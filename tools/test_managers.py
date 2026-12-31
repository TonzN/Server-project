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
from tools.panel_managers import Releases, Backups
from tools.panel_migrations import Migrations, database_task, project_sql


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

    def artifact(self, folder: Path, minimum: str = "0.2.4") -> api.Build:
        """Create inert bytes with a disposable signing identity."""
        data = b"test only"
        info = updates.Release("1.2.3", minimum, len(data), hashlib.sha256(data).hexdigest())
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
            archive.writestr("client/transport.py", "build_proof()")
            archive.writestr("server4/config.json", '{"minimum_client_version":"0.2.4"}')
            archive.writestr("server4/migrations/001_init.sql", "fixture")
            archive.writestr("tools/social_grants.sql", "fixture grants")

        def execute(args: list, **kw) -> object:
            """Do not run any external commands."""
            if args[0] != "git":
                stage = kw["cwd"]
                self.assertNotEqual(stage, self.root)
                self.assertIn('"1.2.3"', (stage / "client/__init__.py").read_text())
                if "tools.sign_client" in args:
                    self.assertEqual(args[-2:], ["--minimum", expected])
                    (stage / "dist").mkdir()
                    self.artifact(stage / "dist", expected)
            return api.subprocess.CompletedProcess(args, 0, stdout=data.getvalue())

        with patch.dict(os.environ, LOCALAPPDATA=str(self.root)), patch.object(api.subprocess, "run", execute):
            for requested, expected in [("", "0.2.4"), ("0.10.0", "0.10.0"), ("1.2.3", "1.2.3")]:
                package = api.build(self.root, "1.2.3", self.sha, requested)
                self.assertEqual(package.minimum, expected)
                self.assertTrue((package.folder / updates.MANIFEST).is_file())
            for invalid in ("0.2.3", "1.2.4"):
                with self.assertRaises(api.Notice):
                    api.build(self.root, "1.2.3", self.sha, invalid)
            self.assertFalse((self.root / "client").exists())

    def test_minimum_field(self) -> None:
        """The minimum changes the signed payload and invalidates prior approval."""
        app = QApplication.instance() or QApplication([])
        source = QWidget()
        source.folder = QLineEdit(str(self.root))
        python = self.root / ".venv/Scripts/python.exe"
        python.parent.mkdir(parents=True)
        python.touch()
        tab = Releases(source)
        tab.number.setText("1.2.3")
        calls = []
        tab.requested.connect(calls.append)
        with patch("tools.panel_managers.confirm", return_value=True):
            for invalid in ("1.2", "1.3.0", "latest"):
                tab.minimum.setText(invalid)
                tab.build()
            self.assertFalse(calls)
            tab.minimum.setText("0.10.1")
            tab.build()
            self.assertEqual(calls[0]["minimum"], "0.10.1")
            tab.package = self.artifact(self.root)
            tab.minimum.setText("1.2.3")
            self.assertIsNone(tab.package)
            self.assertFalse(tab.review.isEnabled())
        app.processEvents()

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

    def test_database_flow(self) -> None:
        """Never resume the caller on cancellation, errors or an incomplete upgrade."""
        app = QApplication.instance() or QApplication([])
        source = QWidget()
        source.folder = QLineEdit()
        source.pick = lambda: None
        tab = Migrations(source)
        calls, ready = [], []
        tab.requested.connect(calls.append)
        tab.ready.connect(ready.append)
        task = dict(kind="database", flow="deploy", bundle=b"tested")
        plan = dict(hashes={"005.sql": "a"}, pending=["005.sql"], grants_needed=True)
        result = dict(plan=plan, label="test")
        with patch("tools.panel_migrations.review_sql", side_effect=[False, True]):
            tab.display(task, result)
            self.assertFalse(calls)
            tab.display(task, result)
        self.assertEqual(calls, [dict(task, approved=plan)])
        tab.display(calls[0], {"error": "failed"})
        tab.display(calls[0], result)
        self.assertFalse(ready)
        tab.display(calls[0], dict(result, plan=dict(plan, pending=[], grants_needed=False)))
        self.assertEqual(ready, calls)
        app.processEvents()

    def test_pinned_sql(self) -> None:
        """Deployment and release use their snapshots even if local files change."""
        from run_server import bundle, ROOT
        payload = bundle(ROOT)
        source = project_sql(ROOT)
        task = dict(flow="deploy", bundle=payload)
        with patch.object(api, "remote", return_value={"plan": {}}) as remote:
            self.assertEqual(database_task(task)["source"], source)
            package = api.Build(self.root, "1.2.3", "0.2.4", self.sha, "digest", {}, source)
            task = dict(flow="release", release={"build": package})
            with patch.object(api, "candidate", side_effect=[self.sha, "b" * 40]):
                self.assertEqual(database_task(task)["source"], source)
                with self.assertRaises(api.Notice):
                    database_task(dict(task, approved={}))
            self.assertEqual(remote.call_count, 2)

    def test_deployment_sql(self) -> None:
        """The deployment archive and the folder agree, without the tables for empty databases."""
        import run_server
        with zipfile.ZipFile(io.BytesIO(run_server.bundle(run_server.ROOT))) as archive:
            source = api.sql_source(archive)
        self.assertEqual(source["files"], project_sql(run_server.ROOT)["files"])
        self.assertNotIn("000_users_messages.sql", source["files"])

    def test_panel_routes(self) -> None:
        """Route both entry points through checks and preserve each final decision."""
        from server_panel import Panel

        app = QApplication.instance() or QApplication([])
        with patch.object(Panel, "submit") as submit:
            panel = Panel()
            panel.deployment.tested = b"tested"
            panel.deployment.deploy.setEnabled(True)
            submit.reset_mock()
            panel.deployment.deploy.click()
            submit.assert_called_once_with("review_deploy")
            panel.releases.package = self.artifact(self.root)
            panel.releases.inspect()
            task = submit.call_args.args[1]
            self.assertEqual(task["flow"], "release")
            self.assertEqual(task["kind"], "database")
            submit.reset_mock()
            panel.resume_workflow(task)
            submit.assert_called_once_with("manage", task["release"])
            submit.reset_mock()
            with patch("tools.panel_admin.confirm", return_value=False) as confirm:
                panel.resume_workflow(dict(flow="deploy", bundle=panel.deployment.tested))
                confirm.assert_called_once()
                submit.assert_not_called()
            panel.deleteLater()
        app.processEvents()

    def test_phone_access(self) -> None:
        """Send phone switches only after confirmation, and never offer them on an older server."""
        from tools.panel_admin import Users
        app = QApplication.instance() or QApplication([])  # noqa: F841, keep a reference
        users = Users()
        sent = []
        users.requested.connect(sent.append)
        users.display([], None)
        self.assertFalse(users.phone_login.isEnabled() or users.phone_register.isEnabled())
        users.display([], None, dict(login=False, register=False))
        self.assertTrue(users.phone_login.isEnabled())
        self.assertFalse(users.phone_register.isEnabled())
        with patch("tools.panel_admin.confirm", return_value=False):
            users.phone_login.click()
        self.assertEqual(sent, [])
        with patch("tools.panel_admin.confirm", return_value=True):
            users.phone_login.click()
            users.display([], True, dict(login=True, register=False))
            users.phone_register.click()
            users.display([dict(id="1", name="ada", role="basic", banned=False, session="x", phone=True)],
                          True, dict(login=True, register=True))
            users.phone_login.click()
        self.assertEqual(sent, [dict(action="mobile", login=True, register=False),
                                dict(action="mobile", login=True, register=True),
                                dict(action="mobile", login=False, register=False)])
        self.assertEqual(users.tree.topLevelItem(0).text(4), "Online · Phone")

    def test_close_during_poll(self) -> None:
        """A hidden panel should exit after its final read-only status poll."""
        from unittest.mock import Mock
        from server_panel import Panel

        app = QApplication.instance() or QApplication([])
        with patch.object(Panel, "submit"), patch.object(QApplication, "quit") as quit_panel:
            panel = Panel()
            panel.show()
            panel.job = Mock(action="status")
            panel.close()
            self.assertTrue(panel.closing)
            panel.finish()
            quit_panel.assert_called_once()
            panel.deleteLater()
        app.processEvents()

    def test_backup_gate(self) -> None:
        """A missing backup or changed approval cannot run the transaction."""
        from run_server import ROOT
        source = project_sql(ROOT)
        with patch.object(backups, "schema", return_value=dict(ids=[1, 2, 3, 4], files={})), \
                patch.object(backups, "create_backup", side_effect=ValueError), patch.object(backups, "psql") as sql:
            task = dict(source=source, approved=backups.plan(source))
            self.assertEqual(backups.apply_plan(task)["error"], "backup_failed")
            source["grants"] += "\n"
            self.assertEqual(backups.apply_plan(task)["error"], "changed")
            sql.assert_not_called()
            source["files"]["005_other.sql"] = "invalid"
            with self.assertRaises(ValueError):
                backups.plan(source)

    def test_cleanup_cancel(self) -> None:
        """A preview or dismissed confirmation never authorizes a deletion."""
        app = QApplication.instance() or QApplication([])
        tab = Backups()
        calls = []
        tab.requested.connect(calls.append)
        with patch("tools.panel_managers.QMessageBox.exec", return_value=0):
            tab.display(dict(days=30, candidates=[["archive.s4bak", 1, 2, 3]]))
        self.assertFalse(calls)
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

    def test_release_preflight(self) -> None:
        """Stop before publication on old servers and disallowed minimum changes."""
        package = self.artifact(self.root)
        policy = dict(minimum="0.3.0", release="0.3.0", floor="0.2.4")
        with patch.object(api, "candidate", return_value=self.sha), \
                patch.object(api, "server_policy", return_value=policy), \
                patch.object(api, "migration_review", return_value=[]) as review:
            with self.assertRaises(api.Notice):
                api.preflight(self.root, package)
            policy.update(file_check=1, enforced=True)
            with self.assertRaises(api.Notice):
                api.preflight(self.root, package)
            review.assert_not_called()
            self.assertEqual(api.preflight(self.root, self.artifact(self.root, "1.2.3")), [])

    def test_activation(self) -> None:
        """Verify anonymous downloads before activating and allow SSH retry without a second post."""
        from tools.panel_managers import perform
        package = self.artifact(self.root)
        task = dict(kind="publish", project=str(self.root), build=package, form=self.form, issues=[])
        with patch.object(api, "publish", return_value="published") as publish, \
                patch.object(api, "read_metadata", return_value=(self.root / updates.MANIFEST).read_bytes()), \
                patch.object(api, "urlopen", side_effect=[io.BytesIO(b"bad"), io.BytesIO(b"test only")]), \
                patch.object(api, "server_policy", return_value=dict(minimum="0.2.4", release="1.2.3", file_check=1)) as policy:
            self.assertTrue(perform(task)["retry"])
            policy.assert_not_called()
            self.assertEqual(perform(dict(task, kind="activate", url="published")), {"url": "published"})
            from client.contracts import file_mark
            policy.assert_called_once_with(minimum="0.2.4", release="1.2.3",
                                           file_mark=file_mark(self.root / "SuperApp-1.2.3.exe").hex())
            publish.assert_called_once()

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
