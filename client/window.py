"""Desktop views and user actions for the social client."""
from datetime import datetime
from functools import partial
from pathlib import Path
import sys

from PyQt6.QtCore import QSettings, Qt, QThread, QTimer
from PyQt6.QtGui import QIcon
from PyQt6.QtWidgets import (QApplication, QCheckBox, QInputDialog, QLineEdit, QMainWindow,
                             QMessageBox, QPushButton, QSystemTrayIcon, QWidget)

from client import __version__, updates
from client.message_actions import DeleteDialog, message_menu
from client.state import State
from client.transport import ENDPOINT
from client.widgets import STYLE, button, card, label, panel, scroll
from client.worker import Worker

ERRORS = {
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
        self.worker.received.connect(self.receive)
        self.worker.finished.connect(self.done)
        self.failure = ""
        self.worker.start()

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
        if event == "closed":
            self.failure = ERRORS.get(info["code"], "Could not connect to the server.")
            if self.registering is None or info["code"] == "in_use":
                self.registering = False
        elif event == "ready":
            self.registering = None
            self.state.update(info)
            self.poll.start()
            self.read_timer.start()
            self.render()
        elif event in ("social_event", "chat"):
            if info.get("event") == "changed":
                self.reload_change(info)
            if not self.refresh.isActive():
                self.refresh.start()
        elif event == "denied":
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
        if op == "sync":
            old = (self.state.links, self.state.spaces, self.state.invites)
            previous, requests = self.state.unread, self.state.requests()
            self.state.update(data)
            visible = self.state.stream() if self.at_end() else ""
            incoming = any(key != visible and last > previous.get(key, [0, 0])[1]
                           for key, (_, last) in self.state.unread.items())
            if self.state.requests() - requests:
                self.notify("New friend request or invitation")
            elif incoming:
                self.notify("New message")
            self.update_badges()
            if old != (self.state.links, self.state.spaces, self.state.invites):
                self.render()
            elif self.state.page in ("channel", "global", "dm"):
                self.load()
        elif op == "mark_read":
            self.last_read[info["stream"]] = info["mid"]
            self.pending_read = None
            self.sync()
        elif op in ("edit", "delete"):
            if info["generation"] == self.state.generation:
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

    def render(self) -> None:
        """Compose persistent navigation and the active view."""
        s = self.state
        space = s.space()
        root, layout = panel("canvas", True)
        layout.setSpacing(0)
        self.setCentralWidget(root)
        rail, icons = panel("rail", padding=10)
        rail.setFixedWidth(70)
        home = button("S4", partial(self.navigate, "friends"), "active" if not space else "tile")
        home.setFixedSize(48, 48)
        home.setToolTip("Home")
        self.badges = []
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
                icons.addWidget(self.badge(tile, [f"channel:{c['id']}" for c in item["channels"]], True))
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
        elif space:
            items.addWidget(self.badge(button("Chat", partial(self.navigate, "channel", channel=space["channels"][0]["id"]),
                                   "selected" if s.page == "channel" else "nav"),
                                       [f"channel:{space['channels'][0]['id']}"]))
            items.addSpacing(10)
            items.addWidget(label(f"MEMBERS  ·  {len(space['members'])}", "section"))
            for member in space["members"]:
                items.addWidget(label(member["name"]))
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
        side.addWidget(label("●   " + s.user, "online"))
        if not space:
            side.addWidget(button("Settings", partial(self.navigate, "settings"), "nav"))
        main, self.body = panel(padding=22)
        layout.addWidget(main, 1)
        self.alert = label("", "error")
        self.alert.hide()
        self.body.addWidget(self.alert)
        if s.page in ("dm", "channel", "global"):
            self.chat(space)
        else:
            self.lists()
        self.update_badges()

    def heading(self, text: str, actions: list) -> None:
        """Place commands beside the active title."""
        header, row = panel(horizontal=True)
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
                rows.addWidget(card(name, detail, actions))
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
                rows.addWidget(card(name, ROLES[rank], actions))
            if role != "owner":
                rows.addWidget(button("Leave", partial(self.confirm, "Leave this conversation?", "leave", space=sid), "danger"))
        else:
            self.heading("Settings", [])
            rows.addWidget(card(s.user, "Server 4  ·  " + self.url, [("Log out", self.worker.submit, "danger")]))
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
        if space:
            channel = next(c for c in space["channels"] if c["id"] == s.target["channel"])
            title = space["name"] + "   /   # " + channel["name"] if space["kind"] == "server" else space["name"]
            actions.append((f"Members  ·  {len(space['members'])}", partial(
                self.navigate, "members", space=space["id"], back=channel["id"])))
        self.heading(title, actions)
        self.older = button("Load older messages", partial(self.load, True))
        self.older.hide()
        self.body.addWidget(self.older)
        self.timeline = scroll(QWidget())
        self.body.addWidget(self.timeline, 1)
        bottom, row = panel(horizontal=True)
        self.composer = QLineEdit()
        self.composer.setMaxLength(4000)
        self.composer.setPlaceholderText("Write a message…")
        key = (s.page, tuple(s.target.items()))
        self.composer.setText(self.drafts.get(key, ""))
        self.composer.textChanged.connect(partial(self.drafts.__setitem__, key))
        self.composer.returnPressed.connect(self.send)
        row.addWidget(self.composer, 1)
        self.send_button = button("Send", self.send, "primary")
        row.addWidget(self.send_button)
        self.body.addWidget(bottom)
        self.composer.setFocus()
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
        """Keep a modal dialog bound to its original conversation."""
        s = self.state
        if not s or not any(post is msg for post in s.posts):
            return
        generation = s.generation
        payload = dict(s.target or {"global": True}, id=msg["id"])
        if op == "edit":
            text, ok = QInputDialog.getMultiLineText(self, "Edit message", "Message", msg["body"])
            if not ok or text.strip() == msg["body"]:
                return
            if not 1 <= len(text.strip()) <= 4000:
                self.notice("Enter between 1 and 4,000 characters.")
                return
            payload["body"] = text.strip()
        elif not DeleteDialog(self, msg).exec():
            return
        if self.worker and self.state is s and s.generation == generation:
            self.worker.submit(op, payload, generation=generation)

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
        for msg in visible:
            line, entry = panel("card", padding=10)
            entry.setSpacing(4)
            stamp = ""
            if msg["sent"] and self.settings.value("time", True, type=bool):
                stamp = "    ·    " + datetime.fromisoformat(msg["sent"]).astimezone().strftime("%d.%m  %H:%M")
            own = msg["author"] == self.state.user
            header, controls = panel(horizontal=True)
            if msg.get("edited"):
                stamp += "    ·    Edited"
            controls.addWidget(label(msg["author"] + stamp, "online" if own else "muted"), 1)
            entry.addWidget(header)
            body = label(msg["body"])
            if own:
                for part in (line, header, controls.itemAt(0).widget(), body):
                    part.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
                    part.customContextMenuRequested.connect(partial(message_menu, part, msg, self.modify))
            body.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
            entry.addWidget(body)
            rows.addWidget(line)
        rows.addStretch()
        area.setWidget(widget)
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
