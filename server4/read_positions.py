"""Private read cursors. PostgreSQL sees opaque lookups and authenticated ciphertext."""
from functools import lru_cache
import hmac
import json
import os
from pathlib import Path
import secrets

import asyncpg
from cryptography.hazmat.primitives.ciphers.aead import AESGCM


@lru_cache(maxsize=1)
def master() -> bytes:
    """Fail closed on missing or shared key material."""
    path = Path.home() / ".config/server4/positions.key"
    info = path.stat()
    if info.st_uid != os.getuid() or info.st_mode & 0o077:
        raise RuntimeError("Unsafe read position key permissions")
    key = path.read_bytes()
    if len(key) != 32:
        raise RuntimeError("Invalid read position key")
    return key


def lookup(uid: str, stream: str) -> bytes:
    """Use a keyed index so no account, channel or peer is stored in the clear."""
    raw = json.dumps([uid, stream]).encode()
    return hmac.digest(master(), b"index/v1/" + raw, "sha256")


def cipher() -> AESGCM:
    """Separate encryption and lookup keys."""
    return AESGCM(hmac.digest(master(), b"positions/v1", "sha256"))


def opened(key: bytes, sealed: bytes) -> int:
    """Authenticate the associated index before interpreting a cursor."""
    return int.from_bytes(cipher().decrypt(sealed[:12], sealed[12:], key), "big")


async def advance(db: asyncpg.Connection, uid: str, stream: str, mid: int) -> None:
    """Serialize competing first writes and ignore late acknowledgements."""
    key = lookup(uid, stream)
    await db.execute("SELECT pg_advisory_xact_lock($1::bigint)", int.from_bytes(key[:8], "big", signed=True))
    old = await db.fetchval("SELECT sealed FROM read_positions WHERE lookup=$1", key)
    if old and opened(key, old) >= mid:
        return
    nonce = secrets.token_bytes(12)
    sealed = nonce + cipher().encrypt(nonce, mid.to_bytes(8, "big"), key)
    await db.execute("""INSERT INTO read_positions VALUES($1,$2)
        ON CONFLICT(lookup) DO UPDATE SET sealed=excluded.sealed""", key, sealed)


async def unread(db: asyncpg.Connection, uid: str, peers: dict, channels: list) -> dict:
    """Count only incoming messages from the authorized snapshot, in bulk."""
    streams = ["global"] + ["dm:" + peer for peer in peers] + ["channel:" + str(c) for c in channels]
    keys = [lookup(uid, stream) for stream in streams]
    rows = await db.fetch("SELECT lookup,sealed FROM read_positions WHERE lookup=ANY($1::bytea[])", keys)
    known = {r[0]: opened(*r) for r in rows}
    public, private = await db.fetchrow("SELECT public_id,private_id FROM history_cutoff")
    positions = [max(known.get(k, 0), private) for k in keys[1:]]
    result = {}
    count, last = await db.fetchrow("""
        SELECT count(*),max(message_id) FROM messages
        WHERE receiver='global' AND NOT deleted AND message_id>$1 AND sender<>(SELECT username FROM users WHERE id=$2)
        AND NOT EXISTS(SELECT 1 FROM users WHERE username='global')""", max(public, known.get(keys[0], 0)), uid)
    if count:
        result["global"] = [count, last]
    for peer, count, last in await db.fetch("""
            SELECT author,count(*),max(id) FROM posts
            JOIN unnest($1::varchar[], $2::bigint[]) AS t(person,pos) ON author=person
            WHERE peer=$3 AND NOT deleted AND id>pos GROUP BY author""", list(peers), positions[:len(peers)], uid):
        result["dm:" + peers[peer]] = [count, last]
    for cid, count, last in await db.fetch("""
            SELECT channel,count(*),max(id) FROM posts
            JOIN unnest($1::int[], $2::bigint[]) AS t(cid,pos) ON channel=cid
            WHERE author<>$3 AND NOT deleted AND id>pos GROUP BY channel""", channels, positions[len(peers):], uid):
        result["channel:" + str(cid)] = [count, last]
    return result
