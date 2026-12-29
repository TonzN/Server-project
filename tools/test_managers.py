"""Offline operator checks with temporary keys, dummy packages and no remote writes."""
from dataclasses import asdict
import hashlib
import io
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
import zipfile

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from PyQt6.QtWidgets import QApplication, QLineEdit, QWidget

from client import updates
from tools import panel_backups as backups, panel_release as api
from tools.panel_managers import Releases


class ManagerTests(unittest.TestCase):
    def setUp(self) -> None:
        """Use a temporary release directory, never the publisher's key."""
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.key = Ed25519PrivateKey.generate()
        pub = patch.object(updates, "PUBLIC_KEY", self.key.public_key().public_bytes_raw())
        pub.start()
        self.addCleanup(pub.stop)
        self.sha = "a" * 40
        self.form = dict(title="Night sky", preview=True, notes="Fixture")

    def artifact(self, folder: Path) -> api.Build:
        """Create inert bytes with a disposable signing identity."""
        data = b"test only"
        info = updates.Release("1.2.3", "0.2.4", len(data), hashlib.sha256(data).hexdigest())
        raw = dict(asdict(info), signature=self.key.sign(info.signed_data()).hex())
        (folder / info.filename).write_bytes(data)
        (folder / updates.MANIFEST).write_text(json.dumps(raw))
        return api.Build(folder, info.version, info.minimum, self.sha, info.sha256, {})

    def test_isolated_build(self) -> None:
        """Simulate the builder and verify the version is changed only in staging."""
        python = self.root / ".venv/Scripts/python.exe"
        python.parent.mkdir(parents=True)
        python.touch()
        data = io.BytesIO()
        with zipfile.ZipFile(data, "w") as archive:
            archive.writestr("client/__init__.py", '__version__ = "0.2.4"')
            archive.writestr("server4/config.json", '{"minimum_client_version":"0.2.4"}')
            archive.writestr("server4/migrations/001_init.sql", "fixture")

        def execute(args: list, **kw) -> object:
            """Do not run any external commands."""
            if args[0] != "git":
                stage = kw["cwd"]
                self.assertNotEqual(stage, self.root)
                self.assertIn('"1.2.3"', (stage / "client/__init__.py").read_text())
                if args[-1] == "tools.sign_client":
                    (stage / "dist").mkdir()
                    self.artifact(stage / "dist")
            return api.subprocess.CompletedProcess(args, 0, stdout=data.getvalue())

        with patch.dict(os.environ, LOCALAPPDATA=str(self.root)), patch.object(api.subprocess, "run", execute):
            package = api.build(self.root, "1.2.3", self.sha)
            self.assertTrue((package.folder / updates.MANIFEST).is_file())
            self.assertFalse((self.root / "client").exists())

    def test_migration_review(self) -> None:
        """Detect pending, extra and modified SQL, and require separate consent."""
        files = {"001_init.sql": "A", "002_more.sql": "B"}
        self.assertFalse(api.warnings(files, files, dict(ids=[1, 2], files=files)))
        issues = api.warnings(files, {}, dict(ids=[1, 3], files={"001_init.sql": "C"}))
        self.assertEqual(len(issues), 4)
        app = QApplication.instance() or QApplication([])
        source = QWidget()
        source.folder = QLineEdit()
        tab = Releases(source)
        tab.package = self.artifact(self.root)
        calls = []
        tab.requested.connect(calls.append)
        task = dict(kind="review", form=self.form, build=tab.package)
        for answers in ([False], [True, False], [True, True]):
            with patch("tools.panel_managers.confirm", side_effect=answers):
                tab.display(task, {"issues": issues})
        self.assertEqual(len(calls), 1)
        self.assertEqual(calls[0]["issues"], issues)
        app.processEvents()

    def test_draft(self) -> None:
        """Only publish after both uploads match their expected digests."""
        package = self.artifact(self.root)
        for broken in (True, False):
            methods = []

            def github(path: str, method: str = "GET", body: object = None) -> dict:
                """Collect fake requests in memory."""
                methods.append(method)
                if isinstance(body, bytes):
                    digest = "bad" if broken else hashlib.sha256(body).hexdigest()
                    return dict(state="uploaded", digest="sha256:" + digest)
                if method == "POST":
                    self.assertTrue(body["draft"] and body["prerelease"])
                    self.assertEqual(body["name"], self.form["title"])
                    return {"id": 123}
                if method == "GET":
                    return {"object": {"sha": self.sha}}
                return {"tag_name": "v1.2.3", "draft": False}

            with patch.object(api, "github", github), patch.object(api, "preflight", return_value=[]), \
                 patch.object(api, "migration_review", return_value=[]):
                if broken:
                    with self.assertRaises(api.Notice):
                        api.publish(self.root, package, self.form, [])
                    self.assertNotIn("PATCH", methods)
                else:
                    self.assertIn("v1.2.3", api.publish(self.root, package, self.form, []))
                    self.assertEqual(methods, ["POST", "POST", "POST", "GET", "PATCH"])

    def test_changed_inputs(self) -> None:
        """Block publication if the database state or local binary changes after review."""
        package = self.artifact(self.root)
        with patch.object(api, "github") as github, patch.object(api, "preflight", return_value=["new"]):
            with self.assertRaises(api.Notice):
                api.publish(self.root, package, self.form, [])
            (self.root / "SuperApp-1.2.3.exe").write_bytes(b"changed")
            with self.assertRaises(api.Notice):
                api.publish(self.root, package, self.form, ["new"])
            github.assert_not_called()

    def test_archive(self) -> None:
        """Reject altered ciphertext before passing plaintext to pg_restore."""
        def fake(args: list, **kw) -> None:
            """Write a dummy stream instead of querying a database."""
            if args[0] == "sudo":
                kw["stdout"].write(b"synthetic database")
            else:
                self.assertEqual(kw["stdin"].read(), b"synthetic database")

        with patch.object(backups, "ROOT", self.root), patch.object(backups, "key", return_value=os.urandom(32)), \
             patch.object(backups.subprocess, "run", fake):
            archive = self.root / backups.create_backup()
            raw = archive.read_bytes()
            self.assertNotIn(b"synthetic database", raw)
            archive.write_bytes(raw[:-1] + bytes([raw[-1] ^ 1]))
            with self.assertRaises(InvalidTag):
                backups.verify(archive)
