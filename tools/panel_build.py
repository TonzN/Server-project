"""Rebuild the operator EXE from the local project and switch to it. No Git writes or downloads."""
from datetime import datetime
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys

from PyQt6.QtCore import Qt, pyqtSignal
from PyQt6.QtWidgets import QHBoxLayout, QLabel, QPlainTextEdit, QPushButton, QVBoxLayout, QWidget

from tools.panel_admin import confirm
from tools.panel_git import git
from tools.panel_release import HIDDEN, Notice, env

NAME = "Server 4 Control Panel"
INFO = "panel_build.json"
CHECK = "--check-build"


def sources(root: Path) -> list[Path]:
    """List the files packaged in the panel. The client version alone does not change it."""
    names = ("server_panel.py", "run_server.py", "client/updates.py", "client/superapp.svg", "tools/build_panel.py")
    return sorted([*(root / name for name in names), *(root / "tools").glob("panel_*.py")])


def fingerprint(root: Path) -> str:
    """Identify saved panel code, including edits that are not committed."""
    digest = hashlib.sha256()
    for path in sources(root):
        data = path.read_bytes().replace(b"\r\n", b"\n")
        digest.update(f"{path.relative_to(root).as_posix()}|{len(data)}|".encode() + data)
    return digest.hexdigest()


def describe(root: Path) -> dict:
    """Record which commit and local edits a build came from."""
    names = [path.relative_to(root).as_posix() for path in sources(root)]
    return dict(sha=git(root, "rev-parse", "HEAD"), modified=bool(git(root, "status", "--porcelain", "--", *names)),
                source=fingerprint(root), built=datetime.now().strftime("%Y-%m-%d %H:%M"))


def current() -> dict | None:
    """Read the details packaged in this EXE. Source runs and older builds have none."""
    try:
        return json.loads(Path(__file__).with_name(INFO).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def label(info: dict) -> str:
    """Show uncommitted edits, since the commit alone would not identify the code."""
    return f"{info['sha'][:7]}{' + local changes' if info['modified'] else ''}   ·   built {info['built']}"


def execute(args: list, cwd: Path, log: Path, timeout: int) -> bool:
    """Run one step with its output in the build log, and end its whole process tree on timeout."""
    with log.open("ab") as output:
        process = subprocess.Popen(args, cwd=cwd, env=env(), stdin=subprocess.DEVNULL, stdout=output,
                                   stderr=subprocess.STDOUT, creationflags=HIDDEN)
        try:
            return process.wait(timeout) == 0
        except subprocess.TimeoutExpired:
            subprocess.run(["taskkill", "/PID", str(process.pid), "/T", "/F"], capture_output=True,
                           creationflags=HIDDEN)
            process.wait(10)
            return False


def file_hash(path: Path) -> str:
    """Pin the checked file until it is installed."""
    return hashlib.sha256(path.read_bytes()).hexdigest()


def build_folder() -> Path:
    """Keep one build at a time, outside the project and apart from the installed EXE."""
    return Path(os.environ["LOCALAPPDATA"]) / "SuperAppOperator" / "panel-build"


def build(project: Path) -> dict:
    """Test, package and start-check the saved project files. The running panel is not touched."""
    python = project / ".venv/Scripts/python.exe"
    if not python.is_file() or not (project / "tools/build_panel.py").is_file():
        raise Notice("Choose the trusted project under Deployment first. Its Windows .venv is required.")
    before = fingerprint(project)
    folder = build_folder()
    try:
        if folder.exists():
            shutil.rmtree(folder)
        folder.mkdir(parents=True)
    except OSError:
        raise Notice(f"Could not clear the previous build. Close any program using {folder}.") from None
    log = folder / "build.log"
    exe = folder / (NAME + ".exe")
    report = folder / "check.json"
    for args, error, timeout in [
            ([python, "-m", "unittest", "tools.test_managers", "tools.test_panel_git", "tools.test_panel_build",
              "tools.test_panel_ios", "tools.test_panel_load"],
             "Panel tests failed.", 300),
            ([python, "-m", "tools.build_panel", "--output", folder],
             "Panel build failed. Check PyInstaller and the project environment.", 900),
            ([exe, CHECK, report], "The new panel did not start correctly.", 120)]:
        try:
            passed = execute([str(arg) for arg in args], project, log, timeout)
        except OSError:
            passed = False
        if not passed:
            raise Notice(f"{error} The current panel is unchanged. Details are in {log}")
    if fingerprint(project) != before:
        raise Notice("Project files changed during the build. The current panel is unchanged. Build again.")
    return dict(path=exe, digest=file_hash(exe), info=json.loads(report.read_text(encoding="utf-8")))


def self_check(create: object, output: Path) -> int:
    """Run inside the new EXE: open the window code offline and report the packaged details."""
    try:
        info = current()
        here = Path(__file__).parent
        needed = (here / "panel_probe.py", here / "panel_backups.py", here / "panel_site.py",
                  here.parent / "client/superapp.svg")
        if not info or not all(path.is_file() for path in needed):
            return 1
        create()
        output.write_text(json.dumps(info), encoding="utf-8")
        return 0
    except Exception:
        # An unhandled error in a windowed EXE opens a dialog and would block the build.
        return 1


def switch(package: dict, target: Path) -> None:
    """Swap names, since Windows can rename a running EXE but not overwrite it. Undo on failure."""
    staged = target.with_name(target.stem + ".new.exe")
    previous = target.with_name(target.stem + ".previous.exe")
    moved = False
    try:
        shutil.copyfile(package["path"], staged)
        if file_hash(staged) != package["digest"]:
            raise Notice("The build changed after it was checked. Build again.")
        os.replace(target, previous)
        moved = True
        os.replace(staged, target)
        subprocess.Popen([str(target)], cwd=target.parent, env=env())
    except (OSError, Notice) as error:
        if moved:
            try:
                os.replace(previous, target)
            except OSError:
                raise Notice(f"Could not switch or restore the name. The working panel is {previous}") from None
        try:
            staged.unlink(missing_ok=True)
        except OSError:
            pass
        if isinstance(error, Notice):
            raise
        raise Notice("Could not switch. The current panel is unchanged. "
                     "Close other panel windows and try again.") from None


class PanelBuild(QWidget):
    requested = pyqtSignal(dict)
    restarting = pyqtSignal()

    def __init__(self, deployment: QWidget) -> None:
        """Keep building apart from replacing the running panel."""
        super().__init__()
        self.deployment = deployment
        self.info = current()
        self.target = Path(sys.executable) if getattr(sys, "frozen", False) else None
        self.package = None
        self.outdated = False
        layout = QVBoxLayout(self)
        self.running = QLabel()
        self.running.setObjectName("heading")
        self.source = QLabel()
        for item in (self.running, self.source):
            item.setTextFormat(Qt.TextFormat.PlainText)
            item.setWordWrap(True)
            layout.addWidget(item)
        self.status = QPlainTextEdit()
        self.status.setReadOnly(True)
        self.status.setStyleSheet("font: 10pt 'Segoe UI'")
        layout.addWidget(self.status, 1)
        buttons = QHBoxLayout()
        note = QLabel("For the Windows client, use Releases.")
        note.setObjectName("sub")
        buttons.addWidget(note, 1)
        self.open = QPushButton("Open build folder")
        self.open.clicked.connect(lambda: os.startfile(build_folder()))
        self.make = QPushButton("Build newest")
        self.make.clicked.connect(self.start)
        self.restart = QPushButton("Switch && restart")
        self.restart.setObjectName("start")
        self.restart.clicked.connect(self.install)
        for btn in (self.open, self.make, self.restart):
            buttons.addWidget(btn)
        layout.addLayout(buttons)
        deployment.folder.textChanged.connect(self.reset)
        self.reset()

    def reset(self) -> None:
        """A different project requires a new build."""
        self.package = None
        self.restart.setEnabled(False)
        self.status.setPlainText("Builds the control panel from the saved files in the project, including changes that "
                                 "are not committed. Nothing is pulled from Git. The current panel keeps working "
                                 "until you switch, and stays as a .previous.exe file afterwards.")
        self.refresh()

    def refresh(self) -> None:
        """Compare the packaged code with the saved project files."""
        self.running.setText("Running   " + (label(self.info) if self.info else
                                             "unknown build" if self.target else "from source"))
        self.open.setEnabled(build_folder().is_dir())
        self.outdated = False
        project = self.deployment.folder.text()
        try:
            latest = fingerprint(Path(project)) if project else None
        except OSError:
            latest = None
        if latest is None:
            text = "Choose the project folder under Deployment."
        elif not self.target:
            text = "The project can be built here. Switching works from the installed panel."
        elif self.info and self.info["source"] == latest:
            text = "Up to date with the project folder."
        else:
            self.outdated = True
            text = "The project folder has different panel code. Build to update."
        self.source.setText(text)
        self.make.setEnabled(latest is not None)

    def start(self) -> None:
        """Building runs project code on this PC, so name the folder first."""
        project = self.deployment.folder.text()
        if confirm(self, "Build newest panel", "Test and build the control panel from this trusted folder?\n\n" + project
                   + "\n\nUncommitted changes are included. The current panel keeps running."):
            self.package = None
            self.restart.setEnabled(False)
            self.requested.emit(dict(kind="panel_build", project=project))

    def display(self, result: dict) -> None:
        """Offer the switch straight after a successful build."""
        self.refresh()
        if "error" in result:
            self.status.setPlainText(result["error"])
            return
        self.package = result
        self.status.setPlainText(f"New panel built and checked\n{label(result['info'])}\n"
                                 f"SHA-256 {result['digest']}\n\n{result['path']}")
        if self.target:
            self.restart.setEnabled(True)
            self.install()

    def install(self) -> None:
        """Replace the EXE only after approval, then hand over to the new window."""
        if not self.package or not self.target:
            return
        if not confirm(self, "Switch to the new panel?", f"{label(self.package['info'])}\n\nThe panel restarts. "
                       "Server 4 keeps running. Unpublished builds and test results in this window are lost."):
            return
        try:
            switch(self.package, self.target)
        except Notice as error:
            self.status.setPlainText(str(error))
            return
        self.restarting.emit()
