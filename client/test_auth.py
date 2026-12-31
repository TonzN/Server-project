"""Run with python -m unittest client.test_auth -v. No server connection is made."""
import os
import shutil
import tempfile
import unittest
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PyQt6.QtCore import QEvent, QObject, QPoint, QSettings, Qt
from PyQt6.QtTest import QTest
from PyQt6.QtWidgets import QApplication, QComboBox, QLabel, QLineEdit, QPushButton, QWidget

from client.state import State
from client.window import Window


class AuthTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        """Share one Qt application for the form tests."""
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self) -> None:
        """Replace the network worker before interacting with the window."""
        worker = patch("client.window.Worker")
        self.worker = worker.start()
        self.addCleanup(worker.stop)
        self.window = Window()
        self.window.show()
        self.app.processEvents()
        self.addCleanup(self.window.deleteLater)

    def click(self, title: str) -> None:
        """Click one action on the active page."""
        buttons = self.window.centralWidget().findChildren(QPushButton)
        match, = [btn for btn in buttons if btn.text() == title]
        QTest.mouseClick(match, Qt.MouseButton.LeftButton)
        self.app.processEvents()

    def test_back(self) -> None:
        """Menu choices never submit credentials, and Back clears form values."""
        self.assertFalse(self.window.centralWidget().findChildren(QLineEdit))
        self.click("Create account")
        self.window.password.setText("fixture")
        self.click("Back")
        self.click("Log in")
        self.assertEqual(self.window.password.text(), "")
        self.assertEqual(len(self.window.centralWidget().findChildren(QLineEdit)), 2)
        self.worker.assert_not_called()

    def test_dm_safety(self) -> None:
        """Label old plaintext and never show a delayed fingerprint for another peer."""
        w = self.window
        w.worker = self.worker.return_value
        w.state = State("ada")
        w.navigate("dm", user="bob")
        w.state.posts = [dict(author="bob", body="fixture", id=1, sent=None),
                         dict(author="ada", body="second", id=2, sent=None, encrypted=True)]
        w.show_posts(False)
        labels = [row.text() for row in w.timeline.widget().findChildren(QLabel)]
        self.assertEqual(labels.count("Legacy message · not end-to-end encrypted"), 1)
        self.click("Safety number")
        generation = w.state.generation
        w.worker.submit.assert_called_with("safety_number", {"user": "bob"}, generation=generation)
        info = dict(op="safety_number", data={"number": "12345" * 12}, generation=generation)
        with patch("client.window.QMessageBox.information") as dialog:
            w.reply(info)
            self.assertIn("12345 12345", dialog.call_args.args[2])
            w.navigate("dm", user="cy")
            w.reply(info)
            dialog.assert_called_once()

    def test_edit_delete(self) -> None:
        """Offer controls only on live own posts and require deletion confirmation."""
        w = self.window
        w.worker = self.worker.return_value
        w.state = State("ada")
        w.navigate("global")
        w.state.posts = [dict(author=user, body="fixture", id=i, sent=None, deleted=i == 3)
                         for i, user in enumerate(["ada", "bob", "ada"], 1)]
        w.show_posts(False)
        self.app.processEvents()
        w.worker.submit.reset_mock()
        from PyQt6.QtWidgets import QMenu
        from client.message_actions import DeleteDialog
        self.assertFalse(any(b.text() in ("Edit", "Delete") for b in w.timeline.findChildren(QPushButton)))
        self.assertEqual(len([x for x in w.timeline.findChildren(QLabel) if x.text() == "fixture"]), 2)
        own = next(x for x in w.timeline.findChildren(QLabel) if x.text() == "fixture"
                   and x.contextMenuPolicy() == Qt.ContextMenuPolicy.CustomContextMenu)

        def choose(text: str) -> None:
            """Use the real context menu."""
            own.customContextMenuRequested.emit(own.rect().center())
            self.app.processEvents()
            menu = next(m for m in w.findChildren(QMenu) if m.isVisible())
            item = next(a.defaultWidget() for a in menu.actions() if a.defaultWidget().text() == text)
            item.click()

        choose("Edit message")
        self.assertTrue(w.timeline.isAncestorOf(w.editor))
        self.assertEqual(w.editor.toPlainText(), "fixture")
        QTest.keyClick(w.editor, Qt.Key.Key_Return, Qt.KeyboardModifier.ShiftModifier)
        self.assertEqual(w.editor.toPlainText(), "fixture\n")
        w.show_posts(False)
        self.assertEqual(w.editor.toPlainText(), "fixture\n")
        QTest.keyClick(w.editor, Qt.Key.Key_Escape)
        self.assertIsNone(w.editor)
        w.worker.submit.assert_not_called()
        w.modify("edit", w.state.posts[0])
        w.editor.setPlainText("change")
        QTest.keyClick(w.editor, Qt.Key.Key_Return)
        w.worker.submit.assert_called_once_with("edit", {"global": True, "id": 1, "body": "change"},
                                                generation=w.state.generation, editing=1)
        w.receive("denied", dict(op="edit", code="rate_limited", generation=w.state.generation, editing=1))
        self.assertFalse(w.editor.isReadOnly())
        self.assertEqual(w.editor.toPlainText(), "change")
        w.cancel_edit()
        own = next(x for x in w.timeline.findChildren(QLabel) if x.text() == "fixture"
                   and x.contextMenuPolicy() == Qt.ContextMenuPolicy.CustomContextMenu)
        with patch.object(DeleteDialog, "exec", return_value=0):
            choose("Delete message")
        self.assertEqual(w.worker.submit.call_count, 1)
        with patch.object(DeleteDialog, "exec", return_value=1):
            choose("Delete message")
        w.worker.submit.assert_called_with("delete", {"global": True, "id": 1}, generation=w.state.generation)
        w.receive("social_event", {"event": "changed", "public": True, "id": 1})
        w.worker.submit.assert_called_with("global_history", {"before": 2}, generation=w.state.generation,
                                           changed=1)
        w.reply(dict(op="global_history", changed=1, generation=w.state.generation, data={"posts": []}))
        self.assertFalse(any(row["id"] == 1 for row in w.state.posts))

    def test_edit_refresh(self) -> None:
        """Presence sync keeps a draft local to its conversation until acknowledged."""
        w = self.window
        w.worker = self.worker.return_value
        w.state = State("ada")
        w.navigate("global")
        msg = dict(id=7, author="ada", body="original", sent="2026-12-29T01:05:00+01:00")
        w.state.posts = [msg]
        w.show_posts(False)
        w.modify("edit", msg)
        w.editor.setPlainText("revised")
        w.reply(dict(op="sync", data=dict(spaces=[], links=[], invites=[dict(id=42)])))
        self.app.processEvents()
        self.assertTrue(w.timeline.isAncestorOf(w.editor))
        self.assertEqual(w.editor.toPlainText(), "revised")
        self.click("Save  ·  Enter")
        w.reply(dict(op="edit", editing=7, generation=w.state.generation, data=dict(id=7, public=True)))
        self.assertIsNone(w.editor)
        w.modify("edit", msg)
        w.navigate("friends")
        self.assertIsNone(w.editor)

    def test_space_settings(self) -> None:
        """Show presence, request a changed icon once and target a stable channel ID."""
        from client.widgets import decode_icon, encode_icon
        from PyQt6.QtGui import QImage
        from tempfile import TemporaryDirectory
        with TemporaryDirectory() as folder:
            image = QImage(160, 90, QImage.Format.Format_RGB32)
            image.fill(Qt.GlobalColor.blue)
            path = folder + "/picture.png"
            self.assertTrue(image.save(path))
            encoded = encode_icon(path)
        self.assertEqual(len(encoded), 12288)
        self.assertFalse(decode_icon(encoded).isNull())
        with self.assertRaises(ValueError):
            decode_icon("bad")
        w = self.window
        w.worker = self.worker.return_value
        space = dict(id=5, kind="server", role="owner", name="Club", icon_version=2,
                     members=[dict(name="ada", role="owner", online=True),
                              dict(name="bob", role="member", online=False)],
                     channels=[dict(id=8, name="general")], pending=[])
        w.state = State("ada", spaces=[space])
        w.navigate("channel", channel=8)
        w.worker.submit.assert_any_call("get_icon", {"space": 5})
        w.reply(dict(op="get_icon", data=dict(icon=encoded, icon_version=2)))
        self.assertFalse(w.tiles[5, 2].icon().isNull())
        self.assertEqual(len(w.member_panel.findChildren(QLabel, "presence")), 2)
        self.assertFalse(any(x.text() in ("Online", "Offline") for x in w.member_panel.findChildren(QLabel)))
        w.update_profiles({"avatars": {"bob": 1}})
        w.paint_profiles()
        w.worker.submit.assert_called_with("get_avatars", {"names": ["bob"]})
        w.reply(dict(op="get_avatars", data={"avatars": {"bob": [1, encoded]}}))
        photo = next(x for x in w.member_panel.findChildren(QLabel, "avatar") if x.property("profileName") == "bob")
        self.assertFalse(photo.pixmap().isNull())
        w.update_profiles({"avatars": {}})
        w.paint_profiles()
        self.assertEqual(photo.text(), "BO")
        w.composer.setText("draft")
        self.click("Members  ·  2")
        self.assertTrue(w.member_panel.isHidden())
        self.assertEqual(w.composer.text(), "draft")
        w.worker.submit.reset_mock()
        w.render()
        self.assertTrue(w.member_panel.isHidden())
        self.click("Members  ·  2")
        self.assertFalse(w.member_panel.isHidden())
        self.assertFalse(any(call.args[0] == "get_icon" for call in w.worker.submit.call_args_list))
        menu = next(b.menu() for b in w.centralWidget().findChildren(QPushButton) if b.text() == "Server settings")
        with patch("client.window.QInputDialog.getText", return_value=("routes", True)):
            menu.actions()[-1].menu().actions()[0].trigger()
        w.worker.submit.assert_called_with("rename_channel", dict(space=5, channel=8, name="routes"))
        space["role"] = "admin"
        admin = w.space_options(space)
        self.assertEqual([a.text() for a in admin.menu().actions()], ["Rename channel"])
        space["role"] = "member"
        w.render()
        self.assertFalse(any(b.text() == "Server settings" for b in w.centralWidget().findChildren(QPushButton)))

    def test_member_order(self) -> None:
        """Rank takes priority over presence, then sort online members first."""
        w = self.window
        w.worker = self.worker.return_value
        members = [dict(name=name, role=role, online=online) for name, role, online in [
            ("Ada", "member", False), ("Bob", "member", True), ("Cy", "admin", True), ("Dee", "owner", False)]]
        w.state = State("Bob", spaces=[dict(id=1, name="Tower", kind="server", role="member",
                                            members=members, channels=[dict(id=7, name="maps")])])
        w.navigate("channel", channel=7)
        self.app.processEvents()
        names = [x.property("profileName") for x in w.member_panel.findChildren(QLabel, "avatar")]
        self.assertEqual(names, ["Dee", "Cy", "Bob", "Ada"])
        self.assertEqual(w.member_panel.mapTo(w.centralWidget(), w.member_panel.rect().topRight()).x(),
                         w.centralWidget().rect().right())

    def test_profile_settings(self) -> None:
        """Require confirmation and send only the signed-in user's new picture."""
        from PyQt6.QtWidgets import QMessageBox
        w = self.window
        w.worker = self.worker.return_value
        w.state = State("ada")
        w.update_profiles({"avatars": {}})
        w.navigate("settings")
        texts = [row.text() for row in w.centralWidget().findChildren(QLabel)]
        self.assertFalse(any(w.url in text or "Server 4" in text for text in texts))
        account = w.centralWidget().findChild(QWidget, "myAccount")
        self.assertEqual(account.findChild(QLabel, "avatar").property("profileName"), "ada")
        encoded = "A" * 12288
        with patch("client.navigation_view.QFileDialog.getOpenFileName", return_value=("test.png", "")), \
                patch("client.navigation_view.encode_icon", return_value=encoded), \
                patch.object(QMessageBox, "exec", side_effect=[QMessageBox.StandardButton.Cancel,
                                                             QMessageBox.StandardButton.Save]):
            self.click("Choose picture")
            w.worker.submit.assert_not_called()
            self.click("Choose picture")
            w.worker.submit.assert_called_once_with("set_avatar", {"icon": encoded})
        w.reply(dict(op="sync", data=dict(avatars={"ada": 1}, spaces=[], invites=[], links=[])))
        with patch.object(QMessageBox, "question", return_value=QMessageBox.StandardButton.Yes):
            self.click("Remove")
        w.worker.submit.assert_called_with("set_avatar", {"icon": None})

    def test_emoji(self) -> None:
        """Insert standard aliases and picker results without overwriting adjacent text."""
        from PyQt6.QtWidgets import QListWidget
        w = self.window
        w.worker = self.worker.return_value
        w.state = State("ada")
        w.navigate("global")
        QTest.keyClicks(w.composer, ":smile::heart: :not_an_emoji:")
        self.assertEqual(w.composer.text(), "😄❤️ :not_an_emoji:")
        w.composer.setText("🔥 end")
        w.composer.setCursorPosition(2)
        QTest.keyClicks(w.composer, ":thumbsup:")
        self.assertEqual(w.composer.text(), "🔥👍 end")
        w.composer.picker.click()
        self.app.processEvents()
        popup = self.app.activePopupWidget()
        search = popup.findChild(QLineEdit)
        search.setText("rocket")
        grid = popup.findChild(QListWidget)
        self.assertEqual(grid.currentItem().text(), "🚀")
        QTest.keyClick(search, Qt.Key.Key_Return)
        self.assertEqual(w.composer.text(), "🔥👍🚀 end")
        msg = dict(id=1, body="hello ", author="ada", sent=None)
        w.state.posts = [msg]
        w.modify("edit", msg)
        QTest.keyClicks(w.editor, ":smile:")
        self.assertEqual(w.editor.toPlainText(), "hello 😄")

    def test_notifications(self) -> None:
        """A hidden chat stays unread and a visible one only acknowledges loaded rows."""
        w = self.window
        w.worker = self.worker.return_value
        w.state = State("ada")
        data = dict(links=[], invites=[], spaces=[], unread={"global": [1, 7]})
        with patch.object(w, "notify") as notice:
            w.receive("ready", data)
            notice.assert_not_called()
            w.reply(dict(op="sync", data=dict(data, unread={"global": [2, 8]})))
            notice.assert_called_once_with("New message")
            self.click("#   Global chat  ·  2")
            w.state.posts = [dict(id=7, body="fixture", sent=None, author="bob")]
            w.show_posts(False)
            w.worker.submit.reset_mock()
            w.hide()
            w.mark_visible()
            w.worker.submit.assert_not_called()
            w.show()
            self.app.processEvents()
            with patch.object(w, "isActiveWindow", return_value=True):
                w.mark_visible()
                w.mark_visible()
            w.worker.submit.assert_called_once_with("mark_read", {"global": True, "id": 7},
                                                    stream="global", mid=7)
            w.refresh.stop()
            w.reply(dict(op="mark_read", data={}, stream="global", mid=7))
            w.mark_visible()
            w.worker.submit.assert_called_once()
            self.assertTrue(w.refresh.isActive())  # Message 8 arrived meanwhile.
            w.refresh.stop()
            w.reply(dict(op="mark_read", data={}, stream="global", mid=8))
            self.assertFalse(w.refresh.isActive())
            self.assertEqual(w.state.unread, {})

    def test_busy_chat(self) -> None:
        """A burst of messages costs one sync and one history page, not several of each."""
        w = self.window
        w.worker = self.worker.return_value
        w.state = State("ada")
        w.navigate("global")
        data = dict(links=[], invites=[], spaces=[], unread={})
        post = dict(id=1, body="fixture", sent=None, author="bob")
        page = dict(op="global_history", older=False, generation=w.state.generation)
        w.receive("reply", dict(page, data=dict(posts=[post], more=False)))
        w.worker.submit.reset_mock()
        w.reply(dict(op="sync", data=data))
        w.worker.submit.assert_not_called()
        w.sync()
        for _ in range(5):
            w.receive("chat", {})
        self.assertGreater(w.refresh.remainingTime(), 500)
        w.worker.submit.assert_called_once_with("sync")
        w.worker.submit.reset_mock()
        w.reply(dict(op="sync", data=dict(data, unread={"global": [5, 6]})))
        w.worker.submit.assert_called_once_with("global_history", {}, generation=w.state.generation, older=False)
        w.receive("denied", dict(page, code="rate_limited"))
        self.assertTrue(w.state.behind())

    def test_message_theme(self) -> None:
        """Clean boxes match the chat, hover lights one message and the choice is saved."""
        w = self.window
        w.worker = self.worker.return_value
        folder = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, folder, ignore_errors=True)
        w.settings = QSettings(os.path.join(folder, "fixture.ini"), QSettings.Format.IniFormat)
        w.state = State("ada")

        def colors(theme: str | None = None) -> list:
            """Return the background of a message at rest and under the pointer."""
            if theme:
                w.navigate("settings")
                box = next(b for b in w.centralWidget().findChildren(QComboBox)
                           if b.accessibleName() == "Message box theme")
                box.setCurrentIndex(box.findData(theme))
                box.activated.emit(box.currentIndex())
            w.navigate("global")
            w.state.posts = [dict(id=i, author="bob", body="fixture", sent=None) for i in (1, 2)]
            w.show_posts(False)
            self.app.processEvents()
            card, other = w.cards[1][2], w.cards[2][2]
            shades = []
            for target in (w.composer, card.findChildren(QLabel)[-1]):
                QTest.mouseMove(target)
                QTest.qWait(30)
                image = w.grab().toImage()
                shades.append(image.pixelColor(card.mapTo(w, card.rect().bottomRight() - QPoint(20, 4))).name())
            self.assertEqual(image.pixelColor(other.mapTo(w, other.rect().bottomRight() - QPoint(20, 4))).name(),
                             shades[0])
            return shades

        self.assertEqual(colors(), ["#191c27", "#222636"])
        self.assertEqual(colors("filled"), ["#232736", "#2b3044"])
        self.assertEqual(w.settings.value("message_theme"), "filled")
        self.assertEqual(colors("outlined"), ["#191c27", "#222636"])
        w.settings.setValue("message_theme", "unknown")
        self.assertEqual(colors()[0], "#191c27")

    def test_card_reuse(self) -> None:
        """Only new and changed messages are drawn again, in order, with the scroll anchor kept."""
        w = self.window
        w.worker = self.worker.return_value
        w.state = State("ada")
        w.navigate("global")

        def show(first: int, last: int, older: bool = False, **changed: str) -> dict:
            """Deliver a page of equal but separate message objects."""
            posts = [dict(id=i, author="ada", sent=None, body=changed.get(f"m{i}", f"text {i}"))
                     for i in range(first, last + 1)]
            w.reply(dict(op="global_history", older=older, generation=w.state.generation,
                         data=dict(posts=posts, more=True)))
            self.app.processEvents()
            return {key: card[2] for key, card in w.cards.items()}

        def drawn() -> list:
            """Read message text from top to bottom."""
            return [w.rows.itemAt(i).widget().findChildren(QLabel)[-1].text() for i in range(w.rows.count() - 1)]

        bar = w.timeline.verticalScrollBar()
        before = show(21, 60)
        self.assertEqual(bar.value(), bar.maximum())
        self.assertGreater(bar.maximum(), 0)
        after = show(21, 61, m30="edited")
        self.assertEqual({k for k in before if before[k] is not after[k]}, {30})
        self.assertEqual(drawn(), ["edited" if i == 30 else f"text {i}" for i in range(21, 62)])
        self.assertEqual(bar.value(), bar.maximum())
        bar.setValue(0)
        top = after[21].mapTo(w.timeline, after[21].rect().topLeft()).y()
        w.reply(dict(op="global_history", older=True, generation=w.state.generation, data=dict(
            posts=[dict(id=i, author="ada", sent=None, body=f"text {i}") for i in range(1, 21)], more=False)))
        self.app.processEvents()
        self.assertEqual(len(drawn()), 61)
        self.assertAlmostEqual(after[21].mapTo(w.timeline, after[21].rect().topLeft()).y(), top, delta=60)
        w.modify("edit", w.state.posts[-1])
        self.assertTrue(w.timeline.isAncestorOf(w.editor))
        w.cancel_edit()
        self.assertEqual(len(drawn()), 61)

    def test_sidebar(self) -> None:
        """The rail stays visible, home controls return only outside the space."""
        w = self.window
        w.worker = self.worker.return_value
        w.state = State("ada", spaces=[
            dict(id=i, name=name, kind=kind, role="owner", members=[dict(name="ada", role="owner")],
                 pending=[], channels=[dict(id=i, name="general")])
            for i, name, kind in [(1, "Wizard Tower", "server"), (2, "Study", "group")]
        ])

        def texts() -> set[str]:
            """Collect labels and actions from the current page only."""
            return {widget.text() for cls in (QLabel, QPushButton)
                    for widget in w.centralWidget().findChildren(cls)}

        popups = []

        class ShowObserver(QObject):
            def eventFilter(self, obj: QObject, event: QEvent) -> bool:
                """Catch even a single show event before the roster is embedded."""
                if (event.type() == QEvent.Type.Show and isinstance(obj, QWidget)
                        and obj.isWindow() and obj.objectName() == "memberList"):
                    popups.append(obj.objectName())
                return False

        observer = ShowObserver()
        self.app.installEventFilter(observer)
        self.addCleanup(self.app.removeEventFilter, observer)
        w.render()
        self.assertNotIn("Servers", texts())
        home = {"Friends", "Group chats", "DIRECT MESSAGES", "Settings", "#   Global chat"}
        for group in (False, True, False):
            if group:
                self.click("Group chats")
                self.click("Open")
            else:
                self.click("WI")
            self.assertTrue({"S4", "WI", "+"} <= texts())
            self.assertFalse(home & texts())
            self.assertEqual("TEXT CHANNELS" in texts(), not group)
            self.assertEqual("Chat" in texts(), group)
            self.assertEqual(popups, [])
            self.assertTrue(w.member_panel.isVisible())
            self.assertGreater(w.member_panel.mapToGlobal(w.member_panel.rect().topLeft()).x(),
                               w.timeline.mapToGlobal(w.timeline.rect().topRight()).x())
            width = w.timeline.width()
            self.click("Members  ·  1")
            self.assertEqual(w.state.page, "channel")
            self.assertFalse(w.member_panel.isVisible())
            self.assertGreater(w.timeline.width(), width)
            self.click("Members  ·  1")
            self.assertTrue(w.member_panel.isVisible())
            self.click("Manage members")
            self.assertEqual(w.state.page, "members")
            self.assertFalse(home & texts())
            self.click("S4")
            self.assertTrue(home <= texts())

    def test_register(self) -> None:
        """Registration requires a match and cannot invoke the login action."""
        self.click("Create account")
        w = self.window
        w.username.setText("ada")
        w.password.setText("fixture")
        QTest.keyClick(w.password, Qt.Key.Key_Return)
        self.assertTrue(w.confirm_password.hasFocus())
        w.confirm_password.setText("different")
        self.click("Create account")
        self.worker.assert_not_called()
        self.assertEqual(w.alert.text(), "Passwords do not match.")
        w.password.setText("abc")
        w.confirm_password.setText("abc")
        self.click("Create account")
        self.worker.assert_not_called()
        self.assertEqual(w.alert.text(), "Use at least 4 characters in your password.")
        w.password.setText("fixture")
        w.confirm_password.setText("fixture")
        QTest.keyClick(w.confirm_password, Qt.Key.Key_Return)
        self.worker.assert_called_once_with(w.url, "ada", "fixture", True)
        w.receive("closed", {"code": "registration"})
        w.done()
        self.assertTrue(w.registering)
        self.assertEqual(w.username.text(), "ada")
        self.assertEqual(w.confirm_password.text(), "")

    def test_login(self) -> None:
        """Enter logs in once and failed authentication stays on the login form."""
        self.click("Log in")
        w = self.window
        w.username.setText("ada")
        QTest.keyClick(w.username, Qt.Key.Key_Return)
        self.assertTrue(w.password.hasFocus())
        w.password.setText("fixture")
        QTest.keyClick(w.password, Qt.Key.Key_Return)
        w.start()
        self.worker.assert_called_once_with(w.url, "ada", "fixture", False)
        w.receive("closed", {"code": "login"})
        w.done()
        self.assertIs(w.registering, False)
        self.assertEqual(w.alert.text(), "Incorrect username or password.")
