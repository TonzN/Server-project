"""Call controls and the voice channel page."""
from functools import partial

from PyQt6.QtCore import Qt
from PyQt6.QtWidgets import QGridLayout, QWidget

from client.text import ERRORS
from client.widgets import button, label, panel, profile_avatar, voice_icon


class VoiceView:
    """Voice state shown in the sidebar and call page. Mixed into Window, which owns the shared state."""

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
