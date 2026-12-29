"""Read-only, in-memory views for the SSH dashboard."""
from collections import deque

from PyQt6.QtCore import QPointF, Qt
from PyQt6.QtGui import QColor, QPainter, QPen
from PyQt6.QtWidgets import (QHBoxLayout, QLabel, QLineEdit, QPlainTextEdit, QSplitter,
                             QTabWidget, QTreeWidget, QTreeWidgetItem, QVBoxLayout, QWidget)


def size(value: float) -> str:
    """Format bytes in binary units."""
    for unit in ("B", "KiB", "MiB", "GiB", "TiB"):
        if value < 1024 or unit == "TiB":
            return f"{value:.1f} {unit}"
        value /= 1024


class TrafficPlot(QWidget):
    def __init__(self) -> None:
        """Keep the last 90 intervals in memory only."""
        super().__init__()
        self.points = deque(maxlen=90)
        self.setMinimumHeight(125)

    def paintEvent(self, event: object) -> None:
        """Plot download and upload with a common zero baseline."""
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.fillRect(self.rect(), QColor("#191f2e"))
        h = self.height() - 36
        peak = max([1] + [max(point) for point in self.points])
        p.setPen(QColor("#a9b5c9"))
        p.drawText(12, 19, size(peak) + "/s" if self.points else "Waiting for the next sample…")
        p.setPen(QColor("#313a50"))
        for i in range(5):
            y = 26 + int(h * i / 4)
            p.drawLine(12, y, self.width() - 12, y)
        for i, color in enumerate(("#65ddba", "#afa5ff")):
            p.setPen(QPen(QColor(color), 2.5))
            last = None
            for n, point in enumerate(self.points):
                x = self.width() - 12 - (len(self.points) - 1 - n) * (self.width() - 24) / max(1, len(self.points) - 1)
                current = QPointF(x, 26 + h * (1 - point[i] / peak))
                if last is not None:
                    p.drawLine(last, current)
                else:
                    p.drawPoint(current)
                last = current
        p.end()


class Views(QTabWidget):
    def __init__(self, tree: QTreeWidget) -> None:
        """Separate current presence, recent activity, database and host metrics."""
        super().__init__()
        self.previous = None
        self.events = []
        self.logs = {}
        overview = QSplitter(Qt.Orientation.Horizontal)
        self.online = QTreeWidget()
        self.online.setHeaderLabels(["Online users", "Connected for"])
        self.online.setColumnWidth(0, 205)
        overview.addWidget(self.online)
        self.addTab(overview, "Overview")
        self.filters = {"All": (), "Connections": ("connection_", "server_", "shutdown_", "refresh_"),
                        "Login": ("login_", "registration_", "client_update_", "token_", "validate_token"),
                        "Messages": ("message_", "group_", "dm_", "social_"),
                        "Warnings": ("WARNING", "ERROR", "CRITICAL")}
        for title in self.filters:
            box = QWidget()
            col = QVBoxLayout(box)
            search = QLineEdit()
            search.setPlaceholderText("Filter events by time, code or connection reference…")
            search.setClearButtonEnabled(True)
            log = QPlainTextEdit()
            log.setReadOnly(True)
            log.setLineWrapMode(QPlainTextEdit.LineWrapMode.NoWrap)
            caption = QLabel()
            caption.setObjectName("sub")
            col.addWidget(search)
            col.addWidget(log)
            col.addWidget(caption)
            self.logs[title] = (search, log, caption)
            search.textChanged.connect(lambda _, key=title: self.filter_log(key))
            if title == "All":
                overview.addWidget(box)
            else:
                self.addTab(box, title)
        overview.setSizes([345, 700])
        self.addTab(tree, "Databases")
        metrics = QWidget()
        column = QVBoxLayout(metrics)
        self.totals = QLabel()
        self.totals.setObjectName("sub")
        self.host = QLabel()
        self.host.setObjectName("heading")
        self.plot = TrafficPlot()
        row = QHBoxLayout()
        self.down, self.up = QLabel(), QLabel()
        for label, color in [(self.down, "#65ddba"), (self.up, "#afa5ff")]:
            label.setStyleSheet(f"color:{color};font:600 14pt 'Segoe UI'")
            row.addWidget(label)
        column.addLayout(row)
        column.addWidget(self.plot, 1)
        column.addWidget(self.totals)
        column.addSpacing(12)
        column.addWidget(self.host)
        column.addWidget(QLabel("Whole Ubuntu VPS   ·   Last 90 samples   ·   Includes SSH and other services"))
        self.addTab(metrics, "VPS traffic")

    def filter_log(self, title: str) -> None:
        """Filter sanitized event codes without losing the operator's scroll position."""
        search, log, caption = self.logs[title]
        terms = self.filters[title]
        query = search.text().casefold()
        lines = [s for s in self.events or [] if query in s.casefold()
                 and (not terms or any(t in s for t in terms))]
        caption.setText(f"{len(lines)} matches   ·   Last {len(self.events or [])} entries   ·   Newest first   ·   UTC")
        text = "\n".join(reversed(lines)) or ("Log unavailable" if self.events is None else "No matching events")
        if log.toPlainText() != text:
            bar = log.verticalScrollBar()
            position = bar.value()
            log.setPlainText(text)
            bar.setValue(position)

    def display(self, data: dict) -> None:
        """Refresh the volatile online list and all tabs without persisting usernames."""
        self.events = data.get("events")
        for title in self.filters:
            self.filter_log(title)
        users = data.get("online")
        self.online.clear()
        if not users:
            QTreeWidgetItem(self.online, ["Unavailable" if users is None else "Nobody online"])
        for user in sorted(users or [], key=lambda u: u["name"].casefold()):
            hours, seconds = divmod(user["seconds"], 3600)
            QTreeWidgetItem(self.online, [user["name"], f"{hours:02}:{seconds//60:02}:{seconds%60:02}"])
        sample, old = data.get("resources"), self.previous
        self.previous = sample
        cpu, down, up = "—", "—", "—"
        if (old and sample and sample["interface"] == old["interface"] and
                all(sample[k] >= old[k] for k in ("rx", "tx", "cpu", "idle"))
                and sample["time"] > old["time"] and sample["cpu"] > old["cpu"]):
            elapsed = sample["time"] - old["time"]
            pair = tuple((sample[k] - old[k]) / elapsed for k in ("rx", "tx"))
            self.plot.points.append(pair)
            down, up = [size(rate) + "/s" for rate in pair]
            ratio = (sample["idle"] - old["idle"]) / (sample["cpu"] - old["cpu"])
            cpu = f"{100 * (1 - ratio):.1f}%"
        else:
            self.plot.points.clear()
        self.plot.update()
        self.down.setText("↓  Received    " + down)
        self.up.setText("↑  Sent    " + up)
        if sample:
            self.host.setText(f"CPU   {cpu}      RAM   {size(sample['used'])} / {size(sample['memory'])}"
                              f"      Disk   {size(sample['occupied'])} / {size(sample['disk'])}")
            self.totals.setText(f"{sample['interface']}   ·   Interface totals    ↓ {size(sample['rx'])}"
                                f"    ↑ {size(sample['tx'])}")
        else:
            self.host.setText("VPS metrics unavailable")
            self.totals.clear()
