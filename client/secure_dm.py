"""Windows-only Signal sessions. Only public bundles and ciphertext go to Server 4."""
import hashlib
import json
import os
from contextlib import contextmanager
from collections.abc import Callable, Iterator
from pathlib import Path
import sqlite3

from client.contracts import ClientError


class Vault:
    """Protect identity, ratchet state and message copies with user-scoped Windows DPAPI."""

    def __init__(self, root: Path, endpoint: str, user: str) -> None:
        """Isolate accounts and servers. Never regenerate a damaged identity."""
        import win32crypt
        from client import superapp_signal

        self.native = superapp_signal
        self.protect = win32crypt.CryptProtectData
        self.unprotect = win32crypt.CryptUnprotectData
        self.user = user
        self.scope = hashlib.sha256(json.dumps([endpoint, user]).encode()).digest()
        root.mkdir(parents=True, exist_ok=True)
        self.path = root / (self.scope.hex() + ".sqlite")
        with self.connection() as db:
            db.execute("CREATE TABLE IF NOT EXISTS records(k BLOB PRIMARY KEY, v BLOB NOT NULL)")
            pair = self.read(db, "device")
            if pair is None:
                pair = self.native.generate_keys()
                self.write(db, "device", pair)
            self.private, self.public = pair

    @contextmanager
    def connection(self) -> Iterator[sqlite3.Connection]:
        """Serialize state transitions even when two local processes share a vault."""
        db = sqlite3.connect(self.path, timeout=2)
        try:
            with db:
                db.execute("PRAGMA secure_delete=ON")
                db.execute("BEGIN IMMEDIATE")
                yield db
        finally:
            db.close()

    def key(self, name: str) -> bytes:
        """Bind the DPAPI entropy to the account and record."""
        return hashlib.sha256(self.scope + name.encode()).digest()

    def read(self, db: sqlite3.Connection, name: str) -> object:
        """Return only authenticated local data."""
        key = self.key(name)
        row = db.execute("SELECT v FROM records WHERE k=?", (key,)).fetchone()
        if row:
            return json.loads(self.unprotect(row[0], key, None, None, 1)[1])
        return None

    def write(self, db: sqlite3.Connection, name: str, value: object) -> None:
        """Persist a protected record in the caller's transaction."""
        key = self.key(name)
        raw = json.dumps(value, ensure_ascii=False).encode()
        sealed = self.protect(raw, None, key, None, None, 1)
        db.execute("INSERT OR REPLACE INTO records VALUES(?,?)", (key, sealed))

    def pin(self, peer: str, bundle: dict) -> None:
        """Trust the first identity, reject all changes until independently resolved."""
        with self.connection() as db:
            old = self.read(db, "peer:" + peer)
            if old is not None and json.loads(old) != bundle:
                raise ClientError("device_changed")
            if old is None:
                self.write(db, "peer:" + peer, json.dumps(bundle, sort_keys=True))

    def number(self, peer: str) -> str:
        """Return the same Signal safety number to both participants."""
        with self.connection() as db:
            public = self.read(db, "peer:" + peer)
            return self.native.safety_number(self.user, self.public, peer, public)

    def encrypt(self, peer: str, data: dict) -> str:
        """Commit the next ratchet and sender's copy before handing ciphertext to the network."""
        body = data["body"]
        if not body.strip() or len(body) > 4000:
            raise ClientError("invalid_data")
        name = "session:" + peer
        text = json.dumps([self.user, peer, data.get("id"), body], ensure_ascii=False)
        with self.connection() as db:
            state, wire = self.native.transform(self.private, self.read(db, "peer:" + peer),
                                                self.read(db, name) or "", self.user, peer, text, True)
            if len(wire) > 44000:
                raise ClientError("invalid_data")
            self.write(db, name, state)
            self.write(db, "post:" + wire, [self.user, peer, data.get("id"), body])
            return wire

    def remember(self, db: sqlite3.Connection, mid: int, wire: str) -> None:
        """Bind a payload to one post and discard superseded local content."""
        bound = self.read(db, "bound:" + wire)
        if bound is not None:
            if bound != mid:
                raise ClientError("invalid_ciphertext")
            return
        self.discard(db, mid)
        self.write(db, "bound:" + wire, mid)
        self.write(db, f"current:{mid}", wire)

    def discard(self, db: sqlite3.Connection, mid: int) -> None:
        """Keep a replay marker instead of a cached copy after an observed deletion."""
        wire = self.read(db, f"current:{mid}")
        if wire:
            db.execute("DELETE FROM records WHERE k IN (?,?)",
                       (self.key("post:" + wire), self.key(f"current:{mid}")))
            self.write(db, "bound:" + wire, -1)

    def decrypt(self, peer: str, row: dict) -> str:
        """Read one message in its own transaction."""
        with self.connection() as db:
            return self.open_row(db, peer, row)

    def decrypt_page(self, peer: str, rows: list) -> list:
        """Read a page in one transaction. A refused message gives None and changes nothing."""
        bodies = []
        with self.connection() as db:
            for row in rows:
                db.execute("SAVEPOINT message")
                try:
                    bodies.append(self.open_row(db, peer, row))
                except Exception:
                    db.execute("ROLLBACK TO message")
                    bodies.append(None)
                db.execute("RELEASE message")
        return bodies

    def open_row(self, db: sqlite3.Connection, peer: str, row: dict) -> str:
        """Read cached rows without advancing twice. Refuse sender or conversation swaps."""
        wire = row["sealed"]
        name = "session:" + peer
        author = row["author"]
        other = peer if author == self.user else self.user
        item = self.read(db, "post:" + wire)
        if item is None:
            if author != peer:
                raise ClientError("device_changed")
            state, text = self.native.transform(self.private, self.read(db, "peer:" + peer),
                                               self.read(db, name) or "", self.user, peer, wire, False)
            item = json.loads(text)
            self.write(db, name, state)
            self.write(db, "post:" + wire, item)
        if (not isinstance(item, list) or len(item) != 4 or author not in (peer, self.user)
                or item[:3] != [author, other, row["id"] if row["edited"] else None]
                or not isinstance(item[3], str) or not 1 <= len(item[3]) <= 4000):
            raise ClientError("invalid_ciphertext")
        self.remember(db, row["id"], wire)
        return item[3]


def open_vault(endpoint: str, user: str) -> Vault:
    """Never silently downgrade if the native library or protected storage fails."""
    return Vault(Path(os.environ["LOCALAPPDATA"]) / "SuperApp" / "Signal", endpoint, user)


class DirectMessages:
    """Keep encrypted DM operations on the network worker, outside the Qt event loop."""

    def __init__(self, request: Callable) -> None:
        """Keep enrollment failures separate from non-DM use."""
        self.request = request
        self.vault = None
        self.error = "encryption_required"
        self.contacts = set()

    async def enroll(self, endpoint: str, user: str) -> None:
        """Register only public material, including on a repeat login."""
        try:
            vault = open_vault(endpoint, user)
            await self.request("signal_publish", {"bundle": json.loads(vault.public)})
            self.vault = vault
        except ClientError as error:
            self.error = str(error)
        except Exception:
            self.error = "device_unavailable"

    async def process(self, op: str, data: dict, changed: int | None = None) -> dict:
        """Never send a plaintext body to the WebSocket for a DM."""
        peer = data["user"]
        vault = self.vault
        if op == "delete":
            reply = await self.request(op, data)
            if vault:
                with vault.connection() as db:
                    vault.discard(db, data["id"])
            return reply
        if op == "history":
            page = await self.request(op, data)
            if vault and changed and not any(row["id"] == changed for row in page["posts"]):
                with vault.connection() as db:
                    vault.discard(db, changed)
            if not any(row.get("sealed") for row in page["posts"]):
                return page
            if not vault:
                for row in page["posts"]:
                    if row.pop("sealed", None):
                        row.update(body="Encrypted message · registered device required",
                                   encrypted=True, unavailable=True)
                return page
        if not vault:
            raise ClientError(self.error)
        if peer not in self.contacts:
            value = await self.request("signal_bundle", {"user": peer})
            vault.pin(peer, value["bundle"])
            self.contacts.add(peer)
        if op == "safety_number":
            return {"number": vault.number(peer)}
        if op == "history":
            sealed = [row for row in page["posts"] if row.get("sealed")]
            try:
                bodies = vault.decrypt_page(peer, sealed)
            except Exception:
                bodies = [None] * len(sealed)
            for row, body in zip(sealed, bodies):
                row.pop("sealed")
                row.update(body=body or "Unable to decrypt this message.", encrypted=True)
                if body is None:
                    row["unavailable"] = True
            return page
        if op not in ("send", "edit"):
            raise ClientError("invalid_data")
        wire = {"user": peer, "sealed": vault.encrypt(peer, data)}
        if op == "edit":
            wire["id"] = data["id"]
        reply = await self.request(op, wire)
        with vault.connection() as db:
            vault.remember(db, reply["id"], wire["sealed"])
        return reply
