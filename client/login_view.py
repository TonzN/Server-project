"""Update prompts, the entry menu and login forms."""
from functools import partial

from PyQt6.QtCore import QThread, Qt
from PyQt6.QtWidgets import QLineEdit

from client import __version__, updates
from client.widgets import button, label, panel


class UpdateTask(QThread):
    """Only fetch a binary when passed the manifest approved in the window."""

    def __init__(self, approved: bytes | None) -> None:
        super().__init__()
        self.approved = approved
        self.offer = None
        self.failed = False

    def run(self) -> None:
        """Keep network and verification work off the UI thread."""
        try:
            if self.approved is None:
                self.offer = updates.check()
            else:
                updates.install(self.approved)
        except Exception:
            self.failed = True


class LoginView:
    """Screens shown before a session starts. Mixed into Window, which owns the shared state."""

    def update_page(self, text: str) -> object:
        """Keep update decisions separate from login and registration."""
        root, layout = panel("canvas", padding=36)
        self.setCentralWidget(root)
        layout.setAlignment(Qt.AlignmentFlag.AlignCenter)
        form, stack = panel("card", padding=32)
        form.setFixedWidth(440)
        layout.addWidget(form)
        stack.setSpacing(14)
        stack.addWidget(label(f"SuperApp   /   {__version__}", "section"))
        stack.addWidget(label(text, "title"))
        return stack

    def check_updates(self, approved: bytes | None = None) -> None:
        """Check metadata automatically, or install an explicitly accepted offer."""
        if self.updater:
            return
        self.update_page("Checking for updates…" if approved is None else "Downloading and verifying…")
        self.updater = UpdateTask(approved)
        self.updater.finished.connect(self.update_done)
        self.updater.start()

    def update_done(self) -> None:
        """Start the accepted build or continue using the current version."""
        task = self.updater
        self.updater = None
        task.deleteLater()
        if getattr(self, "quitting", False):
            self.close()
        elif task.approved is not None:
            if not task.failed and updates.launch_installed():
                self.close()
                return
            stack = self.update_page("Update failed")
            stack.addWidget(label("SuperApp could not download, verify or open the update."))
            stack.addWidget(button("Try again", self.check_updates, "primary"))
            stack.addWidget(button("Close", self.close))
        elif task.offer:
            self.offer_update(task.offer)
        else:
            self.login_view()
            if task.failed:
                self.statusBar().showMessage("Could not check for updates. Restart to try again.", 10000)

    def offer_update(self, raw: bytes) -> None:
        """Only the Update button authorizes the download."""
        release = updates.verify(raw)
        required = updates.version(__version__) < updates.version(release.minimum)
        stack = self.update_page(f"SuperApp {release.version} is available")
        stack.addWidget(label("This update is required to log in." if required else
                              "You can keep using this version and update later."))
        stack.addWidget(label(f"Download {release.size / 1_000_000:.1f} MB from GitHub and restart "
                              "SuperApp? This includes test releases.", "muted"))
        stack.addWidget(button("Update and restart", partial(self.check_updates, raw), "primary"))
        stack.addWidget(button("Exit" if required else "Not now", self.close if required else self.login_view))

    def login_view(self, register: bool | None = None, error: str = "", user: str = "") -> None:
        """Show the entry menu or one dedicated form, with no cross-mode submission."""
        self.call = self.joining = self.rejoin = None
        self.read_timer.stop()
        self.pending_read = None
        self.last_read = {}
        self.tray.hide()
        self.statusBar().clearMessage()
        self.poll.stop()
        self.refresh.stop()
        self.registering = register
        self.state = None
        self.drafts = {}
        self.editor = None
        self.collapsed = set()
        self.versions = {}
        self.profile_images = {}
        self.fetching_profiles = False
        self.supports_profiles = False
        self.icons = {}
        self.fetching_icon = None
        root, layout = panel("canvas", padding=36)
        self.setCentralWidget(root)
        layout.setAlignment(Qt.AlignmentFlag.AlignCenter)
        form, stack = panel("card", padding=32)
        form.setFixedWidth(420)
        layout.addWidget(form)
        stack.setSpacing(10)
        header, row = panel(horizontal=True)
        logo = label("")
        logo.setPixmap(self.windowIcon().pixmap(38, 38))
        row.addWidget(logo)
        row.addWidget(label("SuperApp", "brand"), 1)
        stack.addWidget(header)
        stack.addSpacing(10)
        if register is None:
            stack.addWidget(label("Welcome to SuperApp", "title"))
            stack.addWidget(label("Chat with friends, groups and communities.", "muted"))
            stack.addSpacing(12)
            stack.addWidget(button("Log in", partial(self.login_view, False), "primary"))
            stack.addWidget(button("Create account", partial(self.login_view, True)))
            return

        action = "Create account" if register else "Log in"
        stack.addWidget(label("Create your account" if register else "Welcome back", "title"))
        stack.addSpacing(6)
        stack.addWidget(label("Username", "muted"))
        self.username = QLineEdit(user)
        self.username.setAccessibleName("Username")
        self.username.setPlaceholderText("Choose a username" if register else "Enter your username")
        self.username.setMaxLength(200)
        stack.addWidget(self.username)
        stack.addWidget(label("Password", "muted"))
        self.password = QLineEdit()
        self.password.setAccessibleName("Password")
        self.password.setPlaceholderText("Choose a password" if register else "Enter your password")
        self.password.setEchoMode(QLineEdit.EchoMode.Password)
        self.username.returnPressed.connect(self.password.setFocus)
        stack.addWidget(self.password)
        if register:
            stack.addWidget(label("Confirm password", "muted"))
            self.confirm_password = QLineEdit()
            self.confirm_password.setAccessibleName("Confirm password")
            self.confirm_password.setPlaceholderText("Repeat your password")
            self.confirm_password.setEchoMode(QLineEdit.EchoMode.Password)
            stack.addWidget(self.confirm_password)
            self.password.returnPressed.connect(self.confirm_password.setFocus)
            self.confirm_password.returnPressed.connect(self.start)
        else:
            self.password.returnPressed.connect(self.start)
        self.alert = label(error, "error")
        self.alert.setVisible(bool(error))
        stack.addWidget(self.alert)
        stack.addSpacing(6)
        self.submit_button = button(action, self.start, "primary")
        stack.addWidget(self.submit_button)
        stack.addWidget(button("Back", self.login_view))
        (self.password if user else self.username).setFocus()
