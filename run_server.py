"""Test and start the local Server 4 version on Ubuntu over OpenSSH."""
import argparse
import io
from pathlib import Path
import shlex
import subprocess
import sys
import zipfile

ROOT = Path(__file__).resolve().parent
REMOTE = "administrator@85.190.97.54"
PYTHON = '"$HOME/venv/bin/python" -Bu'
BASE = 'cd "$HOME/Server-project-dev" && '
UPLOAD = """
import io, subprocess, sys, tempfile, zipfile
with tempfile.TemporaryDirectory(dir=".") as stage:
    with zipfile.ZipFile(io.BytesIO(sys.stdin.buffer.read())) as archive:
        archive.extractall(stage)
    sys.exit(subprocess.call([sys.executable, "-B", "tools/prepare.py", sys.argv[1]], cwd=stage))
"""


def bundle(root: Path) -> bytes:
    """Package source and tests, excluding local user data and environments."""
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as archive:
        for folder in ("server4", "tests"):
            for path in (root / folder).rglob("*.py"):
                if "__pycache__" not in path.parts and not path.is_symlink():
                    archive.write(path, path.relative_to(root))
        archive.write(root / "server4/config.json", "server4/config.json")
        archive.write(root / "run_server.py", "run_server.py")
        archive.write(root / "tools/prepare.py", "tools/prepare.py")
        archive.writestr("server4/users.json", "{}")
    return buffer.getvalue()


def ssh(command: str, payload: bytes | None = None, tty: bool = False) -> int:
    """Send an optional binary archive without terminal conversion."""
    args = ["ssh", "-t" if tty else "-T", "-o", "ConnectTimeout=10",
            "-o", "StrictHostKeyChecking=yes", "-i", str(Path.home() / ".ssh/id_ed25519"),
            REMOTE, BASE + command]
    return subprocess.run(args, input=payload).returncode


def main() -> int:
    """Run tests before installing, then attach to the remote foreground process."""
    parser = argparse.ArgumentParser(description=__doc__)
    modes = parser.add_mutually_exclusive_group()
    modes.add_argument("--check", action="store_true", help="Check installed imports only")
    modes.add_argument("--test", action="store_true", help="Test local code on Ubuntu without installing")
    args = parser.parse_args()
    if args.check:
        check = 'import sys; sys.path.insert(0, "server4"); import server_manager as s; print(s.HOST, s.PORT)'
        return ssh(f"exec {PYTHON} -c {shlex.quote(check)}")

    mode = "test" if args.test else "install"
    result = ssh(f"exec {PYTHON} -c {shlex.quote(UPLOAD)} {mode}", bundle(ROOT))
    if result or args.test:
        return result
    return ssh(f"exec flock -n .server4.lock {PYTHON} server4/server_manager.py", tty=True)


if __name__ == "__main__":
    sys.exit(main())
