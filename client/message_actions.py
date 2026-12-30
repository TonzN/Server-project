"""Private message preview and contextual chat controls."""
from datetime import datetime
from functools import partial
from typing import Callable

from PyQt6.QtCore import QPoint, Qt, pyqtSignal
from PyQt6.QtWidgets import (QApplication, QDialog, QMenu, QPlainTextEdit, QVBoxLayout, QWidget,
                             QWidgetAction)

from client.widgets import button, expand_emoji, label, panel, profile_avatar, scroll


def message_card(message: dict, style: str, padding: int, show_time: bool) -> tuple:
    """Keep sender identity and local time consistent in the timeline and preview."""
    card, preview = panel(style, True, padding)
    avatar = profile_avatar(message["author"])
    preview.addWidget(avatar, 0, Qt.AlignmentFlag.AlignTop)
    content, body = panel()
    body.setSpacing(4)
    name, meta = panel(horizontal=True)
    meta.addWidget(label(message["author"][:26], "online"))
    if show_time and message.get("sent"):
        stamp = datetime.fromisoformat(message["sent"]).astimezone()
        meta.addWidget(label(stamp.strftime("%d %b, %H:%M"), "muted"))
    if message.get("edited"):
        meta.addWidget(label("Edited", "muted"))
    meta.addStretch()
    body.addWidget(name)
    preview.addWidget(content, 1)
    return card, body


class InlineEdit(QPlainTextEdit):
    """Keep multiline editing and keyboard shortcuts inside the selected message."""

    save = pyqtSignal()
    cancel = pyqtSignal()

    def __init__(self, message: dict, generation: int) -> None:
        """Start at the end of the original plain text."""
        super().__init__()
        self.message = message
        self.generation = generation
        self.setAccessibleName("Edit message")
        self.setStyleSheet("background:#141722; border:1px solid #948bff; border-radius:8px; padding:6px;")
        self.setTabChangesFocus(True)
        self.setPlainText(message["body"])
        self.moveCursor(self.textCursor().MoveOperation.End)
        self.blockCountChanged.connect(self.fit_lines)
        self.fit_lines()

    def fit_lines(self) -> None:
        """Show up to six lines before scrolling."""
        self.setFixedHeight(26 + self.fontMetrics().lineSpacing() * min(6, self.blockCount()))

    def keyPressEvent(self, event: object) -> None:
        """Enter saves, Shift+Enter inserts a line and Escape cancels."""
        if event.key() == Qt.Key.Key_Escape:
            self.cancel.emit()
        elif event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter) and not event.modifiers():
            self.save.emit()
        else:
            super().keyPressEvent(event)
            if event.text() == ":" and not self.isReadOnly():
                expand_emoji(self)


class DeleteDialog(QDialog):
    def __init__(self, parent: QWidget, message: dict, show_time: bool = True) -> None:
        """Preview the selected post without interpreting user text as markup."""
        super().__init__(parent, Qt.WindowType.Dialog | Qt.WindowType.FramelessWindowHint)
        self.setWindowTitle("Delete message")
        self.setFixedWidth(472)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        surface, layout = panel("deleteSurface", padding=23)
        surface.setStyleSheet("""
            QFrame#deleteSurface {background:#232633;border:1px solid #424658;border-radius:16px;}
            QFrame#preview {background:#191c27;border-radius:10px;}
            QPushButton#confirm {background:#cd344e;color:white;}
            QPushButton#confirm:hover {background:#ed455e;}
            QPushButton#close {background:transparent;color:#a2acc4;font-size:22px;padding:0;}
            QPushButton#close:hover {color:white;}
        """)
        outer.addWidget(surface)
        heading, top = panel(horizontal=True)
        top.addWidget(label("Delete message?", "title"), 1)
        close = button("×", self.reject, "close")
        close.setAccessibleName("Close")
        close.setFixedSize(28, 28)
        top.addWidget(close)
        layout.addWidget(heading)
        layout.addWidget(label("This will remove the message for everyone. You can’t undo this.", "muted"))
        layout.addSpacing(8)
        card, body = message_card(message, "preview", 14, show_time)
        text = label(message["body"])
        area = scroll(text)
        area.setFixedHeight(min(144, max(25, text.heightForWidth(320) + 6)))
        body.addWidget(area)
        layout.addWidget(card)
        layout.addSpacing(12)
        footer, actions = panel(horizontal=True)
        cancel = button("Cancel", self.reject)
        confirm = button("Delete", self.accept, "confirm")
        for item in (cancel, confirm):
            item.setFixedHeight(40)
            actions.addWidget(item, 1)
        layout.addWidget(footer)
        cancel.setDefault(True)
        cancel.setFocus()


def message_menu(widget: QWidget, message: dict, change: Callable, point: QPoint) -> None:
    """Show actions on demand, including a red destructive action."""
    menu = QMenu(widget.window())
    menu.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
    menu.setStyleSheet("""
        QMenu {background:#151824;border:1px solid #383f53;padding:5px;}
        QPushButton {background:transparent;text-align:left;padding:8px 14px;min-width:130px;}
        QPushButton:hover {background:#393f57;}
        QPushButton#remove {color:#ff7889;}
        QPushButton#remove:hover {background:#592538;color:#ffacb3;}
    """)

    def choose(action: str) -> None:
        """Dismiss the popup before opening a modal dialog."""
        menu.close()
        if action == "copy":
            QApplication.clipboard().setText(message["body"])
        else:
            change(action, message)

    for op, title in [("edit", "Edit message"), ("copy", "Copy text"), ("delete", "Delete message")]:
        action = QWidgetAction(menu)
        action.setDefaultWidget(button(title, partial(choose, op), "remove" if op == "delete" else ""))
        menu.addAction(action)
    menu.popup(widget.mapToGlobal(point))
