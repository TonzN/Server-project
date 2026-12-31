"""Offline checks for Server 4. Run unittest discovery from the repository root."""
import asyncio
import inspect
import secrets
import json
import logging
import tempfile
import sys
import unittest
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock, Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "server4"))

import server_manager as server
import traffic
import websockets
import database_manager as db
import message_manager as messages
import group_manager as groups
from data_contracts import RequestPacket, build_session_profile
from request_manager import join_group_chat, leave_group_chat, ping
from security_manager import get_permission_level


class SocketAuthorizationTests(unittest.IsolatedAsyncioTestCase):
    async def test_action_guards(self) -> None:
        """Reject every protected packet before running handlers or renewing credentials."""
        actions = set(server.func_keys) | {"renew_token"}
        self.assertEqual(set(server.AUTH), {"veus", "create_user", "set_user"})
        data = dict(username="fixture", client_version=server.operator_controls.active_minimum)
        with patch.object(server.utils, "runtime_settings",
                          return_value={"SERVER4_JWT_SECRET": secrets.token_urlsafe(48)}), \
                patch.object(server, "get_user_profile") as profile, \
                patch.object(server, "dispatch_action", new_callable=AsyncMock) as dispatch, \
                patch.object(server.Session, "renew") as renew:
            valid = server.utils.generate_token()
            other = server.utils.generate_token()
            expired = server.utils.generate_token(-10)
            for action in sorted(actions):
                for case in ("missing", "foreign", "expired", "deadline", "wrong_socket",
                             "missing_profile", "revoked", "before_login", "repeat_login"):
                    if case == "before_login" and action in ("veus", "create_user"):
                        continue
                    if case == "repeat_login" and action not in server.AUTH:
                        continue
                    with self.subTest(action=action, case=case), patch.object(server, "traffic", server.Traffic()):
                        token = {"missing": None, "foreign": other, "expired": expired}.get(case, valid)
                        packet = dict(action=action, token=token, data=data, tag="check")
                        ws = Mock(revoked=case == "revoked", send=AsyncMock(),
                                  recv=AsyncMock(return_value=json.dumps(packet)))
                        profile.return_value = None if case == "missing_profile" else {
                            "socket": object() if case == "wrong_socket" else ws}
                        pending = case == "before_login" or (
                            action in server.AUTH and case in ("foreign", "missing", "expired"))
                        guard = server.Session(b"fixture", expired if case == "expired" else valid,
                                               account=b"" if pending else b"account",
                                               deadline=0 if case == "deadline" else 2**40)
                        await server.client_recieve_handler(ws, None, 1, guard)
                        dispatch.assert_not_awaited()
                        renew.assert_not_called()
                        if case == "revoked":
                            ws.send.assert_not_awaited()
                        else:
                            ws.send.assert_awaited_once()
                            denial = {"ok": False, "error": "unauthorized"} if action == "social" else "unauthorized"
                            self.assertEqual(json.loads(ws.send.await_args.args[0])["data"], [denial, "check"])


    async def test_session_traffic(self) -> None:
        """An exhausted account allowance never blocks heartbeats or renewal, which have their own."""
        ws = object()
        with patch.object(server.utils, "runtime_settings",
                          return_value={"SERVER4_JWT_SECRET": secrets.token_urlsafe(48)}), \
                patch.object(server, "get_user_profile", return_value={"socket": ws}), \
                patch.object(server, "traffic", server.Traffic()), \
                patch("traffic.time.monotonic", return_value=100):
            token = server.utils.generate_token()
            guard = server.Session(b"fixture", token, account=b"account", deadline=2**40)
            replies = [guard.check(ws, "social", token, {}) for _ in range(31)]
            self.assertEqual(replies, [""] * 30 + ["rate_limited"])
            replies = [guard.check(ws, action, token, []) for action in ("ping", "renew_token") * 5]
            self.assertEqual(replies, [""] * 10)
            self.assertEqual(guard.check(ws, "ping", token, []), "rate_limited")
            guard = server.Session(b"fixture", token, account=b"other", deadline=2**40)
            with patch.object(server.traffic, "allow", wraps=server.traffic.allow) as allow:
                guard.check(ws, "social", token, {"op": " invite "})
                guard.check(ws, "social", token, {"op": "send"})
                guard.check(ws, "social", token, {"op": ["invite"]})
                guard.check(ws, "message_group", token, ["global", "x"])
                guard.check(ws, "social", token, {"op": "history "})
                guard.check(ws, "social", token, {"op": "sync"})
            self.assertEqual([call.args[0] for call in allow.call_args_list],
                             ["account", "lasting", "account", "writes", "account", "account", "writes",
                              "account", "pages", "account"])

    async def test_consecutive_requests(self) -> None:
        """Handle queued requests in order without a fixed pause between them."""
        pauses = []
        actions = iter(["ping"] * 5 + ["Client closed"])
        profile = dict(name="ada", socket=None, heartbeat=2**40)
        socket = Mock(close_code=None, close=AsyncMock())
        profile["socket"] = socket
        real = asyncio.sleep

        async def sleep(seconds: float) -> None:
            """Record the requested pause."""
            pauses.append(seconds)
            await real(0)

        with patch.object(server.utils, "generate_token", return_value="token"), \
                patch.object(server.utils, "validate_token", return_value={"session_key": "key"}), \
                patch.object(server, "traffic", Mock(active={}, enter=Mock(return_value=True))), \
                patch.object(server, "send_to_user", return_value=True), \
                patch.object(server, "login", return_value=True), \
                patch.object(server, "get_user_profile", return_value=profile), \
                patch.object(server, "client_recieve_handler", side_effect=lambda *args: next(actions)), \
                patch.object(server.asyncio, "sleep", sleep), patch.dict(db._online_users, clear=True):
            guard = server.Session
            with patch.object(server, "Session", side_effect=lambda ip, token: guard(ip, token, deadline=2**40)):
                await server.client_handler(socket)
        self.assertEqual(pauses, [0] * 5)

    async def test_hash_thread(self) -> None:
        """Password checks leave the event loop free for other clients."""
        import threading
        release = threading.Event()
        work = asyncio.create_task(server.utils.in_hash_thread(lambda: release.wait(5)))
        await asyncio.sleep(0.01)
        self.assertFalse(work.done())
        release.set()
        self.assertTrue(await work)

    async def test_token_cache(self) -> None:
        """Verify a signature once, and still enforce expiry, the current secret and tampering."""
        utils = server.utils
        with patch.object(utils, "runtime_settings", return_value={"SERVER4_JWT_SECRET": "a" * 48}) as settings:
            token = utils.generate_token(60)
            with patch.object(utils.jwt, "decode", wraps=utils.jwt.decode) as decode:
                payload = utils.validate_token(token)
                payload["session_key"] = "changed"
                self.assertNotEqual(utils.validate_token(token)["session_key"], "changed")
                decode.assert_called_once()
            with patch.object(utils.time, "time", return_value=payload["exp"]):
                self.assertIsNone(utils.validate_token(token))
            for bad in (token[:-2], None, utils.jwt.encode({"session_key": "x"}, "a" * 48, algorithm="HS256"),
                        utils.jwt.encode({"exp": 2**40}, "a" * 48, algorithm="HS256")):
                self.assertIsNone(utils.validate_token(bad))
            settings.return_value = {"SERVER4_JWT_SECRET": "b" * 48}
            self.assertIsNone(utils.validate_token(token))


class PhoneTests(unittest.IsolatedAsyncioTestCase):
    """Phone sign-in over real loopback sockets, with the database replaced by a dict."""

    async def asyncSetUp(self) -> None:
        """Open both switches and require the file proof from Windows, as on the live service."""
        asyncio.get_running_loop().set_debug(False)  # Debug tracebacks take most of the time here.
        self.users = {}
        self.calls = []

        async def add(row: list) -> bool:
            """Store a synthetic account."""
            self.users[row[0]] = dict(id=row[0], username=row[0], password=row[1], permission_level=row[2])
            return True

        async def social(data: dict, token: str) -> dict:
            """Record what reaches the social operations."""
            self.calls.append(data)
            return {"ok": True, "result": {"signal_dm": 1, "unread": {"dm:x": [1, 1], "global": [1, 2]},
                                           "spaces": [{"id": 1, "voice_channels": []}]}}

        async def find(name: str) -> dict | None:
            """Look up a synthetic account."""
            return self.users.get(name)

        async def taken(name: str) -> bool:
            """Compare without case, like the database query."""
            return name.lower() in map(str.lower, self.users)

        import security_manager
        self.controls = server.operator_controls
        items = [patch.object(server, "traffic", server.Traffic()),
                 patch.object(server.utils, "runtime_settings",
                              return_value={"SERVER4_JWT_SECRET": secrets.token_urlsafe(48)}),
                 patch.object(server, "db_get_user_profile", find), patch.object(server, "db_add_user_profile", add),
                 patch.object(server, "db_name_taken", taken),
                 patch.object(security_manager, "db_get_user_profile", find), patch.object(server, "social", social),
                 patch.object(self.controls, "banned", AsyncMock(return_value=False)),
                 patch.object(self.controls, "mobile", dict(login=True, register=True)),
                 patch.object(self.controls, "approved_builds", {"0.5.0": "a" * 64}),
                 patch.dict(groups._groups, {"global": groups.GroupChat("global")}, clear=True),
                 patch.dict(db._user_profiles, clear=True), patch.dict(db._online_users, clear=True)]
        for item in items:
            item.start()
            self.addCleanup(item.stop)
        listener = await websockets.serve(server.client_handler, "127.0.0.1", 0)
        self.addAsyncCleanup(listener.wait_closed)
        self.addCleanup(listener.close)
        self.url = f"ws://127.0.0.1:{listener.sockets[0].getsockname()[1]}"
        self.origin = server.config["mobile_origin"]

    async def connect(self, *origins: str) -> list:
        """Open a socket with exactly the given Origin headers."""
        ws = await websockets.connect(self.url, additional_headers=[("Origin", o) for o in origins])
        self.addAsyncCleanup(ws.close)
        return [ws, json.loads(await ws.recv())["data"][0]]

    async def call(self, client: list, action: str, data: object) -> object:
        """Return the tagged reply."""
        await client[0].send(json.dumps(dict(v=1, action=action, data=data, tag="t", token=client[1])))
        return json.loads(await asyncio.wait_for(client[0].recv(), 5))["data"][0]

    @staticmethod
    def phone(name: str = "ada", **changes) -> dict:
        """Credentials as the phone app sends them."""
        return dict(dict(username=name, password="fixture", client_version="0.1.0", client_type="mobile"), **changes)

    async def join(self, name: str = "ada", action: str = "create_user") -> list:
        """Finish a phone login."""
        client = await self.connect(self.origin)
        self.assertEqual(await self.call(client, action, self.phone(name)), "1")
        client[1] = (await self.call(client, "set_user", self.phone(name)))["token"]
        return client

    async def test_phone_login(self) -> None:
        """Register, renew and sign in again without any Windows file proof."""
        client = await self.join()
        self.assertTrue(db.get_user("ada").mobile)
        client[1] = (await self.call(client, "renew_token", []))["token"]
        self.assertEqual(await self.call(client, "ping", []), "pong")
        self.assertEqual(await self.call(client, "join_group_chat", ["global"]), "join_group_chat->success")
        snapshot = (await self.call(client, "social", {"op": "sync"}))["result"]
        self.assertEqual(snapshot, {"unread": {"global": [1, 2]}, "spaces": [{"id": 1, "voice_channels": []}]})
        other = await self.connect(self.origin)
        self.assertEqual(await self.call(other, "veus", self.phone(password="wrong")), "0")
        await client[0].close()
        for _ in range(50):
            if not db.get_user("ada"):
                break
            await asyncio.sleep(0.02)
        await self.join(action="veus")

    async def test_phone_limits(self) -> None:
        """An unofficial client gets the same limits, also after renewing its session."""
        client = await self.join()
        denied = [dict(op=op, user="bob", id=1, body="x", sealed="2.x") for op in sorted(server.CONVERSATION)]
        denied += [dict(op=op, channel=1, user="bob") for op in sorted(server.CONVERSATION)]
        denied += [dict(op=op, channel=1, space=1, name="x", user="bob") for op in
                   ("signal_publish", "signal_bundle", "future", "voice_kick", " send ", "", None)]
        denied += [[], "sync", None, {"op": ["sync"]}, {"op": "mark_read", "global": True, "user": "bob"}]
        with patch.object(server.traffic, "allow", return_value=True):
            for turn in range(2):
                for data in denied:
                    with self.subTest(turn=turn, data=data):
                        self.assertEqual(await self.call(client, "social", data), {"ok": False, "error": "forbidden"})
                for action in sorted(set(server.func_keys) - set(server.AUTH) - {"social", "ping", "join_group_chat"}):
                    self.assertEqual(await self.call(client, action, ["global", "x"]), "forbidden")
                self.assertEqual(await self.call(client, "join_group_chat", ["other"]), "forbidden")
                for action in server.AUTH:
                    self.assertEqual(await self.call(client, action, self.phone(client_type="windows")), "unauthorized")
                self.assertEqual(self.calls, [])
                client[1] = (await self.call(client, "renew_token", []))["token"]
            for op in sorted(server.MOBILE_OPS):
                self.assertTrue((await self.call(client, "social", {"op": op, "channel": 1}))["ok"])
        self.assertEqual(len(self.calls), len(server.MOBILE_OPS))

    async def test_phone_gate(self) -> None:
        """Origin, version and both switches are checked before any password work."""
        async def reply(action: str, data: dict, *origins: str) -> object:
            """Use a fresh connection per attempt."""
            return await self.call(await self.connect(*origins), action, data)

        with patch.object(server.traffic, "allow", return_value=True), \
                patch.object(server.utils, "in_hash_thread", side_effect=AssertionError):
            for origins in ((), ("null",), (self.origin + "/",), ("https://example.org",)):
                self.assertEqual(await reply("veus", self.phone(), *origins), "unauthorized")
            for kind in ("Mobile", "windows", None, 1, []):
                self.assertEqual(await reply("veus", self.phone(client_type=kind), self.origin), "unauthorized")
            for version in ("0.0.9", "", None, 1):
                self.assertEqual(await reply("veus", self.phone(client_version=version), self.origin), "update_required")
            for extra in server.config["mobile_extra_origins"]:
                self.assertEqual(await reply("veus", self.phone(client_version="0.0.9"), extra), "update_required")
                for origins in ((extra + "/",), (extra.replace("https", "http"),)):
                    self.assertEqual(await reply("veus", self.phone(), *origins), "unauthorized")
            self.controls.mobile["register"] = False
            self.assertEqual(await reply("create_user", self.phone(), self.origin), "registration_closed")
            self.controls.mobile["login"] = False
            for action in server.AUTH:
                self.assertEqual(await reply(action, self.phone(), self.origin), "mobile_closed")
        self.assertEqual(self.users, {})

    async def test_phone_and_windows(self) -> None:
        """The Windows file proof stays required, and one attempt cannot switch between the two."""
        windows = dict(username="ada", password="fixture", client_version="0.5.0")
        for action in ("create_user", "veus"):
            self.assertEqual(await self.call(await self.connect(self.origin), action, windows), "build_required")
        client = await self.connect(self.origin)
        self.assertEqual(await self.call(client, "create_user", self.phone()), "1")
        self.assertEqual(await self.call(client, "set_user", windows), "unauthorized")
        for changes in (dict(client_version="0.1.1"), dict(username="bob")):
            client = await self.connect(self.origin)
            self.assertEqual(await self.call(client, "veus", self.phone()), "1")
            self.assertEqual(await self.call(client, "set_user", self.phone(**changes)), "unauthorized")
        with patch.object(self.controls, "approved_client", return_value=True), \
                patch.object(server.traffic, "allow", return_value=True):
            client = await self.connect(self.origin)
            self.assertEqual(await self.call(client, "veus", windows), "1")
            self.assertEqual(await self.call(client, "set_user", self.phone()), "unauthorized")
            client = await self.connect()
            self.assertEqual(await self.call(client, "veus", windows), "1")
            client[1] = (await self.call(client, "set_user", windows))["token"]
            self.assertIs(db.get_user("ada").mobile, False)
            self.assertTrue((await self.call(client, "social", {"op": "send", "user": "bob"}))["ok"])
            phone = await self.connect(self.origin)
            self.assertEqual(await self.call(phone, "veus", self.phone()), "1")
            self.assertEqual(await self.call(phone, "set_user", self.phone()), "False")

    async def test_phone_registration(self) -> None:
        """Three accounts per network, with reserved and misleading names refused by the server."""
        for name in ("Global", " ada", "ada\u202e", "", "x" * 201, 5, "Admin", "[global]ada", "a\u3164", "\uff41da"):
            self.assertFalse(await server.create_user(dict(username=name, password="fixture"), "token"))
        for password in ("", "abc", "\u00e6\u00f8\u00e5", None, ["a"] * 4):
            self.assertFalse(await server.create_user(dict(username="ada", password=password), "token"))
        self.assertEqual(self.users, {})
        for name, answer in (("a", "1"), ("b", "1"), ("c", "1"), ("d", "rate_limited")):
            self.assertEqual(await self.call(await self.connect(self.origin), "create_user", self.phone(name)), answer)
        self.assertNotIn("d", self.users)
        self.assertEqual(str(await server.create_user(dict(username="A", password="fixture"), self.token())), "False")
        self.assertEqual(await server.create_user(dict(username="\u00c5se", password="fixture"), self.token()), 1)
        limits = server.Traffic()
        with patch("traffic.time.monotonic", return_value=100) as clock:
            self.assertEqual([limits.allow("mobile_register", b"x", 3, 1 / 1200) for _ in range(4)], [True] * 3 + [False])
            clock.return_value = 1200
            self.assertFalse(limits.allow("mobile_register", b"x", 3, 1 / 1200))
            clock.return_value = 1310
            self.assertTrue(limits.allow("mobile_register", b"x", 3, 1 / 1200))
        ws = Mock()
        ws.request.headers.get_all.return_value = []
        ws.remote_address = ("2001:db8::1", 1)
        first = limits.source(ws)
        ws.remote_address = ("2001:db8::2", 1)
        self.assertEqual(first, limits.source(ws))
        ws.remote_address = ("2001:db8:0:1::2", 1)
        self.assertNotEqual(first, limits.source(ws))

    @staticmethod
    def token() -> str:
        """A valid bootstrap credential."""
        return server.utils.generate_token()

    async def test_windows_registration(self) -> None:
        """Both client types share one budget per network, checked after the file proof."""
        def data(name: str) -> dict:
            """Credentials as the desktop sends them."""
            return dict(username=name, password="fixture", client_version="0.5.0")

        self.assertEqual(await self.call(await self.connect(), "create_user", data("x")), "build_required")
        with patch.object(self.controls, "approved_client", return_value=True):
            for number in range(11):
                reply = await self.call(await self.connect(), "create_user", data(f"w{number}"))
                self.assertEqual(reply, "1" if number < 10 else "rate_limited")
        self.assertEqual(len(self.users), 10)
        self.assertEqual(await self.call(await self.connect(self.origin), "create_user", self.phone("p")), "rate_limited")

    async def test_password_length(self) -> None:
        """New accounts need four characters. Older accounts with shorter passwords still sign in."""
        self.assertEqual(await self.call(await self.connect(self.origin), "create_user", self.phone(password="abc")), "False")
        self.assertEqual(await self.call(await self.connect(self.origin), "create_user", self.phone(password="abcd")), "1")
        self.users["old"] = dict(id="old", username="old", password=server.utils.hash_password("x"), permission_level="basic")
        client = await self.connect(self.origin)
        self.assertEqual(await self.call(client, "veus", self.phone("old", password="x")), "1")
        self.assertIn("token", await self.call(client, "set_user", self.phone("old", password="x")))

    async def test_daily_guesses(self) -> None:
        """Wrong passwords from unfamiliar networks share a daily budget. Correct ones and known networks do not use it."""
        limits = server.Traffic()
        name, home, other = limits.key("ada"), limits.key("home"), limits.key("other")
        with patch("traffic.time.monotonic", return_value=1000) as clock:
            limits.remember(name, home)
            for number in range(traffic.GUESSES):
                clock.return_value += 10
                self.assertTrue(limits.allow_login(name, limits.key(str(number))))
                limits.missed(name, limits.key(str(number)))
                limits.missed(name, home)
            clock.return_value += 60
            self.assertFalse(limits.allow_login(name, other))
            self.assertTrue(limits.allow_login(name, home))
            self.assertTrue(limits.allow_login(limits.key("bob"), other))
            clock.return_value += 86400 / traffic.GUESSES
            self.assertTrue(limits.allow_login(name, other))
            limits.missed(name, other)
            clock.return_value += 60
            self.assertFalse(limits.allow_login(name, other))
            for number in range(20001):
                limits.missed(limits.key(str(number)), other)
        self.assertEqual(len(limits.misses), 20000)
        with patch.object(server.traffic, "missed") as missed:
            await self.call(await self.connect(self.origin), "create_user", self.phone())
            await self.call(await self.connect(self.origin), "veus", self.phone())
            missed.assert_not_called()
            await self.call(await self.connect(self.origin), "veus", self.phone(password="wrong"))
            missed.assert_called_once()

    async def test_login_lockout(self) -> None:
        """Guesses from strangers are limited together, and never lock out a network that has signed in."""
        limits = server.Traffic()
        name, home = limits.key("ada"), limits.key("home")
        with patch("traffic.time.monotonic", return_value=100):
            limits.remember(name, home)
            guesses = [limits.allow_login(name, limits.key(str(n))) for n in range(8)]
            self.assertEqual(guesses, [True] * 6 + [False] * 2)
            self.assertEqual([limits.allow_login(name, home) for _ in range(7)], [True] * 6 + [False])
            self.assertTrue(limits.allow_login(limits.key("bob"), home))
        for number in range(10001):
            limits.remember(name, limits.key(str(number)))
        self.assertEqual(len(limits.known), 10000)

    async def test_phone_events(self) -> None:
        """Activity in a private conversation is not announced to phones."""
        import social_manager
        phone, desktop = Mock(social_enabled=True, mobile=True), Mock(social_enabled=True, mobile=False)
        with patch.object(social_manager, "get_user", side_effect=dict(ada=phone, bob=desktop).get), \
                patch.object(social_manager, "push") as push:
            social_manager.refresh(["ada", "bob"], private=True)
            social_manager.refresh(["ada", "bob"])
        self.assertEqual([call.args[0] for call in push.call_args_list], [[desktop], [phone, desktop]])

    async def test_phone_switches(self) -> None:
        """Both switches start off, survive a restart and leave the Windows policy alone."""
        with tempfile.TemporaryDirectory() as folder, patch.object(self.controls, "MOBILE", Path(folder) / "mobile.json"), \
                patch.object(self.controls, "POLICY", Path(folder) / "policy.json"):
            self.controls.load_policy()
            self.assertEqual(self.controls.mobile, dict(login=False, register=False))
            self.assertTrue((await self.controls.operate(dict(action="mobile", login=True, register=False)))["ok"])
            for bad in (dict(login=False, register=True), dict(login=1, register=False), dict(login=True)):
                with self.assertRaises(ValueError):
                    await self.controls.operate(dict(bad, action="mobile"))
            self.controls.mobile = dict(login=False, register=False)
            self.controls.load_policy()
            self.assertEqual(self.controls.mobile, dict(login=True, register=False))
            self.assertFalse(self.controls.POLICY.exists())
            self.assertEqual(self.controls.approved_builds, {"0.5.0": "a" * 64})


class EventLogTests(unittest.TestCase):
    def test_release_enforcement(self) -> None:
        """Optional releases preserve access until the first mandatory verified release."""
        from client.contracts import build_proof
        controls = server.operator_controls
        with tempfile.TemporaryDirectory() as folder, patch.object(controls, "POLICY", Path(folder) / "policy.json"), \
                patch.object(controls, "published", "0.0.0"), patch.object(controls, "active_minimum", "0.2.4"), \
                patch.object(controls, "approved_builds", {}), patch.object(controls, "FLOOR", "0.2.4"):
            command = dict(action="activate_minimum", minimum="0.2.4", release="0.3.0", file_mark="a"*64)
            self.assertFalse(controls.client_policy(command)["enforced"])
            required = dict(command, minimum="0.3.1", release="0.3.1")
            self.assertFalse(controls.client_policy(dict(required, file_mark=""))["ok"])
            self.assertTrue(controls.client_policy(required)["enforced"])
            self.assertTrue(controls.client_policy(required)["ok"])
            self.assertFalse(controls.client_policy(dict(required, file_mark="b"*64))["ok"])
            optional = dict(required, release="0.3.2", file_mark="b"*64)
            self.assertFalse(controls.client_policy(dict(optional, minimum="0.2.4"))["ok"])
            self.assertTrue(controls.client_policy(optional)["enforced"])
            controls.approved_builds = {}
            controls.load_policy()
            self.assertEqual(set(controls.approved_builds), {"0.3.1", "0.3.2"})
            proof = build_proof(bytes.fromhex(required["file_mark"]), "fixture", "veus", "0.3.1", "Ada")
            data = dict(client_version="0.3.1", username="Ada", build_proof=proof)
            self.assertTrue(controls.approved_client(data, "fixture", "veus"))
            self.assertFalse(controls.approved_client(data, "other", "veus"))
            self.assertFalse(controls.approved_client(data, "fixture", "set_user"))
            for invalid in (dict(username="Bob"), dict(client_version="0.3.2"),
                            dict(client_version="9.9.9"), dict(build_proof=None)):
                self.assertFalse(controls.approved_client(dict(data, **invalid), "fixture", "veus"))
            self.assertTrue(controls.client_policy(dict(optional, release="0.3.3", minimum="0.3.3"))["ok"])
            self.assertEqual(set(controls.approved_builds), {"0.3.3"})

    def test_login_minimum(self) -> None:
        """The activated login floor survives restart and rejects a stale activation."""
        controls = server.operator_controls
        with tempfile.TemporaryDirectory() as folder, patch.object(controls, "POLICY", Path(folder) / "policy.json"), \
                patch.object(controls, "published", "0.0.0"), patch.object(controls, "active_minimum", "0.2.4"), \
                patch.object(controls, "FLOOR", "0.2.4"):
            command = dict(action="activate_minimum", minimum="0.3.0", release="0.3.1", file_mark="a"*64)
            self.assertTrue(controls.client_policy(command)["ok"])
            self.assertFalse(server.supported_client({"client_version": "0.2.9"}))
            self.assertTrue(server.supported_client({"client_version": "0.3.0"}))
            controls.active_minimum = "0.2.4"
            controls.load_policy()
            self.assertEqual(controls.active_minimum, "0.3.0")
            self.assertFalse(controls.client_policy(dict(command, release="0.3.0"))["ok"])
            self.assertFalse(controls.client_policy(dict(command, minimum="0.2.3", release="0.4.0"))["ok"])

    def test_traffic(self) -> None:
        """Check proxy trust, refill, connection cap and separation between shared users."""
        limits = server.Traffic()
        ws = Mock(remote_address=("192.0.2.1", 1234))
        ws.request.headers.get_all.return_value = ["192.0.2.2"]
        key = limits.source(ws)
        self.assertEqual(key, limits.key("192.0.2.1"))
        ws.remote_address = ("127.0.0.1", 1234)
        self.assertEqual(limits.source(ws), limits.key("192.0.2.2"))
        with patch("traffic.time.monotonic", return_value=100) as clock:
            self.assertTrue(all(limits.enter(key) for _ in range(30)))
            self.assertFalse(limits.enter(key))
            clock.return_value = 120
            self.assertTrue(all(limits.enter(key) for _ in range(10)))
            self.assertFalse(limits.enter(key))
            limits.leave(key)
            self.assertTrue(limits.enter(key))
            self.assertTrue(limits.allow("account", key, 1, 1))
            self.assertFalse(limits.allow("account", key, 1, 1))
            self.assertTrue(limits.allow("account", limits.key("bob"), 1, 1))
            self.assertTrue(limits.allow("packets", key, 1, 1))
            clock.return_value = 121
            self.assertTrue(limits.allow("account", key, 1, 1))

    def test_client_state(self) -> None:
        """Clear revoked history and discard a late reply from the previous channel."""
        from client.state import State
        state = State("ada")
        state.select("channel", channel=1)
        page = {"posts": [{"id": 1}], "more": False}
        self.assertTrue(state.history(1, page, False))
        state.update({"links": [], "invites": [], "spaces": []})
        self.assertFalse(state.history(1, page, False))
        self.assertEqual(state.posts, [])

    def test_known_messages(self) -> None:
        """Fetch history only when a newer message is known, and keep unchanged messages in place."""
        from client.state import State
        state = State("ada")
        self.assertFalse(state.behind())
        state.select("global")
        self.assertTrue(state.behind())
        state.history(1, {"posts": [{"id": 1}, {"id": 2}], "more": False}, False)
        self.assertFalse(state.behind())
        first = state.posts[0]
        state.unread = {"global": [1, 3]}
        self.assertTrue(state.behind())
        state.history(1, {"posts": [{"id": 1}, {"id": 2, "edited": True}, {"id": 3}], "more": False}, False)
        self.assertFalse(state.behind())
        self.assertIs(state.posts[0], first)
        self.assertTrue(state.posts[1]["edited"])
        self.assertFalse(state.read("global", 2))
        self.assertTrue(state.read("global", 3))
        self.assertEqual(state.unread, {})

    def test_event_file(self) -> None:
        """Rotate the log and exclude unrelated library messages."""
        with tempfile.TemporaryDirectory() as temp:
            folder = Path(temp) / ".logs"
            handler = server.event_log(folder)
            log = logging.Logger("fixture")
            log.addHandler(handler)
            try:
                log.info("event=connection_opened")
                handler.doRollover()
                log.warning("unrelated diagnostic")
                log.info("event=registration_created")
            finally:
                handler.close()
            current = (folder / "server4.log").read_text()
            self.assertIn("registration_created", current)
            self.assertNotIn("unrelated", current)
            self.assertIn("connection_opened", (folder / "server4.log.1").read_text())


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
        """Always use the connection receiving set_user."""
        for data in ({}, {"socket": None}, {"socket": "placeholder"}):
            with self.subTest(data=data):
                socket = AsyncMock()
                socket.recv.return_value = json.dumps(dict(action="set_user", tag="setup",
                                                           data=dict(data, username="ada", client_version=server.config["minimum_client_version"]),
                                                           token="token"))
                with patch.object(server, "set_client", return_value=True) as handler, \
                     patch.object(server.utils, "generate_token", return_value="fresh"):
                    await server.client_recieve_handler(socket, asyncio.get_running_loop(), 1,
                                                        Mock(account=b"", mobile=False, admit=Mock(return_value=""),
                                                             check=Mock(return_value="")))
                self.assertIs(handler.await_args.args[0]["socket"], socket)

    async def test_failed_registration(self) -> None:
        """Deny registration when PostgreSQL refuses an insert, and never choose the ID."""
        with patch.object(server.utils, "hash_password", return_value="dummy"), \
             patch.object(server.utils, "validate_token", return_value=True), \
             patch.object(server, "db_name_taken", return_value=False), \
             patch.object(server, "db_add_user_profile", return_value=None) as insert:
            result = await server.create_user({"username": "ada", "password": "fixture"}, "token")
        self.assertIs(result, False)
        insert.assert_awaited_once_with(["ada", "dummy", "basic", "normal"])

    async def test_ping_through_dispatch(self) -> None:
        socket = AsyncMock()
        socket.recv.return_value = json.dumps(dict(v=1, action="ping", tag="abc",
                                                   data="ping", token="token"))
        session = {"name": "ada", "heartbeat": 0}
        with patch("auth_context.get_user_profile", return_value=session):
            await server.client_recieve_handler(socket, asyncio.get_running_loop(), 1, Mock(check=Mock(return_value="")))
        socket.send.assert_awaited_once_with(b'{"data": ["pong", "abc"]}\n')
        self.assertGreater(session["heartbeat"], 0)

    async def test_async_identity(self) -> None:
        with patch("auth_context.get_user_profile", return_value={"name": "ada", "id": "01"}), \
             patch("security_manager.db_get_user_profile", return_value={"permission_level": "basic"}) as lookup:
            self.assertEqual(await get_permission_level([], "token"), "basic")
            lookup.assert_awaited_once_with("ada")
            for failure in (dict(side_effect=OSError("private detail")), dict(return_value=None)):
                with patch("security_manager.db_get_user_profile", **failure):
                    self.assertEqual(await get_permission_level([], "token"),
                                     "get_permission_level->Error retrieving permission level")

    async def test_unknown_user(self) -> None:
        """An unknown name costs one password check, like a wrong password, and never signs in."""
        utils = server.utils
        known = {"password": utils.hash_password("fixture")}
        for account, password, answer in ((known, "wrong", 0), (known, "fixture", 1), (None, "wrong", 0)):
            with patch("security_manager.db_get_user_profile", return_value=account), \
                    patch.object(utils, "get_user_profile", return_value=False), \
                    patch.object(utils, "verify_password", wraps=utils.verify_password) as verify:
                self.assertEqual(await server.verify_user(dict(username="ada", password=password), "token"), answer)
                verify.assert_called_once()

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


class DispatchAndRoomTests(unittest.IsolatedAsyncioTestCase):
    def test_registered_contracts(self) -> None:
        """Ensure every configured action exists and both routing maps match the handlers."""
        self.assertEqual(set(server.dp.Packet.model_fields), set(RequestPacket.__annotations__))
        self.assertEqual(set(server.func_keys), {
            "veus", "create_user", "set_user", "ping", "social", "join_group_chat", "leave_group_chat",
            "message_group", "get_id", "get_permission_level", "change_permission_level", "kill_server",
        })
        declared = server.async_function_keys | server.message_function_keys
        for mapping in (server.async_function_keys, server.message_function_keys):
            for action, name in mapping.items():
                self.assertEqual(server.func_keys[action], name)
        for action, name in server.func_keys.items():
            with self.subTest(action=action):
                handler = getattr(server, name)
                self.assertTrue(callable(handler))
                self.assertEqual(inspect.iscoroutinefunction(handler), action in declared)

    @patch.object(server.utils, "runtime_settings", return_value={"SERVER4_JWT_SECRET": secrets.token_urlsafe(48)})
    async def test_token_errors(self, settings: Mock) -> None:
        """Keep the token gates and handler-specific denials for invalid identities."""
        self.assertEqual(await server.dispatch_action("get_id", [], None),
                         "WARNING: Missing token, please login again")
        self.assertEqual(await server.dispatch_action("get_id", [], "bad"), "Unverfied token")
        self.assertEqual(await server.dispatch_action("message_group", ["global", "fixture"], None),
                         "message_group->invalid token")

    async def test_orphaned_group_recipient(self) -> None:
        """An offline member cannot prevent delivery or storage for the remaining users."""
        group = groups.GroupChat("global")
        for name in ("gone", "ada", "bob"):
            group.add_user({"name": name})
        receiver = Mock(close_code=None)
        session = {"name": "ada", "subscribed_room": "global"}
        with patch.dict(groups._groups, {"global": group}), \
             patch.dict(db._online_users, {"bob": receiver}, clear=True), \
             patch("auth_context.get_user_profile", return_value=session), \
             patch.object(messages, "push") as push, \
             patch.object(messages, "db_add_message") as insert:
            result = await messages.message_group(["global", "hello"], "token")
        self.assertEqual(result, "Sent message to global")
        self.assertNotIn("gone", group.users)
        push.assert_called_once()
        sockets, packet = push.call_args.args
        self.assertEqual(sockets, [receiver])
        self.assertEqual(json.loads(packet)["signals"], "chat")
        insert.assert_awaited_once_with(["ada", "global", "hello"])

    async def test_dm_send_failure(self) -> None:
        """A failed DM push keeps the stored row and is never reported as sent."""
        receiver = AsyncMock()
        receiver.send.side_effect = asyncio.TimeoutError()
        session = {"name": "ada", "subscribed_room": "dm"}
        room = {"users": ["ada", "bob"], "active_users": {"ada", "bob"}}
        with patch.dict(groups._rooms, {"dm": room}), \
             patch.dict(db._online_users, {"bob": receiver}), \
             patch("auth_context.get_user_profile", return_value=session), \
             patch.object(messages, "db_add_message") as insert:
            with self.assertLogs("message_manager", level="WARNING") as logs:
                result = await messages.message_user(["bob", "hello"], "token")
            self.assertIn("event=dm_timeout", logs.output[0])
        self.assertEqual(result, "message_user->Did not send message")
        insert.assert_awaited_once_with(["ada", "bob", "hello"])

    async def test_database_failure(self) -> None:
        """A failed or incomplete insert is never acknowledged, and nobody receives the message."""
        connection = Mock(execute=AsyncMock(side_effect=OSError))
        pool = MagicMock()
        pool.acquire.return_value.__aenter__.return_value = connection
        group = groups.GroupChat("global")
        for name in ("ada", "bob"):
            group.add_user({"name": name})
        room = {"users": ["ada", "bob"], "active_users": {"ada", "bob"}}
        receiver = AsyncMock()
        session = {"name": "ada"}
        cases = ((messages.message_group, "global", "message_group->Did not send message"),
                 (messages.message_user, "bob", "message_user->Did not log message"))
        with patch.dict(groups._groups, {"global": group}), patch.dict(groups._rooms, {"dm": room}), \
             patch.dict(db._online_users, {"bob": receiver}, clear=True), \
             patch.object(db, "server_pool", Mock(get_pool=Mock(return_value=pool))), \
             patch.object(messages, "push") as push, \
             patch("auth_context.get_user_profile", return_value=session):
            with self.assertLogs("database_manager", level="WARNING"), self.assertRaises(OSError):
                await db.db_add_message(["ada", "global", "hello"])
            for handler, target, error in cases:
                for text in ("hello", ""):
                    with self.subTest(target=target, text=text), self.assertLogs(level="WARNING"):
                        session["subscribed_room"] = "global" if target == "global" else "dm"
                        self.assertEqual(await handler([target, text], "token"), error)
        receiver.send.assert_not_awaited()
        push.assert_not_called()

    async def test_group_push_order(self) -> None:
        """Store before the push, and leave closed sockets out."""
        group = groups.GroupChat("global")
        for name in ("ada", "bad", "bob"):
            group.add_user({"name": name})
        steps = []
        bad, good = Mock(close_code=1006), Mock(close_code=None)
        with patch.dict(groups._groups, {"global": group}), \
             patch.dict(db._online_users, {"bad": bad, "bob": good}, clear=True), \
             patch("auth_context.get_user_profile", return_value={"name": "ada", "subscribed_room": "global"}), \
             patch.object(messages, "push", side_effect=lambda sockets, packet: steps.append(sockets)), \
             patch.object(messages, "db_add_message", side_effect=lambda row: steps.append("store")):
            self.assertEqual(await messages.message_group(["global", "hello"], "token"), "Sent message to global")
        self.assertEqual(steps, ["store", [good]])
        self.assertEqual(set(group.users), {"ada", "bob"})

    async def test_legacy_global_limit(self) -> None:
        """The old global action refuses what social.global_send refuses, before storing anything."""
        session = {"name": "ada", "subscribed_room": "global"}
        with patch("auth_context.get_user_profile", return_value=session), \
                patch.object(messages, "db_add_message", new_callable=AsyncMock) as insert:
            for body in ("x" * 4001, "a\x00", 5, ["x"], None):
                self.assertEqual(await messages.message_group(["global", body], "token"),
                                 "message_group->Did not send message")
            insert.assert_not_awaited()
            self.assertEqual(await messages.message_group(["global", "x" * 4000], "token"), "Sent message to global")
            insert.assert_awaited_once()

    async def test_push_failure(self) -> None:
        """A notification error after saving still counts as sent, and the rest are notified."""
        group = groups.GroupChat("global")
        for name in ("ada", "bad", "bob"):
            group.add_user({"name": name})
        bad, good = (Mock(close_code=None) for _ in range(2))
        for socket in (bad, good):
            socket.transport.get_write_buffer_size.return_value = 0
        delivered = []

        def send(sockets: list, packet: bytes) -> None:
            if sockets == [bad]:
                raise OSError
            delivered.extend(sockets)

        with patch.dict(groups._groups, {"global": group}), \
             patch.dict(db._online_users, {"bad": bad, "bob": good}, clear=True), \
             patch("auth_context.get_user_profile", return_value={"name": "ada", "subscribed_room": "global"}), \
             patch.object(messages, "db_add_message") as insert, patch.object(traffic, "broadcast", send), \
             self.assertLogs("traffic", level="WARNING"):
            self.assertEqual(await messages.message_group(["global", "hello"], "token"), "Sent message to global")
        insert.assert_awaited_once()
        self.assertEqual(delivered, [good])

    async def test_slow_client(self) -> None:
        """A client that stops reading delays nobody, and a full backlog disconnects only that client."""
        sockets = []

        async def handler(ws: object) -> None:
            sockets.append(ws)
            await ws.wait_closed()

        async with websockets.serve(handler, "127.0.0.1", 0) as listener:
            url = f"ws://127.0.0.1:{listener.sockets[0].getsockname()[1]}"
            async with websockets.connect(url, close_timeout=0.2) as slow, websockets.connect(url) as fast:
                slow.transport.pause_reading()
                while len(sockets) < 2:
                    await asyncio.sleep(0.01)
                packet = b"x" * 2**18
                for _ in range(20):
                    traffic.push(sockets, packet)
                    self.assertEqual(await asyncio.wait_for(fast.recv(), 2), packet)
                stuck = next(ws for ws in sockets if ws.remote_address == slow.local_address)
                # Windows loopback accepts unlimited data, so report a full buffer instead.
                with patch.object(stuck.transport, "get_write_buffer_size", return_value=traffic.BACKLOG + 1):
                    traffic.push(sockets, packet)
                self.assertEqual(await asyncio.wait_for(fast.recv(), 2), packet)
                await asyncio.wait_for(stuck.wait_closed(), 2)
                self.assertEqual([ws.close_code for ws in sockets if ws is not stuck], [None])

    async def test_cleanup_before_close_failure(self) -> None:
        """A failed socket close cannot strand a session, group, invite or empty DM."""
        socket = AsyncMock()
        profile = build_session_profile({"username": "ada", "id": "01"}, socket, 0)
        group = groups.GroupChat("global")
        group.add_user({"name": "ada"})
        with patch.dict(db._online_users, {"ada": socket}), \
             patch.dict(db._user_profiles, {"key": profile}), \
             patch.dict(groups._groups, {"global": group}), \
             patch.dict(groups._room_invites, {"ada": {}}), \
             patch.dict(groups._rooms, clear=True), patch.dict(groups._user_room2, clear=True):
            socket.close.side_effect = OSError
            groups.create_2user_room("ada", "bob")
            with self.assertRaises(OSError):
                await server.safe_client_disconnect(socket, None, "ada", "expired")
            self.assertFalse(groups._rooms)
            self.assertFalse(groups._user_room2)
            self.assertFalse(group.users)
            self.assertIsNone(groups.get_room_invite("ada"))
            self.assertIsNone(db.get_user("ada"))
            self.assertFalse(db.get_profile("key"))
            socket.close.assert_awaited_once()

    async def test_private_logs(self) -> None:
        """Verify the error class is retained without transferring user-controlled values."""
        socket = AsyncMock()
        socket.recv.return_value = json.dumps(dict(action="ping", tag="fixture-tag",
                                                   data="fixture-message", token="fixture-token"))
        with patch.object(server, "ping", side_effect=ValueError("fixture-password")), \
             self.assertLogs("server_manager", level="DEBUG") as logs:
            await server.client_recieve_handler(socket, None, 1, Mock(check=Mock(return_value="")))
        output = "\n".join(logs.output)
        self.assertIn("error=ValueError", output)
        self.assertNotIn("fixture-", output)
        socket.send.assert_awaited_once()
