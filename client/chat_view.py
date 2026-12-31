"""Conversations, message editing and the member roster."""
from functools import partial

from PyQt6.QtCore import QEvent, Qt
from PyQt6.QtWidgets import QApplication, QWidget

from client.message_actions import DeleteDialog, InlineEdit, message_card, message_menu
from client.text import ROLES
from client.widgets import MESSAGE_THEMES, Composer, button, label, panel, pick_emoji, profile_avatar, scroll


class ChatView:
    """The active DM, channel or global chat. Mixed into Window, which owns the shared state."""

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
        self.cards = {}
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
        """Display plain text, reuse unchanged cards and keep the scroll anchor when prepending."""
        area = self.timeline
        bar = area.verticalScrollBar()
        position = bar.value()
        offset = bar.maximum() - position
        self.older.setVisible(self.state.more)
        visible = [p for p in self.state.posts if not p.get("deleted")]
        show_time = self.settings.value("time", True, type=bool)
        focused = self.editor and self.editor.hasFocus()
        if self.editor and not any(m["id"] == self.editor.message["id"] for m in visible):
            self.editor = None
        board = None
        if not self.cards:
            board, self.rows = panel()
            # Clean messages have no visible box, so their own padding separates them.
            compact, clean = self.settings.value("compact", False, type=bool), self.message_theme() == "clean"
            self.rows.setSpacing((0 if clean else 3) if compact else (4 if clean else 12))
            self.rows.addStretch()
        # Build replacements before removing old cards, which may still hold the editor.
        cards = {}
        for msg in visible:
            editing = bool(self.editor) and msg["id"] == self.editor.message["id"]
            old = self.cards.get(msg["id"])
            keep = old and old[0] is msg and not editing and not old[1]
            cards[msg["id"]] = old if keep else (msg, editing, self.post_card(msg, editing, show_time))
        if not visible:
            text = "No messages yet. Start the conversation!"
            cards[None] = self.cards.get(None) or (None, False, label(text, "muted"))
        for key, old in self.cards.items():
            if cards.get(key) is not old:
                self.rows.removeWidget(old[2])
                old[2].hide()
                old[2].deleteLater()
        for index, (_, _, card) in enumerate(cards.values()):
            if self.rows.itemAt(index).widget() is not card:
                self.rows.insertWidget(index, card)
                if not board:
                    card.show()
        self.cards = cards
        if board:
            area.setWidget(board)
        self.paint_profiles()
        if self.editor:
            self.editor.show()
            if focused:
                self.editor.setFocus()
        # Apply the new height now, so the scroll position below uses the current range.
        QApplication.sendPostedEvents(None, QEvent.Type.LayoutRequest.value)
        bar.setValue(bar.maximum() - offset if older else (position if offset else bar.maximum()))

    def message_theme(self) -> str:
        """Return the saved box theme, or the default if this version does not know it."""
        theme = self.settings.value("message_theme", "clean")
        return theme if theme in MESSAGE_THEMES else "clean"

    def post_card(self, msg: dict, editing: bool, show_time: bool) -> QWidget:
        """Build one message, with the inline editor in place of the text while editing."""
        line, entry = message_card(msg, MESSAGE_THEMES[self.message_theme()][1], 10, show_time)
        if self.state.page == "dm" and not msg.get("encrypted"):
            entry.addWidget(label("Legacy message · not end-to-end encrypted", "muted"))
        if editing:
            entry.addWidget(self.editor)
            if self.editor.isReadOnly():
                entry.addWidget(label("Saving…", "muted"))
                return line
            actions, row = panel(horizontal=True)
            picker = button("😊", lambda: pick_emoji(self.editor, picker))
            picker.setAccessibleName("Choose emoji")
            picker.setToolTip("Choose emoji")
            row.addWidget(picker)
            row.addWidget(label("Shift + Enter for a new line", "muted"), 1)
            row.addWidget(button("Cancel  ·  Esc", self.cancel_edit))
            row.addWidget(button("Save  ·  Enter", self.save_edit, "primary"))
            entry.addWidget(actions)
            return line
        body = label(msg["body"])
        body.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        entry.addWidget(body)
        if msg["author"] == self.state.user:
            for part in (line, *line.findChildren(QWidget)):
                part.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
                part.customContextMenuRequested.connect(partial(message_menu, part, msg, self.modify))
        return line
