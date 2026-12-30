"""Desktop views and user actions for the social client."""
from functools import partial
from pathlib import Path
import sys

from PyQt6.QtCore import QSettings, QSize, Qt, QThread, QTimer
from PyQt6.QtGui import QIcon
from PyQt6.QtWidgets import (QApplication, QCheckBox, QFileDialog, QGridLayout, QInputDialog, QLabel, QLineEdit, QMainWindow,
                             QMenu, QMessageBox, QPushButton, QSystemTrayIcon, QWidget)

from client import __version__, updates
from client.message_actions import DeleteDialog, InlineEdit, message_card, message_menu
from client.state import State
from client.transport import ENDPOINT
from client.voice_settings import VoiceSettings, saved_devices
from client.widgets import (STYLE, Composer, button, card, decode_icon, encode_icon, label,
                            panel, pick_emoji, profile_avatar, scroll, voice_icon)
from client.worker import Worker

ERRORS = {
    "encryption_required": "Encrypted direct messages require the updated Windows client and server.",
    "device_missing": "Your friend needs to sign in with the updated Windows client before you can send a DM.",
    "device_changed": "The registered device key does not match. Direct messages are blocked.",
    "device_unavailable": "Cannot access your protected Signal keys. No message was sent.",
    "build_required": "This build is not approved. Download the official Windows release and try again.",
    "voice_full": "This voice channel already has eight participants.",
    "voice_busy": "Leave your current voice channel first.",
    "voice_unavailable": "Voice is unavailable. Try again later.",
    "signed_out": "An operator ended this session. You can log in again.",
    "banned": "This account is suspended. Contact the server operator.",
    "rate_limited": "Too many requests. Wait a moment and try again.",
    "update_required": "This version is no longer supported. Restart SuperApp to check for updates.",
    "login": "Incorrect username or password.",
    "registration": "Could not create your account. Try a different username.",
    "in_use": "Could not log in. Check whether you’re already logged in on another device.",
    "network": "Connection lost. Check your internet connection and try again.",
    "expired": "Your session expired. Please log in again.",
    "unauthorized": "Your session expired. Please log in again.",
    "forbidden": "You don’t have permission to do that.",
    "invalid_data": "Check the details and try again.",
    "unknown_user": "Could not find a unique match for that username.",
    "self": "Choose someone other than yourself.",
    "conflict": "That request or name already exists.",
    "already_member": "This user is already a member.",
    "wrong_state": "This request has already been handled.",
    "protocol": "The server sent an unexpected response.",
    "send": "Could not send your message. Please try again.",
    "unavailable": "The service is temporarily unavailable. Please try again.",
}
ROLES = {"member": "Member", "admin": "Administrator", "owner": "Owner"}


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


class Window(QMainWindow):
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
        self.refresh = QTimer(self, singleShot=True, interval=180)
        self.refresh.timeout.connect(self.sync)
        self.login_view()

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
            self.worker.submit("sync")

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
            if not self.refresh.isActive():
                self.refresh.start()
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
                if self.state.page in ("channel", "global", "dm"):
                    self.load()
        elif op == "mark_read":
            self.last_read[info["stream"]] = info["mid"]
            self.pending_read = None
            self.sync()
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
                    self.state.posts = [replacements.get(p["id"], p) for p in self.state.posts
                                        if p["id"] != info["changed"] or p["id"] in replacements]
                    self.show_posts(False)
            elif self.state.history(info["generation"], data, info["older"]):
                self.show_posts(info["older"])
        elif op in ("send", "global_send"):
            if info["generation"] == self.state.generation:
                self.send_button.setEnabled(True)
                if self.composer.text() == info["draft"]:
                    self.composer.clear()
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

    def at_end(self) -> bool:
        """Only acknowledge messages in an active, visible conversation."""
        if not (self.state and self.state.stream() and self.isActiveWindow()
                and self.isVisible() and not self.isMinimized() and self.timeline.isVisible()):
            return False
        bar = self.timeline.verticalScrollBar()
        return bar.value() == bar.maximum()

    def mark_visible(self) -> None:
        """Never advance past a message that has arrived since the last history page."""
        if not self.at_end() or not self.state.posts:
            return
        s = self.state
        key, mid = s.stream(), s.posts[-1]["id"]
        if s.page == "dm" and any(row.get("unavailable") for row in s.posts):
            return
        if key not in s.unread or self.pending_read or self.last_read.get(key, 0) >= mid:
            return
        self.pending_read = key, mid
        payload = s.target or {"global": True}
        self.worker.submit("mark_read", dict(payload, id=mid), stream=key, mid=mid)

    def badge(self, widget: QWidget, keys: list, small: bool = False) -> QWidget:
        """Track navigation labels independently of the message timeline."""
        self.badges.append((widget, widget.text(), keys, small))
        return widget

    def update_badges(self) -> None:
        """Update counts in place so a background message cannot steal focus."""
        for widget, title, keys, small in self.badges:
            count = sum(self.state.unread.get(k, [0])[0] for k in keys)
            suffix = (" •" if small else f"  ·  {count}") if count else ""
            if small and not widget.icon().isNull():
                widget.setText("")
                widget.setStyleSheet("border: 2px solid #67dec1;" if count else "")
            else:
                widget.setText(title + suffix)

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

    def refresh_icons(self) -> None:
        """Fetch one missing revision at a time and forget inaccessible images."""
        self.icons = {key: icon for key, icon in self.icons.items() if key in self.tiles}
        for key, tile in self.tiles.items():
            if key in self.icons:
                tile.setIcon(self.icons[key])
                tile.setIconSize(QSize(40, 40))
            elif not self.fetching_icon:
                self.fetching_icon = key
                self.worker.submit("get_icon", {"space": key[0]})
        self.update_badges()

    def choose_icon(self, sid: int | None = None) -> None:
        """Read the selected file only on this PC and preview its square crop."""
        session = self.state
        path, _ = QFileDialog.getOpenFileName(self, "Choose image", "", "Images (*.png *.jpg *.jpeg *.webp)")
        if not path or self.state is not session:
            return
        try:
            encoded = encode_icon(path)
        except ValueError:
            self.notice("Choose a valid PNG, JPEG or WebP up to 24 megapixels.")
            return
        check = QMessageBox(self)
        check.setWindowTitle("Server image" if sid else "Profile picture")
        check.setText("Use this image for everyone in the server?" if sid else
                      "Share this picture with friends and people in your groups and servers?")
        check.setIconPixmap(decode_icon(encoded, 14 if sid else 24).pixmap(48, 48))
        check.setStandardButtons(QMessageBox.StandardButton.Save | QMessageBox.StandardButton.Cancel)
        if check.exec() == QMessageBox.StandardButton.Save and self.state is session:
            if sid is None:
                self.change("set_avatar", icon=encoded)
            else:
                self.change("set_icon", space=sid, icon=encoded)

    def rename(self, sid: int, target: dict, title: str, channel: bool = False) -> None:
        """Rename by stable ID so history and read positions stay attached."""
        session = self.state
        text, ok = QInputDialog.getText(self, title, "Name (1–64 characters)", text=target["name"])
        if not ok or self.state is not session or text.strip() == target["name"]:
            return
        if not 1 <= len(text.strip()) <= 64:
            self.notice("Enter between 1 and 64 characters.")
        elif channel:
            self.change("rename_channel", space=sid, channel=target["id"], name=text.strip())
        else:
            self.change("rename_space", space=sid, name=text.strip())

    def space_options(self, space: dict) -> QPushButton:
        """Expose only actions available to this role in this community."""
        sid = space["id"]
        server = space["kind"] == "server"
        title = "Server settings" if server else "Group settings"
        control = QPushButton(title)
        control.setObjectName("nav")
        menu = QMenu(control)
        if space["role"] == "owner":
            name = "Rename server" if server else "Rename group"
            menu.addAction(name, partial(self.rename, sid, space, name))
            if server:
                menu.addAction("Choose server image…", partial(self.choose_icon, sid))
                if space.get("icon_version"):
                    menu.addAction("Remove server image", partial(self.confirm, "Remove server image?",
                                                                  "set_icon", space=sid, icon=None))
        if server:
            channels = menu.addMenu("Rename channel")
            for channel in space["channels"]:
                channels.addAction("# " + channel["name"].replace("&", "&&"),
                                   partial(self.rename, sid, channel, "Rename channel", True))
        control.setMenu(menu)
        return control

    def member_list(self, space: dict) -> QWidget:
        """Keep the roster scrollable and the management action pinned on the right."""
        sid, members = space["id"], space["members"]
        listing, column = panel("memberList", padding=9)
        listing.setFixedWidth(218)
        content, rows = panel()
        rows.setSpacing(2)
        sections = [("owner", "OWNER"), ("admin", "ADMINISTRATORS"), ("member", "MEMBERS")]
        if space["kind"] == "group":
            sections = [("", "MEMBERS")]
        for role, title in sections:
            group = [m for m in members if not role or m["role"] == role]
            if not group:
                continue
            heading = label(f"{title}  ·  {len(group)}", "section")
            heading.setContentsMargins(5, 12, 0, 4)
            rows.addWidget(heading)
            for member in sorted(group, key=lambda m: (not m.get("online"), m["name"].casefold())):
                row, fields = panel("memberRow", horizontal=True, padding=4)
                fields.addWidget(profile_avatar(member["name"], member.get("online")))
                style = "muted" if member.get("online") is False else ""
                fields.addWidget(label(member["name"], style), 1)
                row.setToolTip(ROLES[member["role"]])
                rows.addWidget(row)
        rows.addStretch()
        column.addWidget(scroll(content), 1)
        column.addWidget(button("Manage members" if space["role"] != "member" else "Member details",
                                partial(self.navigate, "members", space=sid, back=self.state.target["channel"])))
        if sid in self.collapsed:
            listing.hide()
        return listing

    def toggle_members(self, sid: int) -> None:
        """Toggle the right roster without rebuilding the chat or its drafts."""
        self.collapsed.symmetric_difference_update({sid})
        self.member_panel.setHidden(sid in self.collapsed)

    def render(self) -> None:
        """Compose persistent navigation and the active view."""
        s = self.state
        space = s.space()
        root, layout = panel("canvas", True)
        layout.setSpacing(0)
        editing = self.editor and self.editor.hasFocus()
        if self.editor:
            if self.editor.generation == s.generation:
                self.editor.setParent(self)
            else:
                self.editor = None
        self.setCentralWidget(root)
        rail, icons = panel("rail", padding=10)
        rail.setFixedWidth(70)
        home = button("S4", partial(self.navigate, "friends"), "active" if not space else "tile")
        home.setFixedSize(48, 48)
        home.setToolTip("Home")
        self.badges = []
        self.tiles = {}
        self.group_keys = [f"channel:{c['id']}" for g in s.spaces if g["kind"] == "group" for c in g["channels"]]
        home_keys = ["global"] + self.group_keys + ["dm:" + f["name"] for f in s.links]
        icons.addWidget(self.badge(home, home_keys, True))
        for item in s.spaces:
            if item["kind"] == "server":
                tile = button(item["name"][:2].upper(),
                              partial(self.navigate, "channel", channel=item["channels"][0]["id"]),
                              "active" if item == space else "tile")
                tile.setToolTip("Server · " + item["name"].replace("<", "‹"))
                tile.setFixedSize(48, 48)
                if item.get("icon_version"):
                    self.tiles[item["id"], item["icon_version"]] = tile
                    tile.setAccessibleName(item["name"])
                icons.addWidget(self.badge(tile, [f"channel:{c['id']}" for c in item["channels"]], True))
        self.refresh_icons()
        plus = button("+", partial(self.ask, "create", "name", "New server", kind="server"), "tile")
        plus.setFixedSize(48, 48)
        plus.setToolTip("Create server")
        icons.addWidget(plus)
        icons.addStretch()
        rail_scroll = scroll(rail)
        rail_scroll.setFixedWidth(76)
        layout.addWidget(rail_scroll)
        sidebar, side = panel("side", padding=14)
        sidebar.setFixedWidth(222)
        layout.addWidget(sidebar)
        side.addWidget(label(space["name"] if space else "SuperApp", "brand"))
        if space and "icon_version" in space and (
                space["role"] == "owner" or (space["kind"] == "server" and space["role"] == "admin")):
            side.addWidget(self.space_options(space))
        side.addSpacing(12)
        listing, items = panel()
        if space and space["kind"] == "server":
            items.addWidget(label("TEXT CHANNELS", "section"))
            for channel in space["channels"]:
                items.addWidget(self.badge(button("#   " + channel["name"], partial(self.navigate, "channel", channel=channel["id"]),
                                       "selected" if s.target.get("channel") == channel["id"] else "nav"),
                                           [f"channel:{channel['id']}"]))
            if space["role"] != "member":
                items.addWidget(button("+  Channel", partial(self.ask, "channel", "name", "New channel", space=space["id"])))
            if "voice_channels" in space:
                items.addSpacing(12)
                items.addWidget(label("VOICE CHANNELS", "section"))
                for channel in space["voice_channels"]:
                    active = self.call and channel["id"] == self.call["channel"]
                    title = f"◖   {channel['name']}   ·   {len(channel['people'])}/8"
                    items.addWidget(button(title, partial(self.join_voice, channel["id"]),
                                           "selected" if active else "nav"))
                    for name in channel["people"]:
                        items.addWidget(label("       " + name))
                if space["role"] != "member":
                    items.addWidget(button("+  Voice channel", partial(
                        self.ask, "voice_create", "name", "New voice channel", space=space["id"])))
        elif space:
            items.addWidget(self.badge(button("Chat", partial(self.navigate, "channel", channel=space["channels"][0]["id"]),
                                   "selected" if s.page == "channel" else "nav"),
                                       [f"channel:{space['channels'][0]['id']}"]))
        else:
            count = len(s.invites) + sum(not f["accepted"] and not f["outgoing"] for f in s.links)
            for key, title in [("friends", "Friends"), ("requests", f"Requests   ·   {count}"),
                               ("global", "#   Global chat"), ("groups", "Group chats")]:
                keys = self.group_keys if key == "groups" else [key]
                side.addWidget(self.badge(button(title, partial(self.navigate, key),
                                                 "selected" if s.page == key else "nav"), keys))
            side.addSpacing(10)
            items.addWidget(label("DIRECT MESSAGES", "section"))
            for link in s.links:
                if link["accepted"]:
                    items.addWidget(self.badge(button(("●   " if link["online"] else "○   ") + link["name"],
                                           partial(self.navigate, "dm", user=link["name"]),
                                           "selected" if s.target.get("user") == link["name"] else "nav"), ["dm:" + link["name"]]))
        items.addStretch()
        side.addWidget(scroll(listing), 1)
        side.addWidget(self.account_panel())
        if not space:
            side.addWidget(button("Settings", partial(self.navigate, "settings"), "nav"))
        main, self.body = panel(padding=22)
        if space and s.page == "channel":
            self.body.setContentsMargins(16, 10, 0, 0)
            self.body.setSpacing(0)
        layout.addWidget(main, 1)
        self.alert = label("", "error")
        self.alert.hide()
        self.body.addWidget(self.alert)
        if s.page in ("dm", "channel", "global"):
            self.chat(space)
            if editing and self.editor:
                self.editor.setFocus()
                self.timeline.ensureWidgetVisible(self.editor)
        elif s.page == "voice":
            self.heading(self.voice_channel()["name"], [])
            self.grid_view = scroll(QWidget())
            self.body.addWidget(self.grid_view, 1)
        else:
            self.lists()
        if self.call:
            self.paint_voice()
        self.update_badges()
        self.paint_profiles()

    def account_panel(self) -> QWidget:
        """Keep call status and device controls together beside the current profile."""
        account, identity = panel("myAccount", horizontal=True)
        identity.setSpacing(4)
        identity.addWidget(profile_avatar(self.state.user, True))
        username = label(self.state.user, "brand" if self.call else "online")
        identity.addWidget(username, 1)
        if not self.call:
            return account
        username.setStyleSheet("font-size:14px;")
        username.setWordWrap(False)
        username.setToolTip(self.state.user)
        username.setText(username.fontMetrics().elidedText(self.state.user, Qt.TextElideMode.ElideRight, 64))
        bar, controls = panel("callBar", padding=9)
        top, row = panel(horizontal=True)
        title, lines = panel()
        lines.setSpacing(1)
        open_call = partial(self.join_voice, self.call["channel"])
        lines.addWidget(button("Voice connected", open_call, "callTitle"))
        server = next(s for s in self.state.spaces if s["id"] == self.call["space"])
        path = self.voice_channel()["name"] + " / " + server["name"]
        channel = label("", "callChannel")
        channel.setWordWrap(False)
        channel.setToolTip(path.replace("<", "‹"))
        channel.setText(channel.fontMetrics().elidedText(path, Qt.TextElideMode.ElideRight, 130))
        lines.addWidget(channel)
        row.addWidget(title, 1)
        leave = button("", self.leave_voice, "voiceAction")
        voice_icon(leave, "leave", "Leave voice")
        row.addWidget(leave)
        controls.addWidget(top)
        divider, _ = panel("callLine")
        divider.setFixedHeight(1)
        controls.addWidget(divider)
        self.mic = button("", partial(self.worker.audio, "mic"), "voiceAction")
        self.listen = button("", partial(self.worker.audio, "deafen"), "voiceAction")
        identity.addWidget(self.mic)
        identity.addWidget(self.listen)
        controls.addWidget(account)
        return bar

    def voice_channel(self) -> dict | None:
        """Resolve the current call against the latest membership snapshot."""
        return next((c for space in self.state.spaces if space["id"] == self.call["space"]
                     for c in space.get("voice_channels", []) if c["id"] == self.call["channel"]), None)

    def leave_voice(self, reconnect: bool = False) -> None:
        """Only an explicit settings action may request a muted rejoin."""
        if reconnect and (not self.call or self.call["deaf"] or self.rejoin):
            return
        self.rejoin = self.call["channel"] if reconnect else None
        if self.state.page == "settings":
            self.voice_settings.finish_test()
        self.worker.audio("leave")

    def join_voice(self, channel: int) -> None:
        """Return to an existing call or request a muted connection."""
        if self.call and channel == self.call["channel"]:
            self.navigate("voice", space=self.call["space"])
        elif self.call:
            self.notice(ERRORS["voice_busy"])
        elif not self.joining:
            self.joining = channel
            self.statusBar().showMessage("Joining voice with microphone off…")
            self.change("voice_join", channel=channel)

    def voice_event(self, event: str, info: dict) -> None:
        """Keep media active while browsing other chats."""
        self.statusBar().clearMessage()
        self.joining = None
        first = not self.call
        if event == "voice_end":
            channel, self.rejoin = self.rejoin, None
            resume = (channel and self.call and channel == self.call["channel"]
                      and not info["failed"] and self.voice_channel())
            self.call = None
            space = self.state.space()
            if self.state.page == "voice" and space:
                self.navigate("channel", channel=space["channels"][0]["id"])
            elif not first:
                self.render()
            if info["failed"]:
                self.notice(ERRORS["voice_unavailable"])
            elif resume:
                self.join_voice(channel)
            return
        self.call = info
        if not self.voice_channel():
            self.call = None
            self.worker.audio("leave")
        elif first:
            self.join_voice(info["channel"])
        else:
            self.paint_voice()

    def paint_voice(self) -> None:
        """Refresh controls and show connected participants, including muted speakers."""
        if self.state.page == "settings":
            self.voice_settings.set_call(self.call)
        voice_icon(self.mic, "mic", "Unmute" if self.call["muted"] else "Mute", self.call["muted"])
        self.mic.setEnabled(not self.call["deaf"])
        voice_icon(self.listen, "listen", "Listen" if self.call["deaf"] else "Deafen", self.call["deaf"])
        if self.state.page != "voice":
            return
        content = QWidget()
        grid = QGridLayout(content)
        grid.setContentsMargins(0, 0, 0, 0)
        grid.setSpacing(12)
        people = self.call["people"]
        columns = 3 if len(people) > 4 and self.width() >= 1000 else min(2, len(people))
        center = Qt.AlignmentFlag.AlignCenter
        for index, person in enumerate(people):
            tile, layout = panel("speaking" if person["speaking"] else "voiceTile", padding=12)
            tile.setMinimumHeight(146)
            avatar = profile_avatar(person["name"])
            avatar.setFixedSize(64, 64)
            avatar.setScaledContents(True)
            avatar.setStyleSheet("border-radius:32px; font-size:20px;")
            layout.addStretch()
            layout.addWidget(avatar, 0, center)
            layout.addWidget(label(person["name"], "brand"), 0, center)
            status = "Muted" if person["muted"] else "Speaking" if person["speaking"] else "Listening"
            layout.addWidget(label(status, "online" if person["speaking"] else "section"), 0, center)
            layout.addStretch()
            grid.addWidget(tile, index // columns, index % columns)
        self.grid_view.setWidget(content)
        self.paint_profiles()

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

    def lists(self) -> None:
        """Render invitations, friendships, spaces and preferences."""
        s = self.state
        content, rows = panel()
        if s.page in ("friends", "requests"):
            requests = s.page == "requests"
            self.heading("Requests" if requests else "Friends",
                         [("+  Add friend", partial(self.ask, "request", "user", "Username"), "primary")])
            if requests:
                for invite in s.invites:
                    rows.addWidget(card(invite["name"], "Invited by " + invite["inviter"], [
                        ("Join", partial(self.change, "join", space=invite["id"]), "primary"),
                        ("Decline", partial(self.change, "decline", space=invite["id"]))]))
            for f in s.links:
                name = f["name"]
                if f["accepted"] == requests:
                    continue
                if f["accepted"]:
                    detail = "Online" if f["online"] else "Offline"
                    actions = [("Message", partial(self.navigate, "dm", user=name), "primary"),
                               ("Remove", partial(self.confirm, "Remove this friend?", "unfriend", user=name), "danger")]
                elif f["outgoing"]:
                    detail = "Friend request sent"
                    actions = [("Cancel request", partial(self.change, "cancel", user=name))]
                else:
                    detail = "Wants to be your friend"
                    actions = [("Accept", partial(self.change, "accept", user=name), "primary"),
                               ("Decline", partial(self.change, "reject", user=name))]
                rows.addWidget(card(name, detail, actions, profile=True))
            empty = "No pending requests." if requests else "Add a friend using their username."
        elif s.page == "groups":
            self.heading("Group chats", [("+  New group chat", partial(
                self.ask, "create", "name", "New group chat", kind="group"), "primary")])
            for item in s.spaces:
                if item["kind"] == "group":
                    count = len(item["members"])
                    members = "1 member" if count == 1 else f"{count} members"
                    group_card = card(item["name"], f"{members}  ·  {ROLES[item['role']]}",
                                        [("Open", partial(self.navigate, "channel", channel=item["channels"][0]["id"]))])
                    self.badge(group_card.findChild(QPushButton), [f"channel:{item['channels'][0]['id']}"])
                    rows.addWidget(group_card)
            empty = "Create a group chat or accept an invitation in Requests."
        elif s.page == "members":
            current = next((x for x in s.spaces if x["id"] == s.target["space"]), None)
            if not current:
                self.navigate("groups")
                return
            sid, role = current["id"], current["role"]
            self.heading("Members", [("Back", partial(self.navigate, "channel", channel=s.target["back"]))])
            if role != "member":
                rows.addWidget(button("+  Invite by username", partial(self.ask, "invite", "user", "Invite user", space=sid), "primary"))
                for name in current["pending"]:
                    rows.addWidget(card(name, "Invited", [("Revoke invite", partial(self.change, "revoke", user=name, space=sid))]))
            for member in current["members"]:
                name, rank = member["name"], member["role"]
                actions = []
                if role == "owner" and rank != "owner":
                    op, text = ("promote", "Make admin") if rank == "member" else ("demote", "Make member")
                    actions.append((text, partial(self.change, op, space=sid, user=name)))
                if (role == "owner" and rank != "owner") or (role == "admin" and rank == "member"):
                    actions.append(("Remove", partial(self.confirm, "Remove this member?", "remove", space=sid, user=name), "danger"))
                rows.addWidget(card(name, ROLES[rank], actions, profile=True))
            if role != "owner":
                rows.addWidget(button("Leave", partial(self.confirm, "Leave this conversation?", "leave", space=sid), "danger"))
        else:
            self.heading("Settings", [])
            rows.addWidget(card(s.user, "", [("Log out", self.worker.submit, "danger")], profile=True))
            actions = [("Choose picture", self.choose_icon, "primary")]
            if s.user in self.versions:
                actions.append(("Remove", partial(self.confirm, "Remove profile picture?", "set_avatar", icon=None)))
            detail = ("Visible to friends and shared group and server members." if self.supports_profiles
                      else "Profile uploads are unavailable on this connection.")
            picture = card("Profile picture", detail, actions)
            picture.findChild(QPushButton).setEnabled(self.supports_profiles)
            rows.addWidget(picture)
            reconnect = partial(self.leave_voice, True) if self.call else None
            self.voice_settings = VoiceSettings(self.settings, self.choose_devices, reconnect)
            self.voice_settings.set_call(self.call)
            rows.addWidget(self.voice_settings)
            self.worker.audio("devices")
            for key, text in [("compact", "Compact messages"), ("time", "Show timestamps"),
                              ("notifications", "Desktop notifications while SuperApp is in the background")]:
                box = QCheckBox(text)
                box.setChecked(self.settings.value(key, key == "time", type=bool))
                box.toggled.connect(partial(self.settings.setValue, key))
                rows.addWidget(box)
        if not rows.count():
            rows.addWidget(label(empty, "muted"))
        rows.addStretch()
        self.body.addWidget(scroll(content), 1)

    def chat(self, space: dict | None) -> None:
        """Render a conversation with a persistent draft per target."""
        s = self.state
        actions = []
        title = s.target.get("user", "#   Global chat")
        if s.page == "dm":
            actions.append(("Safety number", partial(self.worker.submit, "safety_number",
                                                      s.target.copy(), generation=s.generation)))
        if space:
            channel = next(c for c in space["channels"] if c["id"] == s.target["channel"])
            title = space["name"] + "   /   # " + channel["name"] if space["kind"] == "server" else space["name"]
            actions.append((f"Members  ·  {len(space['members'])}", partial(self.toggle_members, space["id"])))
        self.heading(title, actions)
        content, columns = panel(horizontal=True)
        columns.setSpacing(0)
        self.body.addWidget(content, 1)
        chat, conversation = panel()
        if space:
            conversation.setContentsMargins(0, 10, 12, 12)
        columns.addWidget(chat, 1)
        if space:
            self.member_panel = self.member_list(space)
            columns.addWidget(self.member_panel)
        self.older = button("Load older messages", partial(self.load, True))
        self.older.hide()
        conversation.addWidget(self.older)
        self.timeline = scroll(QWidget())
        conversation.addWidget(self.timeline, 1)
        bottom, row = panel(horizontal=True)
        self.composer = Composer()
        self.composer.setMaxLength(4000)
        self.composer.setPlaceholderText("Write a message…")
        if s.page == "dm":
            self.composer.setPlaceholderText("Write an encrypted message…")
        key = (s.page, tuple(s.target.items()))
        self.composer.setText(self.drafts.get(key, ""))
        self.composer.textChanged.connect(partial(self.drafts.__setitem__, key))
        self.composer.returnPressed.connect(self.send)
        row.addWidget(self.composer, 1)
        self.send_button = button("Send", self.send, "primary")
        row.addWidget(self.send_button)
        conversation.addWidget(bottom)
        self.composer.setFocus()
        if s.posts:
            self.show_posts(False)
        self.load()

    def send(self) -> None:
        """Clear the draft only after acknowledgement."""
        text = self.composer.text()
        if text.strip() and self.send_button.isEnabled():
            self.notice("")
            self.send_button.setEnabled(False)
            self.worker.submit("global_send" if self.state.page == "global" else "send",
                               dict(self.state.target, body=text), generation=self.state.generation, draft=text)

    def reload_change(self, info: dict) -> None:
        """Re-fetch a loaded row even when it predates the newest page."""
        s = self.state
        if (s.page == "global") != info["public"] or not any(p["id"] == info["id"] for p in s.posts):
            return
        self.worker.submit("global_history" if info["public"] else "history",
                           dict(s.target, before=info["id"] + 1), generation=s.generation,
                           changed=info["id"])

    def modify(self, op: str, msg: dict) -> None:
        """Bind actions to this conversation and to a currently visible owned post."""
        s = self.state
        if not s or msg["author"] != s.user or not any(post is msg for post in s.posts):
            return
        generation = s.generation
        if op == "edit":
            if msg.get("unavailable"):
                self.notice("Unlock the original message before editing it.")
                return
            if self.editor:
                self.editor.setFocus()
                self.timeline.ensureWidgetVisible(self.editor)
                return
            self.editor = InlineEdit(msg, generation)
            self.editor.save.connect(self.save_edit)
            self.editor.cancel.connect(self.cancel_edit)
            self.show_posts(False)
            self.editor.setFocus()
            self.timeline.ensureWidgetVisible(self.editor)
        elif op == "delete":
            dialog = DeleteDialog(self, msg, self.settings.value("time", True, type=bool))
            self.paint_profiles()
            confirmed = dialog.exec()
            dialog.deleteLater()
            if not confirmed:
                return
            if self.worker and self.state is s and s.generation == generation:
                self.worker.submit(op, dict(s.target or {"global": True}, id=msg["id"]), generation=generation)

    def cancel_edit(self) -> None:
        """Restore the message without disturbing the composer draft."""
        if self.editor and self.editor.isReadOnly():
            return
        self.editor = None
        self.notice("")
        self.show_posts(False)
        self.composer.setFocus()

    def save_edit(self) -> None:
        """Keep the draft available until the server accepts the edit."""
        editor, s = self.editor, self.state
        if not editor or editor.isReadOnly() or editor.generation != s.generation:
            return
        text = editor.toPlainText().strip()
        if text == editor.message["body"]:
            self.cancel_edit()
            return
        if not 1 <= len(text) <= 4000:
            self.notice("Enter between 1 and 4,000 characters.")
            return
        self.notice("")
        editor.setReadOnly(True)
        self.show_posts(False)
        payload = dict(s.target or {"global": True}, id=editor.message["id"], body=text)
        self.worker.submit("edit", payload, generation=s.generation, editing=editor.message["id"])

    def load(self, older: bool = False) -> None:
        """Fetch one ordered page with a conversation generation."""
        s = self.state
        values = s.target.copy()
        if older and s.posts:
            values["before"] = s.posts[0]["id"]
        self.worker.submit("global_history" if s.page == "global" else "history",
                           values, generation=s.generation, older=older)

    def show_posts(self, older: bool) -> None:
        """Display plain text and retain the scroll anchor when prepending."""
        area = self.timeline
        bar = area.verticalScrollBar()
        position = bar.value()
        offset = bar.maximum() - position
        widget, rows = panel()
        rows.setSpacing(3 if self.settings.value("compact", False, type=bool) else 12)
        self.older.setVisible(self.state.more)
        visible = [p for p in self.state.posts if not p.get("deleted")]
        if not visible:
            rows.addWidget(label("No messages yet. Start the conversation!", "muted"))
        show_time = self.settings.value("time", True, type=bool)
        focused = self.editor and self.editor.hasFocus()
        if self.editor and not any(m["id"] == self.editor.message["id"] for m in visible):
            self.editor = None
        for msg in visible:
            line, entry = message_card(msg, "card", 10, show_time)
            if self.state.page == "dm" and not msg.get("encrypted"):
                entry.addWidget(label("Legacy message · not end-to-end encrypted", "muted"))
            if self.editor and msg["id"] == self.editor.message["id"]:
                entry.addWidget(self.editor)
                if self.editor.isReadOnly():
                    entry.addWidget(label("Saving…", "muted"))
                    rows.addWidget(line)
                    continue
                actions, row = panel(horizontal=True)
                picker = button("😊", lambda: pick_emoji(self.editor, picker))
                picker.setAccessibleName("Choose emoji")
                picker.setToolTip("Choose emoji")
                row.addWidget(picker)
                row.addWidget(label("Shift + Enter for a new line", "muted"), 1)
                row.addWidget(button("Cancel  ·  Esc", self.cancel_edit))
                row.addWidget(button("Save  ·  Enter", self.save_edit, "primary"))
                entry.addWidget(actions)
            else:
                body = label(msg["body"])
                body.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
                entry.addWidget(body)
                if msg["author"] == self.state.user:
                    for part in (line, *line.findChildren(QWidget)):
                        part.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
                        part.customContextMenuRequested.connect(partial(message_menu, part, msg, self.modify))
            rows.addWidget(line)
        rows.addStretch()
        area.setWidget(widget)
        self.paint_profiles()
        if self.editor:
            self.editor.show()
            if focused:
                self.editor.setFocus()
        bar.setValue(bar.maximum() - offset if older else (position if offset else bar.maximum()))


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
