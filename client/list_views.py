"""Friends, requests, groups, members and settings pages."""
from functools import partial

from PyQt6.QtWidgets import QCheckBox, QComboBox, QPushButton

from client.text import ROLES
from client.voice_settings import VoiceSettings
from client.widgets import MESSAGE_THEMES, button, card, label, panel, scroll


class ListViews:
    """Pages built from rows of cards. Mixed into Window, which owns the shared state."""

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
            rows.addWidget(label("Message box theme", "section"))
            themes = QComboBox()
            themes.setAccessibleName("Message box theme")
            for key, (text, _) in MESSAGE_THEMES.items():
                themes.addItem(text, key)
            themes.setCurrentIndex(themes.findData(self.message_theme()))
            themes.activated.connect(lambda index: self.settings.setValue("message_theme", themes.itemData(index)))
            rows.addWidget(themes)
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
