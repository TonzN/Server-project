"""Build the portable Windows release with python -m tools.build_client."""
from pathlib import Path
import subprocess
import sys

from PyQt6.QtGui import QImage, QPainter
from PyQt6.QtSvg import QSvgRenderer

from client import __version__
from client.build_signal import build as build_signal

ROOT = Path(__file__).resolve().parents[1]


def build() -> None:
    """Generate Windows metadata and package only the desktop entry point."""
    if sys.platform != "win32":
        raise SystemExit("Build the Windows release on Windows.")
    build_signal()
    work = ROOT / "build" / "release"
    work.mkdir(parents=True, exist_ok=True)
    name = f"SuperApp-{__version__}"
    svg = ROOT / "client" / "superapp.svg"
    icon = work / "superapp.ico"
    renderer = QSvgRenderer(str(svg))
    image = QImage(256, 256, QImage.Format.Format_ARGB32)
    image.fill(0)
    painter = QPainter(image)
    renderer.render(painter)
    painter.end()
    if not renderer.isValid() or not image.save(str(icon)):
        raise SystemExit("Could not render the application icon.")

    version = tuple(map(int, __version__.split("."))) + (0,)
    metadata = work / "version.txt"
    metadata.write_text(f"""VSVersionInfo(
        ffi=FixedFileInfo(filevers={version}, prodvers={version}, fileType=1, flags=0),
        kids=[StringFileInfo([StringTable('040904B0', [
            StringStruct('ProductName', 'SuperApp'),
            StringStruct('FileDescription', 'SuperApp desktop client for Server 4'),
            StringStruct('OriginalFilename', '{name}.exe'),
            StringStruct('FileVersion', '{__version__}'),
            StringStruct('ProductVersion', '{__version__}')
        ])]), VarFileInfo([VarStruct('Translation', [1033, 1200])])])""", encoding="utf-8")
    subprocess.run([
        sys.executable, "-m", "PyInstaller", "--onefile", "--windowed", "--noupx",
        "--name", name, "--paths", str(ROOT), "--specpath", str(work),
        "--workpath", str(work), "--icon", str(icon), "--version-file", str(metadata),
        "--collect-data", "emoji",
        "--hidden-import", "client.superapp_signal", "--hidden-import", "win32crypt",
        "--collect-all", "livekit.rtc", "--copy-metadata", "livekit",
        "--add-data", f"{svg}:client", "--log-level", "WARN", "client/__main__.py",
    ], cwd=ROOT, check=True)
    print(ROOT / "dist" / f"{name}.exe")


if __name__ == "__main__":
    build()
