"""Exercise launcher behavior using only temporary files and mocked SSH."""
import io
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import Mock, patch
import zipfile

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import run_server
from tools.prepare import install


class LaunchTests(unittest.TestCase):
    def test_follow_logs(self) -> None:
        """Watching the log must never install or launch a server."""
        with patch.object(sys, "argv", ["run_server.py", "--follow-logs"]), \
             patch.object(run_server, "ssh", return_value=0) as ssh:
            self.assertEqual(run_server.main(), 0)
            ssh.assert_called_once_with("exec tail -n 40 -F -- .logs/server4.log", tty=True)

    def test_logs_window(self) -> None:
        """Windows opens an independent console for the read-only viewer."""
        with patch.object(sys, "argv", ["run_server.py", "--logs"]), \
             patch.object(sys, "platform", "win32"), \
             patch.object(run_server.subprocess, "CREATE_NEW_CONSOLE", 16, create=True), \
             patch.object(run_server.subprocess, "Popen") as spawn:
            self.assertEqual(run_server.main(), 0)
            spawn.assert_called_once_with([sys.executable, str(run_server.ROOT / "run_server.py"),
                                           "--follow-logs"], creationflags=16)

    def test_bundle(self) -> None:
        """Verify local state and credentials files are excluded from transfers."""
        with zipfile.ZipFile(io.BytesIO(run_server.bundle(run_server.ROOT))) as archive:
            self.assertIn("server4/server_manager.py", archive.namelist())
            self.assertIn("tests/test_integration.py", archive.namelist())
            self.assertIn("tools/server4_schema.sql", archive.namelist())
            self.assertNotIn("server4/users.json", archive.namelist())
            self.assertFalse(any(".env" in name or ".venv" in name for name in archive.namelist()))

    def test_no_launch_after_failure(self) -> None:
        """A failing test or upload must stop the launch."""
        with patch.object(sys, "argv", ["run_server.py"]), patch.object(run_server, "ssh", return_value=1) as ssh:
            self.assertEqual(run_server.main(), 1)
            ssh.assert_called_once()

    def test_start_after_sync(self) -> None:
        """Start in a terminal only after the preparation command succeeds."""
        with patch.object(sys, "argv", ["run_server.py"]), patch.object(run_server, "ssh", return_value=0) as ssh:
            self.assertEqual(run_server.main(), 0)
            self.assertEqual(ssh.call_count, 2)
            self.assertTrue(ssh.call_args.kwargs["tty"])
            self.assertIn("server4/server_manager.py", ssh.call_args.args[0])
            self.assertIn("systemctl start server4.service", ssh.call_args.args[0])

    def test_deploy_rollback(self) -> None:
        """A missing migration never stops the service. A failed startup restores the code."""
        from tools import prepare
        with tempfile.TemporaryDirectory() as folder, patch.dict(sys.modules, {"fcntl": Mock(LOCK_EX=2, LOCK_NB=4)}), \
             patch.object(prepare, "service") as service, patch.object(prepare, "schema_ready") as schema, \
             patch.object(prepare, "healthy", side_effect=[False, True]), \
             patch.object(prepare.subprocess, "run", return_value=Mock(returncode=0)):
            root = Path(folder)
            stage = root / "tmp"
            for directory in (stage / "server4", root / "server4"):
                directory.mkdir(parents=True)
                (directory / "config.json").write_text(json.dumps(dict(HOST="127.0.0.1", PORT=0, user_count=1)))
            (root / "server4/old.py").touch()
            schema.return_value = False
            self.assertEqual(prepare.deploy(stage), 42)
            service.assert_not_called()
            schema.return_value = True
            self.assertEqual(prepare.deploy(stage), 43)
            self.assertTrue((root / "server4/old.py").is_file())
            service.assert_called_with("start")

    def test_install(self) -> None:
        """Replace code, drop obsolete modules and retain server-managed state."""
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            target, stage = root / "server4", root / "stage"
            for path, count in [(target, 42), (stage / "server4", 1)]:
                path.mkdir(parents=True)
                config = dict(HOST="127.0.0.1", PORT=0, user_count=count, other=count)
                (path / "config.json").write_text(json.dumps(config))
            (target / "users.json").write_text('{"fixture": true}')
            (target / "old.py").touch()
            (stage / "server4/new.py").touch()
            install(stage, target)
            self.assertTrue((target / "new.py").exists())
            self.assertFalse((target / "old.py").exists())
            self.assertTrue((root / "server4.previous/old.py").exists())
            self.assertEqual(json.loads((target / "users.json").read_text()), {"fixture": True})
            saved = json.loads((target / "config.json").read_text())
            self.assertEqual((saved["user_count"], saved["other"]), (42, 1))
