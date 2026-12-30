"""Exercise real Windows DPAPI and libsignal against disposable identities."""
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import AsyncMock, patch

from client.contracts import ClientError
from client.secure_dm import DirectMessages, Vault


@unittest.skipUnless(os.name == "nt", "Windows native build")
class BuildTests(unittest.TestCase):
    def test_protoc_outside_python_directory(self) -> None:
        """GitHub Actions runs Python outside Scripts, with no adjacent protoc launcher."""
        from protoc import PROTOC_EXE
        from client import build_signal

        with tempfile.TemporaryDirectory() as root, \
                patch.object(build_signal.sys, "executable", str(Path(root) / "python.exe")), \
                patch.object(build_signal.subprocess, "run") as cargo, \
                patch.object(build_signal.shutil, "copyfile"):
            build_signal.build()
            env = cargo.call_args.kwargs["env"]
            self.assertEqual(env["PROTOC"], PROTOC_EXE)
            self.assertTrue(Path(env["PROTOC"]).is_file())
            self.assertEqual(env["PYO3_PYTHON"], str(Path(root) / "python.exe"))


@unittest.skipUnless(os.name == "nt", "Windows DPAPI")
class SecureTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self) -> None:
        """Use independent local vaults and the same public bundle format as WebSocket."""
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.a = Vault(self.root, "fixture", "Ada")
        self.b = Vault(self.root, "fixture", "Bob")
        self.a.pin("Bob", json.loads(self.b.public))
        self.b.pin("Ada", json.loads(self.a.public))

    def test_session(self) -> None:
        """Decrypt out of order, resume after restart and read local copies."""
        a, b = self.a, self.b
        self.assertEqual(a.number("Bob"), b.number("Ada"))
        first = a.encrypt("Bob", {"body": "private fixture"})
        second = a.encrypt("Bob", {"body": "😄"*4000})
        row = dict(id=2, author="Ada", sealed=second, edited=False)
        self.assertEqual(b.decrypt("Ada", row), "😄"*4000)
        row = dict(row, id=1, sealed=first)
        self.assertEqual(b.decrypt("Ada", row), "private fixture")
        self.assertEqual(a.decrypt("Bob", row), "private fixture")
        b = Vault(self.root, "fixture", "Bob")
        self.assertEqual(b.decrypt("Ada", row), "private fixture")
        wire = b.encrypt("Ada", {"body": "reply"})
        self.assertEqual(a.decrypt("Bob", dict(row, author="Bob", id=3, sealed=wire)), "reply")
        edit = a.encrypt("Bob", dict(body="updated", id=1))
        self.assertEqual(b.decrypt("Ada", dict(row, sealed=edit, edited=True)), "updated")
        for path in self.root.iterdir():
            self.assertNotIn(b"private fixture", path.read_bytes())
            self.assertNotIn(json.loads(a.private)["pair"].encode(), path.read_bytes())

    def test_refusals(self) -> None:
        """Reject tampering, substituted identities and replay without corrupting state."""
        a, b = self.a, self.b
        wire = a.encrypt("Bob", {"body": "fixture"})
        row = dict(id=1, author="Ada", sealed=wire, edited=False)
        changed = wire[:120] + ("B" if wire[120] == "A" else "A") + wire[121:]
        with self.assertRaises(ValueError):
            b.decrypt("Ada", dict(row, sealed=changed))
        with self.assertRaises(ClientError):
            b.pin("Ada", json.loads(a.native.generate_keys()[1]))
        self.assertEqual(b.decrypt("Ada", row), "fixture")
        with self.assertRaises(ClientError):
            b.decrypt("Ada", dict(row, id=2))
        with self.assertRaises(ClientError):
            b.decrypt("Ada", dict(row, edited=True))

    def test_page(self) -> None:
        """One bad row leaves the others readable, and the page needs a single transaction."""
        a, b = self.a, self.b
        rows = [dict(id=i, author="Ada", sealed=a.encrypt("Bob", {"body": f"fixture {i}"}), edited=False)
                for i in (1, 2, 3)]
        wire = rows[1]["sealed"]
        rows[1] = dict(rows[1], sealed=wire[:120] + ("B" if wire[120] == "A" else "A") + wire[121:])
        with patch.object(b, "connection", wraps=b.connection) as opened:
            self.assertEqual(b.decrypt_page("Ada", rows), ["fixture 1", None, "fixture 3"])
            opened.assert_called_once()
        rows[1] = dict(rows[1], sealed=wire)
        b = Vault(self.root, "fixture", "Bob")
        self.assertEqual(b.decrypt_page("Ada", rows), ["fixture 1", "fixture 2", "fixture 3"])

    async def test_unreadable_page(self) -> None:
        """A locked vault marks sealed rows as unavailable and never shows ciphertext."""
        request = AsyncMock(side_effect=lambda op, data: {"bundle": json.loads(self.b.public)} if op == "signal_bundle"
                            else {"posts": [dict(id=1, author="Bob", sealed="opaque", body="", edited=False)]})
        dm = DirectMessages(request)
        dm.vault = self.a
        with patch.object(self.a, "decrypt_page", side_effect=OSError):
            row, = (await dm.process("history", {"user": "Bob"}))["posts"]
        self.assertEqual(row["body"], "Unable to decrypt this message.")
        self.assertTrue(row["unavailable"] and row["encrypted"])
        self.assertNotIn("sealed", row)

    async def test_no_fallback(self) -> None:
        """Only send ciphertext to the relay, including for edits."""
        request = AsyncMock(return_value={"bundle": json.loads(self.b.public), "id": 1})
        dm = DirectMessages(request)
        with self.assertRaisesRegex(ClientError, "encryption_required"):
            await dm.process("send", dict(user="Bob", body="fixture"))
        request.assert_not_awaited()
        dm.vault = self.a
        await dm.process("send", dict(user="Bob", body="fixture"))
        await dm.process("edit", dict(user="Bob", id=1, body="changed"))
        for call in request.await_args_list:
            self.assertNotIn("body", call.args[1])
            self.assertNotIn("fixture", str(call.args))
        self.assertEqual(set(request.await_args.args[1]), {"sealed", "user", "id"})
        original = request.await_args_list[1].args[1]["sealed"]
        edited = request.await_args.args[1]["sealed"]
        await dm.process("delete", dict(user="Bob", id=1))
        with self.a.connection() as db:
            for packet in (original, edited):
                self.assertIsNone(self.a.read(db, "post:" + packet))
                self.assertEqual(self.a.read(db, "bound:" + packet), -1)

    async def test_missing_device_history(self) -> None:
        """Never display a ciphertext payload as text or hide earlier legacy history."""
        request = AsyncMock(return_value={"posts": [
            dict(id=1, sealed=None, body="legacy"), dict(id=2, sealed="opaque", body=""),
        ]})
        dm = DirectMessages(request)
        page = await dm.process("history", {"user": "Bob"})
        old, encrypted = page["posts"]
        self.assertEqual(old["body"], "legacy")
        self.assertTrue(encrypted["unavailable"])
        self.assertNotIn("sealed", encrypted)
        self.assertNotIn("opaque", encrypted["body"])

    def test_simultaneous_start(self) -> None:
        """Both friends may start sending before either has read the other's message."""
        a, b = self.a, self.b
        first = a.encrypt("Bob", {"body": "a"})
        second = b.encrypt("Ada", {"body": "b"})
        for mid, sender, recipient, wire, expected in (
            (1, a, b, first, "a"), (2, b, a, second, "b"),
        ):
            row = dict(id=mid, author=sender.user, sealed=wire, edited=False)
            self.assertEqual(recipient.decrypt(sender.user, row), expected)
        followup = b.encrypt("Ada", {"body": "c"})
        self.assertEqual(a.decrypt("Bob", dict(id=3, author="Bob", sealed=followup, edited=False)), "c")
