"""Windows operator tabs. Only confirmed actions leave the GUI."""
from pathlib import Path

from PyQt6.QtCore import QSettings, Qt, pyqtSignal
from PyQt6.QtWidgets import (QFileDialog, QHBoxLayout, QLabel, QLineEdit, QMessageBox,
                             QPlainTextEdit, QPushButton, QTreeWidget, QTreeWidgetItem,
                             QVBoxLayout, QWidget)


def confirm(parent: QWidget, title: str, message: str) -> bool:
    """Never treat account names or local paths as HTML."""
    box = QMessageBox(parent)
    box.setWindowTitle(title)
    box.setTextFormat(Qt.TextFormat.PlainText)
    box.setText(message)
    box.setStandardButtons(QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.Cancel)
    box.setDefaultButton(QMessageBox.StandardButton.Cancel)
    return box.exec() == QMessageBox.StandardButton.Yes


class Users(QWidget):
    requested = pyqtSignal(dict)

    def __init__(self) -> None:
        """Display only the account fields exposed by the private operator channel."""
        super().__init__()
        layout = QVBoxLayout(self)
        self.search = QLineEdit()
        self.search.setPlaceholderText("Search by username or account ID")
        self.search.setClearButtonEnabled(True)
        self.search.textChanged.connect(self.filter_rows)
        layout.addWidget(self.search)
        self.tree = QTreeWidget()
        self.tree.setRootIsDecorated(False)
        self.tree.setHeaderLabels(["Username", "Account ID", "Role", "Access", "Session"])
        self.tree.setColumnWidth(0, 280)
        self.tree.setColumnWidth(1, 160)
        self.tree.setColumnWidth(2, 130)
        self.tree.setColumnWidth(3, 150)
        self.tree.itemSelectionChanged.connect(self.selection)
        layout.addWidget(self.tree)
        row = QHBoxLayout()
        self.note = QLabel("Select an account")
        self.note.setWordWrap(True)
        row.addWidget(self.note, 1)
        self.role = QPushButton("Change role")
        self.disconnect = QPushButton("End session")
        self.ban = QPushButton("Ban")
        self.ban.setObjectName("stop")
        for key, btn in [("role", self.role), ("disconnect", self.disconnect), ("ban", self.ban)]:
            btn.clicked.connect(lambda _, action=key: self.choose(action))
            row.addWidget(btn)
        layout.addLayout(row)
        self.mobile = None
        phones = QHBoxLayout()
        self.phone_note = QLabel()
        self.phone_note.setWordWrap(True)
        phones.addWidget(self.phone_note, 1)
        self.phone_login = QPushButton()
        self.phone_register = QPushButton()
        self.phone_login.clicked.connect(lambda: self.switch("login"))
        self.phone_register.clicked.connect(lambda: self.switch("register"))
        phones.addWidget(self.phone_login)
        phones.addWidget(self.phone_register)
        layout.addLayout(phones)
        self.selection()
        self.display_phones(None)

    def display_phones(self, mobile: dict | None) -> None:
        """Show the server's own switches. Unknown means the installed server lacks them or is stopped."""
        self.mobile = mobile
        login, register = (mobile or {}).get("login"), (mobile or {}).get("register")
        self.phone_login.setText("Close phone sign-in" if login else "Open phone sign-in")
        self.phone_register.setText("Close phone registration" if register else "Open phone registration")
        self.phone_login.setEnabled(mobile is not None)
        self.phone_register.setEnabled(bool(login))
        if mobile is None:
            self.phone_note.setText("Phone access: unavailable on this server.")
        else:
            self.phone_note.setText(f"Phone access:   sign-in {'open' if login else 'closed'}   ·   "
                                    f"registration {'open' if register else 'closed'}")

    def switch(self, key: str) -> None:
        """Closing sign-in also closes registration. Active phone sessions end one by one above."""
        if not self.mobile:
            return
        value = not self.mobile[key]
        command = dict(self.mobile, action="mobile", **{key: value})
        if key == "login":
            command["register"] = False
            question = ("Let accounts sign in from the phone app? The server cannot prove that a phone client is official."
                        if value else "Refuse new phone sign-ins and registrations? Phones already signed in stay "
                        "connected until they disconnect. Select them above to end their sessions.")
        else:
            question = ("Let anyone create an account from the phone app? Each network gets three attempts, "
                        "then one every 20 minutes." if value else "Stop creating accounts from the phone app?")
        if confirm(self, "Confirm phone access", question):
            self.requested.emit(command)

    def selected(self) -> dict:
        """Return a snapshot of the selected account only if still visible."""
        items = self.tree.selectedItems()
        return items[0].data(0, Qt.ItemDataRole.UserRole) if items and not items[0].isHidden() else {}

    def selection(self) -> None:
        """Enable only applicable commands."""
        row = self.selected()
        self.role.setEnabled(bool(row))
        self.ban.setEnabled(bool(row))
        self.disconnect.setEnabled(bool(row.get("session")))
        self.role.setText(("Set basic" if row.get("role") == "admin" else "Set admin") if row else "Change role")
        self.ban.setText("Unban" if row.get("banned") else "Ban")

    def display(self, rows: list | None, result: bool | None, mobile: dict | None = None) -> None:
        """Preserve selection by account ID. Never target a reused row number."""
        self.display_phones(mobile)
        selected = self.selected().get("id")
        bar = self.tree.verticalScrollBar()
        offset = bar.value()
        self.tree.clear()
        for row in rows or []:
            item = QTreeWidgetItem(self.tree, [row["name"], row["id"], row["role"],
                                              "Banned" if row["banned"] else "Allowed",
                                              ("Online · Phone" if row.get("phone") else "Online") if row["session"] else "Offline"])
            item.setData(0, Qt.ItemDataRole.UserRole, row)
            if selected == row["id"]:
                self.tree.setCurrentItem(item)
        self.filter_rows()
        bar.setValue(offset)
        if rows is None:
            self.note.setText("Account controls unavailable. Check that Server 4 is running.")
        elif result is not None:
            self.note.setText("Action completed." if result else "Action declined. Verify the current account state.")
        else:
            self.note.setText(f"{len(rows)} accounts   ·   App roles do not grant SSH access.")

    def filter_rows(self) -> None:
        """Filter in memory without sending search text to Ubuntu."""
        query = self.search.text().casefold()
        for i in range(self.tree.topLevelItemCount()):
            item = self.tree.topLevelItem(i)
            item.setHidden(query not in (item.text(0) + " " + item.text(1)).casefold())
        self.selection()

    def choose(self, action: str) -> None:
        """Bind confirmation to an immutable account and, for logout, a session."""
        row = self.selected()
        if not row:
            return
        command = {"action": action, "id": row["id"]}
        if action == "role":
            new = "basic" if row["role"] == "admin" else "admin"
            command.update(role=new, previous=row["role"])
            question = f"Change the global account role from {row['role']} to {new}?"
        elif action == "disconnect":
            command["session"] = row["session"]
            question = "End this session? The user can sign in again."
        elif row["banned"]:
            command["action"] = "unban"
            question = "Allow this account to sign in again?"
        else:
            question = "Ban this account and end its active session? Access stays blocked until you unban it."
        if confirm(self, "Confirm account action", f"{row['name']}   ·   ID {row['id']}\n\n{question}"):
            self.requested.emit(command)


class Deployment(QWidget):
    requested = pyqtSignal(str)

    def __init__(self) -> None:
        """Keep the tested bundle in this panel process until deployment or a new test."""
        super().__init__()
        self.tested = None
        self.settings = QSettings("SuperApp", "Server4Operator")
        layout = QVBoxLayout(self)
        layout.addWidget(QLabel("Local project   ·   Includes saved changes, even before a Git commit"))
        row = QHBoxLayout()
        self.folder = QLineEdit(self.settings.value("project", "", type=str))
        self.folder.setReadOnly(True)
        self.folder.setPlaceholderText("Choose the trusted project folder containing run_server.py")
        pick = QPushButton("Choose folder")
        pick.clicked.connect(self.pick)
        row.addWidget(self.folder, 1)
        row.addWidget(pick)
        layout.addLayout(row)
        self.report = QPlainTextEdit()
        self.report.setReadOnly(True)
        self.report.setPlaceholderText("Test the local server package on Ubuntu in a temporary database. "
                                       "The running service stays online during tests.")
        layout.addWidget(self.report)
        buttons = QHBoxLayout()
        note = QLabel("Review any pending migrations and grants before confirming installation.")
        note.setWordWrap(True)
        buttons.addWidget(note, 1)
        self.test = QPushButton("Run tests")
        self.test.setEnabled(bool(self.folder.text()))
        self.test.clicked.connect(self.check)
        self.deploy = QPushButton("Deploy tested build")
        self.deploy.setObjectName("start")
        self.deploy.setEnabled(False)
        self.deploy.clicked.connect(lambda: self.requested.emit("review_deploy"))
        buttons.addWidget(self.test)
        buttons.addWidget(self.deploy)
        layout.addLayout(buttons)

    def pick(self) -> None:
        """Changing the project invalidates previous approval and test results."""
        folder = QFileDialog.getExistingDirectory(self, "Select trusted project", self.folder.text())
        if folder:
            self.folder.setText(folder)
            self.settings.setValue("project", folder)
            self.tested = None
            self.test.setEnabled(True)
            self.deploy.setEnabled(False)
            self.report.clear()

    def check(self) -> None:
        """Require a trusted source before executing uploaded tests on the VPS."""
        if not (Path(self.folder.text()) / "run_server.py").is_file():
            self.report.setPlainText("Select the project root containing run_server.py.")
            return
        if confirm(self, "Test local code", "Upload and execute code from this trusted folder on Ubuntu?\n\n"
                   + self.folder.text() + "\n\nOnly test data is isolated. Review untrusted code first."):
            self.tested = None
            self.deploy.setEnabled(False)
            self.requested.emit("test")

    def install(self) -> None:
        """Clarify downtime, exact source and recovery behavior before deploying."""
        if self.tested and confirm(self, "Deploy Server 4?",
                                   "Re-test and install the saved package shown above? Later edits are excluded."
                                   "\n\nConnected users will be disconnected. A failed startup restores the previous code."):
            self.requested.emit("deploy")
