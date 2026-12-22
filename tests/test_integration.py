"""Exercise real database operations and loopback WebSockets on isolated Ubuntu fixtures."""
import asyncio
from contextlib import redirect_stdout
import io
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

import asyncpg
import websockets

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "server4"))
import server_manager as server
import database_manager as db
import group_manager as groups
import request_manager as requests


@unittest.skipUnless(os.getenv("SERVER4_INTEGRATION") == "1", "Use python run_server.py --test")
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
        await self.pool.execute("""
            DROP TABLE IF EXISTS users, messages;
            CREATE TABLE users (username text PRIMARY KEY, password text NOT NULL, id text UNIQUE,
                                permission_level text, security_mode text NOT NULL);
            CREATE TABLE messages (message_id serial PRIMARY KEY, sender text, receiver text,
                                   message text, timestamp timestamptz DEFAULT now());
        """)
        patches = [patch.dict(db.server_pool._pools, {"main_pool": self.pool}),
                   patch.object(requests, "config_path", self.root / "config.json"),
                   patch.object(db, "users_path", self.root / "users.json"),
                   patch.object(db, "users_file", {}),
                   patch.dict(server.config, user_count=1),
                   patch.dict(groups._groups, {"global": groups.GroupChat("global")}, clear=True)]
        for registry in (db._user_profiles, db._online_users, groups._rooms,
                         groups._room_invites, groups._user_room2, server.utils.blacklisted_tokens):
            patches.append(patch.dict(registry, clear=True))
        for item in patches:
            item.start()
            self.addCleanup(item.stop)
        listener = await websockets.serve(server.client_handler, "127.0.0.1", 0)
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
        self.assertEqual(await self.call(client, "set_user", data), "True")
        return client

    async def existing_user(self, name: str) -> tuple:
        """Log in from a seeded account independently of registration."""
        await db.db_add_user_profile([name, server.utils.hash_password("fixture-only"),
                                      name, "basic", "normal"])
        client = await self.connect()
        data = {"username": name, "password": "fixture-only", "socket": None}
        self.assertEqual(await self.call(client, "veus", data), "1")
        self.assertEqual(await self.call(client, "set_user", data), "True")
        return client

    @unittest.expectedFailure  # securitymode is still read instead of security_mode
    async def test_registration(self) -> None:
        """Check that the default security mode is persisted."""
        await self.register("ada")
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
        self.assertEqual(await db.db_add_user_profile(["ada", "dummy", "01", "basic", "normal"]),
                         "INSERT 0 1")
        self.assertEqual(await db.db_add_user_data("ada", "permission_level", "admin"), "UPDATE 1")
        self.assertEqual((await db.db_get_user_profile("ada"))["permission_level"], "admin")
        self.assertEqual(await db.db_delete_user_profile("ada"), "DELETE 1")
        self.assertIsNone(await db.db_get_user_profile("ada"))

    async def test_login(self) -> None:
        """Reject a wrong password, verify an existing account and check ping."""
        await db.db_add_user_profile(["ada", server.utils.hash_password("fixture-only"),
                                      "01", "basic", "normal"])
        client = await self.connect()
        data = {"username": "ada", "password": "wrong"}
        self.assertEqual(await self.call(client, "veus", data), "0")
        self.assertFalse(db.get_user("ada"))
        data["password"] = "fixture-only"
        self.assertEqual(await self.call(client, "veus", data), "1")
        data["socket"] = None
        self.assertEqual(await self.call(client, "set_user", data), "True")
        self.assertEqual(await self.call(client, "ping", "ping"), "pong")
        await client[0].close()
        for _ in range(50):
            if not db.get_user("ada"):
                break
            await asyncio.sleep(0.05)
        self.assertIsNone(db.get_user("ada"))
        self.assertFalse(server.utils.get_user_profile(client[1]))

    @unittest.expectedFailure  # set_client still expects a client-provided socket
    async def test_server_supplies_socket(self) -> None:
        """The session should hold the actual server-side WebSocket."""
        client = await self.existing_user("ada")
        self.assertIs(server.utils.get_user_profile(client[1])["socket"], db.get_user("ada"))

    async def test_chat(self) -> None:
        """Verify DM and group delivery, offline behavior and stored history."""
        ada = await self.existing_user("ada")
        bob = await self.existing_user("bob")
        self.assertEqual(await self.call(ada, "message_user", ["away", "a"]), "away is not online")
        self.assertEqual(await self.pool.fetchval("SELECT count(*) FROM messages"), 0)
        for client, peer in ((ada, "bob"), (bob, "ada")):
            self.assertIn("success", await self.call(client, "join_room", [peer]))
        self.assertEqual(await self.call(ada, "message_user", ["bob", "b"]), "Sent message to bob")
        dm = json.loads(await asyncio.wait_for(bob[0].recv(), 3))["data"]
        self.assertEqual(dm, [{"user": "ada", "message": "b", "signal": "chat"}, "chat"])
        history = await db.db_get_messages_from_user_to("bob", "ada")
        self.assertEqual([r["message"] for r in history], ["b"])
        for client in (ada, bob):
            self.assertEqual(await self.call(client, "join_group_chat", ["global"]), "join_group_chat->success")
        self.assertEqual(await self.call(bob, "message_group", ["global", "c"]), "Sent message to global")
        push = json.loads(await asyncio.wait_for(ada[0].recv(), 3))["data"]
        self.assertEqual(push, [{"user": "[global]bob", "message": "c", "signal": "chat"}, "chat"])
        rows = await db.db_get_messages_from_user_to("bob", "global")
        self.assertEqual([r["message"] for r in rows], ["c"])
