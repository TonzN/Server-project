"""Offline benchmark checks. No network access or operator history required."""
import asyncio
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import Mock, patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from PyQt6.QtWidgets import QApplication, QLineEdit
from tools import panel_load as load
from tests import load_chat


class LoadTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        """Use a single Qt application for all widget checks."""
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self) -> None:
        """Keep history isolated from actual measurements."""
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        directory = patch.object(load.QStandardPaths, "writableLocation", return_value=tmp.name)
        directory.start()
        self.addCleanup(directory.stop)
        self.tab = load.LoadTesting(QLineEdit())
        self.tab.directory.mkdir(parents=True)
        self.tab.process = Mock()
        self.tab.buffer = b""
        self.tab.run = dict(date="fixture", duration=1, rate=2, users=4, ready=0, online=0,
                            digest="fixture", status="Joining", samples=[], host=[])
        self.sample = dict(phase="chat", elapsed=1, users=4, sent=2, delivered=6, ready=100,
                           cpu=20, ram=30, delivery_p95_ms=2, ack_p95_ms=3, slowest_ms=4)

    def test_history(self) -> None:
        """Partial SSH packets are reassembled before rendering or exporting."""
        data = json.dumps(self.sample).encode()
        self.tab.process.readAllStandardOutput.side_effect = [
            data[:7], data[7:] + b'\n{"stored":2}\n']
        self.tab.receive()
        self.assertEqual(self.tab.run["samples"], [])
        self.tab.done(0)
        reopened = load.LoadTesting(QLineEdit())
        self.assertEqual(reopened.run["status"], "Passed")
        self.assertEqual(reopened.plots[0].points, [2])
        target = self.root / "report.md"
        with patch.object(load.QFileDialog, "getSaveFileName", return_value=(str(target), "")):
            reopened.save()
        self.assertIn("Recipient deliveries: 6", target.read_text(encoding="utf-8"))

    def test_partial(self) -> None:
        """A successful SSH exit without the final row count cannot pass."""
        self.tab.process.readAllStandardOutput.return_value = json.dumps(self.sample).encode() + b'\n'
        self.tab.done(0)
        self.assertEqual(self.tab.run["status"], "Failed")

    def test_queue_stream(self) -> None:
        """Show current waits, persist peaks and mark synthetic sign-ins in reports."""
        self.assertFalse(self.tab.fast.isChecked())
        self.tab.run.update(queues=[], traffic_only=True, parallel=4)
        q = dict(active=2, slots=2, waiting=2, peak=2, oldest_ms=8, wait_ms=3, max_ms=6,
                 work_ms=7, queued=5, completed=7, rejected=0)
        packet = dict(phase="queues", queues=dict(login=q))
        self.tab.process.readAllStandardOutput.return_value = json.dumps(packet).encode() + b'\n'
        self.tab.receive()
        self.assertEqual([v.text() for v in self.tab.cells["login"]][:3], ["2/2", "2", "8 ms"])
        self.assertEqual(self.tab.cells["message"][0].text(), "—")
        report = load.report(self.tab.run)
        self.assertIn("Argon2 excluded", report)
        self.assertIn("| login | 2 | 5 | 3 | 6 |", report)

    def test_probe(self) -> None:
        """Even waits shorter than a panel sample must appear in the totals."""
        from tests.test_work_queue import WorkQueue, QueueBusy

        async def exercise() -> None:
            probe = load_chat.QueueProbe(WorkQueue(1, 1, 1))

            async def queued() -> None:
                async with probe.slot() as waited:
                    self.assertTrue(waited)

            async with probe.slot():
                task = asyncio.create_task(queued())
                await asyncio.sleep(0)
                clock.return_value = 10.012
                self.assertEqual(probe.snapshot()["waiting"], 1)
                with self.assertRaises(QueueBusy):
                    await queued()
            await task
            final = probe.snapshot()
            self.assertEqual((final["waiting"], final["peak"], final["queued"]), (0, 1, 1))
            self.assertEqual((final["completed"], final["rejected"]), (2, 1))
            self.assertEqual(final["wait_ms"], 12)

        with patch.object(load_chat, "monotonic", return_value=10) as clock:
            asyncio.run(exercise())

    def test_missing_delivery(self) -> None:
        """A row count alone cannot compensate for a missing push."""
        self.sample["delivered"] -= 1
        self.tab.process.readAllStandardOutput.return_value = json.dumps(self.sample).encode() + b'\n{"stored":2}\n'
        self.tab.done(0)
        self.assertEqual(self.tab.run["status"], "Failed")

    def test_stop(self) -> None:
        """SSH EOF requests cleanup and partial samples remain labelled."""
        self.tab.stop()
        self.tab.process.closeWriteChannel.assert_called_once()
        self.tab.process.readAllStandardOutput.return_value = b''
        self.tab.done(1)
        self.assertEqual(self.tab.run["status"], "Stopped")

    def test_settings(self) -> None:
        """Keep the per-user sending rate within the session limit."""
        users, seconds, rate, parallel = self.tab.inputs
        self.assertEqual((parallel.value(), parallel.maximum()), (2, 8))
        self.assertEqual((users.maximum(), seconds.maximum()), (5000, 1800))
        users.setValue(5000)
        self.assertEqual(users.value(), 5000)
        users.setValue(2)
        self.assertEqual(rate.maximum(), 2)
        self.assertEqual(parallel.maximum(), 2)
        self.assertEqual(load_chat.p95([.1]*19 + [1]), 100)

    def test_socket_budget(self) -> None:
        """Only raise the soft limit when necessary and never raise the hard limit."""
        resource = Mock(RLIM_INFINITY=-1, RLIMIT_NOFILE=7)
        with patch.dict("sys.modules", resource=resource), patch.object(load_chat.sys, "__stdout__", Mock()):
            resource.getrlimit.return_value = (1024, 524288)
            load_chat.prepare_sockets(100)
            resource.setrlimit.assert_not_called()
            load_chat.prepare_sockets(5000)
            resource.setrlimit.assert_called_once_with(7, (5256, 524288))
            resource.getrlimit.return_value = (1024, 4096)
            with self.assertRaises(ValueError):
                load_chat.prepare_sockets(5000)
            self.assertEqual(resource.setrlimit.call_count, 1)

    def test_long_ramp_renewal(self) -> None:
        """Rotate once before expiry and continue heartbeat on the same session."""
        from unittest.mock import AsyncMock
        user = load_chat.User(0)
        user.token = "initial"
        user.renew_at = 0
        user.exchange = AsyncMock(side_effect=[dict(token="fresh", expires_in=3600), "pong", "pong"])
        asyncio.run(user.ping())
        asyncio.run(user.ping())
        self.assertEqual(user.token, "fresh")
        self.assertEqual([c.args[0] for c in user.exchange.await_args_list], ["renew_token", "ping", "ping"])

    def test_scheduled_windows(self) -> None:
        """The second send must start even when the first reply is still pending."""
        async def exercise() -> None:
            next_send = asyncio.Event()

            class Client(load_chat.User):
                async def ping(self) -> None:
                    pass

                async def exchange(self, action: str, data: dict) -> dict:
                    for user in users:
                        if user is not self:
                            user.received[("[global]" + self.name, data["body"])] = load_chat.monotonic()
                    if self.index == 0:
                        await asyncio.wait_for(next_send.wait(), 1.7)
                    else:
                        next_send.set()
                    return {"id": 1}

            users = [Client(0), Client(1)]
            with patch.object(load_chat, "resources", return_value=(1, 0, 100, 50)), patch("builtins.print") as log:
                await load_chat.timed_chat(users, 2, 1, [0.1])
            rows = [json.loads(call.args[0]) for call in log.call_args_list]
            self.assertEqual([row["delivered"] for row in rows], [1, 1])
            self.assertTrue(all("send_lag_ms" in row for row in rows))

        asyncio.run(exercise())

    def test_heartbeat_groups(self) -> None:
        """A slow group cannot hold up the next tick or skip individual users."""
        async def exercise() -> None:
            next_group = asyncio.Event()
            seen = []

            class Client(load_chat.User):
                async def ping(self) -> None:
                    seen.append(self.index)
                    if self.index == 0:
                        await asyncio.wait_for(next_group.wait(), 1)
                    if self.index == 1:
                        next_group.set()

            users = [Client(i) for i in range(103)]
            for second in range(5):
                await load_chat.heartbeats(users, second, load_chat.monotonic() - second - 1)
            self.assertEqual(sorted(seen), list(range(len(users))))

        asyncio.run(exercise())

    def test_overload_still_fails(self) -> None:
        """Do not hide a real delay in starting sends."""
        with self.assertRaisesRegex(RuntimeError, "schedule overload"):
            asyncio.run(load_chat.chat([load_chat.User(0)], "0", 1, 1,
                                       scheduled=load_chat.monotonic() - 3))

    def test_guard(self) -> None:
        """Abort before continuing under memory pressure."""
        with patch.object(load_chat, "resources", return_value=(100, 50, 2048000, 500)), \
                patch("select.select", return_value=([], [], [])), \
                patch("shutil.disk_usage", return_value=Mock(free=10**10)), \
                patch.object(load_chat.sys, "__stdout__", Mock()):
            with self.assertRaisesRegex(RuntimeError, "Resource guard"):
                asyncio.run(load_chat.monitor(Mock(returncode=None), asyncio.Event()))

    def test_login_progress(self) -> None:
        """Saturated CPU with continued joins can outlast the ten-sample guard."""
        self.run_cpu_guard(joining=True)

    def test_sustained_cpu(self) -> None:
        """Without new logins, a saturated chat or stalled ramp still stops."""
        with self.assertRaisesRegex(RuntimeError, "Resource guard"):
            self.run_cpu_guard(joining=False)

    def run_cpu_guard(self, joining: bool) -> None:
        """Feed a virtual 99% CPU load for 25 seconds with optional login events."""
        progress = asyncio.Event()
        proc = Mock(returncode=None)
        counters = iter((i * 100, i, 4000000, 3000000) for i in range(27))
        seconds = 0

        async def tick(_: float) -> None:
            nonlocal seconds
            seconds += 1
            if joining and seconds % 4 == 0:
                progress.set()
            if seconds == 25:
                proc.returncode = 0

        with patch.object(load_chat, "resources", side_effect=counters), \
                patch("select.select", return_value=([], [], [])), \
                patch("shutil.disk_usage", return_value=Mock(free=10**10)), \
                patch.object(load_chat.sys, "__stdout__", Mock()), \
                patch.object(asyncio, "sleep", tick):
            asyncio.run(load_chat.monitor(proc, progress))
