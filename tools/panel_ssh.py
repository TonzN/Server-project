"""Noninteractive controller for the installed Ubuntu service."""
import json
import os
from pathlib import Path
import subprocess

from run_server import BASE, PYTHON, REMOTE


def request(action: str = "status") -> dict:
    """Send the fixed probe on stdin and never return SSH diagnostics or secrets."""
    if action not in ("status", "start", "stop"):
        raise ValueError("Invalid operation")
    executable = Path(os.environ.get("SystemRoot", "C:/Windows")) / "System32/OpenSSH/ssh.exe"
    args = [str(executable) if os.name == "nt" else "ssh", "-T", "-F", "none",
            "-o", "IdentitiesOnly=yes", "-o", "PreferredAuthentications=publickey", "-o", "BatchMode=yes", "-o", "StrictHostKeyChecking=yes",
            "-o", "ConnectTimeout=6", "-i", str(Path.home() / ".ssh/id_ed25519"),
            REMOTE, BASE + f"exec {PYTHON} - {action}"]
    response = subprocess.run(args, input=Path(__file__).with_name("panel_probe.py").read_bytes(),
                              stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, check=True,
                              timeout=22 if action == "status" else 60,
                              creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    return json.loads(response.stdout)
