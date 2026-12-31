"""Run an opt-in timed chat benchmark through the operator's existing SSH connection."""
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path

from PyQt6.QtCore import QProcess, QStandardPaths, QTimer, pyqtSignal
from PyQt6.QtGui import QColor, QPainter, QPen
from PyQt6.QtWidgets import (QCheckBox, QComboBox, QFileDialog, QGridLayout, QHBoxLayout, QLabel,
                             QMessageBox, QPushButton, QSpinBox, QVBoxLayout, QWidget)

from run_server import PYTHON, bundle
from tools.panel_admin import confirm
from tools.panel_ssh import ssh_args

# Keep stdin open after the length-prefixed package. EOF cancels the job.
REMOTE = """
import fcntl, io, json, os, sys, tempfile, zipfile
lock = os.open(".", os.O_RDONLY)
try:
    fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
except BlockingIOError:
    print(json.dumps(dict(phase="Already running")))
    sys.exit(1)
size, users, duration, rate, parallel, fast = map(int, sys.stdin.buffer.readline().split())
with tempfile.TemporaryDirectory() as tmp:
    zipfile.ZipFile(io.BytesIO(sys.stdin.buffer.read(size))).extractall(tmp)
    os.chdir(tmp)
    sys.path.insert(0, tmp)
    os.environ["SERVER4_INTEGRATION"] = "1"
    from tests.load_chat import isolated
    isolated(target=users, duration=duration, rate=rate, parallel=parallel, traffic_only=fast == 1)
"""


def command() -> list[str]:
    """Use the fixed operator host with a bounded SSH liveness check."""
    import shlex
    args = ssh_args("exec nice -n 15 " + PYTHON + " -c " + shlex.quote(REMOTE))
    return [args[0], "-o", "ServerAliveInterval=10", "-o", "ServerAliveCountMax=3", *args[1:]]


def report(run: dict) -> str:
    """Format the measured windows and distinguish partial from validated results."""
    rows = run["samples"]
    host = run.get("host") or rows
    lines = ["# Server 4 · Chat benchmark", "", f"**{run['status']}** · {run['date']} UTC",
             "", "Traffic only · synthetic credentials, Argon2 excluded. Do not compare login times."
             if run.get("traffic_only") else "Full login · Argon2 included.",
             "", f"Source package SHA-256 `{run['digest']}`", "",
             f"Target: {run['users']} users · {run['duration']} s · {run['rate']} messages/s",
             f"\nReady: {run['online']} users · login p95 {run['ready']} ms",
             f"\nVerified windows: {len(rows)} · stored rows checked: {run.get('stored', 'pending')}",
             f"\nRecipient deliveries: {sum(r['delivered'] for r in rows):,}", "",
             f"Login batch size {run.get('parallel', 2)}, followed by rotating senders in one global room. "
             "The timer starts after login. Both generator and disposable server run on the "
             "same Ubuntu host. CPU and memory include other workloads. PostgreSQL fsync, "
             "public TLS, file verification and voice are excluded. Only a passed run "
             "has completed all final checks.", ""]
    if run.get("failure"):
        lines.append(f"Failure stage: {run['failure']}\n")
    if run.get("ramp_seconds"):
        lines.append(f"Ramp: {run['ramp_seconds']} s · {run['online']/run['ramp_seconds']:.2f} users/s\n")
    if run.get("queues"):
        lines += ["## Server queues", "", "Wait times cover admitted requests that queued. "
                  "Work is elapsed handler time per request. Login includes two requests per user.", "",
                  "| Queue | Peak waiting | Queued | Mean wait ms | Max wait ms | Mean work ms | Finished | Rejected |",
                  "| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |"]
        for name, q in run["queues"][-1].items():
            lines.append(f"| {name} | " + "{peak} | {queued} | {wait_ms} | {max_ms} | "
                         "{work_ms} | {completed} | {rejected} |".format(**q))
        lines.append("")
    if host:
        lines.append(f"Peak host CPU: {max(r['cpu'] for r in host)}% · "
                     f"RAM: {max(r['ram'] for r in host)}% (includes ramp-up)\n")
    if rows:
        if "heartbeat_ms" in rows[0]:
            lines += ["Slowest window completion measured from its scheduled start (includes pacing):",
                      f"- All ping groups: {max(r['heartbeat_ms'] for r in rows)} ms",
                      f"- All sender replies: {max(r['seconds'] for r in rows) * 1000:.0f} ms",
                      f"- All delivery checks: {max(r['verified_ms'] for r in rows)} ms", ""]
        if "send_lag_ms" in rows[0]:
            lines.append(f"Largest send schedule delay: {max(r['send_lag_ms'] for r in rows)} ms "
                         "(planned send to start of client request, excluding acknowledgement)\n")
        lines += [f"Worst one-second delivery p95: {max(r['delivery_p95_ms'] for r in rows)} ms",
                  f"\nSlowest delivery: {max(r['slowest_ms'] for r in rows)} ms",
                  "", "| Second | Sent | Delivered | Ack p95 ms | Delivery p95 ms | CPU % | RAM % |",
                  "| ---: | ---: | ---: | ---: | ---: | ---: | ---: |"]
        for row in rows:
            lines.append("| {elapsed} | {sent} | {delivered} | {ack_p95_ms} | "
                         "{delivery_p95_ms} | {cpu} | {ram} |".format(**row))
    return "\n".join(lines) + "\n"


class Plot(QWidget):
    def __init__(self, title: str, field: str, unit: str, color: str) -> None:
        """Draw a labelled time series with a zero baseline."""
        super().__init__()
        self.title, self.field, self.unit, self.color = title, field, unit, color
        self.points = []
        self.setMinimumHeight(78)

    def paintEvent(self, event: object) -> None:
        """Show samples in chronological order, keeping peaks visible."""
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.fillRect(self.rect(), QColor("#191f2e"))
        peak = 100 if self.unit == "%" else max([1] + self.points)
        p.setPen(QColor("#b5c1d8"))
        p.drawText(12, 20, self.title)
        if not self.points:
            return
        p.setPen(QColor(self.color))
        p.drawText(12, 41, f"{self.points[-1]:g}{self.unit}    ·    peak {max(self.points):g}{self.unit}")
        w, h = self.width() - 24, self.height() - 56
        p.setPen(QPen(QColor("#343d55"), 1))
        p.drawLine(12, h+48, w+12, h+48)
        p.setPen(QPen(QColor(self.color), 2))
        last = None
        for i, value in enumerate(self.points):
            x = 12 + round(w * i / max(1, len(self.points)-1))
            y = 48 + round(h * (1 - value / peak))
            if last:
                p.drawLine(*last, x, y)
            else:
                p.drawPoint(x, y)
            last = x, y


class LoadTesting(QWidget):
    active = pyqtSignal(bool)

    def __init__(self, folder: QWidget) -> None:
        """Keep local history separate from the trusted deployment folder."""
        super().__init__()
        self.folder = folder
        self.directory = Path(QStandardPaths.writableLocation(
            QStandardPaths.StandardLocation.GenericDataLocation)) / "SuperApp" / "Benchmarks"
        self.process = None
        self.run = None
        layout = QVBoxLayout(self)
        controls = QHBoxLayout()
        layout.addLayout(controls)
        self.inputs = []
        for name, low, high, value in (("Users", 2, 5000, 100), ("Seconds", 5, 1800, 60),
                                       ("Messages/s", 1, 20, 3), ("Login batch", 1, 8, 2)):
            controls.addWidget(QLabel(name))
            spin = QSpinBox()
            spin.setRange(low, high)
            spin.setValue(value)
            spin.setMinimumWidth(54)
            controls.addWidget(spin)
            self.inputs.append(spin)
        self.inputs[0].valueChanged.connect(lambda n: self.inputs[2].setMaximum(min(n, 20)))
        self.inputs[0].valueChanged.connect(lambda n: self.inputs[3].setMaximum(min(n, 8)))
        self.inputs[3].setToolTip("Simultaneous sign-ins per batch. Try 4 or 8 to exercise the two login slots.")
        self.fast = QCheckBox("Traffic only")
        self.fast.setToolTip("Skip Argon2 only in the disposable test. Sessions and message permissions still apply.")
        controls.addWidget(self.fast)
        controls.addStretch()
        self.start = QPushButton("Run test", objectName="start")
        self.cancel = QPushButton("Stop test", objectName="stop")
        self.cancel.setEnabled(False)
        controls.addWidget(self.start)
        controls.addWidget(self.cancel)
        self.start.clicked.connect(self.begin)
        self.cancel.clicked.connect(self.stop)
        self.note = QLabel("Uses the Deployment folder and a temporary database on the shared VPS.")
        self.note.setWordWrap(True)
        layout.addWidget(self.note)
        table = QGridLayout()
        table.setVerticalSpacing(1)
        layout.addLayout(table)
        self.cells = {}
        for col, title in enumerate(("Queue", "Active", "Waiting", "Oldest", "Peak queue",
                                     "Avg wait", "Max wait", "Avg work", "Rejected")):
            heading = QLabel(title, objectName="sub")
            table.addWidget(heading, 0, col)
        for i, name in enumerate(("login", "message", "dispatch"), 1):
            table.addWidget(QLabel(name.capitalize()), i, 0)
            self.cells[name] = []
            for col in range(1, 9):
                cell = QLabel("—")
                cell.setToolTip("Current active, waiting and oldest wait are snapshots. Peaks and averages "
                                "cover the whole run. Wait excludes immediate admissions. Work excludes waiting.")
                table.addWidget(cell, i, col)
                self.cells[name].append(cell)
        grid = QGridLayout()
        layout.addLayout(grid, 1)
        self.plots = []
        for i, spec in enumerate([("Delivery p95", "delivery_p95_ms", " ms", "#66dfbf"),
                                  ("Send acknowledgement p95", "ack_p95_ms", " ms", "#aaa1ff"),
                                  ("VPS CPU", "cpu", "%", "#ffbb7a"),
                                  ("VPS memory", "ram", "%", "#72baff")]):
            plot = Plot(*spec)
            self.plots.append(plot)
            grid.addWidget(plot, i // 2, i % 2)
        bottom = QHBoxLayout()
        layout.addLayout(bottom)
        bottom.addWidget(QLabel("History · UTC"))
        self.history = QComboBox()
        bottom.addWidget(self.history, 1)
        self.export = QPushButton("Export report")
        self.export.setEnabled(False)
        bottom.addWidget(self.export)
        self.export.clicked.connect(self.save)
        self.history.currentIndexChanged.connect(self.restore)
        for path in sorted(self.directory.glob("*.json"), reverse=True):
            self.history.addItem(path.stem, str(path))

    def restore(self, index: int) -> None:
        """Replay a completed or interrupted local benchmark."""
        if self.process or index < 0:
            return
        try:
            self.run = json.loads(Path(self.history.itemData(index)).read_text(encoding="utf-8"))
            self.render()
            self.export.setEnabled(True)
        except (OSError, ValueError, KeyError, TypeError, AttributeError):
            self.note.setText("Could not read this history entry.")
            self.export.setEnabled(False)

    def render(self) -> None:
        """Update counters and all four graphs from one run."""
        run = self.run
        rows = run["samples"]
        delivered = sum(r["delivered"] for r in rows)
        status = run["status"] + (" · " + run["failure"] if run.get("failure") else "")
        status += " · Traffic only" if run.get("traffic_only") else " · Full login"
        if run.get("ramp_seconds"):
            status += f"   ·   batch {run['parallel']}   ·   {run['online']/run['ramp_seconds']:.1f} users/s"
        self.note.setText(f"{status}   ·   {run['online']}/{run['users']} ready   ·   "
                          f"Login p95 {run['ready']} ms   ·   {len(rows)}/{run['duration']} s   ·   "
                          f"{run['rate']} msg/s   ·   {delivered:,} deliveries")
        self.render_queues()
        for plot in self.plots:
            source = run.get("host", rows) if plot.unit == "%" else rows
            plot.points = [row[plot.field] for row in source]
            plot.update()

    def render_queues(self) -> None:
        """Update the fast queue stream independently of per-second graphs."""
        snapshot = self.run["queues"][-1] if self.run.get("queues") else {}
        for name, cells in self.cells.items():
            q = snapshot.get(name)
            values = ["—"] * len(cells)
            if q:
                values = [f"{q['active']}/{q['slots']}", str(q["waiting"]), f"{q['oldest_ms']:g} ms",
                          str(q["peak"]), f"{q['wait_ms']:g} ms", f"{q['max_ms']:g} ms",
                          f"{q['work_ms']:g} ms", str(q["rejected"])]
            for cell, value in zip(cells, values):
                cell.setText(value)

    def begin(self) -> None:
        """Confirm shared resource usage before sending any local code."""
        folder = Path(self.folder.text())
        users, duration, rate, parallel = [box.value() for box in self.inputs]
        fast = self.fast.isChecked()
        mode = "Traffic only (no Argon2)" if fast else "Full login (Argon2)"
        warning = ("Large test on a shared VPS. Start at a lower rate and watch CPU and memory.\n"
                   if users > 1000 else "")
        if self.process or not self.folder.text() or not (folder / "tests/load_chat.py").is_file():
            self.note.setText("Choose the updated trusted project in Deployment first.")
            return
        if not confirm(self, "Run isolated benchmark?",
                       f"Upload and run trusted code from {folder} on Ubuntu?\n\n"
                       f"{mode}\n{users} users · login batch {parallel} · {duration} seconds after login · {rate} messages/s\n"
                       f"{duration * rate * (users-1):,} recipient deliveries.\n\n{warning}"
                       "The test shares CPU, disk and memory with the live service. "
                       "It may slow down other users. Only the disposable listener changes capacity."):
            return
        try:
            self.directory.mkdir(parents=True, exist_ok=True)
            package = bundle(folder)
        except OSError:
            self.note.setText("Cannot package this project or create the history folder.")
            return
        self.run = dict(status="Connecting", users=users, duration=duration, rate=rate,
                        parallel=parallel, queues=[], traffic_only=fast,
                        online=0, ready=0, samples=[], host=[], digest=hashlib.sha256(package).hexdigest(),
                        date=datetime.now(timezone.utc).strftime("%Y-%m-%d %H-%M-%S"))
        self.buffer = b""
        self.render()
        for widget in [*self.inputs, self.fast, self.history, self.start, self.export]:
            widget.setEnabled(False)
        self.cancel.setEnabled(True)
        proc = self.process = QProcess(self)
        self.active.emit(True)
        proc.readyReadStandardOutput.connect(self.receive)
        proc.readyReadStandardError.connect(proc.readAllStandardError)
        proc.finished.connect(self.done)
        proc.errorOccurred.connect(self.error)
        args = command()
        proc.start(args[0], args[1:])
        if self.process:
            proc.write(f"{len(package)} {users} {duration} {rate} {parallel} {int(fast)}\n".encode() + package)

    def error(self, kind: QProcess.ProcessError) -> None:
        """Handle missing OpenSSH, which does not emit finished."""
        if kind == QProcess.ProcessError.FailedToStart:
            self.done(1)

    def receive(self) -> None:
        """Consume newline-delimited aggregates only."""
        self.buffer += bytes(self.process.readAllStandardOutput())
        while b"\n" in self.buffer:
            line, self.buffer = self.buffer.split(b"\n", 1)
            try:
                row = json.loads(line)
                phase = row.get("phase")
                if phase in ("login", "chat"):
                    if self.run["status"] != "Stopping":
                        self.run["status"] = "Joining" if phase == "login" else "Measuring"
                    self.run.update(online=row["users"], ready=row["ready"])
                    if "ramp_seconds" in row:
                        self.run["ramp_seconds"] = row["ramp_seconds"]
                    if phase == "chat":
                        self.run["samples"].append(row)
                elif phase == "queues":
                    self.run["queues"].append(row["queues"])
                    self.render_queues()
                    continue
                elif phase == "host":
                    self.run["host"].append(row)
                elif phase == "failure":
                    self.run["failure"] = row["stage"]
                elif phase in ("Resource guard", "Stopped", "Already running"):
                    self.run["status"] = phase
                elif "stored" in row:
                    self.run["stored"] = row["stored"]
                self.render()
            except (ValueError, KeyError, TypeError, AttributeError):
                self.stop()
                return

    def stop(self) -> None:
        """Ask the remote fixture to clean up, with a fallback for broken SSH."""
        if self.process:
            self.run["status"] = "Stopping"
            self.cancel.setEnabled(False)
            self.process.closeWriteChannel()
            proc = self.process
            QTimer.singleShot(15000, lambda: proc.kill() if self.process is proc else None)
            self.render()

    def done(self, code: int) -> None:
        """Persist partial results too, without presenting them as successful."""
        self.receive()
        self.process.deleteLater()
        self.process = None
        run = self.run
        if run["status"] == "Stopping":
            run["status"] = "Stopped"
        elif run["status"] not in ("Resource guard", "Stopped", "Already running"):
            passed = (code == 0 and not run.get("failure") and len(run["samples"]) == run["duration"]
                      and run.get("stored") == run["duration"] * run["rate"]
                      and all(row["elapsed"] == i and row["users"] == run["users"]
                              and row["sent"] == run["rate"]
                              and row["delivered"] == (run["users"] - 1) * run["rate"]
                              for i, row in enumerate(run["samples"], 1)))
            run["status"] = "Passed" if passed else "Failed"
        self.cancel.setEnabled(False)
        for widget in [*self.inputs, self.fast, self.history, self.start, self.export]:
            widget.setEnabled(True)
        self.render()
        mode = "Traffic only" if run.get("traffic_only") else "Full login"
        path = self.directory / f"{run['date']} - {run['users']} users - {mode} - {run['status']}.json"
        try:
            path.write_text(json.dumps(run), encoding="utf-8")
            self.history.insertItem(0, path.stem, str(path))
            self.history.setCurrentIndex(0)
        except OSError:
            self.note.setText("History save failed. Export the report now.")
        self.active.emit(False)

    def save(self) -> None:
        """Export the selected measurement as portable Markdown."""
        path, _ = QFileDialog.getSaveFileName(self, "Export benchmark", "benchmark.md", "Markdown (*.md)")
        if path:
            try:
                Path(path).write_text(report(self.run), encoding="utf-8")
            except OSError:
                QMessageBox.warning(self, "Export failed", "Choose a writable location.")
