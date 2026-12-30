"""Local SSH operator actions. Never register these as WebSocket handlers."""
import asyncio
from contextlib import asynccontextmanager
import hmac
import json
import logging
import os
import re
import tempfile
from pathlib import Path
import secrets

from cryptography.hazmat.primitives.ciphers.aead import AESGCM

from database_manager import get_user, get_session_socket, server_pool
import read_positions
from loads import config, private_file

logger = logging.getLogger(__name__)
account_lock = asyncio.Lock()
POLICY = Path.home() / ".config/server4/client-policy.json"
FLOOR = config["minimum_client_version"]
published = "0.0.0"
active_minimum = FLOOR


def release_number(value: str) -> tuple:
    """Use numeric ordering for validated semantic release numbers."""
    if not isinstance(value, str) or not re.fullmatch(r"(?:0|[1-9][0-9]{0,4})(?:\.(?:0|[1-9][0-9]{0,4})){2}", value):
        raise ValueError("Invalid client version")
    return tuple(map(int, value.split(".")))


def load_policy() -> None:
    """Recover the last activated release across code deployments."""
    global published, active_minimum
    if POLICY.exists():
        saved = private_file(POLICY)
        if release_number(saved["minimum"]) > release_number(saved["release"]):
            raise ValueError("Invalid client policy")
        published = saved["release"]
        active_minimum = max(FLOOR, saved["minimum"], key=release_number)


def client_policy(data: dict) -> dict:
    """Read or atomically persist an SSH-approved minimum. Reject stale releases."""
    global published, active_minimum
    if data["action"] == "activate_minimum":
        minimum, release = data.get("minimum"), data.get("release")
        if (not release_number(FLOOR) <= release_number(minimum) <= release_number(release)
                or release_number(release) < release_number(published)
                or (release == published and minimum != active_minimum)):
            return {"ok": False}
        with tempfile.NamedTemporaryFile(mode="w", dir=POLICY.parent, delete=False) as file:
            json.dump(dict(minimum=minimum, release=release), file)
            file.flush()
            os.fsync(file.fileno())
        os.replace(file.name, POLICY)
        published = release
        active_minimum = minimum
        logger.info("event=minimum_activated")
    return dict(ok=True, minimum=active_minimum, floor=FLOOR, release=published)


def index(uid: str) -> bytes:
    """Separate opaque ban indexes from read position lookups."""
    return hmac.digest(read_positions.master(), b"ban/v1/" + uid.encode(), "sha256")


async def banned(uid: str) -> bool:
    """Check persistent suspension during the serialized final login step."""
    return bool(await server_pool.get_pool("main_pool").fetchval(
        "SELECT true FROM account_bans WHERE lookup=$1", index(uid)))


def audit(uid: str, action: str, old: str, new: str) -> bytes:
    """Seal target and operation without storing credentials or usernames."""
    key = hmac.digest(read_positions.master(), b"operator-audit/v1", "sha256")
    nonce = secrets.token_bytes(12)
    raw = json.dumps(["administrator", uid, action, old, new]).encode()
    return nonce + AESGCM(key).encrypt(nonce, raw, b"v1")


def session(name: str, uid: str) -> object | None:
    """Match account ID as well as name, including a pending login."""
    ws = get_user(name) or get_session_socket(name)
    if ws and ws.close_code is None and getattr(ws, "account_id", None) == uid:
        return ws
    return None


async def accounts() -> list:
    """Read only public display fields and volatile session references."""
    pool = server_pool.get_pool("main_pool")
    async with pool.acquire() as db, db.transaction(isolation="repeatable_read", readonly=True):
        rows = await db.fetch("SELECT id, username, permission_level FROM users ORDER BY lower(username), id")
        bans = {row[0] for row in await db.fetch("SELECT lookup FROM account_bans")}
    result = []
    for uid, name, role in rows:
        ws = session(name, uid)
        result.append(dict(id=uid, name=name, role=role, banned=index(uid) in bans,
                           session=ws.trace if ws else ""))
    return result


async def operate(data: dict) -> dict:
    """Apply a confirmed operation once. Reject stale session or role selections."""
    action, uid = data.get("action"), data.get("id")
    if action in ("client_policy", "activate_minimum"):
        return client_policy(data)
    if action == "accounts":
        return {"ok": True, "accounts": await accounts()}
    if action not in ("role", "ban", "unban", "disconnect") or not isinstance(uid, str):
        return {"ok": False}
    close = None
    pool = server_pool.get_pool("main_pool")
    async with account_lock:
        async with pool.acquire() as db, db.transaction():
            row = await db.fetchrow("SELECT username, permission_level FROM users WHERE id=$1 FOR UPDATE", uid)
            if not row:
                return {"ok": False}
            name, role = row
            old = new = ""
            if action == "role":
                old, new = role, data.get("role")
                if old != data.get("previous") or new not in ("basic", "admin") or old == new:
                    return {"ok": False}
                await db.execute("UPDATE users SET permission_level=$1 WHERE id=$2", new, uid)
            elif action == "ban":
                if not await db.fetchval("""INSERT INTO account_bans VALUES($1)
                        ON CONFLICT DO NOTHING RETURNING true""", index(uid)):
                    return {"ok": False}
                close = session(name, uid)
            elif action == "unban":
                if not await db.fetchval("DELETE FROM account_bans WHERE lookup=$1 RETURNING true", index(uid)):
                    return {"ok": False}
            else:
                close = session(name, uid)
                if not close or data.get("session") != close.trace:
                    return {"ok": False}
            await db.execute("INSERT INTO operator_audit(sealed) VALUES($1)", audit(uid, action, old, new))
        if close:
            close.revoked = True
    if close:
        await close.close(1008, "banned" if action == "ban" else "signed_out")
    logger.info("event=operator_%s", action)
    return {"ok": True}


async def handle(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
    """Serve a single size-limited local command with a generic failure response."""
    try:
        try:
            data = json.loads(await asyncio.wait_for(reader.readline(), 3))
            result = await operate(data) if isinstance(data, dict) else {"ok": False}
        except Exception:
            logger.warning("event=operator_failed")
            result = {"ok": False}
        writer.write(json.dumps(result).encode())
        await asyncio.wait_for(writer.drain(), 5)
    except (OSError, asyncio.TimeoutError):
        pass
    finally:
        writer.close()


@asynccontextmanager
async def control_socket(folder: Path):
    """Only bind inside the existing private, owner-controlled directory."""
    info = folder.stat()
    if folder.is_symlink() or info.st_uid != os.getuid() or info.st_mode & 0o077:
        raise RuntimeError("Unsafe control directory")
    path = folder / "operator.sock"
    server = await asyncio.start_unix_server(handle, path=path, limit=4096)
    try:
        path.chmod(0o600)
        async with server:
            yield
    finally:
        path.unlink(missing_ok=True)
