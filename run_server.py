"""Test and start the local Server 4 version on Ubuntu over OpenSSH."""
import argparse
import io
from pathlib import Path
import secrets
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
        for module in ("__init__", "contracts", "transport", "state"):
            path = root / "client" / (module + ".py")
            archive.write(path, path.relative_to(root))
        for path in (root / "server4/migrations").glob("*.sql"):
            archive.write(path, path.relative_to(root))
        archive.write(root / "run_server.py", "run_server.py")
        archive.write(root / "tools/panel_probe.py", "tools/panel_probe.py")
        archive.write(root / "tools/panel_ssh.py", "tools/panel_ssh.py")
        archive.write(root / "tools/prepare.py", "tools/prepare.py")
        archive.write(root / "tools/infisical_setup.py", "tools/infisical_setup.py")
        archive.write(root / "tools/server4_schema.sql", "tools/server4_schema.sql")
        archive.write(root / "tools/social_grants.sql", "tools/social_grants.sql")
    return buffer.getvalue()


def ssh(command: str, payload: bytes | None = None, tty: bool = False) -> int:
    """Send an optional binary archive without terminal conversion."""
    args = ["ssh", "-t" if tty else "-T", "-o", "ConnectTimeout=10",
            "-o", "StrictHostKeyChecking=yes", "-i", str(Path.home() / ".ssh/id_ed25519"),
            REMOTE, BASE + command]
    return subprocess.run(args, input=payload).returncode


def connect_infisical() -> int:
    """Transfer only the setup code and prompt for identities in a private SSH terminal."""
    directory = ".infisical-setup-" + secrets.token_hex(8)
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        archive.write(ROOT / "server4/infisical_eu.py", "infisical_eu.py")
        archive.write(ROOT / "tools/infisical_setup.py", "setup.py")
    extract = "import io,sys,zipfile; zipfile.ZipFile(io.BytesIO(sys.stdin.buffer.read())).extractall()"
    upload = f"umask 077 && mkdir {directory} && cd {directory} && {PYTHON} -c {shlex.quote(extract)}"
    result = ssh(upload, buffer.getvalue())
    if result:
        return result
    try:
        return ssh(f"exec {PYTHON} {directory}/setup.py", tty=True)
    finally:
        ssh(f"rm -f {directory}/setup.py {directory}/infisical_eu.py && rmdir {directory}")


def main() -> int:
    """Run tests before installing, then attach to the remote foreground process."""
    parser = argparse.ArgumentParser(description=__doc__)
    modes = parser.add_mutually_exclusive_group()
    modes.add_argument("--logs", action="store_true", help="Follow server events in a new Windows terminal")
    modes.add_argument("--follow-logs", action="store_true", help="Follow server events in this terminal")
    modes.add_argument("--check", action="store_true", help="Check installed imports only")
    modes.add_argument("--test", action="store_true", help="Test local code on Ubuntu without installing")
    modes.add_argument("--connect-infisical", action="store_true", help="Connect Ubuntu to Infisical EU")
    args = parser.parse_args()
    if args.logs and sys.platform == "win32":
        subprocess.Popen([sys.executable, str(ROOT / "run_server.py"), "--follow-logs"],
                         creationflags=subprocess.CREATE_NEW_CONSOLE)
        return 0
    if args.logs or args.follow_logs:
        print("Server 4 | Direkte logg fra Ubuntu | Ctrl+C lukker bare loggen", flush=True)
        try:
            return ssh("exec tail -n 40 -F -- .logs/server4.log", tty=True)
        except KeyboardInterrupt:
            return 0
    if args.connect_infisical:
        return connect_infisical()
    if args.check:
        check = 'import sys; sys.path.insert(0, "server4"); import server_manager as s; print(s.HOST, s.PORT)'
        return ssh(f"exec {PYTHON} -c {shlex.quote(check)}")

    mode = "test" if args.test else "install"
    result = ssh(f"exec {PYTHON} -c {shlex.quote(UPLOAD)} {mode}", bundle(ROOT))
    if result or args.test:
        return result
    return ssh("if test -f /etc/systemd/system/server4.service; then "
               "exec sudo -n systemctl start server4.service; "
               f"else exec flock -n .server4.lock {PYTHON} server4/server_manager.py; fi", tty=True)


if __name__ == "__main__":
    sys.exit(main())
