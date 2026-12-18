"""Start the installed Server 4 copy on Ubuntu over OpenSSH."""
import argparse
from pathlib import Path
import subprocess


def main() -> int:
    """Run in the foreground or verify imports and return the SSH exit code."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true", help="Check remote imports without starting")
    args = parser.parse_args()
    command = 'cd "$HOME/Server-project-dev" && exec "$HOME/venv/bin/python" -Bu '
    if args.check:
        command += """-c 'import sys; sys.path.insert(0, "server4"); import server_manager as s; print("Server 4 ready for startup check", s.HOST, s.PORT)'"""
    else:
        command += "server4/server_manager.py"

    ssh = ["ssh", "-T" if args.check else "-t", "-o", "ConnectTimeout=10",
           "-o", "StrictHostKeyChecking=yes", "-i", str(Path.home() / ".ssh" / "id_ed25519"),
           "administrator@85.190.97.54", command]
    return subprocess.run(ssh).returncode


if __name__ == "__main__":
    raise SystemExit(main())
