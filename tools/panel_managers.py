"""Operator-initiated backups and signed Windows release workflow."""
from datetime import datetime, timezone
from pathlib import Path
import os
import re

from PyQt6.QtCore import QSettings, Qt, pyqtSignal
from PyQt6.QtWidgets import (QCheckBox, QHBoxLayout, QLabel, QLineEdit, QMessageBox, QPlainTextEdit,
                             QPushButton, QSpinBox, QTreeWidget, QTreeWidgetItem, QVBoxLayout, QWidget)

from tools.panel_admin import confirm
from tools import panel_release as api
from tools.panel_migrations import database_task

BACKUP_TASKS = ("backups", "backup", "verify", "preview_cleanup", "prune")


def perform(task: dict) -> dict:
    """Run in the SSH worker after access verification. Only publish on an explicit final request."""
    kind = task["kind"]
    if kind == "database":
        return database_task(task)
    if kind in BACKUP_TASKS:
        return api.remote(task)
    project = Path(task["project"])
    if kind == "build":
        sha = api.candidate(task["number"])
        return {"build": api.build(project, task["number"], sha)}
    if kind == "review":
        return {"issues": api.preflight(project, task["build"])}
    if kind == "publish":
        return {"url": api.publish(project, task["build"], task["form"], task["issues"])}
    raise api.Notice("Unknown operation.")


class Backups(QWidget):
    requested = pyqtSignal(dict)

    def __init__(self) -> None:
        """Keep retention review separate from archive creation."""
        super().__init__()
        layout = QVBoxLayout(self)
        head = QHBoxLayout()
        title = QLabel("server4_dev   /   PostgreSQL")
        title.setObjectName("heading")
        head.addWidget(title, 1)
        refresh = QPushButton("Refresh list")
        refresh.clicked.connect(lambda: self.requested.emit({"kind": "backups"}))
        self.verify = QPushButton("Verify selected")
        self.verify.setEnabled(False)
        self.verify.clicked.connect(self.check)
        create = QPushButton("Create backup")
        create.setObjectName("start")
        create.clicked.connect(self.create)
        for btn in (refresh, self.verify, create):
            head.addWidget(btn)
        layout.addLayout(head)
        self.files = QTreeWidget()
        self.files.setRootIsDecorated(False)
        self.files.setHeaderLabels(["Archive on Ubuntu", "Modified (UTC)", "Size", "Format"])
        for column, width in enumerate((370, 200, 115)):
            self.files.setColumnWidth(column, width)
        self.files.itemSelectionChanged.connect(lambda: self.verify.setEnabled(bool(self.files.selectedItems())))
        layout.addWidget(self.files)
        controls = QHBoxLayout()
        controls.addWidget(QLabel("Review encrypted backups older than"))
        self.settings = QSettings("SuperApp", "Server4Operator")
        self.days = QSpinBox()
        self.days.setRange(1, 3650)
        self.days.setSuffix(" days")
        self.days.setValue(self.settings.value("backupDays", 30, type=int))
        self.days.valueChanged.connect(lambda n: self.settings.setValue("backupDays", n))
        controls.addWidget(self.days)
        controls.addWidget(QLabel("Always keep the newest three."), 1)
        cleanup = QPushButton("Preview cleanup…")
        cleanup.clicked.connect(lambda: self.requested.emit(dict(kind="preview_cleanup", days=self.days.value())))
        controls.addWidget(cleanup)
        layout.addLayout(controls)
        self.status = QLabel("Select Refresh list to load archives.")
        self.status.setTextFormat(Qt.TextFormat.PlainText)
        self.status.setWordWrap(True)
        layout.addWidget(self.status)
        note = QLabel("New backups are encrypted on the VPS. Store a separate recovery copy of backup.key. "
                      "Legacy dumps stay unchanged. Verification checks the archive without restoring it.")
        note.setWordWrap(True)
        note.setObjectName("sub")
        layout.addWidget(note)

    def create(self) -> None:
        """Require approval before writing a new encrypted dump on the host."""
        if confirm(self, "Create backup", "Create and verify an encrypted backup of server4_dev on Ubuntu? "
                   "The first backup creates the local recovery key. Existing files are kept."):
            self.requested.emit({"kind": "backup"})

    def check(self) -> None:
        """Send only the selected basename, validated again on Ubuntu."""
        selected = self.files.selectedItems()
        if selected:
            self.requested.emit({"kind": "verify", "name": selected[0].text(0)})

    def display(self, result: dict) -> None:
        """Label legacy files without implying they were encrypted."""
        if "candidates" in result:
            candidates = result["candidates"]
            if not candidates:
                self.status.setText("No eligible backups. The newest three are always protected.")
                return
            total = sum(row[3] for row in candidates)
            summary = f"{len(candidates)} archives older than {result['days']} days ({total/1048576:.2f} MiB)"
            self.status.setText(summary)
            box = QMessageBox(self)
            box.setWindowTitle("Delete encrypted backups?")
            box.setTextFormat(Qt.TextFormat.PlainText)
            box.setText(summary + "\nThe newest three stay on Ubuntu. Deletion cannot be undone.\n\n"
                        + "\n".join(row[0] for row in candidates[:6]))
            if len(candidates) > 6:
                box.setInformativeText("Show Details to review the full list.")
                box.setDetailedText("\n".join(row[0] for row in candidates))
            remove = box.addButton("Delete reviewed archives", QMessageBox.ButtonRole.DestructiveRole)
            box.setDefaultButton(box.addButton(QMessageBox.StandardButton.Cancel))
            box.exec()
            if box.clickedButton() == remove:
                self.requested.emit(dict(kind="prune", days=result["days"], approved=candidates))
            return
        self.files.clear()
        checked = result["verified"]
        for row in result["rows"]:
            stamp = datetime.fromtimestamp(row["modified"], timezone.utc).strftime("%Y-%m-%d %H:%M:%S")
            kind = "AES-256-GCM" if row["file"].endswith(".s4bak") else "Legacy dump"
            item = QTreeWidgetItem(self.files, [row["file"], stamp, f"{row['size']/1024:,.1f} KiB", kind])
            if row["file"] == checked:
                self.files.setCurrentItem(item)
        self.status.setText("Verified " + checked if checked else f"{len(result['rows'])} archives on Ubuntu")
        if result.get("removed"):
            self.status.setText(f"Deleted {result['removed']} approved backups. {len(result['rows'])} remain.")


class Releases(QWidget):
    requested = pyqtSignal(dict)

    def __init__(self, deployment: QWidget) -> None:
        """Separate build approval, migration review and final GitHub publication."""
        super().__init__()
        self.deployment = deployment
        self.package = None
        layout = QVBoxLayout(self)
        self.source = QLabel()
        self.source.setTextFormat(Qt.TextFormat.PlainText)
        self.source.setWordWrap(True)
        layout.addWidget(self.source)
        deployment.folder.textChanged.connect(self.reset)
        fields = QHBoxLayout()
        self.number = QLineEdit()
        self.number.setPlaceholderText("0.3.0")
        self.number.setMaximumWidth(130)
        self.number.textChanged.connect(self.reset)
        self.title = QLineEdit()
        self.title.setPlaceholderText("Optional release name")
        self.title.setMaxLength(120)
        self.preview = QCheckBox("Test release")
        self.preview.setChecked(True)
        for item in (QLabel("Version"), self.number, QLabel("Name"), self.title, self.preview):
            fields.addWidget(item)
        layout.addLayout(fields)
        columns = QHBoxLayout()
        self.notes = QPlainTextEdit()
        self.notes.setPlaceholderText("Release notes for GitHub (Markdown)")
        self.status = QPlainTextEdit()
        self.status.setReadOnly(True)
        self.status.setStyleSheet("font: 10pt 'Segoe UI'")
        columns.addWidget(self.notes, 4)
        columns.addWidget(self.status, 5)
        layout.addLayout(columns, 1)
        buttons = QHBoxLayout()
        info = QLabel("Test releases also appear in the desktop updater.")
        info.setWordWrap(True)
        buttons.addWidget(info, 1)
        build = QPushButton("Build && sign")
        build.clicked.connect(self.build)
        self.open = QPushButton("Open build")
        self.open.clicked.connect(lambda: os.startfile(self.package.folder))
        self.review = QPushButton("Review && publish")
        self.review.setObjectName("start")
        self.review.clicked.connect(self.inspect)
        for btn in (build, self.open, self.review):
            buttons.addWidget(btn)
        layout.addLayout(buttons)
        self.reset()

    def reset(self) -> None:
        """A different version or project requires a new signed artifact."""
        self.package = None
        self.review.setEnabled(False)
        self.open.setEnabled(False)
        self.source.setText("GitHub   /   TonzN/Server-project   /   dev-build     ·     " +
                            (self.deployment.folder.text() or "Select project under Deployment"))
        self.status.setPlainText("Build from the latest pushed dev-build commit. Uncommitted changes are excluded. "
                                 "The version is set only in the build copy. Signing uses your Windows account. "
                                 "No Git push or server deployment.")

    def build(self) -> None:
        """Authorize the isolated Windows build and manifest signature only."""
        number = self.number.text().strip()
        project = self.deployment.folder.text()
        if not project or not (Path(project) / ".venv/Scripts/python.exe").is_file():
            self.status.setPlainText("Choose the trusted project under Deployment first. Its Windows .venv is required.")
            return
        if not re.fullmatch(r"(?:0|[1-9][0-9]{0,4})(?:\.(?:0|[1-9][0-9]{0,4})){2}", number):
            self.status.setPlainText("Use a version such as 0.3.0. Put any descriptive name in Name.")
            return
        if confirm(self, "Build and sign", f"Test and build SuperApp {number} from the latest pushed dev-build "
                   "commit and sign its update manifest on this PC? This does not publish the release."):
            self.reset()
            self.requested.emit(dict(kind="build", project=project, number=number))

    def inspect(self) -> None:
        """Snapshot the proposed public metadata and check migration status first."""
        if self.package:
            title = self.title.text().strip() or f"SuperApp {self.package.number} for Windows"
            form = dict(title=title, notes=self.notes.toPlainText().strip(), preview=self.preview.isChecked())
            review = dict(kind="review", project=self.deployment.folder.text(), form=form, build=self.package)
            self.requested.emit(dict(kind="database", flow="release", release=review))

    def display(self, task: dict, result: dict) -> None:
        """Require separate acknowledgement of mismatches before final publication."""
        if task["kind"] == "build":
            self.package = result["build"]
            self.review.setEnabled(True)
            self.open.setEnabled(True)
            self.status.setPlainText(f"Verified signed build {self.package.number}\n"
                                     f"Commit {self.package.sha}\nMinimum client {self.package.minimum}\n"
                                     f"SHA-256 {self.package.digest}\n\n{self.package.folder}")
        elif task["kind"] == "review":
            issues, form, item = result["issues"], task["form"], task["build"]
            if self.package is not item:
                return
            warning = "\n".join(issues)
            self.status.setPlainText(warning or "Migration IDs and files match server4_dev and Ubuntu.")
            if issues and not confirm(self, "Database migration warning", warning +
                    "\n\nThe installed backend or local files may differ. Check deployment before publishing. Continue?"):
                return
            kind = "TEST" if form["preview"] else "STABLE"
            summary = (f"Publish {kind} release to TonzN/Server-project?\n\n{form['title']}\n"
                       f"v{item.number}   ·   dev-build {item.sha[:12]}\nMinimum client {item.minimum}\n"
                       "The executable and signed manifest will be public and offered to clients.")
            if confirm(self, "Publish to GitHub", summary):
                self.requested.emit(dict(task, kind="publish", issues=issues))
        elif task["kind"] == "publish":
            self.review.setEnabled(False)
            self.status.setPlainText("Published on GitHub\n" + result["url"])
