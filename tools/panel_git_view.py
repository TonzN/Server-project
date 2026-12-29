"""Operator review of dev-build changes, commits and outgoing history."""
from pathlib import Path

from PyQt6.QtCore import Qt, pyqtSignal
from PyQt6.QtGui import QColor, QSyntaxHighlighter
from PyQt6.QtWidgets import (QDialog, QHBoxLayout, QLabel, QPlainTextEdit, QPushButton,
                             QSplitter, QTreeWidget, QTreeWidgetItem, QVBoxLayout, QWidget)

from tools import panel_git as repo

CHECKED = Qt.CheckState.Checked
EMPTY = Qt.CheckState.Unchecked


class DiffColors(QSyntaxHighlighter):
    def highlightBlock(self, text: str) -> None:
        """Distinguish added lines, removed lines and context headers."""
        for prefix, color in (("+", "#77e1b9"), ("-", "#ff8c99"), ("@@", "#aca6ff")):
            if text.startswith(prefix):
                self.setFormat(0, len(text), QColor(color))
                break


def approve(parent: QWidget, title: str, details: str, action: str) -> bool:
    """Keep long paths and all outgoing commit subjects visible in a scrollable review."""
    dialog = QDialog(parent)
    dialog.setWindowTitle(title)
    dialog.resize(650, 420)
    layout = QVBoxLayout(dialog)
    label = QLabel(title)
    label.setObjectName("heading")
    layout.addWidget(label)
    view = QPlainTextEdit()
    view.setReadOnly(True)
    view.setPlainText(details)
    layout.addWidget(view)
    row = QHBoxLayout()
    row.addStretch()
    cancel = QPushButton("Cancel")
    cancel.clicked.connect(dialog.reject)
    cancel.setDefault(True)
    accept = QPushButton(action)
    accept.setObjectName("start")
    accept.clicked.connect(dialog.accept)
    row.addWidget(cancel)
    row.addWidget(accept)
    layout.addLayout(row)
    return bool(dialog.exec())


class GitView(QWidget):
    requested = pyqtSignal(dict)

    def __init__(self, deployment: QWidget) -> None:
        """Share the trusted project selection with Deployment and Releases."""
        super().__init__()
        self.project = deployment.folder
        self.data = {}
        layout = QVBoxLayout(self)
        top = QHBoxLayout()
        self.branch = QLabel()
        self.branch.setTextFormat(Qt.TextFormat.PlainText)
        self.branch.setWordWrap(True)
        top.addWidget(self.branch, 1)
        choose = QPushButton("Choose folder")
        choose.clicked.connect(deployment.pick)
        reload = QPushButton("Refresh files")
        reload.clicked.connect(self.refresh)
        self.push = QPushButton("Push to dev-build…")
        self.push.clicked.connect(lambda: self.requested.emit({"kind": "review"}))
        for btn in (choose, reload, self.push):
            top.addWidget(btn)
        layout.addLayout(top)
        split = QSplitter(Qt.Orientation.Horizontal)
        left = QWidget()
        files = QVBoxLayout(left)
        files.setContentsMargins(0, 0, 8, 0)
        bar = QHBoxLayout()
        self.count = QLabel()
        bar.addWidget(self.count, 1)
        for title, value in (("Select all", CHECKED), ("Clear", EMPTY)):
            btn = QPushButton(title)
            btn.clicked.connect(lambda _, state=value: self.select(state))
            bar.addWidget(btn)
        files.addLayout(bar)
        self.tree = QTreeWidget()
        self.tree.setRootIsDecorated(False)
        self.tree.setHeaderLabels(["File", "Change"])
        self.tree.setColumnWidth(0, 295)
        self.tree.currentItemChanged.connect(self.preview)
        self.tree.itemChanged.connect(self.update_count)
        files.addWidget(self.tree)
        split.addWidget(left)
        self.diff = QPlainTextEdit()
        self.diff.setReadOnly(True)
        self.diff.setLineWrapMode(QPlainTextEdit.LineWrapMode.NoWrap)
        self.diff.setPlaceholderText("Select a file to compare it with HEAD.")
        self.colors = DiffColors(self.diff.document())
        split.addWidget(self.diff)
        split.setSizes([445, 690])
        layout.addWidget(split, 1)
        self.message = QPlainTextEdit()
        self.message.setPlaceholderText("Commit message — describe what changed and why")
        self.message.setMaximumHeight(92)
        self.message.textChanged.connect(self.update_count)
        layout.addWidget(self.message)
        actions = QHBoxLayout()
        self.note = QLabel()
        self.note.setTextFormat(Qt.TextFormat.PlainText)
        self.note.setWordWrap(True)
        actions.addWidget(self.note, 1)
        self.save = QPushButton("Commit selected…")
        self.save.setObjectName("start")
        self.save.clicked.connect(self.commit)
        actions.addWidget(self.save)
        layout.addLayout(actions)
        self.project.textChanged.connect(self.reset)
        self.reset()

    def reset(self) -> None:
        """Clear state when the project changes."""
        self.data = {}
        self.tree.clear()
        self.message.clear()
        self.diff.clear()
        self.branch.setText(self.project.text() or "Choose the project folder first.")
        self.push.setEnabled(False)
        self.note.setText("Refresh files to see changes.")
        self.update_count()

    def refresh(self, note: str = "") -> None:
        """Request a new snapshot without staging anything."""
        if self.project.text():
            self.requested.emit(dict(kind="status", note=note or ""))

    def select(self, state: Qt.CheckState) -> None:
        """Only include files that can safely be committed as a whole."""
        self.tree.blockSignals(True)
        for i in range(self.tree.topLevelItemCount()):
            item = self.tree.topLevelItem(i)
            if not item.isDisabled():
                item.setCheckState(0, state)
        self.tree.blockSignals(False)
        self.update_count()

    def selected(self) -> dict:
        """Read explicit checks independently of the current preview."""
        rows = [self.tree.topLevelItem(i) for i in range(self.tree.topLevelItemCount())]
        return {row.text(0): self.data["files"][row.text(0)] for row in rows
                if not row.isDisabled() and row.checkState(0) == CHECKED}

    def update_count(self) -> None:
        """Require a nonempty selection and commit message."""
        count = len(self.selected())
        self.count.setText(f"{count} / {self.tree.topLevelItemCount()} selected")
        self.save.setEnabled(bool(count and self.message.toPlainText().strip()))

    def preview(self, item: QTreeWidgetItem | None) -> None:
        """Keep the selected diff on this PC only."""
        if not item:
            self.diff.clear()
            return
        name = item.text(0)
        try:
            text = repo.preview(Path(self.project.text()), name, self.data["files"][name])
        except Exception:
            text = "Cannot preview this file. Refresh files and check the project folder."
        self.diff.setPlainText(text)

    def commit(self) -> None:
        """Confirm the exact working files and message for a local-only commit."""
        message = self.message.toPlainText().strip()
        selected = self.selected()
        details = message + "\n\n" + "\n".join(selected)
        if approve(self, "Commit selected files locally on dev-build?", details, "Commit locally"):
            self.requested.emit(dict(kind="commit", head=self.data["head"], selected=selected, message=message))

    def display(self, task: dict, result: dict) -> None:
        """Separate the local commit decision from publication of the entire outgoing range."""
        if "error" in result:
            self.note.setText(result["error"])
            return
        if task["kind"] == "review":
            if not result["summary"]:
                self.note.setText("Already up to date. No local commits to push.")
            elif approve(self, "Push these commits to TonzN/Server-project · dev-build?",
                         result["summary"] + "\n\nUncommitted changes stay local.", "Push commits"):
                self.requested.emit(dict(kind="push", approved=result))
            return
        if task["kind"] in ("commit", "push"):
            if task["kind"] == "commit":
                self.message.clear()
            self.refresh(result["message"])
            return
        previous = self.selected()
        self.tree.clear()
        self.data = result
        self.branch.setText(f"dev-build   ·   {result['head'][:10]}     {self.project.text()}")
        self.push.setEnabled(True)
        self.tree.blockSignals(True)
        for name, row in result["files"].items():
            code, _, reason = row
            change = {"M": "Modified", "A": "Added", "D": "Deleted", "??": "New"}.get(code.strip(), code)
            if code[0] not in (" ", "?"):
                change += " · staged"
            item = QTreeWidgetItem(self.tree, [name, reason or change])
            item.setToolTip(0, name)
            item.setToolTip(1, reason or change)
            item.setDisabled(bool(reason))
            item.setCheckState(0, CHECKED if not reason and previous.get(name) == row else EMPTY)
        self.tree.blockSignals(False)
        self.update_count()
        self.note.setText(task.get("note") or ("Commit includes checked files only. Select both paths for a move."
                                             if result["files"] else "Working tree clean."))
