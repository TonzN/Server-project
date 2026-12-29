"""Offline tests for SSH boundaries and metadata-only diagnostics."""
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from tools import panel_probe as probe, panel_ssh


class PanelTests(unittest.TestCase):
    def test_panel_auth(self) -> None:
        """Do not fall back to passwords or accept unknown host keys."""
        with patch.object(panel_ssh.subprocess, "run", side_effect=subprocess.CalledProcessError(255, "ssh")) as run:
            with self.assertRaises(subprocess.CalledProcessError):
                panel_ssh.request()
        args = run.call_args.args[0]
        for value in ("IdentitiesOnly=yes", "BatchMode=yes", "StrictHostKeyChecking=yes",
                      "PreferredAuthentications=publickey"):
            self.assertIn(value, args)

    def test_panel_package(self) -> None:
        """Only allow deploying the immutable test artifact and preserve failure codes."""
        with patch.object(panel_ssh.subprocess, "run", return_value=subprocess.CompletedProcess(
                [], 0, stdout=b"[OK]  fixture")) as run:
            data, _ = panel_ssh.release("test", str(Path(__file__).resolve().parents[1]), None)
            self.assertTrue(data)
            with self.assertRaises(ValueError):
                panel_ssh.release("deploy", ".", None)
            run.return_value = subprocess.CompletedProcess([], 42, stdout=b"")
            saved, report = panel_ssh.release("deploy", "other", data)
            self.assertIs(run.call_args.kwargs["input"], data)
            self.assertIsNone(saved)
            self.assertIn("migration", report)

    def test_panel_control(self) -> None:
        """Reject unknown commands and distinguish a different listener on port 8765."""
        for function in (panel_ssh.request, probe.snapshot):
            with self.assertRaises(ValueError):
                function("restart other")
        fields = "MainPID=12\nLoadState=loaded\nActiveState=active\nUnitFileState=enabled\nActiveEnterTimestamp=now"
        with patch.object(probe, "run", side_effect=["", fields, "127.0.0.1:8765 pid=123,"]) as run, \
             patch.object(probe, "databases", return_value=[]), patch.object(probe, "events", return_value=[]):
            data = probe.snapshot("stop")
            self.assertTrue(data["occupied"])
            self.assertFalse(data["ready"])
            self.assertEqual(run.call_args_list[0].args, ("sudo", "-n", "systemctl", "stop", "server4.service"))

    def test_panel_log(self) -> None:
        """Forward known event fields only."""
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "fixture.log"
            path.write_text("other output\n2026-12-01 00:01:02,345 INFO __main__ event=login_denied private\n")
            self.assertEqual(probe.events(path), ["2026-12-01 00:01:02   INFO   login_denied"])

    def test_panel_catalog(self) -> None:
        """Preserve partial results and reject malformed database names."""
        with self.assertRaises(ValueError):
            probe.query("host=other", probe.TABLES)
        rows = [dict(name="one", app=3), dict(name="two", app=0)]
        with patch.object(probe, "query", side_effect=[rows, ["public.users"], subprocess.TimeoutExpired("psql", 1)]):
            first, second = probe.databases()
        self.assertEqual(first["tables"], ["public.users"])
        self.assertIsNone(second["tables"])
        self.assertEqual(first["app"], 3)
