"""Review a single immutable SQL snapshot before continuing an operator workflow."""
import hashlib
import io
from pathlib import Path
import zipfile

from PyQt6.QtCore import Qt, pyqtSignal
from PyQt6.QtWidgets import (QHBoxLayout, QLabel, QMessageBox, QPlainTextEdit,
                             QPushButton, QVBoxLayout, QWidget)

from tools import panel_release as api


def project_sql(project: Path) -> dict:
    """Read only numbered SQL and the Server 4 grants from the selected checkout."""
    folder = project / "server4/migrations"
    grants = project / "tools/social_grants.sql"
    if not folder.is_dir() or not grants.is_file():
        raise api.Notice("Choose the trusted project folder with Server 4 migrations and grants.")
    return {"files": {p.name: p.read_text(encoding="utf-8-sig") for p in folder.glob("*.sql")},
            "grants": grants.read_text(encoding="utf-8-sig")}


def database_task(task: dict) -> dict:
    """Use the approved source for this workflow and recheck before any write."""
    flow = task["flow"]
    if flow == "release":
        item = task["release"]["build"]
        if not item.sql or api.candidate(item.number) != item.sha:
            raise api.Notice("Release source changed. Rebuild from the latest pushed commit.")
        source = item.sql
        label = "GitHub dev-build  ·  " + item.sha[:12]
    elif flow == "deploy":
        payload = task["bundle"]
        with zipfile.ZipFile(io.BytesIO(payload)) as archive:
            source = api.sql_source(archive)
        label = "Tested deployment  ·  " + hashlib.sha256(payload).hexdigest()[:16]
    else:
        if not task["project"]:
            raise api.Notice("Choose the trusted project folder first.")
        source = project_sql(Path(task["project"]))
        label = "Working folder  ·  " + task["project"]
    command = dict(kind="plan", source=source)
    if "approved" in task:
        command.update(kind="apply", approved=task["approved"])
    return dict(api.remote(command), label=label, source=source)


def review_sql(parent: QWidget, result: dict) -> bool:
    """Offer the complete pending SQL and a single default-cancel decision."""
    plan, source = result["plan"], result["source"]
    pending = plan["pending"]
    box = QMessageBox(parent)
    box.setWindowTitle("Update server4_dev?")
    box.setTextFormat(Qt.TextFormat.PlainText)
    box.setText(result["label"] + "\n\n1. Create and verify an encrypted database backup.\n"
                + ("2. Apply " + ", ".join(pending) + ".\n" if pending else "2. Keep the existing schema.\n")
                + "3. Apply and verify server4_app grants.\n\n"
                "Only approve trusted SQL. Database changes persist even if you cancel the next step. "
                "Tables may be briefly locked.")
    sql = [name + "\n" + source["files"][name] for name in pending]
    box.setDetailedText("\n\n".join([*sql, "tools/social_grants.sql\n" + source["grants"]]))
    approve = box.addButton("Back up and apply", QMessageBox.ButtonRole.AcceptRole)
    cancel = box.addButton(QMessageBox.StandardButton.Cancel)
    box.setDefaultButton(cancel)
    box.exec()
    return box.clickedButton() == approve


class Migrations(QWidget):
    requested = pyqtSignal(dict)
    ready = pyqtSignal(dict)

    def __init__(self, deployment: QWidget) -> None:
        """Use the same trusted folder as deployment for standalone reviews."""
        super().__init__()
        self.deployment = deployment
        self.snapshot = None
        layout = QVBoxLayout(self)
        header = QHBoxLayout()
        title = QLabel("server4_dev   /   Schema and permissions")
        title.setObjectName("heading")
        header.addWidget(title, 1)
        pick = QPushButton("Choose folder")
        pick.clicked.connect(deployment.pick)
        scan = QPushButton("Check database")
        scan.clicked.connect(self.scan)
        self.apply = QPushButton("Review and apply…")
        self.apply.setObjectName("start")
        self.apply.clicked.connect(self.approve)
        for control in (pick, scan, self.apply):
            header.addWidget(control)
        layout.addLayout(header)
        self.source = QLabel()
        self.source.setTextFormat(Qt.TextFormat.PlainText)
        self.source.setWordWrap(True)
        layout.addWidget(self.source)
        self.report = QPlainTextEdit()
        self.report.setReadOnly(True)
        layout.addWidget(self.report, 1)
        tip = QLabel("Only approved SQL runs. Deployment uses the tested snapshot. Releases use the pushed commit.")
        tip.setWordWrap(True)
        layout.addWidget(tip)
        deployment.folder.textChanged.connect(self.reset)
        self.reset()

    def reset(self) -> None:
        """Invalidate stale reviews when switching projects."""
        self.source.setText(self.deployment.folder.text() or "Choose a trusted project folder.")
        self.snapshot = None
        self.apply.setEnabled(False)
        self.report.setPlainText("Check database to compare local SQL and live migration IDs.")

    def scan(self) -> None:
        """Inspect the selected checkout without applying changes."""
        self.reset()
        self.requested.emit(dict(kind="database", flow="manual", project=self.deployment.folder.text()))

    def approve(self) -> None:
        """Make reapplying grants possible even with no outstanding migrations."""
        if self.snapshot and review_sql(self, self.snapshot):
            self.requested.emit(dict(kind="database", flow="manual", project=self.deployment.folder.text(),
                                     approved=self.snapshot["plan"]))

    def display(self, task: dict, result: dict) -> None:
        """Pause the parent workflow until checks and consent have succeeded."""
        self.snapshot = None
        self.apply.setEnabled(False)
        if "error" in result:
            self.report.setPlainText(result["error"])
            return
        plan = result["plan"]
        needed = bool(plan["pending"] or plan["grants_needed"])
        lines = [result["label"], ""]
        if "archive" in result:
            lines.extend(["Verified backup   " + result["archive"], ""])
        for name in sorted(plan["hashes"]):
            lines.append(("Pending    " if name in plan["pending"] else "Applied    ") + name)
        lines.extend(["", "Grants    " + ("Apply required" if needed else "Verified")])
        self.report.setPlainText("\n".join(lines))
        if task["flow"] == "manual":
            self.snapshot = result
            self.apply.setText("Review and apply…" if needed else "Reapply grants…")
            self.apply.setEnabled(True)
        elif needed:
            if "approved" not in task and review_sql(self, result):
                self.requested.emit(dict(task, approved=plan))
            else:
                self.report.appendPlainText("Stopped before installation or publication.")
        else:
            self.ready.emit(task)
