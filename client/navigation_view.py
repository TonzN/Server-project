"""Server rail, sidebar and page composition."""
from functools import partial

from PyQt6.QtCore import QSize
from PyQt6.QtWidgets import QFileDialog, QInputDialog, QMenu, QMessageBox, QPushButton, QWidget

from client.widgets import button, decode_icon, encode_icon, label, panel, scroll


class NavigationView:
    """Persistent navigation around the active page. Mixed into Window, which owns the shared state."""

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
