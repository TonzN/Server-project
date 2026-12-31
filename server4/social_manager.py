"""Persistent friend, invitation and chat actions. Only social clients receive refresh hints."""
import base64
import logging
import hmac
import json
import secrets
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from typing import Any

import asyncpg
import read_positions
import voice_manager as voice

from data_contracts import build_response
from database_manager import get_all_online_users, get_user, server_pool
from group_manager import get_group
from message_manager import push_group
from server_utils import get_user_profile
from traffic import push

logger = logging.getLogger(__name__)

VISIBLE_ACCOUNTS = """
    WITH visible(account) AS (
        SELECT $1::varchar
        UNION SELECT CASE WHEN sender=$1 THEN recipient ELSE sender END
            FROM friendships WHERE accepted AND $1 IN (sender,recipient)
        UNION SELECT other.account FROM memberships mine
            JOIN memberships other ON other.space=mine.space WHERE mine.account=$1
    )
"""


class Denied(Exception):
    """A stable public error code, independent of database diagnostics."""


def require(ok: object, code: str = "forbidden") -> None:
    """Abort and roll back an invalid request."""
    if not ok:
        raise Denied(code)


def field(data: dict, key: str, limit: int = 64) -> str:
    """Validate text before storing it or using it in a lookup."""
    text = data.get(key)
    require(isinstance(text, str) and text.strip() and len(text) <= limit
            and "\x00" not in text, "invalid_data")
    return text.strip()


def number(data: dict, key: str, limit: int = 2147483647) -> int:
    """Accept only positive JSON integers in range."""
    value = data.get(key)
    require(type(value) is int and 0 < value <= limit, "invalid_data")
    return value


def image_value(data: dict) -> str | None:
    """Validate fixed RGBA pixels or an explicit removal without opening image files."""
    require("icon" in data, "invalid_data")
    icon = data["icon"]
    if icon is not None:
        require(isinstance(icon, str) and len(icon) == 12288, "invalid_data")
        try:
            pixels = base64.b64decode(icon, validate=True)
        except ValueError:
            raise Denied("invalid_data") from None
        require(len(pixels) == 48 * 48 * 4, "invalid_data")
    return icon


async def snapshot(db: asyncpg.Connection, uid: str) -> dict:
    """Load only the caller's relationships, invitations and joined spaces."""
    links = await db.fetch("""
        SELECT u.id AS peer, u.username AS name, f.accepted, f.sender=$1 AS outgoing
        FROM friendships f JOIN users u ON u.id=CASE WHEN f.sender=$1 THEN f.recipient ELSE f.sender END
        WHERE $1 IN (f.sender,f.recipient) ORDER BY u.username""", uid)
    invites = await db.fetch("""
        SELECT s.id, s.name, s.kind, u.username AS inviter FROM invitations i
        JOIN spaces s ON s.id=i.space JOIN users u ON u.id=i.inviter
        WHERE i.account=$1 ORDER BY s.id""", uid)
    spaces = await db.fetch("""
        SELECT s.id, s.name, s.kind, m.role,
               CASE WHEN s.icon IS NOT NULL THEN s.icon_version END AS icon_version
        FROM memberships m JOIN spaces s ON s.id=m.space
        WHERE m.account=$1 ORDER BY s.id""", uid)
    by_id = {r["id"]: dict(r, channels=[], members=[], pending=[]) for r in spaces}
    ids = list(by_id)
    for space in by_id.values():
        if space["kind"] == "server":
            space["voice_channels"] = []
    for row in await db.fetch("SELECT * FROM voice_channels WHERE space=ANY($1::int[]) ORDER BY id", ids):
        by_id[row["space"]]["voice_channels"].append(dict(row, people=voice.people(row["id"])))
    for row in await db.fetch("SELECT * FROM channels WHERE space=ANY($1::int[]) ORDER BY id", ids):
        by_id[row["space"]]["channels"].append(dict(row))
    for row in await db.fetch("""
        SELECT space, username AS name, role FROM memberships JOIN users ON id=account
        WHERE space=ANY($1::int[]) ORDER BY username""", ids):
        by_id[row["space"]]["members"].append(dict(row, online=get_user(row["name"]) is not None))
    for row in await db.fetch("""
        SELECT space, username FROM invitations JOIN users ON id=account
        WHERE space=ANY($1::int[]) ORDER BY username""", ids):
        space = by_id[row["space"]]
        if space["role"] != "member":
            space["pending"].append(row["username"])
    peers = {r["peer"]: r["name"] for r in links if r["accepted"]}
    channels = [c["id"] for space in by_id.values() for c in space["channels"]]
    counts = await read_positions.unread(db, uid, peers, channels)
    avatars = await db.fetch(VISIBLE_ACCOUNTS + """
        SELECT u.username, p.revision FROM visible JOIN profile_images p USING(account)
        JOIN users u ON u.id=p.account WHERE p.image IS NOT NULL""", uid)
    return dict(signal_dm=1, global_send=1, avatars=dict(avatars), unread=counts, links=[dict(name=r["name"], accepted=r["accepted"], outgoing=r["outgoing"],
                                          online=r["accepted"] and get_user(r["name"]) is not None)
                       for r in links], invites=[dict(r) for r in invites], spaces=list(by_id.values()))


async def target(db: asyncpg.Connection, data: dict, uid: str) -> str:
    """Resolve a unique peer, never an ID supplied as the acting account."""
    rows = await db.fetch("SELECT id FROM users WHERE username=$1", field(data, "user", 200))
    require(len(rows) == 1, "unknown_user")
    require(rows[0]["id"] != uid, "self")
    return rows[0]["id"]


async def friendship(db: asyncpg.Connection, op: str, uid: str, other: str) -> None:
    """Permit acceptance and rejection only by the pending recipient."""
    if op == "request":
        await db.execute("INSERT INTO friendships(sender,recipient) VALUES($1,$2)", uid, other)
        return
    queries = {
        "accept": "UPDATE friendships SET accepted=true WHERE recipient=$1 AND sender=$2 AND NOT accepted",
        "reject": "DELETE FROM friendships WHERE recipient=$1 AND sender=$2 AND NOT accepted",
        "cancel": "DELETE FROM friendships WHERE sender=$1 AND recipient=$2 AND NOT accepted",
        "unfriend": """DELETE FROM friendships WHERE accepted AND
                       ((sender=$1 AND recipient=$2) OR (sender=$2 AND recipient=$1))"""
    }
    require(op in queries, "invalid_operation")
    result = await db.execute(queries[op], uid, other)
    require(result.endswith(" 1"), "wrong_state")


async def audience(db: asyncpg.Connection, space: int) -> set[str]:
    """Resolve the recipients of a refresh notification."""
    return {r[0] for r in await db.fetch("""
        SELECT account FROM memberships WHERE space=$1
        UNION SELECT account FROM invitations WHERE space=$1""", space)}


async def manage(db: asyncpg.Connection, uid: str, op: str, data: dict) -> set[str]:
    """Serialize role and membership changes on the space row."""
    if op == "create":
        kind = field(data, "kind")
        require(kind in ("group", "server"), "invalid_data")
        sid = await db.fetchval("INSERT INTO spaces(name,kind) VALUES($1,$2) RETURNING id",
                                field(data, "name"), kind)
        await db.execute("INSERT INTO memberships VALUES($1,$2,'owner')", sid, uid)
        await db.execute("INSERT INTO channels(space,name) VALUES($1,'general')", sid)
        return set()
    sid = number(data, "space")
    kind = await db.fetchval("SELECT kind FROM spaces WHERE id=$1 FOR UPDATE", sid)
    require(kind)
    role = await db.fetchval("SELECT role FROM memberships WHERE space=$1 AND account=$2", sid, uid)
    notify = await audience(db, sid)
    if op in ("join", "decline"):
        require(await db.fetchval("DELETE FROM invitations WHERE space=$1 AND account=$2 RETURNING true",
                                  sid, uid))
        if op == "join":
            await db.execute("INSERT INTO memberships VALUES($1,$2,'member')", sid, uid)
    elif op == "leave":
        require(role in ("admin", "member"))
        await db.execute("DELETE FROM memberships WHERE space=$1 AND account=$2", sid, uid)
        await db.execute("DELETE FROM invitations WHERE space=$1 AND inviter=$2", sid, uid)
    elif op == "rename_space":
        require(role == "owner")
        await db.execute("UPDATE spaces SET name=$2 WHERE id=$1", sid, field(data, "name"))
    elif op == "set_icon":
        require(kind == "server" and role == "owner")
        icon = image_value(data)
        await db.execute("UPDATE spaces SET icon=$2, icon_version=icon_version+1 WHERE id=$1", sid, icon)
    elif op == "rename_channel":
        require(kind == "server" and role in ("owner", "admin"))
        require(await db.fetchval("""
            UPDATE channels SET name=$3 WHERE space=$1 AND id=$2 RETURNING true""",
            sid, number(data, "channel"), field(data, "name")))
    elif op == "voice_create":
        require(kind == "server" and role in ("owner", "admin"))
        await db.execute("INSERT INTO voice_channels(space,name) VALUES($1,$2)", sid, field(data, "name"))
    elif op == "channel":
        require(kind == "server" and role in ("owner", "admin"))
        await db.execute("INSERT INTO channels(space,name) VALUES($1,$2)", sid, field(data, "name"))
    else:
        require(role in ("owner", "admin"))
        other = await target(db, data, uid)
        previous = await db.fetchval("SELECT role FROM memberships WHERE space=$1 AND account=$2",
                                     sid, other)
        if op == "invite":
            require(not previous, "already_member")
            await db.execute("INSERT INTO invitations VALUES($1,$2,$3)", sid, other, uid)
            notify.add(other)
        elif op == "revoke":
            require(await db.fetchval("DELETE FROM invitations WHERE space=$1 AND account=$2 RETURNING true",
                                      sid, other))
        elif op == "remove":
            require(previous == "member" or (role == "owner" and previous == "admin"))
            await db.execute("DELETE FROM memberships WHERE space=$1 AND account=$2", sid, other)
        elif op in ("promote", "demote"):
            require(role == "owner" and previous == ("member" if op == "promote" else "admin"))
            await db.execute("UPDATE memberships SET role=$3 WHERE space=$1 AND account=$2",
                             sid, other, "admin" if op == "promote" else "member")
        else:
            raise Denied("invalid_operation")
        if op in ("remove", "demote"):
            await db.execute("DELETE FROM invitations WHERE space=$1 AND inviter=$2", sid, other)
    return notify


def public_bundle(data: dict) -> str:
    """Accept only public libsignal fields. Clients verify the signatures."""
    bundle = data.get("bundle")
    lengths = {"identity": 33, "signed": 33, "signature": 64, "kyber": 1569, "kyber_signature": 64}
    require(isinstance(bundle, dict) and set(bundle) == set(lengths) | {"registration"}, "invalid_data")
    require(type(bundle["registration"]) is int and 1 <= bundle["registration"] <= 16380, "invalid_data")
    for key, size in lengths.items():
        value = bundle[key]
        require(isinstance(value, str) and len(value) <= 2100, "invalid_data")
        try:
            raw = base64.b64decode(value, validate=True)
        except ValueError:
            raise Denied("invalid_data") from None
        require(len(raw) == size and base64.b64encode(raw).decode() == value, "invalid_data")
    return json.dumps(bundle, sort_keys=True, separators=(",", ":"))


async def publish_device(db: asyncpg.Connection, uid: str, data: dict) -> None:
    """Pin one public bundle per account. Never silently replace a lost identity."""
    bundle = public_bundle(data)
    await db.execute("INSERT INTO signal_devices VALUES($1,$2) ON CONFLICT DO NOTHING", uid, bundle)
    saved = await db.fetchval("SELECT bundle FROM signal_devices WHERE account=$1", uid)
    require(saved == bundle, "device_changed")


async def sealed_body(db: asyncpg.Connection, uid: str, peer: str, data: dict) -> str:
    """Require enrolled endpoints and bounded Signal envelopes for private writes."""
    wire = data.get("sealed")
    require("body" not in data and isinstance(wire, str), "encryption_required")
    require(3 < len(wire) <= 44000 and wire[:2] in ("2.", "3."), "invalid_data")
    try:
        raw = base64.b64decode(wire[2:], validate=True)
    except ValueError:
        raise Denied("invalid_data") from None
    require(len(raw) >= 32 and base64.b64encode(raw).decode() == wire[2:], "invalid_data")
    require(await db.fetchval("SELECT count(*) FROM signal_devices WHERE account IN ($1,$2)", uid, peer) == 2,
            "device_missing")
    return wire


async def change_message(db: asyncpg.Connection, uid: str, op: str, data: dict,
                         cid: int | None = None, peer: str | None = None) -> dict:
    """Mutate one owned row. Deletion and its encrypted audit entry commit together."""
    public = cid is None and peer is None
    mid = number(data, "id", 2147483647 if public else 2**63-1)
    deleted = op == "delete"
    sealed = await sealed_body(db, uid, peer, data) if peer and not deleted else None
    text = "" if deleted or peer else field(data, "body", 4000)
    if public:
        changed = await db.fetchval("""
            UPDATE messages SET message=$1, deleted=$2, edited=NOT $2
            WHERE message_id=$3 AND receiver='global' AND NOT deleted
            AND sender=(SELECT username FROM users WHERE id=$4)
            AND (SELECT count(*) FROM users WHERE username=messages.sender)=1
            AND NOT EXISTS (SELECT 1 FROM users WHERE username='global')
            RETURNING message_id""", text, deleted, mid, uid)
    else:
        changed = await db.fetchval("""
            UPDATE posts SET body=$1, deleted=$2, edited=NOT $2, sealed=$7
            WHERE id=$3 AND author=$4 AND NOT deleted AND (channel=$5 OR peer=$6)
            RETURNING id""", text, deleted, mid, uid, cid, peer, sealed)
    require(changed)
    if deleted:
        key = hmac.digest(read_positions.master(), b"deletion-audit/v1", "sha256")
        nonce = secrets.token_bytes(12)
        raw = json.dumps([uid, "messages" if public else "posts", mid]).encode()
        sealed = nonce + AESGCM(key).encrypt(nonce, raw, b"v1")
        await db.execute("INSERT INTO deletion_audit(sealed) VALUES($1)", sealed)
    return {"id": mid, "public": public}


async def chat(db: asyncpg.Connection, uid: str, op: str, data: dict) -> tuple[dict, set[str]]:
    """Authorize each page or post. A direct conversation requires a current friendship."""
    require(("channel" in data) != ("user" in data), "invalid_data")
    cid = peer = None
    if "channel" in data:
        cid = number(data, "channel")
        sid = await db.fetchval("""
            SELECT c.space FROM channels c JOIN memberships m ON m.space=c.space
            WHERE c.id=$1 AND m.account=$2 FOR SHARE OF m""", cid, uid)
        require(sid)
    else:
        peer = await target(db, data, uid)
        require(await db.fetchval("""SELECT true FROM friendships WHERE accepted AND
            ((sender=$1 AND recipient=$2) OR (sender=$2 AND recipient=$1)) FOR SHARE""", uid, peer))
    if op == "signal_bundle":
        require(peer is not None, "invalid_data")
        bundle = await db.fetchval("SELECT bundle FROM signal_devices WHERE account=$1", peer)
        require(bundle, "device_missing")
        return {"bundle": json.loads(bundle)}, set()
    if op == "mark_read":
        mid = number(data, "id", 2**63-1)
        require(await db.fetchval("""SELECT true FROM posts WHERE id=$1 AND
            (channel=$2 OR (author=$3 AND peer=$4) OR (author=$4 AND peer=$3))""",
                                  mid, cid, uid, peer))
        await read_positions.advance(db, uid, f"channel:{cid}" if cid else "dm:" + peer, mid)
        return {}, set()
    if op in ("edit", "delete"):
        result = await change_message(db, uid, op, data, cid, peer)
        recipients = {peer} if peer else {r[0] for r in await db.fetch(
            "SELECT account FROM memberships WHERE space=$1", sid)}
        return result, recipients
    if op == "send":
        sealed = await sealed_body(db, uid, peer, data) if peer else None
        mid = await db.fetchval("""
            INSERT INTO posts(channel,peer,author,body,sealed) VALUES($1,$2,$3,$4,$5) RETURNING id""",
                                cid, peer, uid, "" if peer else field(data, "body", 4000), sealed)
        recipients = {peer} if peer else {r[0] for r in await db.fetch(
            "SELECT account FROM memberships WHERE space=$1", sid)}
        return {"id": mid}, recipients
    before = number(data, "before", 2**63-1) if "before" in data else 2**63-1
    rows = await db.fetch("""
        SELECT p.id, u.username AS author, p.body, p.sealed, p.sent, p.edited, p.deleted FROM posts p JOIN users u ON u.id=p.author
        WHERE NOT p.deleted AND p.id<$1 AND (p.channel=$2 OR (p.author=$3 AND p.peer=$4) OR
                            (p.author=$4 AND p.peer=$3)) ORDER BY p.id DESC LIMIT 51""",
                          before, cid, uid, peer)
    return {"posts": [dict(r, sent=r["sent"].isoformat()) for r in reversed(rows[:50])],
            "more": len(rows) > 50}, set()


async def execute(db: asyncpg.Connection, uid: str, data: dict) -> tuple[dict, set[str]]:
    """Route one validated operation within the caller's transaction."""
    op = field(data, "op")
    if op == "sync":
        return await snapshot(db, uid), set()
    if op == "signal_publish":
        await publish_device(db, uid, data)
        return {}, set()
    if op == "set_avatar":
        require(set(data) == {"op", "icon"}, "invalid_data")
        await db.execute("""
            INSERT INTO profile_images(account,image) VALUES($1,$2)
            ON CONFLICT(account) DO UPDATE SET image=EXCLUDED.image,
                revision=profile_images.revision+1""", uid, image_value(data))
        contacts = await db.fetch(VISIBLE_ACCOUNTS + " SELECT account FROM visible", uid)
        return {}, {r["account"] for r in contacts}
    if op == "get_avatars":
        names = data.get("names")
        require(isinstance(names, list) and 1 <= len(names) <= 12 and
                all(isinstance(n, str) and 0 < len(n) <= 200 and "\x00" not in n for n in names),
                "invalid_data")
        rows = await db.fetch(VISIBLE_ACCOUNTS + """
            SELECT u.username, p.image, p.revision FROM visible JOIN profile_images p USING(account)
            JOIN users u ON u.id=p.account WHERE p.image IS NOT NULL AND u.username=ANY($2::text[])""",
            uid, names)
        return {"avatars": {r["username"]: [r["revision"], r["image"]] for r in rows}}, set()
    if op == "get_icon":
        row = await db.fetchrow("""
            SELECT s.icon, s.icon_version FROM spaces s JOIN memberships m ON m.space=s.id
            WHERE s.id=$1 AND m.account=$2 AND s.kind='server'""", number(data, "space"), uid)
        require(row)
        return dict(row), set()
    if op == "mark_read" and data.get("global") is True:
        mid = number(data, "id", 2147483647)
        require(await db.fetchval("""SELECT true FROM messages WHERE message_id=$1
            AND receiver='global' AND NOT EXISTS(SELECT 1 FROM users WHERE username='global')""", mid))
        await read_positions.advance(db, uid, "global", mid)
        return {}, set()
    if op in ("edit", "delete") and data.get("global") is True:
        require("channel" not in data and "user" not in data, "invalid_data")
        return await change_message(db, uid, op, data), set()
    if op == "global_send":
        require(set(data) == {"op", "body"}, "invalid_data")
        mid = await db.fetchval("""
            INSERT INTO messages(sender,receiver,message) SELECT username,'global',$2 FROM users
            WHERE id=$1 RETURNING message_id""", uid, field(data, "body", 4000))
        require(mid)
        return {"id": mid}, set()
    if op == "global_history":
        before = number(data, "before", 2**63-1) if "before" in data else 2**63-1
        rows = await db.fetch("""
            SELECT message_id AS id, sender AS author, message AS body, timestamp AS sent, edited, deleted
            FROM messages WHERE receiver='global' AND NOT deleted AND message_id < $1::bigint
            AND NOT EXISTS (SELECT 1 FROM users WHERE username='global')
            ORDER BY message_id DESC LIMIT 51""", before)
        return {"posts": [dict(r, sent=r["sent"].isoformat()) for r in reversed(rows[:50])],
                "more": len(rows) > 50}, set()
    if op in ("request", "accept", "reject", "cancel", "unfriend"):
        other = await target(db, data, uid)
        await friendship(db, op, uid, other)
        return {}, {other}
    if op in ("signal_bundle", "history", "send", "mark_read", "edit", "delete"):
        return await chat(db, uid, op, data)
    return {}, await manage(db, uid, op, data)


def refresh(names: list[str], hint: dict | None = None, private: bool = False) -> None:
    """Send a content-free invalidation only to opted-in clients. Phones get none for private messages."""
    sockets = [socket for name in names if getattr(socket := get_user(name), "social_enabled", False)
               and not (private and getattr(socket, "mobile", False))]
    push(sockets, build_response(hint or {"event": "refresh"}, "social_event").encode())


async def voice_action(db: asyncpg.Connection, profile: dict, data: dict) -> tuple[dict, set]:
    """Bind voice_join(channel) and voice_leave() to this socket, never a supplied username."""
    if data["op"] == "voice_leave":
        seat = voice.seats.get(profile["name"])
        if not seat or seat.socket is not profile["socket"]:
            return {}, set()
        sid = seat.space
        await voice.leave(profile["name"], profile["socket"])
        return {}, await audience(db, sid)
    channel = number(data, "channel")
    sid = await db.fetchval("""
        SELECT v.space FROM voice_channels v JOIN memberships m ON v.space=m.space
        JOIN spaces s ON s.id=v.space WHERE v.id=$1 AND m.account=$2 AND s.kind='server'
        FOR SHARE OF m""", channel, profile["id"])
    require(sid)
    recipients = await audience(db, sid)
    try:
        result = await voice.join(profile, sid, channel)
    except Exception:
        raise Denied("voice_unavailable") from None
    if "error" in result:
        raise Denied(result["error"])
    return result, recipients


async def social(data: Any, token: str | None) -> dict:
    """Use the authenticated identity and publish notifications only after commit."""
    profile = get_user_profile(token)
    if not profile or get_user(profile["name"]) is not profile["socket"]:
        return {"ok": False, "error": "unauthorized"}
    try:
        require(isinstance(data, dict), "invalid_data")
        data = dict(data, op=field(data, "op"))
        if data["op"] in ("global_history", "global_send") or data.get("global") is True:
            require(profile.get("subscribed_room") == "global")
        uid = profile["id"]
        async with server_pool.get_pool("main_pool").acquire() as db:
            isolation = "repeatable_read" if data.get("op") == "sync" else "read_committed"
            async with db.transaction(isolation=isolation):
                if data.get("op") in ("voice_join", "voice_leave"):
                    result, recipients = await voice_action(db, profile, data)
                else:
                    result, recipients = await execute(db, uid, data)
                names = await db.fetch("SELECT username FROM users WHERE id=ANY($1::varchar[])",
                                       list(recipients - {uid})) if recipients else []
        if data.get("op") in ("remove", "leave"):
            name = data["user"].strip() if data["op"] == "remove" else profile["name"]
            await voice.leave(name, space=data["space"])
        profile["socket"].social_enabled = True
        targets = [row[0] for row in names]
        hint = None
        if data.get("op") in ("edit", "delete"):
            logger.info("event=message_%s", "deleted" if data["op"] == "delete" else "edited")
            hint = dict(result, event="changed")
            if result["public"]:
                targets = [name for name in get_all_online_users() if name != profile["name"]]
        elif data["op"] == "global_send":
            logger.info("event=message_sent")
            push_group(get_group("global"), profile["name"], field(data, "body", 4000))
        elif data.get("op") == "send":
            logger.info("event=message_sent")
        refresh(targets, hint, "user" in data and data["op"] in ("send", "edit", "delete"))
        return {"ok": True, "result": result}
    except Denied as exc:
        return {"ok": False, "error": str(exc)}
    except (asyncpg.UniqueViolationError, asyncpg.SerializationError):
        return {"ok": False, "error": "conflict"}
    except Exception as exc:
        logger.warning("event=social_failed error=%s", type(exc).__name__)
        return {"ok": False, "error": "unavailable"}
