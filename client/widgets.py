"""Small reusable PyQt views, without network dependencies."""
import base64
import re
import emoji
from collections.abc import Callable
from PyQt6.QtCore import QPoint, QSize, Qt
from PyQt6.QtGui import QIcon, QImage, QImageReader, QPainter, QPainterPath, QPixmap
from PyQt6.QtSvg import QSvgRenderer
from PyQt6.QtWidgets import (QFrame, QHBoxLayout, QLabel, QLineEdit, QListWidget,
                             QListWidgetItem, QPlainTextEdit, QPushButton, QScrollArea,
                             QVBoxLayout, QWidget)

# Stored key, name in Settings and frame style. Same keys as THEMES in ios/app.js.
MESSAGE_THEMES = {"clean": ("Clean", "messageClean"), "filled": ("Filled", "messageFilled"),
                  "outlined": ("Outlined", "messageOutlined")}

STYLE = """
QWidget { color:#e8ebf4; font-family:"Segoe UI"; font-size:14px; }
QWidget#canvas, QDialog, QMessageBox, QInputDialog { background:#191c27; }
QFrame#rail { background:#10121b; }
QFrame#side { background:#141722; }
QFrame#memberList { background:#141722; border-left:1px solid #292d3c; }
QFrame#memberRow:hover { background:#232736; border-radius:7px; }
QFrame#voiceTile { background:#282d40; border:2px solid #323952; border-radius:14px; }
QFrame#speaking { background:#243b3e; border:2px solid #50dfad; border-radius:14px; }
QFrame#callBar { background:#202433; border:1px solid #303549; border-radius:11px; }
QFrame#callLine { background:#34394b; }
QPushButton#voiceAction { background:transparent; padding:0; border-radius:6px; }
QPushButton#voiceAction:hover { background:#383f55; }
QPushButton#callTitle { color:#62e0b0; background:transparent; padding:0; text-align:left; font-size:13px; }
QPushButton#callTitle:hover { text-decoration:underline; }
QLabel#callChannel { color:#b5bdd5; font-size:12px; }
QFrame#card { background:#232736; border-radius:12px; }
QFrame#messageClean { background:transparent; border-radius:10px; }
QFrame#messageFilled { background:#232736; border-radius:12px; }
QFrame#messageOutlined { background:transparent; border:1px solid #343a4e; border-radius:12px; }
QFrame#messageClean:hover, QFrame#messageOutlined:hover { background:#222636; }
QFrame#messageFilled:hover { background:#2b3044; }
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
QComboBox { background:#10131e; padding:9px 11px; border:1px solid #32374a; border-radius:9px; }
QComboBox:focus { border:1px solid #948bff; }
QComboBox QAbstractItemView { background:#151824; border:1px solid #383f53; selection-background-color:#414965; }
QMenu { background:#151824; border:1px solid #383f53; padding:5px; }
QMenu::item { padding:8px 18px; border-radius:5px; }
QMenu::item:selected { background:#414965; }
QScrollArea, QScrollArea > QWidget > QWidget { background:transparent; border:none; }
QScrollBar:vertical { width:7px; background:transparent; }
QScrollBar::handle:vertical { background:#40465d; border-radius:3px; min-height:30px; }
QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical { height:0px; }
"""


def expand_emoji(field: QLineEdit | QPlainTextEdit) -> None:
    """Replace just the completed shortcode, accounting for UTF-16 Qt cursor offsets."""
    single = isinstance(field, QLineEdit)
    if single:
        offset = field.cursorPosition()
        prefix = field.text().encode("utf-16-le")[:offset * 2].decode("utf-16-le", "ignore")
    else:
        cursor = field.textCursor()
        cursor.movePosition(cursor.MoveOperation.StartOfBlock, cursor.MoveMode.KeepAnchor)
        prefix = cursor.selectedText()
    match = re.search(r":[\w+&’'!.,-]+:$", prefix)
    if not match:
        return
    code = match.group()
    glyph = emoji.emojize(code, language="alias")
    if glyph == code:
        return
    length = len(code.encode("utf-16-le")) // 2
    if single:
        field.setSelection(offset - length, length)
        field.insert(glyph)
    else:
        cursor = field.textCursor()
        cursor.setPosition(cursor.position() - length, cursor.MoveMode.KeepAnchor)
        cursor.insertText(glyph)
        field.setTextCursor(cursor)


class Composer(QLineEdit):
    """Place the standard emoji selector inside the right edge of the composer."""

    def __init__(self) -> None:
        """Leave room for the picker without overlapping typed text."""
        super().__init__()
        self.setTextMargins(0, 0, 36, 0)
        self.picker = button("😊", lambda: pick_emoji(self, self.picker))
        self.picker.setParent(self)
        self.picker.setAccessibleName("Choose emoji")
        self.picker.setToolTip("Choose emoji")
        self.picker.setFixedSize(34, 32)
        self.picker.setStyleSheet("QPushButton {background:transparent;padding:0;font-size:20px;}"
                                  "QPushButton:hover {background:#363c60;}")

    def resizeEvent(self, event: object) -> None:
        """Follow the field as the window changes width."""
        super().resizeEvent(event)
        self.picker.move(self.width() - 42, (self.height() - 32) // 2)

    def keyPressEvent(self, event: object) -> None:
        """Expand an alias only when the user types the closing colon."""
        super().keyPressEvent(event)
        if event.text() == ":":
            expand_emoji(self)


def pick_emoji(field: QLineEdit | QPlainTextEdit, anchor: QPushButton) -> None:
    """Search standard Unicode names and aliases and insert at the active cursor."""
    popup = QFrame(field, Qt.WindowType.Popup)
    popup.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
    popup.setObjectName("emojiPanel")
    popup.setStyleSheet("""
        QFrame#emojiPanel {background:#232736; border:1px solid #424966; border-radius:12px;}
        QListWidget {background:transparent; border:none; font:22px 'Segoe UI Emoji';}
        QListWidget::item:selected, QListWidget::item:hover {background:#414965; border-radius:8px;}
    """)
    popup.setFixedSize(378, 350)
    layout = QVBoxLayout(popup)
    search = QLineEdit()
    search.setPlaceholderText("Search emoji by name…")
    layout.addWidget(search)
    grid = QListWidget()
    grid.setViewMode(QListWidget.ViewMode.IconMode)
    grid.setMovement(QListWidget.Movement.Static)
    grid.setGridSize(QSize(42, 42))
    grid.setTextElideMode(Qt.TextElideMode.ElideNone)
    grid.setWordWrap(False)
    grid.setResizeMode(QListWidget.ResizeMode.Adjust)
    grid.setUniformItemSizes(True)
    grid.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
    layout.addWidget(grid)
    hint = label("Choose an emoji or search for a shortcode", "muted")
    layout.addWidget(hint)
    common = "😀 😄 😂 😊 🥹 😍 😎 🤔 😅 😭 🥳 🤣 😁 🙃 😆 🫡 ❤️ 💜 💙 👍 👏 🙌 🎉 🔥 🚀 ✨ ✅ 👀 💯 🙏 👋 🫶".split()
    choices = dict.fromkeys(common)
    standard = [char for char, data in emoji.EMOJI_DATA.items()
                if data["status"] == emoji.STATUS["fully_qualified"]]
    # Keep faces near the top and regional flags together at the end.
    choices.update((char, None) for char in sorted(standard, key=lambda char: (
        0x1F1E6 <= ord(char[0]) <= 0x1F1FF, not 0x1F600 <= ord(char[0]) <= 0x1F64F, char)))
    names = []
    for char in choices:
        data = emoji.EMOJI_DATA[char]
        aliases = data.get("alias", [])
        names.append(" ".join([data["en"], *aliases]).casefold())
        item = QListWidgetItem(char, grid)
        item.setSizeHint(QSize(42, 42))
        item.setToolTip(aliases[0] if aliases else data["en"])
        item.setTextAlignment(Qt.AlignmentFlag.AlignCenter)

    def filter_grid(text: str) -> None:
        """Keep short common aliases discoverable alongside Unicode names."""
        query = text.strip(" :").casefold().replace(" ", "_")
        first = None
        grid.setUpdatesEnabled(False)
        for index, name in enumerate(names):
            item = grid.item(index)
            item.setHidden(query not in name)
            if first is None and query in name:
                first = item
        grid.setCurrentItem(first)
        grid.scrollToTop()
        grid.setUpdatesEnabled(True)
        hint.setText(first.toolTip() if first else "No matching emoji")

    def insert(item: QListWidgetItem | None) -> None:
        """Keep the rest of the draft and any text after the cursor intact."""
        if not item or item.isHidden() or field.isReadOnly():
            return
        if isinstance(field, QLineEdit):
            field.insert(item.text())
        else:
            field.insertPlainText(item.text())
        popup.close()
        field.setFocus()

    search.textChanged.connect(filter_grid)
    search.returnPressed.connect(lambda: insert(grid.currentItem()))
    grid.setMouseTracking(True)
    grid.itemEntered.connect(lambda item: hint.setText(item.toolTip()))
    grid.itemClicked.connect(insert)
    grid.itemActivated.connect(insert)
    pos = anchor.mapToGlobal(QPoint(anchor.width(), 0))
    bounds = anchor.screen().availableGeometry()
    popup.move(max(bounds.left(), pos.x() - popup.width()),
               max(bounds.top(), pos.y() - popup.height() - 6))
    popup.show()
    search.setFocus()


def encode_icon(path: str) -> str:
    """Center-crop a bounded local raster and transmit only fixed-size pixels."""
    reader = QImageReader(path)
    reader.setAutoTransform(True)
    size = reader.size()
    if (bytes(reader.format()) not in (b"png", b"jpeg", b"jpg", b"webp")
            or size.isEmpty() or size.width() * size.height() > 24000000):
        raise ValueError
    image = reader.read()
    if image.isNull():
        raise ValueError
    edge = min(image.width(), image.height())
    square = image.copy((image.width() - edge) // 2, (image.height() - edge) // 2, edge, edge)
    small = square.scaled(48, 48, Qt.AspectRatioMode.IgnoreAspectRatio,
                          Qt.TransformationMode.SmoothTransformation).convertToFormat(QImage.Format.Format_RGBA8888)
    return base64.b64encode(small.constBits().asstring(small.sizeInBytes())).decode("ascii")


def decode_icon(encoded: str, radius: int = 14) -> QIcon:
    """Render only raw RGBA pixels from other users, never arbitrary file formats."""
    if not isinstance(encoded, str) or len(encoded) != 12288:
        raise ValueError
    pixels = base64.b64decode(encoded, validate=True)
    if len(pixels) != 48 * 48 * 4:
        raise ValueError
    image = QImage(pixels, 48, 48, QImage.Format.Format_RGBA8888)
    tile = QPixmap(48, 48)
    tile.fill(Qt.GlobalColor.transparent)
    painter = QPainter(tile)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    clip = QPainterPath()
    clip.addRoundedRect(0, 0, 48, 48, radius, radius)
    painter.setClipPath(clip)
    painter.drawImage(0, 0, image)
    painter.end()
    return QIcon(tile)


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


def voice_icon(widget: QPushButton, name: str, title: str, off: bool = False) -> None:
    """Draw compact audio controls with accessible state-specific commands."""
    paths = {
        "mic": "M9 5a3 3 0 0 1 6 0v6a3 3 0 0 1-6 0z M5 10v1a7 7 0 0 0 14 0v-1 M12 18v4 M9 22h6",
        "listen": "M3 17v-5a9 9 0 0 1 18 0v5 M3 14h4v7H5q-2 0-2-2z M21 14h-4v7h2q2 0 2-2z",
        "leave": "M2 13Q12 3 22 13l-2 4-5-2v-3q-3-1-6 0v3l-5 2z",
    }
    color = "#ff878f" if off or name == "leave" else "#cad1e6"
    slash = '<path d="M3 3L21 21" stroke="#202433" stroke-width="5"/><path d="M3 3L21 21"/>' if off else ""
    svg = (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" stroke="{color}" '
           f'fill="none" stroke-width="2" stroke-linecap="round" stroke-linejoin="round">'
           f'<path d="{paths[name]}"/>{slash}</svg>')
    image = QPixmap(48, 48)
    image.fill(Qt.GlobalColor.transparent)
    painter = QPainter(image)
    QSvgRenderer(svg.encode()).render(painter)
    painter.end()
    widget.setIcon(QIcon(image))
    widget.setIconSize(QSize(20, 20))
    widget.setFixedSize(30, 30)
    widget.setToolTip(title)
    widget.setAccessibleName(title)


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


def profile_avatar(name: str, online: bool | None = None) -> QLabel:
    """Use initials until a permitted profile image arrives."""
    avatar = label(name[:2].upper(), "avatar")
    avatar.setProperty("profileName", name)
    avatar.setFixedSize(34, 34)
    avatar.setAlignment(Qt.AlignmentFlag.AlignCenter)
    if online is not None:
        dot = QLabel(avatar)
        dot.setObjectName("presence")
        dot.setGeometry(21, 21, 13, 13)
        color = "#43db91" if online else "#8992a9"
        dot.setStyleSheet(f"background:{color};border:2px solid #141722;border-radius:6px;")
        status = "Online" if online else "Offline"
        avatar.setToolTip(status)
        avatar.setAccessibleName(f"{name}, {status}")
    return avatar


def card(title: str, detail: str, actions: list, profile: bool = False) -> QWidget:
    """Render a list entry with optional actions."""
    row, line = panel("card", True, 13)
    avatar = profile_avatar(title) if profile else label(title[:1].upper(), "avatar")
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
