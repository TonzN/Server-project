"""Offline checks for the panel's own rebuild, with dummy files and no real packaging."""
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import Mock, patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PyQt6.QtWidgets import QApplication, QLineEdit, QWidget

from tools import panel_build as api
from tools.panel_release import Notice

ROOT = Path(__file__).resolve().parents[1]


class PanelBuildTests(unittest.TestCase):
    def setUp(self) -> None:
        """Create a small project and an installed panel in a disposable folder."""
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.project = self.root / "project"
        for name in ("server_panel.py", "run_server.py", "client/updates.py", "client/superapp.svg",
                     "tools/build_panel.py", "tools/panel_ssh.py", ".venv/Scripts/python.exe"):
            path = self.project / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text("fixture\n")
        self.target = self.root / "installed/Server 4 Control Panel.exe"
        self.target.parent.mkdir()
        self.target.write_bytes(b"old")
        self.info = dict(sha="b" * 40, modified=True, source=api.fingerprint(self.project), built="2026-01-01 10:00")
        folder = patch.dict(os.environ, LOCALAPPDATA=str(self.root))
        folder.start()
        self.addCleanup(folder.stop)

    def package(self) -> dict:
        """Stand in for a checked build."""
        path = self.root / "new.exe"
        path.write_bytes(b"new")
        return dict(path=path, digest=api.file_hash(path), info=self.info)

    def test_sources_cover_imports(self) -> None:
        """A project module packaged in the panel must also count as panel code."""
        code = ("import sys, server_panel; print('\\n'.join(m.__file__ for m in list(sys.modules.values()) "
                "if getattr(m, '__file__', None)))")
        result = subprocess.run([sys.executable, "-c", code], cwd=ROOT, capture_output=True, text=True, check=True)
        loaded = {Path(line).resolve() for line in result.stdout.splitlines()}
        local = {p for p in loaded if p.is_relative_to(ROOT) and ".venv" not in p.parts and p.suffix == ".py"}
        # The client version bumps on every release without changing the panel.
        self.assertEqual(local - set(api.sources(ROOT)) - {ROOT / "client/__init__.py"}, set())
        self.assertIn(ROOT / "tools/panel_probe.py", api.sources(ROOT))

    def test_fingerprint(self) -> None:
        """Saved edits change the result. Checkout line endings do not."""
        before = api.fingerprint(self.project)
        (self.project / "run_server.py").write_bytes(b"fixture\r\n")
        self.assertEqual(api.fingerprint(self.project), before)
        (self.project / "tools/panel_new.py").write_text("")
        self.assertNotEqual(api.fingerprint(self.project), before)

    def test_build(self) -> None:
        """Every failed step stops the build, and edits during it are refused."""
        steps = []

        def run(args: list, cwd: Path, log: Path, timeout: int) -> bool:
            """Create the files the real steps would leave behind."""
            steps.append(args)
            folder = api.build_folder()
            if len(steps) == failing:
                return False
            if "--output" in args:
                (folder / (api.NAME + ".exe")).write_bytes(b"new")
            if api.CHECK in args:
                Path(args[-1]).write_text(json.dumps(self.info))
            return True

        with patch.object(api, "execute", run):
            for failing in (1, 2, 3):
                steps.clear()
                with self.assertRaises(Notice):
                    api.build(self.project)
                self.assertEqual(len(steps), failing)
            failing = 0
            package = api.build(self.project)
            self.assertEqual(package["info"], self.info)
            self.assertEqual(package["digest"], api.file_hash(package["path"]))
            with patch.object(api, "fingerprint", side_effect=["a", "b"]), self.assertRaises(Notice):
                api.build(self.project)
        self.assertEqual(self.target.read_bytes(), b"old")

    def test_switch(self) -> None:
        """Keep the old EXE beside the new one, and start the new one."""
        with patch.object(api.subprocess, "Popen") as launch:
            api.switch(self.package(), self.target)
        launch.assert_called_once()
        self.assertEqual(self.target.read_bytes(), b"new")
        self.assertEqual(self.target.with_name(api.NAME + ".previous.exe").read_bytes(), b"old")
        self.assertEqual(len(list(self.target.parent.iterdir())), 2)

    def test_switch_failures(self) -> None:
        """The installed panel survives a changed build, a locked name and a failed start."""
        changed = dict(self.package(), digest="0" * 64)
        with patch.object(api.subprocess, "Popen") as launch, self.assertRaises(Notice):
            api.switch(changed, self.target)
        launch.assert_not_called()
        with patch.object(api.os, "replace", side_effect=PermissionError), self.assertRaises(Notice):
            api.switch(self.package(), self.target)
        with patch.object(api.subprocess, "Popen", side_effect=OSError), self.assertRaises(Notice):
            api.switch(self.package(), self.target)
        self.assertEqual(self.target.read_bytes(), b"old")
        self.assertEqual([p.name for p in self.target.parent.iterdir()], [self.target.name])

    def test_view(self) -> None:
        """Announce newer code, and require approval for both the build and the switch."""
        app = QApplication.instance() or QApplication([])
        source = QWidget()
        source.folder = QLineEdit(str(self.project))
        with patch.object(api, "current", return_value=self.info), \
                patch.object(api.sys, "frozen", True, create=True), \
                patch.object(api.sys, "executable", str(self.target)):
            tab = api.PanelBuild(source)
        self.assertFalse(tab.outdated)
        self.assertIn("bbbbbbb + local changes", tab.running.text())
        (self.project / "server_panel.py").write_text("newer")
        tab.refresh()
        self.assertTrue(tab.outdated)
        requests, restarts = [], []
        tab.requested.connect(requests.append)
        tab.restarting.connect(lambda: restarts.append(1))
        with patch.object(api, "confirm", return_value=False), patch.object(api, "switch") as switch:
            tab.make.click()
            tab.display(self.package())
            switch.assert_not_called()
        self.assertEqual((requests, restarts), ([], []))
        self.assertTrue(tab.restart.isEnabled())
        with patch.object(api, "confirm", return_value=True):
            with patch.object(api, "switch", side_effect=Notice("kept")):
                tab.restart.click()
            self.assertEqual((restarts, tab.status.toPlainText()), ([], "kept"))
            with patch.object(api, "switch"):
                tab.restart.click()
            self.assertEqual(restarts, [1])
            tab.make.click()
        self.assertEqual(requests, [dict(kind="panel_build", project=str(self.project))])
        self.assertFalse(tab.restart.isEnabled())
        tab.display({"error": "Panel tests failed."})
        self.assertIsNone(tab.package)
        app.processEvents()

    def test_hand_over(self) -> None:
        """Exit at once when idle, or after the status poll that is still running."""
        from server_panel import Panel

        app = QApplication.instance() or QApplication([])
        with patch.object(Panel, "submit"), patch.object(QApplication, "quit") as quit_panel:
            panel = Panel()
            panel.job = Mock(action="status")
            panel.hand_over()
            quit_panel.assert_not_called()
            panel.finish()
            quit_panel.assert_called_once()
            panel.hand_over()
            self.assertEqual(quit_panel.call_count, 2)
            panel.deleteLater()
        app.processEvents()


if __name__ == "__main__":
    unittest.main()
