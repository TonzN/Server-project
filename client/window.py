"""Application window, session lifecycle and network events."""
from pathlib import Path
import sys
import time

from PyQt6.QtCore import QSettings, QTimer
from PyQt6.QtGui import QIcon
from PyQt6.QtWidgets import QApplication, QInputDialog, QLabel, QMainWindow, QMessageBox, QSystemTrayIcon

from client import __version__, updates
from client.chat_view import ChatView
from client.list_views import ListViews
from client.login_view import LoginView
from client.navigation_view import NavigationView
from client.state import State
from client.text import ERRORS
from client.transport import ENDPOINT
from client.voice_settings import saved_devices
from client.voice_view import VoiceView
from client.widgets import STYLE, button, decode_icon, label, panel
from client.worker import Worker


class Window(LoginView, NavigationView, ChatView, VoiceView, ListViews, QMainWindow):
    """Own the session, shared state and network events. Views are mixed in."""

    def __init__(self, url: str = ENDPOINT) -> None:
        """Configure a single desktop session."""
        super().__init__()
        self.url = url
        self.worker = None
        self.updater = None
        self.settings = QSettings("SuperApp", "Server4")
        self.setWindowTitle(f"SuperApp {__version__}")
        self.setWindowIcon(QIcon(str(Path(__file__).with_name("superapp.svg"))))
        self.tray = QSystemTrayIcon(self.windowIcon(), self)
        self.read_timer = QTimer(self, interval=450)
        self.read_timer.timeout.connect(self.mark_visible)
        self.resize(1160, 760)
        self.setMinimumSize(900, 590)
        self.setStyleSheet(STYLE)
        self.poll = QTimer(self, interval=20000)
        self.poll.timeout.connect(self.sync)
        self.synced = 0.0
        self.refresh = QTimer(self, singleShot=True)
        self.refresh.timeout.connect(self.sync)
        self.login_view()

    def start(self) -> None:
        """Submit only the current form, once, after local validation."""
        if self.worker or self.registering is None:
            return
        user, password = self.username.text().strip(), self.password.text()
        if not user or not password:
            self.notice("Enter your username and password.")
            return
        if self.registering and user == "global":
            self.notice("That username is reserved. Choose another one.")
            return
        if self.registering and len(password) < 4:
            self.notice("Use at least 4 characters in your password.")
            return
        if self.registering and password != self.confirm_password.text():
            self.notice("Passwords do not match.")
            self.confirm_password.selectAll()
            self.confirm_password.setFocus()
            return
        self.submit_button.setText("Creating account…" if self.registering else "Logging in…")
        self.centralWidget().setEnabled(False)
        self.alert.hide()
        self.password.clear()
        if self.registering:
            self.confirm_password.clear()
        self.state = State(user)
        self.worker = Worker(self.url, user, password, self.registering)
        self.choose_devices()
        self.worker.received.connect(self.receive)
        self.worker.finished.connect(self.done)
        self.failure = ""
        self.worker.start()

    def choose_devices(self) -> None:
        """Hand the saved audio devices to the worker for the next voice connection."""
        self.worker.devices = saved_devices(self.settings)

    def done(self) -> None:
        """Dispose of the worker after its loop has stopped."""
        self.worker.deleteLater()
        self.worker = None
        if getattr(self, "quitting", False):
            QTimer.singleShot(0, self.close)
        else:
            self.login_view(self.registering, self.failure, self.state.user if self.failure else "")

    def closeEvent(self, event: object) -> None:
        """Wait asynchronously for socket closure before destroying the thread."""
        if self.updater:
            event.ignore()
            self.quitting = True
            self.hide()
        elif self.worker:
            event.ignore()
            self.quitting = True
            self.poll.stop()
            self.refresh.stop()
            self.worker.submit()
        else:
            event.accept()

    def notice(self, text: str) -> None:
        """Keep errors visible until the next action."""
        self.alert.setText(text)
        self.alert.setVisible(bool(text))

    def sync(self) -> None:
        """Refresh membership and presence."""
        if self.worker and self.state:
            self.synced = time.monotonic()
            self.worker.submit("sync")

    def refresh_soon(self) -> None:
        """Gather bursts of events into at most one refresh a second."""
        if not self.refresh.isActive():
            self.refresh.start(max(180, int(1000 * (self.synced + 1 - time.monotonic()))))

    def receive(self, event: str, info: dict) -> None:
        """Apply network events on the Qt thread."""
        if getattr(self, "quitting", False):
            if event == "ready":
                self.worker.submit()
            return
        if event in ("voice", "voice_end"):
            self.voice_event(event, info)
        elif event == "voice_devices":
            if self.state.page == "settings":
                self.voice_settings.fill(info)
        elif event == "closed":
            self.failure = ERRORS.get(info["code"], "Could not connect to the server.")
            if self.registering is None or info["code"] == "in_use":
                self.registering = False
        elif event == "ready":
            self.registering = None
            self.state.update(info)
            self.update_profiles(info)
            self.poll.start()
            self.read_timer.start()
            self.render()
        elif event in ("social_event", "chat"):
            if info.get("event") == "changed":
                self.reload_change(info)
            self.refresh_soon()
        elif event == "denied":
            if info["op"] == "voice_join":
                self.joining = None
                self.statusBar().clearMessage()
            if info["op"] == "get_avatars":
                self.fetching_profiles = False
                return
            if info["op"] == "get_icon":
                self.fetching_icon = None
                return
            if (info["op"] == "edit" and self.editor and info.get("generation") == self.state.generation
                    and info.get("editing") == self.editor.message["id"]):
                self.editor.setReadOnly(False)
                self.show_posts(False)
                self.editor.setFocus()
            if info["op"] == "mark_read":
                self.pending_read = None
            self.notice(ERRORS.get(info["code"], "Could not complete that action."))
            if info["op"] in ("history", "global_history") and info.get("generation") == self.state.generation:
                self.state.stale = True
            if info["op"] in ("send", "global_send"):
                if info["generation"] == self.state.generation:
                    self.send_button.setEnabled(True)
            if info["code"] == "forbidden":
                self.sync()
        elif event == "reply":
            self.reply(info)

    def reply(self, info: dict) -> None:
        """Apply acknowledgements only to the conversation that requested them."""
        op, data = info["op"], info["data"]
        if op == "safety_number":
            if info["generation"] == self.state.generation:
                digits = data["number"]
                number = " ".join(digits[i:i+5] for i in range(0, len(digits), 5))
                QMessageBox.information(self, "Verify conversation",
                                        "Compare this safety number with your friend in person or by phone. "
                                        "If it differs, stop messaging.\n\n" + number)
        elif op == "get_avatars":
            self.fetching_profiles = False
            for name, (version, image) in data["avatars"].items():
                if self.versions.get(name) == version:
                    self.profile_images[name] = decode_icon(image, 24).pixmap(34, 34)
            if data["avatars"]:
                self.paint_profiles()
        elif op == "get_icon":
            key = self.fetching_icon
            self.fetching_icon = None
            if key in self.tiles and key[1] == data.get("icon_version"):
                try:
                    self.icons[key] = decode_icon(data.get("icon"))
                except ValueError:
                    return
            self.refresh_icons()
        elif op == "sync":
            old = (self.state.links, self.state.spaces, self.state.invites)
            had_picture = self.state.user in self.versions
            previous, requests = self.state.unread, self.state.requests()
            self.state.update(data)
            if self.call and not self.voice_channel():
                self.worker.audio("leave")
                self.call = None
                if self.state.page == "voice":
                    self.state.select("friends")
            self.update_profiles(data)
            visible = self.state.stream() if self.at_end() else ""
            incoming = any(key != visible and last > previous.get(key, [0, 0])[1]
                           for key, (_, last) in self.state.unread.items())
            if self.state.requests() - requests:
                self.notify("New friend request or invitation")
            elif incoming:
                self.notify("New message")
            self.update_badges()
            picture_changed = self.state.page == "settings" and had_picture != (self.state.user in self.versions)
            if picture_changed or old != (self.state.links, self.state.spaces, self.state.invites):
                position = None
                if self.state.stream() and self.state.posts:
                    bar = self.timeline.verticalScrollBar()
                    if bar.value() < bar.maximum():
                        position = bar.value()
                self.render()
                if position is not None:
                    self.timeline.verticalScrollBar().setValue(position)
            else:
                self.refresh_icons()
                self.paint_profiles()
                if self.state.behind():
                    self.load()
        elif op == "mark_read":
            self.last_read[info["stream"]] = info["mid"]
            self.pending_read = None
            if self.state.read(info["stream"], info["mid"]):
                self.update_badges()
            else:
                self.refresh_soon()
        elif op in ("edit", "delete"):
            if info["generation"] == self.state.generation:
                if op == "edit" and self.editor and info.get("editing") == self.editor.message["id"]:
                    self.editor.setReadOnly(False)
                    self.cancel_edit()
                self.reload_change(data)
            self.sync()
        elif op in ("history", "global_history"):
            if "changed" in info:
                if info["generation"] == self.state.generation:
                    replacements = {p["id"]: p for p in data["posts"]}
                    self.state.posts = [p if replacements.get(p["id"], p) == p else replacements[p["id"]]
                                        for p in self.state.posts
                                        if p["id"] != info["changed"] or p["id"] in replacements]
                    self.show_posts(False)
            elif self.state.history(info["generation"], data, info["older"]):
                self.show_posts(info["older"])
        elif op in ("send", "global_send"):
            if info["generation"] == self.state.generation:
                self.send_button.setEnabled(True)
                if self.composer.text() == info["draft"]:
                    self.composer.clear()
                self.state.stale = True
                self.load()
        else:
            self.sync()

    def notify(self, text: str) -> None:
        """Show generic notices without names or message text."""
        self.statusBar().showMessage(text, 5000)
        if (not self.isActiveWindow() and self.settings.value("notifications", False, type=bool)
                and QSystemTrayIcon.isSystemTrayAvailable() and QSystemTrayIcon.supportsMessages()):
            self.tray.show()
            self.tray.showMessage("SuperApp", text, QSystemTrayIcon.MessageIcon.Information, 5000)

    def navigate(self, page: str, **values: object) -> None:
        """Select a list, a friend or a channel."""
        self.state.select(page, **values)
        self.render()

    def change(self, op: str, **values: object) -> None:
        """Send a membership or friendship mutation."""
        self.notice("")
        self.worker.submit(op, values)

    def ask(self, op: str, key: str, title: str, **values: object) -> None:
        """Prompt for one name and send only a nonempty value."""
        text, ok = QInputDialog.getText(self, title, title)
        if ok and text.strip() and self.worker:
            self.change(op, **values, **{key: text.strip()})

    def confirm(self, title: str, op: str, **values: object) -> None:
        """Confirm destructive membership actions."""
        if QMessageBox.question(self, "Confirm", title) == QMessageBox.StandardButton.Yes and self.worker:
            self.change(op, **values)

    def update_profiles(self, data: dict) -> None:
        """Drop previously visible photos when permission or revision changes."""
        self.supports_profiles = "avatars" in data
        versions = data.get("avatars", {})
        self.profile_images = {name: image for name, image in self.profile_images.items()
                               if versions.get(name) == self.versions.get(name)}
        self.versions = versions

    def paint_profiles(self) -> None:
        """Reuse one image per account and fetch visible missing photos in bounded batches."""
        missing = {}
        for avatar in self.findChildren(QLabel, "avatar"):
            name = avatar.property("profileName")
            if not name:
                continue
            if name in self.profile_images:
                avatar.setPixmap(self.profile_images[name])
            else:
                avatar.setText(name[:2].upper())
                if name in self.versions:
                    missing[name] = None
        if missing and not self.fetching_profiles:
            self.fetching_profiles = True
            self.worker.submit("get_avatars", {"names": list(missing)[:12]})

    def heading(self, text: str, actions: list) -> None:
        """Place commands beside the active title."""
        header, row = panel(horizontal=True)
        if self.state.page == "channel":
            row.setContentsMargins(0, 0, 12, 2)
        row.addWidget(label(text, "title"), 1)
        for action in actions:
            row.addWidget(button(*action))
        self.body.addWidget(header)
        self.body.addSpacing(8)


def main() -> None:
    """Launch the desktop client."""
    packaged = getattr(sys, "frozen", False) and sys.platform == "win32"
    if packaged and updates.launch_installed():
        return
    app = QApplication([])
    window = Window()
    if packaged:
        window.check_updates()
    window.show()
    app.exec()
