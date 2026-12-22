"""Offline checks for Server 4. Run unittest discovery from the repository root."""
import asyncio
import json
import sys
import unittest
from pathlib import Path
from unittest.mock import AsyncMock, Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "server4"))

import server_manager as server
import group_manager as groups
from data_contracts import build_session_profile
from request_manager import join_group_chat, leave_group_chat, ping
from security_manager import get_permission_level


class SessionTests(unittest.TestCase):
    def setUp(self) -> None:
        self.session = build_session_profile({"username": "ada", "id": "01"}, object(), 0)
        lookup = patch("auth_context.get_user_profile", return_value=self.session)
        lookup.start()
        self.addCleanup(lookup.stop)

    def test_session_is_private(self) -> None:
        other = build_session_profile({"username": "bob", "id": "02"}, object(), 1)
        self.session["rooms_joined"].append(["k", "1"])
        self.assertEqual(other["rooms_joined"], [])
        self.assertIsNone(other["subscribed_room"])
        self.assertNotIn("password", other)

    def test_missing_group_keeps_subscription(self) -> None:
        self.session["subscribed_room"] = "global"
        self.assertEqual(join_group_chat(["missing"], "token"),
                         "join_group_chat->group chat not found ['missing']")
        self.assertEqual(self.session["subscribed_room"], "global")

    def test_group_membership(self) -> None:
        group = groups.GroupChat("demo")
        with patch.dict(groups._groups, {"demo": group}):
            self.assertEqual(join_group_chat(["demo"], "token"), "join_group_chat->success")
            self.assertEqual(self.session["subscribed_room"], "demo")
            self.assertIn("ada", group.users)
            self.assertEqual(leave_group_chat("demo", "token"), "leave_group_chat->success")
            self.assertIsNone(self.session["subscribed_room"])
            self.assertNotIn("ada", group.users)

    def test_denied_ping(self) -> None:
        with patch("auth_context.get_user_profile", return_value=None):
            self.assertIs(ping("ping", "bad"), False)
        self.assertEqual(self.session["heartbeat"], 0)


class AsyncTests(unittest.IsolatedAsyncioTestCase):
    async def test_set_user_socket(self) -> None:
        """Always use the connection receiving set_user, even for legacy clients."""
        for data in ({}, {"socket": None}, {"socket": "placeholder"}):
            with self.subTest(data=data):
                socket = AsyncMock()
                socket.recv.return_value = json.dumps(dict(action="set_user", tag="setup",
                                                           data=data, token="token"))
                with patch.object(server, "set_client", return_value=True) as handler:
                    await server.client_recieve_handler(socket, asyncio.get_running_loop(), 1)
                self.assertIs(handler.await_args.args[0]["socket"], socket)

    async def test_failed_registration_keeps_counter(self) -> None:
        """Do not advance the account counter when PostgreSQL refuses an insert."""
        with patch.object(server.utils, "hash_password", return_value="dummy"), \
             patch.object(server.utils, "validate_token", return_value=True), \
             patch.object(server, "db_get_user_profile", return_value=None), \
             patch.object(server, "db_add_user_profile", return_value=None) as insert, \
             patch.object(server, "update_users_count") as increment:
            result = await server.create_user({"username": "ada", "password": "fixture"}, "token")
        self.assertIs(result, False)
        increment.assert_not_called()
        self.assertEqual(insert.await_args.args[0][-1], "normal")

    async def test_ping_through_dispatch(self) -> None:
        socket = AsyncMock()
        socket.recv.return_value = json.dumps(dict(v=1, action="ping", tag="abc",
                                                   data="ping", token="token"))
        session = {"name": "ada", "heartbeat": 0}
        with patch("auth_context.get_user_profile", return_value=session):
            await server.client_recieve_handler(socket, asyncio.get_running_loop(), 1)
        socket.send.assert_awaited_once_with(b'{"data": ["pong", "abc"]}\n')
        self.assertGreater(session["heartbeat"], 0)

    async def test_async_identity(self) -> None:
        with patch("auth_context.get_user_profile", return_value={"name": "ada", "id": "01"}), \
             patch("security_manager.db_get_user_profile", return_value={"permission_level": "basic"}) as lookup:
            self.assertEqual(await get_permission_level([], "token"), "basic")
            lookup.assert_awaited_once_with("ada")

    async def test_pool_failure_prevents_listening(self) -> None:
        pool_manager = Mock(initialize=AsyncMock())
        pool_manager.get_pool.return_value = None
        with patch.object(server, "server_pool", pool_manager), patch.object(server, "run_server") as run:
            with self.assertRaises(SystemExit):
                await server.main()
            run.assert_not_awaited()

    async def test_pool_closed_on_server_error(self) -> None:
        pool_manager = Mock(initialize=AsyncMock())
        pool = AsyncMock()
        pool_manager.get_pool.return_value = pool
        with patch.object(server, "server_pool", pool_manager), \
             patch.object(server, "run_server", side_effect=OSError):
            with self.assertRaises(OSError):
                await server.main()
        pool.close.assert_awaited_once()
