"""One-shot SSH helper that replaces the static iPhone app files and keeps a copy of the old ones."""
import base64
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import tempfile
import time

SITE = Path("/var/www/superapp-ios")
BACKUPS = Path("/root")
CONFIG = Path("server4/config.json")


def hashes(folder: Path) -> dict:
    """Identify every public file, and refuse links that could lead outside the folder."""
    if folder.is_symlink() or not folder.is_dir():
        raise ValueError("Unsafe directory")
    found = {}
    for path in sorted(folder.rglob("*")):
        if path.is_symlink():
            raise ValueError("Unsafe file")
        if path.is_file():
            found[path.relative_to(folder).as_posix()] = hashlib.sha256(path.read_bytes()).hexdigest()
    return found


def replace(fill: object) -> None:
    """Prepare the new folder beside the old one, so the site is only missing between two renames."""
    with tempfile.TemporaryDirectory(dir=SITE.parent) as temp:
        stage, old = Path(temp) / "public", Path(temp) / "old"
        fill(stage)
        for path in (stage, *stage.rglob("*")):
            path.chmod(0o755 if path.is_dir() else 0o644)
        os.rename(SITE, old)
        try:
            os.rename(stage, SITE)
        except BaseException:
            os.rename(old, SITE)
            raise


def deploy(task: dict) -> dict:
    """Install the reviewed files only over the reviewed state, after a verified backup."""
    if hashes(SITE) != task["live"]:
        return {"error": "changed"}
    backup = BACKUPS / time.strftime("superapp-ios-%Y%m%dT%H%M%SZ", time.gmtime())
    shutil.copytree(SITE, backup)
    if hashes(backup) != task["live"]:
        return {"error": "backup"}

    def fill(stage: Path) -> None:
        """Write the uploaded bytes under validated relative names."""
        for name, data in task["files"].items():
            if not re.fullmatch(r"[A-Za-z0-9_-][A-Za-z0-9._-]*(/[A-Za-z0-9_-][A-Za-z0-9._-]*)*", name):
                raise ValueError("Invalid name")
            path = stage / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(base64.b64decode(data, validate=True))
        if hashes(stage) != task["expected"]:
            raise ValueError("Incomplete upload")

    replace(fill)
    return {"backup": backup.name}


def restore(task: dict) -> dict:
    """Put a failed deployment back, unless someone has changed the site since."""
    if not re.fullmatch(r"superapp-ios-\d{8}T\d{6}Z", task["backup"]):
        raise ValueError("Invalid backup")
    if hashes(SITE) != task["expected"]:
        return {"error": "changed"}
    replace(lambda stage: shutil.copytree(BACKUPS / task["backup"], stage))
    return {"restored": hashes(SITE) == task["live"]}


def execute(task: dict) -> dict:
    """Run one fixed operation. The address comes from the installed server, not from the panel."""
    if task["kind"] == "deploy":
        return deploy(task)
    if task["kind"] == "restore":
        return restore(task)
    return {"live": hashes(SITE), "origin": json.loads(CONFIG.read_text(encoding="utf-8"))["mobile_origin"]}


if __name__ == "__main__":
    try:
        print(json.dumps(execute(TASK)))
    except Exception:
        print(json.dumps({"error": "failed"}))
