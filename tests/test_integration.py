"""Exercise real database operations and loopback WebSockets on isolated Ubuntu fixtures."""
import asyncio
import base64
from contextlib import redirect_stdout
import io
import json
import os
import secrets
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
import uuid
from unittest.mock import patch

import asyncpg
import websockets

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "server4"))
import server_manager as server
import database_manager as db
import group_manager as groups


@unittest.skipUnless(os.getenv("SERVER4_INTEGRATION") == "1", "Kjør python run_server.py --test for å ta med integrasjonstestene.")
class IntegrationTests(unittest.IsolatedAsyncioTestCase):
    @classmethod
    def setUpClass(cls) -> None:
        """Start PostgreSQL on a private Unix socket with TCP disabled."""
        temp = tempfile.TemporaryDirectory(dir="/tmp")
        cls.addClassCleanup(temp.cleanup)
        cls.root = Path(temp.name)
        binaries = max(Path("/usr/lib/postgresql").glob("*/bin/initdb"),
                       key=lambda p: int(p.parents[1].name)).parent
        data = cls.root / "pg"
        subprocess.run([binaries / "initdb", "-D", data, "-U", "tester", "-A", "trust",
                        "--no-sync", "--no-locale", "-E", "UTF8"], check=True, stdout=subprocess.DEVNULL)
        control = [binaries / "pg_ctl", "-D", data, "-s", "-w"]
        subprocess.run([*control, "-l", cls.root / "pg.log", "-o",
                        f"-h '' -k {cls.root} -F", "start"], check=True)
        cls.addClassCleanup(subprocess.run, [*control, "-m", "immediate", "stop"], check=True)

    async def asyncSetUp(self) -> None:
        """Use only the disposable cluster and redirect legacy file writes."""
        # Legacy error output can contain SQL row values. Keep it out of CI logs.
        quiet = redirect_stdout(io.StringIO())
        quiet.__enter__()
        self.addCleanup(quiet.__exit__, None, None, None)
        self.pool = await asyncpg.create_pool(host=str(self.root), port=5432, user="tester",
                                             database="postgres", min_size=1, max_size=4)
        self.addAsyncCleanup(self.pool.close)
        migrations = Path(__file__).resolve().parents[1] / "server4/migrations"
        await self.pool.execute("DROP SCHEMA public CASCADE; CREATE SCHEMA public")
        await self.pool.execute((migrations / "base/000_users_messages.sql").read_text(encoding="utf-8"))
        for migration in sorted(migrations.glob("*.sql")):
            await self.pool.execute(migration.read_text(encoding="utf-8"))
        patches = [patch.object(server.read_positions, "master", return_value=secrets.token_bytes(32)),
                   patch.object(server, "traffic", server.Traffic()),
                   patch.object(server.utils, "runtime_settings",
                                return_value={"SERVER4_JWT_SECRET": secrets.token_urlsafe(48)}),
                   patch.dict(db.server_pool._pools, {"main_pool": self.pool}),
                   patch.dict(groups._groups, {"global": groups.GroupChat("global")}, clear=True)]
        for registry in (db._user_profiles, db._online_users, groups._rooms,
                         groups._room_invites, groups._user_room2):
            patches.append(patch.dict(registry, clear=True))
        for item in patches:
            item.start()
            self.addCleanup(item.stop)
        listener = await websockets.serve(server.client_handler, "127.0.0.1", 0)
        self.listener = listener
        self.addAsyncCleanup(listener.wait_closed)
        self.addCleanup(listener.close)
        self.url = f"ws://127.0.0.1:{listener.sockets[0].getsockname()[1]}"

    async def connect(self) -> tuple:
        """Read the initial token without logging it."""
        ws = await websockets.connect(self.url, open_timeout=3, close_timeout=2)
        self.addAsyncCleanup(ws.close)
        token, tag = json.loads(await asyncio.wait_for(ws.recv(), 5))["data"]
        self.assertEqual(tag, "join_protocol")
        self.assertTrue(token)
        return ws, token

    async def call(self, client: tuple, action: str, data: object) -> str:
        """Send a protocol request and verify the reply framing and tag."""
        ws, token = client
        if action in ("veus", "create_user", "set_user"):
            data = dict(data, client_version=server.config["minimum_client_version"])
        await ws.send(json.dumps(dict(v=1, action=action, data=data, tag="test", token=token)))
        raw = await asyncio.wait_for(ws.recv(), 5)
        self.assertTrue(raw.endswith(b"\n"))
        reply, tag = json.loads(raw)["data"]
        self.assertEqual(tag, "test")
        return reply

    async def register(self, name: str) -> tuple:
        """Register a synthetic account and finish the login handshake."""
        client = await self.connect()
        data = {"username": name, "password": "fixture-only"}
        self.assertEqual(await self.call(client, "create_user", data), "1")
        reply = await self.call(client, "set_user", data)
        self.assertTrue(reply["token"] != client[1])
        client = client[0], reply["token"]
        return client

    async def existing_user(self, name: str) -> tuple:
        """Log in from a seeded account independently of registration."""
        await db.db_add_user_profile([name, server.utils.hash_password("fixture-only"),
                                      "basic", "normal"])
        return await self.sign_in(name)

    async def sign_in(self, name: str) -> tuple:
        """Connect a new socket to an existing fixture account."""
        client = await self.connect()
        data = {"username": name, "password": "fixture-only"}
        self.assertEqual(await self.call(client, "veus", data), "1")
        reply = await self.call(client, "set_user", data)
        self.assertTrue(reply["token"] != client[1])
        client = client[0], reply["token"]
        return client

    async def social(self, client: tuple, op: str, error: str = "", **values) -> dict:
        """Consume refresh hints independently from the tagged response."""
        ws, token = client
        await ws.send(json.dumps(dict(action="social", data=dict(op=op, **values),
                                      token=token, tag="reply")))
        while True:
            payload, tag = json.loads(await asyncio.wait_for(ws.recv(), 4))["data"]
            if tag == "social_event":
                if payload.get("event") == "changed":
                    self.assertEqual(set(payload), {"event", "public", "id"})
                else:
                    self.assertEqual(payload, {"event": "refresh"})
                continue
            self.assertEqual(tag, "reply")
            if error:
                self.assertEqual(payload, {"ok": False, "error": error})
                return {}
            self.assertTrue(payload["ok"], payload.get("error"))
            return payload["result"]

    @staticmethod
    def device() -> dict:
        """Opaque public fixtures for relay tests. Windows tests use actual Signal keys."""
        lengths = dict(identity=33, signed=33, signature=64, kyber=1569, kyber_signature=64)
        return dict(registration=1, **{name: base64.b64encode(secrets.token_bytes(n)).decode()
                                      for name, n in lengths.items()})

    @staticmethod
    def sealed() -> str:
        """Return an opaque test envelope with no cleartext."""
        return "3." + base64.b64encode(secrets.token_bytes(256)).decode()

    async def test_signal_dm(self) -> None:
        """Require both devices, pin identities and never accept a DM plaintext downgrade."""
        a, b = await self.register("ada"), await self.register("bob")
        bundle = self.device()
        await self.social(a, "signal_publish", "invalid_data", bundle=dict(bundle, private="invalid"))
        await self.social(a, "signal_publish", bundle=bundle)
        await self.social(a, "signal_publish", bundle=bundle)
        await self.social(a, "signal_publish", "device_changed", bundle=self.device())
        await self.social(b, "signal_bundle", "forbidden", user="ada")
        await self.social(a, "request", user="bob")
        await self.social(b, "accept", user="ada")
        self.assertEqual((await self.social(b, "signal_bundle", user="ada"))["bundle"], bundle)
        await self.social(a, "signal_bundle", "device_missing", user="bob")
        await self.social(a, "send", "device_missing", user="bob", sealed=self.sealed())
        await self.social(b, "signal_publish", bundle=self.device())
        await self.social(a, "send", "encryption_required", user="bob", body="fixture")
        await self.social(a, "send", "encryption_required", user="bob", body="fixture", sealed=self.sealed())
        await self.social(a, "send", "invalid_data", user="bob", sealed="3.invalid")
        await self.pool.execute("""INSERT INTO posts(author,peer,body)
            SELECT a.id,b.id,'legacy' FROM users a, users b WHERE a.username='ada' AND b.username='bob'""")
        wire = self.sealed()
        mid = (await self.social(a, "send", user="bob", sealed=wire))["id"]
        rows = (await self.social(b, "history", user="ada"))["posts"]
        self.assertEqual([(r["body"], r["sealed"]) for r in rows], [("legacy", None), ("", wire)])
        await self.social(a, "edit", "encryption_required", user="bob", id=mid, body="fixture")
        await self.social(a, "delete", user="bob", id=mid)
        self.assertTrue(await self.pool.fetchval("SELECT deleted AND sealed IS NULL FROM posts WHERE id=$1", mid))
        await self.social(b, "unfriend", user="ada")
        await self.social(a, "signal_bundle", "forbidden", user="bob")

    async def test_friend_flow(self) -> None:
        """Only the recipient can accept. Preserve requests and private messages offline."""
        a = await self.register("ada")
        b = await self.register("bob")
        for client in (a, b):
            await self.social(client, "signal_publish", bundle=self.device())
        await self.social(b, "sync")
        await self.social(a, "request", "self", user="ada")
        await self.social(a, "request", user="bob")
        hint, tag = json.loads(await asyncio.wait_for(b[0].recv(), 3))["data"]
        self.assertEqual((hint, tag), ({"event": "refresh"}, "social_event"))
        await self.social(a, "accept", "wrong_state", user="bob")
        await self.social(b, "request", "conflict", user="ada")
        await self.social(b, "reject", user="ada")
        await self.social(a, "request", user="bob")
        await self.social(a, "cancel", user="bob")
        await b[0].close()
        await self.social(a, "request", user="bob")
        b = await self.sign_in("bob")
        self.assertFalse((await self.social(b, "sync"))["links"][0]["outgoing"])
        await self.social(b, "accept", user="ada")
        await b[0].close()
        await self.social(a, "send", user="bob", sealed=self.sealed())
        b = await self.sign_in("bob")
        self.assertEqual(len((await self.social(b, "history", user="ada"))["posts"]), 1)
        await self.social(a, "unfriend", user="bob")
        await self.social(b, "history", "forbidden", user="ada")
        self.assertFalse((await self.social(b, "sync"))["links"])

    async def test_voice_channels(self) -> None:
        """Only current members obtain scoped microphone tickets for the requested channel."""
        import jwt
        import voice_manager as voice
        a, b = [await self.register(user) for user in ("ada", "bob")]
        await self.social(a, "create", kind="server", name="Club")
        sid = (await self.social(a, "sync"))["spaces"][0]["id"]
        await self.social(a, "voice_create", name="Lobby", space=sid)
        channel = (await self.social(a, "sync"))["spaces"][0]["voice_channels"][0]["id"]
        await self.social(b, "voice_join", "forbidden", channel=channel)
        await self.social(a, "invite", space=sid, user="bob")
        await self.social(b, "join", space=sid)
        await self.social(b, "voice_create", "forbidden", space=sid, name="Other")
        config = dict(url="wss://example.invalid", key="fixture", secret=secrets.token_hex(32))
        with patch.object(voice, "settings", return_value=config), patch.object(voice, "control") as control, \
                patch.dict(voice.seats, clear=True):
            response = await self.social(b, "voice_join", channel=channel, user="ada")
            claims = jwt.decode(response["token"], config["secret"], algorithms=["HS256"])
            self.assertEqual(claims["name"], "bob")
            self.assertEqual(claims["video"]["canPublishSources"], ["microphone"])
            self.assertFalse(claims["video"]["canPublishData"])
            self.assertNotIn("roomAdmin", claims["video"])
            await self.social(b, "voice_join", "voice_busy", channel=channel)
            await voice.leave("bob", object())
            self.assertEqual(voice.people(channel), ["bob"])
            for i in range(7):
                await voice.join(dict(name=f"test{i}", socket=object()), sid, channel)
            await self.social(a, "voice_join", "voice_full", channel=channel)
            await self.social(a, "remove", space=sid, user="bob")
            self.assertNotIn("bob", voice.people(channel))
            self.assertFalse(control.call_args.args[-1])
            await self.social(b, "voice_join", "forbidden", channel=channel)
            await self.social(a, "voice_join", channel=channel)
            await self.social(a, "voice_leave")
            self.assertNotIn("ada", voice.people(channel))

    async def test_profile_images(self) -> None:
        """Enforce self, accepted friend and current co-membership on every fetch."""
        a, b = [await self.register(name) for name in ("ada", "bob")]
        icon = "A" * 12288

        async def images(client: tuple) -> dict:
            """Request the same image regardless of its visibility in sync."""
            return (await self.social(client, "get_avatars", names=["ada"]))["avatars"]

        await self.social(a, "set_avatar", "invalid_data", icon="bad")
        await self.social(b, "set_avatar", "invalid_data", icon=icon, user="ada")
        await self.social(a, "set_avatar", icon=icon)
        self.assertEqual((await images(a))["ada"], [1, icon])
        await self.social(a, "request", user="bob")
        self.assertFalse(await images(b))
        await self.social(b, "accept", user="ada")
        self.assertEqual((await self.social(b, "sync"))["avatars"], {"ada": 1})
        self.assertIn("ada", await images(b))
        await self.social(a, "unfriend", user="bob")
        self.assertFalse(await images(b))
        await self.social(a, "create", name="Study", kind="group")
        sid = (await self.social(a, "sync"))["spaces"][0]["id"]
        await self.social(a, "invite", space=sid, user="bob")
        self.assertFalse(await images(b))
        await self.social(b, "join", space=sid)
        self.assertIn("ada", await images(b))
        await self.social(b, "leave", space=sid)
        self.assertFalse(await images(b))
        await self.social(a, "set_avatar", icon=None)
        self.assertFalse(await images(a))
        await self.social(a, "set_avatar", icon=icon)
        self.assertEqual((await self.social(a, "sync"))["avatars"], {"ada": 3})

    async def test_space_settings(self) -> None:
        """Only members see icons and presence. Renames retain channel identity."""
        a, b = [await self.register(name) for name in ("ada", "bob")]
        await self.social(a, "create", kind="server", name="Club")
        await self.social(a, "create", kind="group", name="Team")
        server, group = (await self.social(a, "sync"))["spaces"]
        sid, gid = server["id"], group["id"]
        cid = server["channels"][0]["id"]
        icon = "A" * 12288
        await self.social(a, "set_icon", "invalid_data", space=sid, icon="!" * 12288)
        await self.social(a, "set_icon", "forbidden", space=gid, icon=icon)
        await self.social(a, "set_icon", space=sid, icon=icon)
        await self.social(a, "rename_space", space=gid, name="Study")
        await self.social(a, "rename_space", space=sid, name="Hiking")
        await self.social(a, "invite", space=sid, user="bob")
        await self.social(b, "get_icon", "forbidden", space=sid)
        await self.social(b, "join", space=sid)
        view = (await self.social(b, "sync"))["spaces"][0]
        self.assertTrue(all(m["online"] for m in view["members"]))
        self.assertEqual(view["name"], "Hiking")
        self.assertNotIn("icon", view)
        self.assertEqual((await self.social(b, "get_icon", space=sid))["icon"], icon)
        await self.social(a, "send", channel=cid, body="😄❤️")
        await b[0].close()
        for _ in range(50):
            if db.get_user("bob") is None:
                break
            await asyncio.sleep(0.02)
        members = (await self.social(a, "sync"))["spaces"][0]["members"]
        self.assertEqual({m["name"]: m["online"] for m in members}, {"ada": True, "bob": False})
        b = await self.sign_in("bob")
        await self.social(b, "rename_channel", "forbidden", space=sid, channel=cid, name="maps")
        await self.social(a, "promote", space=sid, user="bob")
        await self.social(b, "set_icon", "forbidden", space=sid, icon=None)
        await self.social(b, "rename_space", "forbidden", space=sid, name="Other")
        await self.social(b, "rename_channel", "forbidden", space=sid,
                          channel=group["channels"][0]["id"], name="maps")
        await self.social(b, "rename_channel", space=sid, channel=cid, name="maps")
        self.assertEqual((await self.social(b, "history", channel=cid))["posts"][0]["body"], "😄❤️")
        await self.social(a, "set_icon", space=sid, icon=None)
        server, group = (await self.social(a, "sync"))["spaces"]
        self.assertIsNone(server["icon_version"])
        self.assertEqual(group["name"], "Study")
        self.assertEqual((server["channels"][0]["id"], server["channels"][0]["name"]), (cid, "maps"))
        await self.social(b, "leave", space=sid)
        await self.social(b, "get_icon", "forbidden", space=sid)

    async def test_space_access(self) -> None:
        """Access ends on removal, including history and pending admin invitations."""
        a, b, c = [await self.register(name) for name in ("ada", "bob", "cy")]
        await self.social(a, "create", name="Same", kind="server")
        await self.social(a, "create", name="Same", kind="group")
        first, second = (await self.social(a, "sync"))["spaces"]
        sid, cid = first["id"], first["channels"][0]["id"]
        await self.social(a, "channel", "forbidden", space=second["id"], name="extra")
        await self.social(a, "send", channel=cid, body="fixture")
        await self.social(a, "invite", space=sid, user="bob")
        await self.social(c, "join", "forbidden", space=sid)
        await self.social(b, "history", "forbidden", channel=cid)
        await self.social(b, "join", space=sid)
        self.assertEqual(len((await self.social(b, "history", channel=cid))["posts"]), 1)
        await self.social(b, "channel", "forbidden", space=sid, name="two")
        await self.social(a, "promote", space=sid, user="bob")
        await self.social(b, "channel", space=sid, name="two")
        extra = (await self.social(b, "sync"))["spaces"][0]["channels"][1]["id"]
        self.assertFalse((await self.social(b, "history", channel=extra))["posts"])
        await self.social(b, "invite", space=sid, user="cy")
        await self.social(b, "remove", "forbidden", user="ada", space=sid)
        await self.social(a, "remove", user="bob", space=sid)
        await self.social(c, "join", "forbidden", space=sid)
        await self.social(b, "send", "forbidden", channel=cid, body="fixture")
        await self.social(b, "history", "forbidden", channel=cid)
        await self.social(a, "invite", space=sid, user="cy")
        await self.social(c, "decline", space=sid)
        await self.social(a, "invite", space=sid, user="cy")
        await self.social(a, "revoke", space=sid, user="cy")
        self.assertFalse((await self.social(c, "sync"))["invites"])

    async def test_socket_boundaries(self) -> None:
        """A different user cannot lend a session, and login cannot switch identities."""
        first, second = await self.register("ada"), await self.register("bob")
        for action in sorted(set(server.func_keys) | {"renew_token"}):
            with self.subTest(action=action):
                result = await self.call((second[0], first[1]), action, dict(username="ada"))
                expected = {"ok": False, "error": "unauthorized"} if action == "social" else "unauthorized"
                self.assertEqual(result, expected)
        self.assertEqual(await self.call(first, "ping", []), "pong")
        self.assertEqual(await self.call(second, "ping", []), "pong")
        await first[0].close()
        await second[0].close()
        pending = await self.connect()
        ada = dict(username="ada", password="fixture-only")
        bob = dict(username="bob", password="fixture-only")
        self.assertEqual(await self.call(pending, "set_user", ada), "unauthorized")
        self.assertEqual(await self.call(pending, "veus", ada), "1")
        self.assertEqual(await self.call(pending, "set_user", bob), "unauthorized")
        self.assertEqual(await self.call(pending, "ping", []), "unauthorized")
        self.assertFalse(server.utils.get_user_profile(pending[1]))

    async def test_social_guards(self) -> None:
        """Every social operation rejects credentials from another connection."""
        first, second = await self.register("ada"), await self.register("bob")
        operations = (
            "sync set_avatar get_avatars get_icon request accept reject cancel unfriend "
            "create invite revoke join decline leave remove promote demote rename_space set_icon "
            "channel rename_channel voice_create voice_join voice_leave global_history global_send "
            "history send mark_read edit delete signal_publish signal_bundle"
        )
        for op in operations.split():
            with self.subTest(op=op):
                await self.social((second[0], first[1]), op, "unauthorized")
        self.assertFalse((await self.social(second, "sync"))["spaces"])

    async def test_denied_mutations(self) -> None:
        """Refused changes leave the account, conversation and roster intact."""
        owner, member = await self.register("ada"), await self.register("bob")
        await self.social(owner, "create", kind="server", name="Club")
        space = (await self.social(owner, "sync"))["spaces"][0]
        sid, cid = space["id"], space["channels"][0]["id"]
        mid = (await self.social(owner, "send", channel=cid, body="fixture"))["id"]
        for op in ("join", "decline", "leave", "get_icon"):
            await self.social(member, op, "forbidden", space=sid)
        for target in (dict(user="ada"), dict(channel=cid)):
            for op in ("send", "history", "mark_read", "edit", "delete"):
                with self.subTest(op=op, scope=list(target)):
                    await self.social(member, op, "forbidden", id=mid, body="changed", **target)
        await self.social(owner, "invite", space=sid, user="bob")
        await self.social(member, "join", space=sid)
        for op in ("rename_space", "rename_channel", "set_icon", "voice_create", "channel",
                   "invite", "revoke", "promote", "demote", "remove"):
            with self.subTest(op=op):
                await self.social(member, op, "forbidden", space=sid, channel=cid, user="ada",
                                  role="owner", name="changed", icon=None)
        await self.social(member, "delete", "forbidden", channel=cid, id=mid)
        current = (await self.social(member, "sync"))["spaces"][0]
        self.assertEqual(current["role"], "member")
        self.assertEqual(current["name"], "Club")
        self.assertEqual(current["channels"], space["channels"])
        self.assertEqual(current["voice_channels"], [])
        self.assertEqual((await self.social(owner, "history", channel=cid))["posts"][0]["body"], "fixture")
        self.assertEqual(await self.pool.fetchval("SELECT count(*) FROM deletion_audit"), 0)

    async def test_social_identity(self) -> None:
        """Reject mismatched sockets, bad input and stale membership on reconnect."""
        a, b = await self.register("ada"), await self.register("bob")
        await self.social((b[0], a[1]), "sync", "unauthorized")
        await self.social(a, "create", "invalid_data", kind="server", name=" ")
        await self.social(a, "create", kind="group", name="global")
        group = (await self.social(a, "sync"))["spaces"][0]
        sid, cid = group["id"], group["channels"][0]["id"]
        await self.social(a, "invite", space=sid, user="bob")
        await self.social(b, "join", space=sid)
        await self.social(b, "send", "invalid_data", channel=cid, body="x"*4001)
        await self.social(b, "send", channel=cid, body="fixture")
        await b[0].close()
        b = await self.sign_in("bob")
        self.assertEqual((await self.social(b, "sync"))["spaces"][0]["id"], sid)
        await self.social(b, "leave", space=sid)
        await self.social(b, "history", "forbidden", channel=cid)

    async def test_presence(self) -> None:
        """A local owner-only socket exposes just live names and session age."""
        from operations import presence_socket
        folder = self.root / "operations"
        path = folder / "online.sock"
        await self.register("ada")
        async with presence_socket(folder):
            self.assertEqual(path.stat().st_mode & 0o777, 0o600)
            reader, writer = await asyncio.open_unix_connection(str(path))
            try:
                users = json.loads(await asyncio.wait_for(reader.read(), 3))
                self.assertEqual(set(users[0]), {"name", "seconds"})
                self.assertEqual(users[0]["name"], "ada")
            finally:
                writer.close()
                await writer.wait_closed()
        self.assertFalse(path.exists())

    async def test_message_changes(self) -> None:
        """Authorize author and conversation, clear unread, and audit without content."""
        a, b = await self.register("ada"), await self.register("bob")
        for client in (a, b):
            await self.social(client, "signal_publish", bundle=self.device())
        await self.social(a, "request", user="bob")
        await self.social(b, "accept", user="ada")
        await self.social(a, "create", kind="server", name="test")
        space = (await self.social(a, "sync"))["spaces"][0]
        cid = space["channels"][0]["id"]
        await self.social(a, "invite", space=space["id"], user="bob")
        await self.social(b, "join", space=space["id"])
        mid = (await self.social(a, "send", user="bob", sealed=self.sealed()))["id"]
        await self.social(b, "delete", "forbidden", user="ada", id=mid)
        await self.social(a, "delete", "forbidden", channel=cid, id=mid)
        await self.social(a, "edit", "invalid_data", user="bob", id=mid, sealed=" ")
        changed = self.sealed()
        await self.social(a, "edit", user="bob", id=mid, sealed=changed)
        row = (await self.social(b, "history", user="ada"))["posts"][0]
        self.assertTrue(row["edited"] and row["sealed"] == changed)
        await self.social(a, "delete", user="bob", id=mid)
        self.assertFalse((await self.social(b, "sync"))["unread"])
        await self.social(a, "edit", "forbidden", user="bob", id=mid, sealed=self.sealed())
        await self.social(a, "delete", "forbidden", user="bob", id=mid)
        post = (await self.social(a, "send", channel=cid, body="fixture"))["id"]
        await self.social(b, "edit", "forbidden", channel=cid, id=post, body="no")
        await self.social(a, "edit", channel=cid, id=post, body="yes")
        await self.social(a, "delete", channel=cid, id=post)
        self.assertFalse((await self.social(b, "history", channel=cid))["posts"])
        self.assertEqual(await self.pool.fetchval("SELECT count(*) FROM posts WHERE body='' AND deleted"), 2)
        self.assertEqual(await self.pool.fetchval("SELECT count(*) FROM deletion_audit"), 2)

    async def test_global_changes(self) -> None:
        """Require global membership and ownership, with no text after deletion."""
        a, b = await self.register("ada"), await self.register("bob")
        await db.db_add_message(["ada", "global", "original"])
        mid = await self.pool.fetchval("SELECT message_id FROM messages")
        target = {"global": True, "id": mid}
        await self.social(a, "delete", "forbidden", **target)
        for c in (a, b):
            await self.call(c, "join_group_chat", ["global"])
        await self.social(b, "delete", "forbidden", **target)
        await self.social(a, "edit", body="changed", **target)
        self.assertEqual((await self.social(b, "global_history"))["posts"][0]["body"], "changed")
        await self.social(a, "delete", **target)
        self.assertFalse((await self.social(b, "global_history"))["posts"])
        self.assertTrue(await self.pool.fetchval("SELECT deleted AND message='' FROM messages WHERE message_id=$1", mid))
        self.assertFalse((await self.social(b, "sync"))["unread"])
        self.assertEqual(await self.pool.fetchval("SELECT count(*) FROM deletion_audit"), 1)

    async def test_unread(self) -> None:
        """Private cursors survive reconnect and cannot cross conversation boundaries."""
        a, b = await self.register("ada"), await self.register("bob")
        for client in (a, b):
            await self.social(client, "signal_publish", bundle=self.device())
        await self.social(a, "request", user="bob")
        await self.social(b, "accept", user="ada")
        await self.social(a, "create", kind="group", name="team")
        space = (await self.social(a, "sync"))["spaces"][0]
        cid = space["channels"][0]["id"]
        await self.social(a, "invite", space=space["id"], user="bob")
        await self.social(b, "join", space=space["id"])
        first = (await self.social(a, "send", user="bob", sealed=self.sealed()))["id"]
        second = (await self.social(a, "send", user="bob", sealed=self.sealed()))["id"]
        group = (await self.social(a, "send", channel=cid, body="three"))["id"]
        self.assertFalse((await self.social(a, "sync"))["unread"])
        counts = (await self.social(b, "sync"))["unread"]
        self.assertEqual(counts, {"dm:ada": [2, second], f"channel:{cid}": [1, group]})
        await self.social(b, "mark_read", "forbidden", user="ada", id=group)
        await self.social(b, "mark_read", user="ada", id=first)
        self.assertEqual((await self.social(b, "sync"))["unread"]["dm:ada"], [1, second])
        await self.social(b, "mark_read", user="ada", id=second)
        await self.social(b, "mark_read", user="ada", id=first)
        await b[0].close()
        b = await self.sign_in("bob")
        self.assertEqual((await self.social(b, "sync"))["unread"], {f"channel:{cid}": [1, group]})
        await self.social(b, "mark_read", channel=cid, id=group)
        await self.call(b, "join_group_chat", ["global"])
        await db.db_add_message(["ada", "global", "fixture"])
        count, mid = (await self.social(b, "sync"))["unread"]["global"]
        self.assertEqual(count, 1)
        await self.social(b, "mark_read", id=mid, **{"global": True})
        self.assertFalse((await self.social(b, "sync"))["unread"])
        rows = await self.pool.fetch("SELECT lookup,sealed FROM read_positions")
        self.assertEqual(len(rows), 3)
        self.assertTrue(all(len(k) == 32 and len(v) == 36 for k, v in rows))
        from cryptography.exceptions import InvalidTag
        with self.assertRaises(InvalidTag):
            server.read_positions.opened(rows[0][0], rows[1][1])

    @patch.object(server, "ACCESS_SECONDS", 4)
    async def test_auto_renew(self) -> None:
        """A real desktop session still works beyond the first access token lifetime."""
        from client.transport import session
        commands, events = asyncio.Queue(), asyncio.Queue()
        task = asyncio.create_task(session(self.url, "ada", "fixture-only", True, commands,
                                           lambda kind, data: events.put_nowait((kind, data))))
        try:
            self.assertEqual((await asyncio.wait_for(events.get(), 5))[0], "ready")
            await asyncio.sleep(4.2)
            await commands.put(("sync", {}, {}))
            self.assertEqual((await asyncio.wait_for(events.get(), 4))[0], "reply")
        finally:
            await commands.put(None)
            await asyncio.wait_for(task, 5)

    async def test_build_gate(self) -> None:
        """Exercise both account flows using inert files, never a production signing key."""
        from client import transport
        from client.contracts import ClientError, file_mark
        exe = self.root / "fixture.exe"
        exe.write_bytes(b"synthetic release")
        commands = asyncio.Queue()
        events = []

        async def connect(register: bool) -> None:
            """Exit after initial sync if the server accepted the file."""
            await commands.put(None)
            await asyncio.wait_for(transport.session(self.url, "ada", "fixture-only", register,
                                                     commands, lambda kind, data: events.append(kind)), 7)

        with patch.object(server.operator_controls, "approved_builds", {transport.__version__: file_mark(exe).hex()}):
            with self.assertRaisesRegex(ClientError, "build_required"):
                await connect(True)
            with patch.object(transport, "sys", type("Frozen", (), {"frozen": True, "executable": str(exe)})):
                exe.write_bytes(b"modified release")
                with self.assertRaisesRegex(ClientError, "build_required"):
                    await connect(True)
                self.assertEqual(await self.pool.fetchval("SELECT count(*) FROM users"), 0)
                exe.write_bytes(b"synthetic release")
                await connect(True)
                exe.write_bytes(b"modified release")
                with self.assertRaisesRegex(ClientError, "build_required"):
                    await connect(False)
                exe.write_bytes(b"synthetic release")
                await connect(False)
            self.assertEqual(events, ["ready", "ready"])

    async def test_phone_database(self) -> None:
        """Two phone-only accounts use channels, while a private message to a phone is refused."""
        async def phone(name: str) -> tuple:
            """Register and sign in from the approved origin."""
            ws = await websockets.connect(self.url, origin=server.config["mobile_origin"])
            self.addAsyncCleanup(ws.close)
            client = ws, json.loads(await asyncio.wait_for(ws.recv(), 5))["data"][0]
            data = dict(username=name, password="fixture-only", client_type="mobile",
                        client_version=server.config["minimum_mobile_version"])
            for action in ("create_user", "set_user"):
                await ws.send(json.dumps(dict(v=1, action=action, data=data, tag="test", token=client[1])))
                reply = json.loads(await asyncio.wait_for(ws.recv(), 5))["data"][0]
            return ws, reply["token"]

        with patch.object(server.operator_controls, "approved_builds", {"9.9.9": "a" * 64}), \
                patch.object(server.operator_controls, "mobile", dict(login=True, register=True)):
            ada, bob = await phone("ada"), await phone("bob")
        await self.social(ada, "request", user="bob")
        await self.social(bob, "accept", user="ada")
        await self.social(ada, "create", kind="server", name="fixture")
        space = (await self.social(ada, "sync"))["spaces"][0]
        self.assertEqual(space["voice_channels"], [])
        await self.social(ada, "invite", space=space["id"], user="bob")
        await self.social(bob, "join", space=space["id"])
        channel = space["channels"][0]["id"]
        mid = (await self.social(bob, "send", channel=channel, body="fixture"))["id"]
        self.assertEqual((await self.social(ada, "history", channel=channel))["posts"][0]["id"], mid)
        for op in sorted(server.CONVERSATION):
            await self.social(ada, op, "forbidden", user="bob", id=mid, body="fixture")
        carl = await self.register("carl")
        await self.social(carl, "history", "forbidden", channel=channel)
        await self.phone_voice(ada, bob, carl, space["id"])
        await self.social(carl, "request", user="ada")
        await self.social(ada, "accept", user="carl")
        await self.social(carl, "send", "device_missing", user="ada", sealed="2." + base64.b64encode(b"x" * 32).decode())
        self.assertEqual(await self.pool.fetchval("SELECT count(*) FROM posts WHERE peer IS NOT NULL"), 0)

    async def phone_voice(self, ada: tuple, bob: tuple, carl: tuple, space: int) -> None:
        """Phones use voice under the same role, membership and seat rules as Windows."""
        import voice_manager as voice
        await self.social(bob, "voice_create", "forbidden", space=space, name="Lobby")
        await self.social(ada, "voice_create", space=space, name="Lobby")
        channel = (await self.social(bob, "sync"))["spaces"][0]["voice_channels"][0]["id"]
        config = dict(url="wss://voice.test", key="fixture", secret="x" * 32)
        with patch.object(voice, "settings", return_value=config), patch.object(voice, "control"), \
                patch.dict(voice.seats, clear=True):
            await self.social(carl, "voice_join", "forbidden", channel=channel)
            self.assertEqual((await self.social(bob, "voice_join", channel=channel, user="ada"))["channel"], channel)
            self.assertEqual(voice.people(channel), ["bob"])
            await self.social(bob, "voice_join", "voice_busy", channel=channel)
            await self.social(ada, "voice_leave", user="bob")
            self.assertEqual(voice.people(channel), ["bob"])
            await self.social(bob, "voice_leave")
            self.assertEqual(voice.people(channel), [])

    async def test_older_server(self) -> None:
        """The desktop falls back to the string reply when structured sending is not announced."""
        import social_manager
        current = social_manager.snapshot

        async def older(*args) -> dict:
            view = await current(*args)
            del view["global_send"]
            return view

        with patch.object(social_manager, "snapshot", older), \
                patch.object(server, "message_group", wraps=server.message_group) as legacy:
            await self.test_desktop_transport()
        legacy.assert_called_once()

    async def test_desktop_transport(self) -> None:
        """Run the actual desktop transport against an isolated WebSocket listener."""
        from client.transport import session
        commands, events = asyncio.Queue(), asyncio.Queue()
        task = asyncio.create_task(session(self.url, "ada", "fixture-only", True, commands,
                                           lambda kind, data: events.put_nowait((kind, data))))
        try:
            self.assertEqual((await asyncio.wait_for(events.get(), 6))[0], "ready")
            b = await self.register("bob")
            await self.social(b, "request", user="ada")
            self.assertEqual((await asyncio.wait_for(events.get(), 4))[0], "social_event")
            for op, data in [("accept", {"user": "bob"}), ("global_send", {"body": "fixture"}),
                             ("global_history", {})]:
                await commands.put((op, data, {}))
                event, reply = await asyncio.wait_for(events.get(), 4)
                self.assertEqual((event, reply["op"]), ("reply", op))
            self.assertEqual(len(reply["data"]["posts"]), 1)
        finally:
            await commands.put(None)
            await asyncio.wait_for(task, 5)

    async def test_social_pages(self) -> None:
        """Concurrent requests create one link and pagination retains exact message boundaries."""
        a, b = await self.register("ada"), await self.register("bob")
        replies = await asyncio.gather(self.call(a, "social", {"op": "request", "user": "bob"}),
                                       self.call(b, "social", {"op": "request", "user": "ada"}))
        self.assertEqual(sum(r["ok"] for r in replies), 1)
        await self.social(a, "create", name="group", kind="group")
        cid = (await self.social(a, "sync"))["spaces"][0]["channels"][0]["id"]
        await self.pool.execute("""INSERT INTO posts(channel,author,body)
            SELECT $1,id,'fixture' FROM users, generate_series(1,51) WHERE username='ada'""", cid)
        page = await self.social(a, "history", channel=cid)
        self.assertTrue(page["more"])
        self.assertEqual(len(page["posts"]), 50)
        older = await self.social(a, "history", channel=cid, before=page["posts"][0]["id"])
        self.assertFalse(older["more"])
        self.assertEqual(len(older["posts"]), 1)

    async def test_registration(self) -> None:
        """Check that the default security mode is persisted."""
        client = await self.register("ada")
        self.assertEqual(await self.call(client, "ping", "ping"), "pong")
        self.assertEqual((await db.db_get_user_profile("ada"))["security_mode"], "normal")

    async def test_invalid_packet(self) -> None:
        """Reject an incomplete request without authenticating the connection."""
        ws, _ = await self.connect()
        await ws.send("{}")
        raw = await asyncio.wait_for(ws.recv(), 3)
        self.assertEqual(json.loads(raw)["data"], ["Invalid packet format", "error"])
        self.assertFalse(db.get_all_online_users())

    async def test_profile_crud(self) -> None:
        """Exercise inserts, lookups, updates and deletion via the server pool."""
        self.assertEqual(await db.db_add_user_profile(["ada", "dummy", "basic", "normal"]),
                         "INSERT 0 1")
        self.assertEqual(await db.db_add_user_data("ada", "permission_level", "admin"), "UPDATE 1")
        self.assertEqual((await db.db_get_user_profile("ada"))["permission_level"], "admin")
        self.assertEqual(await db.db_delete_user_profile("ada"), "DELETE 1")
        self.assertIsNone(await db.db_get_user_profile("ada"))

    async def test_client_version(self) -> None:
        """Reject absent, outdated and malformed versions before any database changes."""
        for version in (None, "0.2.0", "0.2.1", "0.2.2", "0.2.3", "invalid"):
            ws, token = await self.connect()
            data = dict(username="test", password="fixture-only")
            if version is not None:
                data["client_version"] = version
            for action in ("create_user", "veus", "set_user"):
                await ws.send(json.dumps(dict(action=action, token=token, data=data, tag="version")))
                reply = json.loads(await asyncio.wait_for(ws.recv(), 4))
                self.assertEqual(reply["data"], ["update_required", "version"])
            await ws.close()
        self.assertEqual(await self.pool.fetchval("SELECT COUNT(*) FROM users"), 0)
        self.assertTrue(server.supported_client({"client_version": "0.10.0"}))

    async def test_limits(self) -> None:
        """Block excessive credential checks and prevent renewal beyond the absolute deadline."""
        data = dict(username="limited", password="fixture-only")
        for _ in range(6):
            self.assertEqual(await self.call(await self.connect(), "veus", data), "0")
        self.assertEqual(await self.call(await self.connect(), "veus", data), "rate_limited")
        with patch.object(server, "SESSION_SECONDS", 2):
            client = await self.register("timed")
            renewed = await self.call(client, "renew_token", [])
            self.assertTrue(renewed["final"])
            self.assertLessEqual(renewed["expires_in"], 2)
            await asyncio.sleep(2.1)
            self.assertEqual(await self.call((client[0], renewed["token"]), "renew_token", []),
                             "unauthorized")

    async def test_rotation(self) -> None:
        """Reject handshake, stale and foreign JWTs while preserving subscription."""
        ws, bootstrap = await self.connect()
        data = dict(username="rotation", password="fixture-only")
        self.assertEqual(await self.call((ws, bootstrap), "renew_token", []), "unauthorized")
        self.assertEqual(await self.call((ws, bootstrap), "create_user", data), "1")
        reply = await self.call((ws, bootstrap), "set_user", data)
        current = ws, reply["token"]
        self.assertEqual(await self.call((ws, bootstrap), "ping", []), "unauthorized")
        await self.call(current, "join_group_chat", ["global"])
        fresh = await self.call(current, "renew_token", [])
        self.assertFalse(server.utils.get_user_profile(current[1]))
        self.assertEqual(await self.call(current, "ping", []), "unauthorized")
        self.assertEqual(await self.call((ws, fresh["token"]), "ping", []), "pong")
        self.assertEqual(server.utils.get_user_profile(fresh["token"])["subscribed_room"], "global")
        other = await self.connect()
        self.assertEqual(await self.call((other[0], fresh["token"]), "ping", []), "unauthorized")

    async def test_login(self) -> None:
        """Reject a wrong password, verify an existing account and check ping."""
        await db.db_add_user_profile(["ada", server.utils.hash_password("fixture-only"),
                                      "basic", "normal"])
        client = await self.connect()
        data = {"username": "ada", "password": "wrong"}
        self.assertEqual(await self.call(client, "veus", data), "0")
        self.assertFalse(db.get_user("ada"))
        data["password"] = "fixture-only"
        self.assertEqual(await self.call(client, "veus", data), "1")
        reply = await self.call(client, "set_user", data)
        self.assertTrue(reply["token"] != client[1])
        client = client[0], reply["token"]
        self.assertEqual(await self.call(client, "ping", "ping"), "pong")
        await client[0].close()
        for _ in range(50):
            if not db.get_user("ada"):
                break
            await asyncio.sleep(0.05)
        self.assertIsNone(db.get_user("ada"))
        self.assertFalse(server.utils.get_user_profile(client[1]))

    async def test_server_supplies_socket(self) -> None:
        """The session should hold the actual server-side WebSocket."""
        client = await self.existing_user("ada")
        self.assertIs(server.utils.get_user_profile(client[1])["socket"], db.get_user("ada"))

    async def test_retired_actions(self) -> None:
        """Legacy commands never dispatch, even for authenticated accounts."""
        ada, bob = await self.register("ada"), await self.register("bob")
        retired = {
            "join_room": ["bob"], "leave_room": [], "message_user": ["bob", "fixture"],
            "pull_user_chat_history_to_user": ["bob"], "show_online_users": [],
            "pull_all_chat_history": [], "pull_chat_history": ["global"],
        }
        with patch.object(server, "dispatch_action") as handler:
            for action, data in retired.items():
                with self.subTest(action=action):
                    self.assertEqual(await self.call(ada, action, data), f"invalid action: {action} | False")
            handler.assert_not_called()
        self.assertEqual(await self.pool.fetchval("SELECT count(*) FROM messages"), 0)
        self.assertFalse((await self.social(ada, "sync"))["links"])
        await self.social(ada, "request", user="bob")
        self.assertFalse((await self.social(ada, "sync"))["links"][0]["online"])
        await self.social(bob, "accept", user="ada")
        self.assertTrue((await self.social(ada, "sync"))["links"][0]["online"])
        await self.social(ada, "unfriend", user="bob")
        await self.social(ada, "send", "forbidden", user="bob", body="fixture")
        await self.social(ada, "history", "forbidden", user="bob")
        self.assertFalse((await self.social(ada, "sync"))["links"])

    async def test_chat(self) -> None:
        """Global delivery and storage remain available through the desktop protocol."""
        ada = await self.existing_user("ada")
        bob = await self.existing_user("bob")
        for client in (ada, bob):
            self.assertEqual(await self.call(client, "join_group_chat", ["global"]), "join_group_chat->success")
        self.assertEqual(await self.call(bob, "message_group", ["global", "c"]), "Sent message to global")
        push = json.loads(await asyncio.wait_for(ada[0].recv(), 3))["data"]
        self.assertEqual(push, [{"user": "[global]bob", "message": "c", "signal": "chat"}, "chat"])
        rows = await db.db_get_messages_from_user_to("bob", "global")
        self.assertEqual([r["message"] for r in rows], ["c"])
        history = await self.social(ada, "global_history")
        self.assertEqual([row["body"] for row in history["posts"]], ["c"])

    async def test_get_id(self) -> None:
        """The authenticated account determines the ID even with unrelated input."""
        client = await self.register("ada")
        account = await self.pool.fetchval("SELECT id FROM users WHERE username='ada'")
        self.assertEqual(await self.call(client, "get_id", ["bob"]), "#" + account)
        uuid.UUID(account)

    async def test_unique_username(self) -> None:
        """Two simultaneous registrations of one name create a single account."""
        clients = [await self.connect() for _ in range(2)]
        data = dict(username="ada", password="fixture-only")
        with patch.object(server, "db_name_taken", return_value=False):
            replies = await asyncio.gather(*(self.call(c, "create_user", data) for c in clients))
        self.assertEqual(sorted(replies), ["1", "False"])
        self.assertEqual(await self.pool.fetchval("SELECT count(*) FROM users"), 1)
        self.assertTrue(await db.db_name_taken("ADA"))
        self.assertFalse(await db.db_name_taken("ada_"))
        self.assertEqual(await self.call(await self.connect(), "create_user", dict(data, username="Ada")), "False")
        self.assertIsNone(await db.db_add_user_profile(["ada", "dummy", "basic", "normal"]))
        self.assertEqual(await db.db_add_user_profile(["Ada", "dummy", "basic", "normal"]), "INSERT 0 1")

    async def test_global_send(self) -> None:
        """Return the stored ID, push to old and new clients, and require a subscription."""
        ada, bob = await self.register("ada"), await self.register("bob")
        await self.social(ada, "global_send", "forbidden", body="fixture")
        for client in (ada, bob):
            await self.call(client, "join_group_chat", ["global"])
        for values in (dict(body=" "), dict(body="x" * 4001), dict(body="fixture", sender="bob"), {}):
            await self.social(ada, "global_send", "invalid_data", **values)
        mid = (await self.social(ada, "global_send", body="fixture"))["id"]
        push = json.loads(await asyncio.wait_for(bob[0].recv(), 3))
        self.assertEqual(push, {"data": [{"user": "[global]ada", "message": "fixture", "signal": "chat"}, "chat"],
                                "signals": "chat"})
        post, = (await self.social(bob, "global_history"))["posts"]
        self.assertEqual((post["id"], post["author"], post["body"]), (mid, "ada", "fixture"))
        with patch("traffic.broadcast", side_effect=OSError):
            await self.social(ada, "global_send", body="second")
        self.assertEqual(await self.pool.fetchval("SELECT count(*) FROM messages"), 2)
        await self.pool.execute("ALTER TABLE messages RENAME TO messages_offline")
        await self.social(ada, "global_send", "unavailable", body="lost")
        with self.assertRaises(asyncio.TimeoutError):
            await asyncio.wait_for(bob[0].recv(), 0.3)

    async def test_group_history(self) -> None:
        """Global history requires a current subscription and follows message ID order."""
        client = await self.existing_user("ada")
        await self.social(client, "global_history", "forbidden")
        await self.call(client, "join_group_chat", ["global"])
        self.assertEqual((await self.social(client, "global_history"))["posts"], [])
        await self.pool.execute("""
            INSERT INTO messages (sender, receiver, message, timestamp) VALUES
            ('ada', 'global', 'second', '2026-01-02T00:00:00Z'),
            ('ada', 'bob', 'private', '2026-01-01T00:00:00Z'),
            ('bob', 'global', 'first', '2026-01-01T00:00:00Z'),
            ('ada', 'global', 'third', '2026-01-02T00:00:00Z')
        """)
        history = await self.social(client, "global_history")
        self.assertEqual([row["body"] for row in history["posts"]], ["second", "first", "third"])
        self.assertIn("T", history["posts"][0]["sent"])
        self.assertEqual(await self.call(client, "leave_group_chat", "global"), "leave_group_chat->success")
        await self.social(client, "global_history", "forbidden")
        await client[0].close()
        fresh = await self.sign_in("ada")
        await self.social(fresh, "global_history", "forbidden")

    async def test_global_reconnect(self) -> None:
        """A disconnected member cannot block delivery or rejoining with a new socket."""
        ada = await self.existing_user("ada")
        bob = await self.existing_user("bob")
        join = "join_group_chat"
        for client in (ada, bob):
            self.assertEqual(await self.call(client, join, ["global"]), "join_group_chat->success")
        await ada[0].close()
        for _ in range(50):
            if not db.get_user("ada"):
                break
            await asyncio.sleep(0.05)
        self.assertNotIn("ada", groups.get_group("global").users)
        self.assertIsNone(groups.get_room_invite("ada"))
        self.assertEqual(await self.call(bob, "message_group", ["global", "one"]), "Sent message to global")
        ada = await self.sign_in("ada")
        self.assertEqual(await self.call(ada, join, ["global"]), "join_group_chat->success")
        self.assertEqual(await self.call(bob, "message_group", ["global", "two"]), "Sent message to global")
        push = json.loads(await asyncio.wait_for(ada[0].recv(), 3))["data"]
        self.assertEqual(push[0]["message"], "two")
        await ada[0].close()
        for _ in range(50):
            if not db.get_user("ada"):
                break
            await asyncio.sleep(0.05)
        self.assertEqual(set(groups.get_group("global").users), {"bob"})

    async def test_aborted_disconnect_and_delayed_cleanup(self) -> None:
        """Recover even when a transport abort bypasses the entire disconnect callback."""
        ada = await self.existing_user("ada")
        await self.call(ada, "join_group_chat", ["global"])
        old_socket = db.get_user("ada")
        with patch.object(server, "safe_client_disconnect") as missed:
            ada[0].transport.abort()
            await asyncio.wait_for(old_socket.wait_closed(), 3)
            for _ in range(50):
                if missed.await_count:
                    break
                await asyncio.sleep(0.05)
            missed.assert_awaited_once()
        self.assertIn("ada", groups.get_group("global").users)
        fresh = await self.sign_in("ada")
        self.assertFalse(server.utils.get_user_profile(ada[1]))
        self.assertEqual(await self.call(fresh, "join_group_chat", ["global"]), "join_group_chat->success")
        await server.safe_client_disconnect(old_socket, asyncio.get_running_loop(), "ada", ada[1])
        self.assertIn("ada", groups.get_group("global").users)
        self.assertEqual(await self.call(fresh, "message_group", ["global", "hello"]), "Sent message to global")

    async def test_listener_shutdown(self) -> None:
        """Stop a live listener and wait for all session and room cleanup."""
        ada = await self.existing_user("ada")
        await self.call(ada, "join_group_chat", ["global"])
        self.listener.close()
        await asyncio.wait_for(self.listener.wait_closed(), 5)
        self.assertFalse(groups.get_group("global").users)
        self.assertFalse(groups._room_invites)
        self.assertFalse(db.get_all_online_users())
        self.assertFalse(db._user_profiles)

    async def test_history_name_collision(self) -> None:
        """A matching username makes the receiver ambiguous and must deny group history."""
        ada = await self.existing_user("ada")
        await self.call(ada, "join_group_chat", ["global"])
        await db.db_add_user_profile(["global", "dummy", "basic", "normal"])
        await db.db_add_message(["ada", "global", "fixture"])
        self.assertEqual((await self.social(ada, "global_history"))["posts"], [])

    async def test_duplicate_login_keeps_current_member(self) -> None:
        """Reject a second live connection without clearing the first membership."""
        ada = await self.existing_user("ada")
        await self.call(ada, "join_group_chat", ["global"])
        other = await self.connect()
        credentials = {"username": "ada", "password": "fixture-only"}
        self.assertEqual(await self.call(other, "veus", credentials), "1")
        self.assertEqual(await self.call(other, "set_user", credentials), "False")
        await other[0].close()
        self.assertIn("ada", groups.get_group("global").users)
        self.assertEqual(await self.call(ada, "ping", "ping"), "pong")

    async def test_role_permissions(self) -> None:
        """WebSocket clients cannot change any global account role."""
        ada = await self.existing_user("ada")
        bob = await self.existing_user("bob")
        change = "change_permission_level"
        self.assertEqual(await self.call(ada, change, ["ada", "admin"]),
                         "Not high enough access level to do this")
        self.assertEqual(await self.call(ada, "get_permission_level", []), "basic")
        await db.db_add_user_data("bob", "permission_level", "admin")
        self.assertEqual(await self.call(bob, change, ["ada", "admin"]),
                         "Not high enough access level to do this")
        self.assertEqual(await self.call(ada, "get_permission_level", []), "basic")

    async def test_operator_controls(self) -> None:
        """Verify private operator commands, stale selection protection and persistent bans."""
        from operator_controls import control_socket
        path = self.root / "control"
        path.mkdir(mode=0o700, exist_ok=True)
        a = await self.register("ada")

        async def call(action: str, **values) -> dict:
            """Use the actual private socket."""
            reader, writer = await asyncio.open_unix_connection(str(path / "operator.sock"))
            try:
                writer.write(json.dumps(dict(action=action, **values)).encode() + b"\n")
                return json.loads(await asyncio.wait_for(reader.read(), 4))
            finally:
                writer.close()
                await writer.wait_closed()

        async with control_socket(path):
            self.assertEqual((path / "operator.sock").stat().st_mode & 0o777, 0o600)
            row = (await call("accounts"))["accounts"][0]
            self.assertEqual(set(row), {"id", "name", "role", "banned", "session", "phone"})
            uid = row["id"]
            self.assertFalse((await call("role", id=uid, role="owner", previous="basic"))["ok"])
            self.assertTrue((await call("role", id=uid, role="admin", previous="basic"))["ok"])
            self.assertEqual(await self.call(a, "get_permission_level", []), "admin")
            self.assertTrue((await call("role", id=uid, role="basic", previous="admin"))["ok"])
            self.assertTrue((await call("disconnect", id=uid, session=row["session"]))["ok"])
            await asyncio.wait_for(a[0].wait_closed(), 3)
            b = await self.sign_in("ada")
            self.assertFalse((await call("disconnect", id=uid, session=row["session"]))["ok"])
            self.assertTrue((await call("ban", id=uid))["ok"])
            await asyncio.wait_for(b[0].wait_closed(), 3)
            c = await self.connect()
            credentials = {"username": "ada", "password": "fixture-only"}
            self.assertEqual(await self.call(c, "veus", credentials), "1")
            self.assertEqual(await self.call(c, "set_user", credentials), "banned")
            self.assertTrue((await call("accounts"))["accounts"][0]["banned"])
            self.assertTrue((await call("unban", id=uid))["ok"])
            await self.sign_in("ada")
            self.assertEqual(await self.pool.fetchval("SELECT count(*) FROM operator_audit"), 5)

    async def test_queue_isolation(self) -> None:
        """Hold a write, reject overflow and keep reads and heartbeat responsive."""
        a, b = await self.register("ada"), await self.register("bob")
        for client in (a, b):
            await self.call(client, "join_group_chat", ["global"])
        queue = server.WorkQueue(1, 1, 3)
        with patch.object(server, "MESSAGE_QUEUE", queue):
            async with queue.slot():
                send = asyncio.create_task(self.social(a, "global_send", body="first"))
                for _ in range(100):
                    if queue.waiters:
                        break
                    await asyncio.sleep(.01)
                self.assertEqual(len(queue.waiters), 1)
                await self.social(b, "global_send", "rate_limited", body="rejected")
                self.assertFalse((await self.social(b, "global_history"))["posts"])
                self.assertEqual(await self.call(b, "ping", "ping"), "pong")
            self.assertTrue((await send)["id"])
            await asyncio.wait_for(b[0].recv(), 2)
            self.assertEqual(await self.pool.fetchval("SELECT count(*) FROM messages"), 1)
            self.assertEqual(queue.active, 0)

    async def test_queue_login_overflow(self) -> None:
        """Queue pressure must not count as a password failure or start registration."""
        client = await self.connect()
        with patch.object(server, "LOGIN_QUEUE", server.WorkQueue(1, 0, 1)):
            async with server.LOGIN_QUEUE.slot():
                data = dict(username="queuefixture", password="fixture-only")
                for action in ("veus", "create_user"):
                    self.assertEqual(await self.call(client, action, data), "rate_limited")
            self.assertFalse(server.traffic.misses)
            self.assertEqual(await self.pool.fetchval("SELECT count(*) FROM users"), 0)

    async def test_parallel_clients(self) -> None:
        """Run concurrent loopback requests and verify each identity and cleanup."""
        names = [f"client{i}" for i in range(4)]
        password_hash = server.utils.hash_password("fixture-only")
        for name in names:
            await db.db_add_user_profile([name, password_hash, "basic", "normal"])
        accounts = dict(await self.pool.fetch("SELECT username, id FROM users"))
        clients = await asyncio.gather(*(self.sign_in(name) for name in names))
        for _ in range(5):
            ids = await asyncio.gather(*(self.call(client, "get_id", []) for client in clients))
            self.assertEqual(ids, ["#" + accounts[name] for name in names])
        await asyncio.gather(*(client[0].close() for client in clients))
        self.listener.close()
        await asyncio.wait_for(self.listener.wait_closed(), 5)
        self.assertFalse(db.get_all_online_users())
        self.assertFalse(db._user_profiles)

    async def test_admin_shutdown(self) -> None:
        """Reject shutdown even from a signed-in app admin."""
        ada = await self.existing_user("ada")
        bob = await self.existing_user("bob")
        await self.call(ada, "join_group_chat", ["global"])
        self.assertEqual(await self.call(ada, "kill_server", ["admin"]),
                         "kill_server->Not high enough access level")
        await db.db_add_user_data("ada", "permission_level", "admin")
        self.assertEqual(await self.call((bob[0], ada[1]), "kill_server", []),
                         "unauthorized")
        self.assertEqual(await self.call(bob, "ping", []), "pong")
        self.assertEqual(await self.call(ada, "kill_server", []),
                         "kill_server->Not high enough access level")
        self.assertEqual(await self.call(ada, "ping", []), "pong")

    async def test_revoked_shutdown(self) -> None:
        """Recheck the role on every shutdown request."""
        await db.db_add_user_profile(["ada", server.utils.hash_password("fixture-only"),
                                      "admin", "normal"])
        ada = await self.sign_in("ada")
        await db.db_add_user_data("ada", "permission_level", "basic")
        self.assertEqual(await self.call(ada, "kill_server", []),
                         "kill_server->Not high enough access level")
        self.assertEqual(await self.call(ada, "ping", "ping"), "pong")
