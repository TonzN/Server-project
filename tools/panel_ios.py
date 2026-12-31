"""Deploy the iPhone and iPad web app from the local project. Separate from the server deployment."""
import base64
from concurrent.futures import ThreadPoolExecutor
import hashlib
import json
from pathlib import Path
import re
import shutil
import subprocess
from urllib.error import URLError
from urllib.request import Request, urlopen

from PyQt6.QtCore import Qt, pyqtSignal
from PyQt6.QtWidgets import QFrame, QHBoxLayout, QLabel, QPushButton, QVBoxLayout, QWidget

from tools.panel_admin import confirm
from tools.panel_release import HIDDEN, Notice, env
from tools.panel_ssh import ssh_args

IOS_TASKS = ("ios_review", "ios_deploy")
# The types Nginx is set up to serve. Anything else in ios/ needs a decision first.
TYPES = (".html", ".css", ".js", ".webmanifest", ".png", ".LICENSE")
LIMIT = 10 * 1024 * 1024


def remote(task: dict) -> dict:
    """Send one fixed operation over the verified SSH connection. The web folder belongs to root."""
    source = Path(__file__).with_name("panel_site.py").read_bytes()
    data = b"TASK = " + ascii(task).encode("ascii") + b"\n" + source
    reply = subprocess.run(ssh_args("exec sudo -n python3 -"), input=data, capture_output=True,
                           creationflags=HIDDEN, timeout=90, check=True)
    result = json.loads(reply.stdout)
    if "error" in result:
        raise Notice({"changed": "The live files changed since the review. Review again.",
                      "backup": "The backup could not be verified. The live app is unchanged.",
                      }.get(result["error"], "Ubuntu could not finish the operation. Review again to see what is live."))
    return result


def collect(project: Path) -> dict:
    """Read the public files. Tests and documentation never leave the project."""
    root = project / "ios"
    files, size = {}, 0
    for path in sorted(root.rglob("*")):
        name = path.relative_to(root).as_posix()
        if path.is_symlink():
            raise Notice(f"ios/{name} is a link. Replace it with a file first.")
        if not path.is_file() or name.startswith("test/") or name == "README.md":
            continue
        if path.suffix not in TYPES or not re.fullmatch(r"[A-Za-z0-9_-][A-Za-z0-9._/-]*", name):
            raise Notice(f"ios/{name} is not a known web app file. Nothing was deployed.")
        data = path.read_bytes()
        files[name] = data if path.suffix == ".png" else data.replace(b"\r\n", b"\n")
        size += len(data)
    if not {"index.html", "app.js", "manifest.webmanifest"} <= files.keys() or size > LIMIT:
        raise Notice("Choose the project folder under Deployment. A complete ios folder is required.")
    return files


def digests(files: dict) -> dict:
    """Name the exact bytes that were reviewed."""
    return {name: hashlib.sha256(data).hexdigest() for name, data in files.items()}


def test(project: Path) -> str:
    """Run the app's own tests when Node.js is installed on this PC."""
    node = shutil.which("node")
    if not node:
        return "not run, Node.js was not found on this PC"
    result = subprocess.run([node, "--test", "ios/test/ios.test.js"], cwd=project, env=env(), capture_output=True,
                            timeout=120, creationflags=HIDDEN)
    if result.returncode:
        raise Notice("The iPhone app tests failed. Nothing was deployed. Run node --test ios/test/ios.test.js for details.")
    return "passed"


def fetch(origin: str, name: str) -> str:
    """Download a public file as a phone would, and identify the bytes."""
    url = f"{origin}/app/{'' if name == 'index.html' else name}"
    with urlopen(Request(url, headers={"User-Agent": "SuperApp-operator", "Cache-Control": "no-cache"}),
                 timeout=15) as response:
        return hashlib.sha256(response.read(LIMIT + 1)).hexdigest()


def serves(origin: str, expected: dict) -> bool:
    """Check that the public address returns exactly these files."""
    try:
        with ThreadPoolExecutor(4) as pool:
            return list(pool.map(lambda name: fetch(origin, name), expected)) == list(expected.values())
    except (URLError, OSError, ValueError):
        return False


def review(project: Path) -> dict:
    """Compare local and live files. Prove the address works before anything is replaced."""
    files = collect(project)
    tests = test(project)
    state = remote({"kind": "state"})
    live, origin = state["live"], state["origin"]
    if not re.fullmatch(r"https://[A-Za-z0-9.-]+(:[0-9]+)?", origin):
        raise Notice("mobile_origin in the installed server configuration is not a valid https address.")
    if not serves(origin, {"index.html": live.get("index.html", "")}):
        raise Notice(f"{origin}/app/ does not show the files on this server. Check the address, DNS and Nginx first.")
    new = digests(files)
    changes = [f"{'Changed' if name in live else 'New'}: {name}" for name in new if live.get(name) != new[name]]
    changes += [f"Removed: {name}" for name in live if name not in new]
    # The app names its own chat address, so a moved server needs both to agree.
    hosts = set(re.findall(rb"wss://([A-Za-z0-9.-]+)", files.get("config.js", b"")))
    other = sorted(h.decode() for h in hosts if h.decode() != origin.split("//")[1].split(":")[0])
    return dict(files=files, live=live, origin=origin, changes=changes, tests=tests, other=other)


def deploy(item: dict) -> dict:
    """Replace the live files, then restore the backup if the public page is not the new version."""
    expected = digests(item["files"])
    uploaded = {name: base64.b64encode(data).decode("ascii") for name, data in item["files"].items()}
    backup = remote(dict(kind="deploy", files=uploaded, live=item["live"], expected=expected))["backup"]
    if serves(item["origin"], expected) or serves(item["origin"], expected):
        return {"url": item["origin"] + "/app/", "backup": backup}
    try:
        restored = remote(dict(kind="restore", backup=backup, live=item["live"], expected=expected))["restored"]
    except Exception:
        restored = False
    raise Notice("The new files did not open at the public address. " +
                 ("The previous version is back." if restored else
                  f"Restoring was not confirmed. The previous files are in /root/{backup} on Ubuntu."))


def ios_task(task: dict) -> dict:
    """Run in the SSH worker. Only the reviewed bytes can be deployed."""
    return deploy(task["item"]) if task["kind"] == "ios_deploy" else {"item": review(Path(task["project"]))}


class MobileApp(QFrame):
    requested = pyqtSignal(dict)

    def __init__(self, folder: QWidget) -> None:
        """Sit below the server deployment and share its project folder."""
        super().__init__()
        self.folder = folder
        self.setObjectName("summary")
        self.setMinimumHeight(118)
        layout = QHBoxLayout(self)
        layout.setContentsMargins(4, 0, 4, 0)
        text = QVBoxLayout()
        title = QLabel("iPhone and iPad app")
        title.setObjectName("heading")
        self.status = QLabel()
        self.status.setTextFormat(Qt.TextFormat.PlainText)
        self.status.setWordWrap(True)
        text.addWidget(title)
        text.addWidget(self.status, 1)
        layout.addLayout(text, 1)
        self.button = QPushButton("Review && deploy app")
        self.button.clicked.connect(
            lambda: self.requested.emit(dict(kind="ios_review", project=self.folder.text())))
        layout.addWidget(self.button)
        folder.textChanged.connect(self.reset)
        self.reset()

    def reset(self) -> None:
        """Explain why this is separate from the server deployment."""
        self.button.setEnabled(bool(self.folder.text()))
        self.status.setText("Compares the saved ios files with the live app before you decide. "
                            "The server deployment above does not include them.")

    def display(self, task: dict, result: dict) -> None:
        """Show exactly what changes for phones before asking."""
        if "error" in result:
            self.status.setText(result["error"])
            return
        if task["kind"] == "ios_deploy":
            self.status.setText(f"Deployed and checked at {result['url']}\nBackup on Ubuntu: /root/{result['backup']}\n"
                                "Close the app on the phone and open it again to get the new version.")
            return
        item = result["item"]
        if not item["changes"]:
            self.status.setText(f"The live app already matches the project.\n{item['origin']}/app/")
            return
        count = len(item["changes"])
        self.status.setText(f"{count} file{'' if count == 1 else 's'} to update. App tests: {item['tests']}.")
        message = (f"{item['origin']}/app/\n\n" + "\n".join(item["changes"]) + f"\n\nApp tests: {item['tests']}.\n"
                   "Uncommitted changes are included. The live files are backed up first and restored if the new "
                   "page does not open. Server 4 keeps running.")
        if any(re.search(r"(index\.html|webmanifest|icons/.*)$", line) for line in item["changes"]):
            message += ("\n\nIf the icon, name or status bar changed, people must add the app to the Home Screen again "
                        "to see it.")
        if item["other"]:
            message += ("\n\nWARNING: The app connects to " + ", ".join(item["other"]) + ", which is not the address "
                        "above. Sign-in may fail.")
        if confirm(self, "Deploy the iPhone app?", message):
            self.requested.emit(dict(kind="ios_deploy", item=item))
