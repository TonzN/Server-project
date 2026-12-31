"""Windows operations panel for the installed Server 4 service."""
from datetime import datetime
from pathlib import Path
import subprocess
import sys

from PyQt6.QtCore import Qt, QThread, QTimer
from PyQt6.QtGui import QIcon
from PyQt6.QtWidgets import (QApplication, QFrame, QHBoxLayout, QLabel, QMessageBox,
                             QPushButton, QTreeWidget,
                             QTreeWidgetItem, QVBoxLayout, QWidget)

from run_server import ROOT
from tools.panel_ssh import release, request
from tools.panel_admin import Deployment, Users
from tools.panel_views import Views
from tools.panel_managers import BACKUP_TASKS, Backups, Releases, perform
from tools.panel_migrations import Migrations
from tools.panel_load import LoadTesting
from tools.panel_release import Notice
from tools.panel_git_view import GitView
from tools.panel_build import CHECK, PanelBuild, build as build_panel, self_check
from tools.panel_ios import IOS_TASKS, MobileApp, ios_task
from tools import panel_git

STYLE = """
QWidget {background:#10141e;color:#edf1fb;font:10pt 'Segoe UI'}
QLabel#title {font:700 19pt 'Segoe UI'}
QLabel#heading {font:600 12pt 'Segoe UI'}
QLabel#sub {color:#a9b5c9}
QFrame#summary,QTreeWidget,QPlainTextEdit {background:#191f2e;border:1px solid #2c3448;border-radius:9px;padding:9px}
QFrame#summary QLabel {background:transparent}
QTreeWidget::item {height:26px}
QTreeWidget::item:selected {background:#32416a}
QHeaderView::section {background:#191f2e;color:#a9b5c9;padding:5px;border:0;text-align:left}
QPlainTextEdit {font:10pt Consolas}
QPushButton {background:#303952;border:0;border-radius:6px;padding:9px 18px;font-weight:600}
QPushButton#start {background:#534ccc}
QPushButton#stop {background:#943c50}
QPushButton:hover {border:1px solid #c4caff;padding:8px 17px}
QPushButton:disabled {background:#252c40;color:#7d899f}
QTabWidget::pane {border:0;padding-top:10px}
QTabBar::tab {padding:10px 9px;color:#a9b5c9;background:#10141e;border-bottom:2px solid #303952}
QTabBar::tab:selected {color:#ffffff;border-bottom:2px solid #948aff;background:#1d2435}
QLineEdit {background:#191f2e;border:1px solid #303952;border-radius:6px;padding:8px}
QSplitter::handle {background:#10141e}
"""


class Operation(QThread):
    def __init__(self, action: str, command: dict | None, folder: str, tested: bytes | None) -> None:
        """Run one serialized SSH operation off the UI thread."""
        super().__init__()
        self.action = action
        self.command = command
        self.folder = folder
        self.tested = tested
        self.output = ""
        self.result = {}
        self.report = None
        self.failure = "Could not read server status. Check SSH and your network."

    def run(self) -> None:
        """Keep diagnostic details on the host."""
        try:
            if self.action == "manage":
                self.report = request()
                try:
                    if self.command["kind"] == "git":
                        self.result = panel_git.perform(Path(self.folder), self.command["task"])
                    elif self.command["kind"] == "panel_build":
                        self.result = build_panel(Path(self.command["project"]))
                    elif self.command["kind"] in IOS_TASKS:
                        self.result = ios_task(self.command)
                    else:
                        self.result = perform(self.command)
                except Notice as error:
                    self.result = {"error": str(error)}
                except Exception:
                    self.result = {"error": "Operation not confirmed. Check connectivity, permissions and project setup."}
                if self.command["kind"] in ("build", "backup", "verify", "publish", "database", "prune", "panel_build"):
                    self.report = None
                    self.report = request()
            elif self.action in ("test", "deploy"):
                try:
                    self.tested, self.output = release(self.action, self.folder, self.tested)
                except (OSError, ValueError, subprocess.SubprocessError):
                    self.tested = None
                    self.output = "Could not confirm the result. Verify project files and service status."
                self.report = request()
            else:
                self.report = request(self.action, self.command)
        except subprocess.TimeoutExpired:
            self.failure = "SSH timed out. Refresh to verify the current state."
        except (OSError, ValueError, subprocess.SubprocessError):
            if self.action != "status":
                self.failure = "Could not confirm the operation. Refresh to check server status."


class Panel(QWidget):
    def __init__(self) -> None:
        """Build the service, database and event views."""
        super().__init__()
        self.job = None
        self.pending = None
        self.closing = False
        self.setWindowIcon(QIcon(str(ROOT / "client/superapp.svg")))
        self.setWindowTitle("Server 4  ·  Control panel")
        self.setMinimumSize(870, 640)
        self.resize(1220, 720)
        self.setStyleSheet(STYLE)
        page = QVBoxLayout(self)
        page.setContentsMargins(24, 20, 24, 18)
        page.setSpacing(14)
        top = QHBoxLayout()
        page.addLayout(top)
        title = QLabel("Server 4")
        title.setObjectName("title")
        top.addWidget(title)
        host = QLabel("   Ubuntu   /   one.com   /   Development")
        host.setObjectName("sub")
        top.addWidget(host)
        top.addStretch()
        self.refresh = QPushButton("Refresh")
        self.start = QPushButton("Start server")
        self.stop = QPushButton("Stop server")
        self.start.setObjectName("start")
        self.stop.setObjectName("stop")
        for item in (self.refresh, self.start, self.stop):
            top.addWidget(item)
        self.refresh.clicked.connect(lambda: self.submit())
        self.start.clicked.connect(lambda: self.submit("start"))
        self.stop.clicked.connect(self.confirm_stop)
        summary = QFrame()
        summary.setObjectName("summary")
        page.addWidget(summary)
        row = QHBoxLayout(summary)
        self.service, self.listener, self.database = QLabel(), QLabel(), QLabel()
        self.users = QLabel()
        for name, value in [("Service", self.service), ("WebSocket · 8765", self.listener),
                            ("PostgreSQL · Server 4", self.database), ("Online users", self.users)]:
            section = QVBoxLayout()
            caption = QLabel(name)
            caption.setObjectName("sub")
            section.addWidget(caption)
            section.addWidget(value)
            row.addLayout(section, 1)
        self.detail = QLabel()
        self.detail.setObjectName("sub")
        page.addWidget(self.detail)
        self.tree = QTreeWidget()
        self.tree.setHeaderLabels(["Database / table", "Sessions", "Server 4"])
        self.tree.setColumnWidth(0, 229)
        self.tree.setColumnWidth(1, 80)
        self.views = Views(self.tree)
        self.accounts = Users()
        self.deployment = Deployment()
        self.views.insertTab(1, self.accounts, "Users")
        self.git = GitView(self.deployment)
        self.views.addTab(self.git, "Git")
        self.git.requested.connect(lambda task: self.submit("manage", {"kind": "git", "task": task}))
        self.phone_app = MobileApp(self.deployment.folder)
        self.deployment.layout().addWidget(self.phone_app)
        self.phone_app.requested.connect(lambda task: self.submit("manage", task))
        self.views.addTab(self.deployment, "Deployment")
        self.load = LoadTesting(self.deployment.folder)
        self.views.addTab(self.load, "Load Testing")
        self.load.active.connect(self.benchmark_active)
        self.migrations = Migrations(self.deployment)
        self.views.addTab(self.migrations, "Migrations")
        self.migrations.ready.connect(self.resume_workflow)
        self.backups = Backups()
        self.releases = Releases(self.deployment)
        self.views.addTab(self.backups, "Backups")
        self.views.addTab(self.releases, "Releases")
        self.builder = PanelBuild(self.deployment)
        self.views.addTab(self.builder, "Panel")
        self.builder.requested.connect(lambda task: self.submit("manage", task))
        self.builder.restarting.connect(self.hand_over)
        self.mark_update()
        for page_widget in (self.backups, self.releases, self.migrations):
            page_widget.requested.connect(lambda task: self.submit("manage", task))
        self.accounts.requested.connect(lambda data: self.submit("status", data))
        self.deployment.requested.connect(self.submit)
        self.views.currentChanged.connect(self.tab_changed)
        page.addWidget(self.views, 1)
        self.note = QLabel()
        self.note.setTextFormat(Qt.TextFormat.PlainText)
        page.addWidget(self.note)
        self.timer = QTimer(self, interval=7000)
        self.timer.timeout.connect(self.submit)
        self.unknown()
        self.submit()

    def unknown(self) -> None:
        """Never display stale connection information as current."""
        for label in (self.service, self.listener, self.database, self.users):
            self.status(label, "Unknown", False)
        self.detail.setText("Waiting for service information")
        self.tree.clear()
        self.views.display({})
        self.start.setEnabled(False)
        self.stop.setEnabled(False)

    @staticmethod
    def status(label: QLabel, text: str, good: bool) -> None:
        """Pair each status color with an explicit label."""
        color = "#65ddba" if good else "#ffc376"
        label.setStyleSheet(f"color:{color};font:600 13pt 'Segoe UI'")
        label.setText("●  " + text)

    def confirm_stop(self) -> None:
        """Require a deliberate confirmation before disconnecting clients."""
        self.timer.stop()
        choice = QMessageBox.question(self, "Stop Server 4?",
                                      "Connected clients will be disconnected. Stop Server 4?",
                                      QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.Cancel,
                                      QMessageBox.StandardButton.Cancel)
        if choice == QMessageBox.StandardButton.Yes:
            self.submit("stop")
        else:
            self.timer.start()

    def tab_changed(self, _: int) -> None:
        """Fetch only the management data needed by the selected tab."""
        if self.views.currentWidget() == self.accounts:
            self.submit("status", {"action": "accounts"})
        else:
            self.accounts.tree.clear()
            if self.views.currentWidget() == self.git:
                self.git.refresh()
            if self.views.currentWidget() == self.backups and not self.job:
                self.submit("manage", {"kind": "backups"})
            if self.views.currentWidget() == self.migrations and not self.job and self.deployment.folder.text():
                self.migrations.scan()

    def mark_update(self) -> None:
        """Show on the tab itself when the project has other panel code than this build."""
        self.builder.refresh()
        self.views.setTabText(self.views.indexOf(self.builder), "Panel  ●" if self.builder.outdated else "Panel")

    def hand_over(self) -> None:
        """Exit after the new panel has started, letting a status poll finish first."""
        self.closing = True
        self.timer.stop()
        self.hide()
        if not self.job:
            QApplication.quit()

    def resume_workflow(self, task: dict) -> None:
        """Keep publication and server replacement behind their own confirmations."""
        if task["flow"] == "deploy" and task["bundle"] is self.deployment.tested:
            self.deployment.install()
        elif task["flow"] == "release" and task["release"]["build"] is self.releases.package:
            self.submit("manage", task["release"])

    def benchmark_active(self, active: bool) -> None:
        """Keep server operations and benchmarks mutually exclusive."""
        for i in range(self.views.count()):
            if self.views.widget(i) != self.load:
                self.views.setTabEnabled(i, not active)
        if active:
            self.timer.stop()
            for button in (self.refresh, self.start, self.stop):
                button.setEnabled(False)
            self.note.setText("Isolated benchmark running. Service status refresh paused.")
        else:
            self.submit()

    def submit(self, action: str = "status", command: dict | None = None) -> None:
        """Do not overlap polling, start and stop operations."""
        if self.closing or self.load.process:
            return
        if action == "review_deploy":
            if self.deployment.tested:
                self.submit("manage", dict(kind="database", flow="deploy", bundle=self.deployment.tested))
            return
        if self.job:
            if command is not None or action != "status":
                self.pending = (action, command)
            return
        self.timer.stop()
        if action == "status" and command is None and self.views.currentWidget() == self.accounts:
            command = {"action": "accounts"}
        if action == "manage":
            kind = command["kind"]
            messages = {"backups": "Reading backup list…", "backup": "Creating and verifying encrypted backup…",
                        "activate": "Verifying published files and setting login minimum…",
                        "preview_cleanup": "Checking eligible backups…", "prune": "Verifying newest backup before cleanup…",
                        "verify": "Checking backup integrity…", "build": "Testing, building and signing locally…",
                        "review": "Checking GitHub and database migrations…", "publish": "Publishing approved release…"}
            if kind == "git":
                self.git.note.setText("Checking Git state…")
            elif kind == "database":
                status = ("Creating verified backup, applying SQL and checking grants…" if "approved" in command
                          else "Checking server4_dev migrations and grants…")
                self.migrations.report.setPlainText(status)
                if command["flow"] == "release":
                    self.releases.status.setPlainText(status)
                elif command["flow"] == "deploy":
                    self.deployment.report.appendPlainText(status)
            elif kind == "panel_build":
                self.builder.status.setPlainText("Testing, building and checking the new panel. This takes about a minute…")
            elif kind in IOS_TASKS:
                self.phone_app.status.setText("Comparing local and live files…" if kind == "ios_review" else
                                              "Backing up, replacing files and checking the public page…")
            elif kind in BACKUP_TASKS:
                self.backups.status.setText(messages[kind])
            else:
                self.releases.status.setPlainText(messages[kind])
        self.git.setEnabled(action == "status")
        self.backups.setEnabled(action == "status")
        self.migrations.setEnabled(action == "status")
        self.releases.setEnabled(action == "status")
        self.builder.setEnabled(action == "status")
        if action in ("test", "deploy"):
            self.deployment.report.setPlainText("Running isolated tests on Ubuntu…")
        self.deployment.setEnabled(action == "status")
        self.accounts.setEnabled(action == "status" and (not command or command.get("action") == "accounts"))
        for btn in (self.refresh, self.start, self.stop):
            btn.setEnabled(False)
        self.note.setText({"start": "Starting installed version…", "stop": "Stopping server…",
                           "manage": "Operator task in progress…",
                           "test": "Testing local files on Ubuntu…",
                           "deploy": "Testing package, checking migrations and verifying startup…",
                           "status": "Checking Ubuntu over SSH…"}[action])
        self.load.start.setEnabled(False)
        self.job = Operation(action, command, self.deployment.folder.text(), self.deployment.tested)
        self.job.finished.connect(self.finish)
        self.job.start()

    def finish(self) -> None:
        """Restore polling after success or a recoverable transport failure."""
        job, self.job = self.job, None
        job.deleteLater()
        if self.load.process:
            return
        self.load.start.setEnabled(True)
        if self.closing:
            # The window was hidden during a status poll, so closing it again
            # may never trigger Qt's lastWindowClosed signal.
            QApplication.quit()
            return
        self.refresh.setEnabled(True)
        self.git.setEnabled(True)
        self.backups.setEnabled(True)
        self.migrations.setEnabled(True)
        self.releases.setEnabled(True)
        self.builder.setEnabled(True)
        self.accounts.setEnabled(True)
        self.deployment.setEnabled(True)
        if job.output:
            self.deployment.report.setPlainText(job.output)
            self.deployment.tested = job.tested
            self.deployment.deploy.setEnabled(bool(job.tested))
        if job.action == 'status' and job.command and self.views.currentWidget() == self.accounts and job.report is not None:
            self.accounts.display(job.report.get("accounts"), job.report.get("operation"), job.report.get("mobile"))
        if job.report is None:
            self.unknown()
            self.hide()
            QMessageBox.warning(None, "Server 4 · Access unavailable", job.failure + "\nVerified SSH access is required.")
            QApplication.quit()
            return
        else:
            self.display(job.report)
            self.mark_update()
            if not self.isVisible():
                self.show()
        if job.action == "manage":
            if job.command["kind"] == "git":
                self.git.display(job.command["task"], job.result)
            elif job.command["kind"] == "panel_build":
                self.builder.display(job.result)
                if self.closing:
                    return
            elif job.command["kind"] in IOS_TASKS:
                self.phone_app.display(job.command, job.result)
            elif job.command["kind"] == "database":
                self.migrations.display(job.command, job.result)
                if not self.job:
                    report = self.migrations.report.toPlainText()
                    if job.command["flow"] == "release":
                        self.releases.status.setPlainText(report)
                    elif job.command["flow"] == "deploy":
                        self.deployment.report.appendPlainText(report)
            elif job.command["kind"] in BACKUP_TASKS:
                if "error" in job.result:
                    self.backups.status.setText(job.result["error"])
                else:
                    self.backups.display(job.result)
            elif "error" in job.result:
                self.releases.status.setPlainText(job.result["error"])
            else:
                self.releases.display(job.command, job.result)
            if self.job:
                return
        if self.pending:
            pending, self.pending = self.pending, None
            self.submit(*pending)
            return
        self.timer.start(1500 if job.action == "start" else 7000)

    def display(self, data: dict) -> None:
        """Show service state separately from port ownership and pool connections."""
        state = data["state"]
        active = state == "active"
        ready = data["ready"]
        self.status(self.service, state.capitalize(), active)
        port = "Listening" if ready else "Port occupied" if data["occupied"] else "Not listening"
        self.status(self.listener, port, ready)
        self.start.setEnabled(state in ("inactive", "failed") and not data["occupied"])
        self.stop.setEnabled(state in ("active", "activating"))
        since = "    ·    Since " + data["since"] if data["since"] else ""
        self.detail.setText(f"Start on boot: {data['boot'] or 'unknown'}    ·    PID {data['pid'] or '—'}{since}")
        rows = data["databases"]
        sessions = sum(row["app"] for row in rows or [])
        db = f"{sessions} connected" if sessions else "No app sessions"
        self.status(self.database, db if rows is not None else "Check failed", sessions > 0)
        self.show_databases(rows)
        users = data.get("online")
        self.status(self.users, str(len(users)) if users is not None else "Unknown", users is not None)
        self.views.display(data)
        self.note.setText(datetime.now().strftime("Updated %H:%M:%S") +
                          "    ·    Auto-refresh every 7 seconds    ·    Start runs the installed version")

    def show_databases(self, rows: list | None) -> None:
        """Preserve expanded groups and show only catalog names and counts."""
        expanded = {item.text(0): item.isExpanded() for item in
                    (self.tree.topLevelItem(i) for i in range(self.tree.topLevelItemCount()))}
        self.tree.clear()
        if not rows:
            QTreeWidgetItem(self.tree, ["Check failed" if rows is None else "No project databases"])
        for row in sorted(rows or [], key=lambda r: r["name"] != "server4_dev"):
            tables = row["tables"]
            title = row["name"] + (f"  ({len(tables)})" if tables is not None else "")
            parent = QTreeWidgetItem(self.tree, [title, str(row["sessions"]), str(row["app"])])
            for text in tables or ["Check failed" if tables is None else "No tables"]:
                child = QTreeWidgetItem(parent, [text])
                child.setToolTip(0, text)
            parent.setExpanded(expanded.get(title, True))

    def closeEvent(self, event: object) -> None:
        """Close only the local window after any pending worker exits."""
        if self.load.process:
            event.ignore()
            self.note.setText("Stop the load test or wait for it to finish before closing.")
            return
        if self.job and self.job.action in ("test", "deploy", "manage"):
            event.ignore()
            self.note.setText("Wait for the current operation to finish before closing.")
            return
        self.timer.stop()
        if self.job:
            self.closing = True
            self.hide()
            event.ignore()
        else:
            event.accept()


if __name__ == "__main__":
    app = QApplication(sys.argv)
    if CHECK in sys.argv:
        # A new build opens its own window code without SSH before it may replace this one.
        Panel.submit = lambda *_: None
        sys.exit(self_check(Panel, Path(sys.argv[-1])))
    window = Panel()
    sys.exit(app.exec())
