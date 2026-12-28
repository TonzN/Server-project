"""Run with python -m unittest client.test_auth -v. No server connection is made."""
import os
import unittest
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PyQt6.QtCore import Qt
from PyQt6.QtTest import QTest
from PyQt6.QtWidgets import QApplication, QLineEdit, QPushButton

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
