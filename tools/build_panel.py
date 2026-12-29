"""Build the operator-only Windows app without embedding SSH credentials."""
from pathlib import Path
import subprocess
import sys

from PyQt6.QtGui import QImage, QPainter
from PyQt6.QtSvg import QSvgRenderer


def build() -> None:
    """Package the SSH probe as data and bundle only the operator interface."""
    root = Path(__file__).resolve().parents[1]
    work = root / "build/panel"
    work.mkdir(parents=True, exist_ok=True)
    svg = root / "client/superapp.svg"
    icon = work / "panel.ico"
    image = QImage(256, 256, QImage.Format.Format_ARGB32)
    image.fill(0)
    painter = QPainter(image)
    QSvgRenderer(str(svg)).render(painter)
    painter.end()
    if not image.save(str(icon)):
        raise RuntimeError("Cannot write icon")
    subprocess.run([sys.executable, "-m", "PyInstaller", "--onefile", "--windowed", "--noupx",
                    "--name", "Server 4 Control Panel", "--paths", str(root),
                    "--specpath", str(work), "--workpath", str(work), "--icon", str(icon),
                    "--add-data", f"{svg};client", "--add-data", f"{root / 'tools/panel_probe.py'};tools",
                    "--add-data", f"{root / 'tools/panel_backups.py'};tools",
                    str(root / "server_panel.py")], cwd=root, check=True)


if __name__ == "__main__":
    build()
