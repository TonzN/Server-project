"""Offline checks for the iPhone app deployment. No SSH, network or live files."""
import base64
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PyQt6.QtWidgets import QApplication, QLineEdit

from tools import panel_ios as api, panel_site as site
from tools.panel_release import Notice

ROOT = Path(__file__).resolve().parents[1]
ORIGIN = "https://chat.example"


class PhoneAppTests(unittest.TestCase):
    def setUp(self) -> None:
        """Run the Ubuntu helper against disposable folders."""
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        self.project, self.live, self.backups = root / "project", root / "www/superapp-ios", root / "root"
        self.backups.mkdir()
        self.write(self.project / "ios", {"index.html": "new\r\n", "app.js": "app", "manifest.webmanifest": "{}",
                                         "config.js": '"wss://chat.example/ws"', "vendor/lib.js": "lib",
                                         "README.md": "docs", "test/ios.test.js": "test"})
        self.write(self.live, {"index.html": "old", "app.js": "app", "manifest.webmanifest": "{}", "gone.js": "x"})
        config = root / "config.json"
        config.write_text('{"mobile_origin": "%s"}' % ORIGIN)
        self.online = True
        for target, name, value in [(site, "SITE", self.live), (site, "BACKUPS", self.backups),
                                    (site, "CONFIG", config), (api, "remote", self.remote),
                                    (api, "fetch", self.fetch), (api.shutil, "which", lambda _: None)]:
            item = patch.object(target, name, value)
            item.start()
            self.addCleanup(item.stop)

    @staticmethod
    def write(folder: Path, files: dict) -> None:
        """Create small fixtures."""
        for name, text in files.items():
            path = folder / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(text.encode())

    @staticmethod
    def remote(task: dict) -> dict:
        """Replace SSH with a direct call."""
        result = site.execute(task)
        if "error" in result:
            raise Notice(result["error"])
        return result

    def fetch(self, origin: str, name: str) -> str:
        """Serve the disposable live folder, or fail once the new version is in place."""
        self.assertEqual(origin, ORIGIN)
        if not self.online and (self.live / "index.html").read_bytes() == b"new\n":
            raise OSError
        return site.hashes(self.live)[name]

    def test_real_files(self) -> None:
        """The project's own app contains only publishable files."""
        files = api.collect(ROOT)
        self.assertFalse([name for name in files if name.startswith("test") or name.endswith(".md")])
        self.assertIn("vendor/livekit-client.umd.js", files)

    def test_deploy(self) -> None:
        """Review names every change, and deployment leaves a full backup."""
        before = site.hashes(self.live)
        item = api.review(self.project)
        self.assertEqual(item["changes"], ["New: config.js", "Changed: index.html", "New: vendor/lib.js",
                                           "Removed: gone.js"])
        self.assertEqual((item["origin"], item["other"]), (ORIGIN, []))
        self.assertEqual(site.hashes(self.live), before)
        result = api.deploy(item)
        self.assertEqual(result["url"], ORIGIN + "/app/")
        self.assertEqual(site.hashes(self.live), api.digests(item["files"]))
        self.assertEqual(site.hashes(self.backups / result["backup"]), before)
        self.assertEqual(api.review(self.project)["changes"], [])
        self.assertEqual([p.name for p in self.live.parent.iterdir()], [self.live.name])

    def test_restore(self) -> None:
        """Put the previous version back when the public page does not open."""
        before = site.hashes(self.live)
        item = api.review(self.project)
        self.online = False
        with self.assertRaisesRegex(Notice, "previous version is back"):
            api.deploy(item)
        self.assertEqual(site.hashes(self.live), before)

    def test_refusals(self) -> None:
        """Stop on a wrong address, a changed site, a bad upload and an unexpected file."""
        item = api.review(self.project)
        with patch.object(api, "fetch", return_value="other"), self.assertRaisesRegex(Notice, "does not show"):
            api.review(self.project)
        before = site.hashes(self.live)
        task = dict(kind="deploy", live=before, expected={}, files={"../x.js": base64.b64encode(b"x").decode()})
        with self.assertRaises(ValueError):
            site.execute(task)
        self.assertEqual(site.hashes(self.live), before)
        with self.assertRaises(ValueError):
            site.execute(dict(kind="restore", backup="../x", live={}, expected=before))
        (self.live / "app.js").write_text("someone else")
        with self.assertRaisesRegex(Notice, "changed"):
            api.deploy(item)
        self.write(self.project / "ios", {"config.js": '"wss://old.example/ws"'})
        self.assertEqual(api.review(self.project)["other"], ["old.example"])
        self.write(self.project / "ios", {".env": "secret"})
        with self.assertRaisesRegex(Notice, "not a known"):
            api.review(self.project)

    def test_view(self) -> None:
        """Deploy only after approval, and warn when the app points elsewhere."""
        app = QApplication.instance() or QApplication([])
        view = api.MobileApp(QLineEdit(str(self.project)))
        sent = []
        view.requested.connect(sent.append)
        view.button.click()
        self.assertEqual(sent.pop(), dict(kind="ios_review", project=str(self.project)))
        item = dict(api.review(self.project), other=["old.example"])
        with patch.object(api, "confirm", return_value=False) as ask:
            view.display({"kind": "ios_review"}, {"item": item})
            self.assertIn("WARNING", ask.call_args.args[2])
            self.assertIn("Home Screen", ask.call_args.args[2])
        self.assertEqual(sent, [])
        with patch.object(api, "confirm", return_value=True):
            view.display({"kind": "ios_review"}, {"item": item})
        self.assertIs(sent[0]["item"], item)
        with patch.object(api, "confirm") as ask:
            view.display({"kind": "ios_review"}, {"item": dict(item, changes=[])})
            ask.assert_not_called()
        app.processEvents()


if __name__ == "__main__":
    unittest.main()
