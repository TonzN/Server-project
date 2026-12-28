"""Small reusable PyQt views, without network dependencies."""
from collections.abc import Callable
from PyQt6.QtCore import Qt
from PyQt6.QtWidgets import (QFrame, QHBoxLayout, QLabel, QPushButton, QScrollArea,
                             QVBoxLayout, QWidget)

STYLE = """
QWidget { color:#e8ebf4; font-family:"Segoe UI"; font-size:14px; }
QWidget#canvas, QDialog, QMessageBox, QInputDialog { background:#191c27; }
QFrame#rail { background:#10121b; }
QFrame#side { background:#141722; }
QFrame#card { background:#232736; border-radius:12px; }
QLabel { background:transparent; }
QLabel#title { font-size:23px; font-weight:700; }
QLabel#brand { font-size:18px; font-weight:700; }
QLabel#muted { color:#a2acc4; font-size:13px; }
QLabel#section { color:#929dbb; font-size:11px; font-weight:700; letter-spacing:1px; }
QLabel#online { color:#67dec1; font-weight:600; }
QLabel#error { color:#ffadaf; background:#402632; padding:8px; border-radius:7px; }
QLabel#avatar { font-weight:700; background:#363c60; color:#ccd5ff; border-radius:17px; }
QPushButton { background:#30364b; border:none; border-radius:8px; padding:9px 13px; font-weight:600; }
QPushButton:hover { background:#414965; }
QPushButton:disabled { color:#82899d; background:#303343; }
QPushButton#primary { background:#6054d9; color:white; }
QPushButton#primary:hover { background:#786bff; }
QPushButton#danger { color:#ffacb3; background:#422833; }
QPushButton#nav, QPushButton#selected { background:transparent; text-align:left; padding:10px; }
QPushButton#nav:hover, QPushButton#selected { background:#2a3046; color:white; }
QPushButton#tile, QPushButton#active { border-radius:16px; padding:0; font-size:16px; }
QPushButton#tile:hover, QPushButton#active { background:#6459e5; color:white; }
QLineEdit { background:#10131e; padding:11px; border:1px solid #32374a; border-radius:9px; selection-background-color:#6159cc; }
QLineEdit:focus { border:1px solid #948bff; }
QScrollArea, QScrollArea > QWidget > QWidget { background:transparent; border:none; }
QScrollBar:vertical { width:7px; background:transparent; }
QScrollBar::handle:vertical { background:#40465d; border-radius:3px; min-height:30px; }
QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical { height:0px; }
"""


def label(text: str, style: str = "") -> QLabel:
    """Always treat user content as plain text."""
    widget = QLabel(str(text))
    widget.setTextFormat(Qt.TextFormat.PlainText)
    widget.setObjectName(style)
    widget.setWordWrap(True)
    return widget


def button(text: str, callback: Callable, style: str = "") -> QPushButton:
    """Adapt Qt's checked argument to a parameterless command."""
    widget = QPushButton(text.replace("&", "&&"))
    widget.setObjectName(style)
    widget.setCursor(Qt.CursorShape.PointingHandCursor)
    widget.clicked.connect(lambda _: callback())
    return widget


def panel(style: str = "", horizontal: bool = False, padding: int = 0) -> tuple:
    """Create a named container with consistent spacing."""
    widget = QFrame()
    widget.setObjectName(style)
    layout = QHBoxLayout(widget) if horizontal else QVBoxLayout(widget)
    layout.setContentsMargins(padding, padding, padding, padding)
    layout.setSpacing(8)
    return widget, layout


def scroll(content: QWidget) -> QScrollArea:
    """Keep long lists accessible without growing the application window."""
    area = QScrollArea()
    area.setWidgetResizable(True)
    area.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
    area.setWidget(content)
    return area


def card(title: str, detail: str, actions: list) -> QWidget:
    """Render a list entry with optional actions."""
    row, line = panel("card", True, 13)
    avatar = label(title[:1].upper(), "avatar")
    avatar.setFixedSize(34, 34)
    avatar.setAlignment(Qt.AlignmentFlag.AlignCenter)
    line.addWidget(avatar)
    info, stack = panel()
    stack.setSpacing(2)
    stack.addWidget(label(title, "brand"))
    if detail:
        stack.addWidget(label(detail, "online" if detail == "Online" else "muted"))
    line.addWidget(info, 1)
    for action in actions:
        line.addWidget(button(*action))
    return row
