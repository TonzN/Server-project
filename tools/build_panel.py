"""Build the operator-only Windows app without embedding SSH credentials."""
from argparse import ArgumentParser
import json
from pathlib import Path
import subprocess
import sys

from PyQt6.QtGui import QImage, QPainter
from PyQt6.QtSvg import QSvgRenderer

from tools.panel_build import INFO, NAME, describe


def build(output: Path | None = None) -> None:
    """Package the SSH probe as data and bundle only the operator interface."""
    root = Path(__file__).resolve().parents[1]
    work = output / "work" if output else root / "build/panel"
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
    info = work / INFO
    info.write_text(json.dumps(describe(root)), encoding="utf-8")
    subprocess.run([sys.executable, "-m", "PyInstaller", "--onefile", "--windowed", "--noupx", "--noconfirm",
                    "--name", NAME, "--paths", str(root), "--distpath", str(output or root / "dist"),
                    "--specpath", str(work), "--workpath", str(work), "--icon", str(icon),
                    "--add-data", f"{svg};client", "--add-data", f"{root / 'tools/panel_probe.py'};tools",
                    "--add-data", f"{root / 'tools/panel_backups.py'};tools", "--add-data", f"{root / 'tools/panel_site.py'};tools",
                    "--add-data", f"{info};tools",
                    str(root / "server_panel.py")], cwd=root, check=True)


if __name__ == "__main__":
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, help="folder for the EXE and work files, default dist and build/panel")
    folder = parser.parse_args().output
    build(folder.resolve() if folder else None)
