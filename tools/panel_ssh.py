"""Noninteractive controller for the installed Ubuntu service."""
import json
import os
import shlex
import hashlib
from pathlib import Path
import subprocess

from run_server import BASE, PYTHON, REMOTE, UPLOAD, bundle


def ssh_args(command: str) -> list[str]:
    """Pin the operator identity, verified host and noninteractive SSH mode."""
    executable = Path(os.environ.get("SystemRoot", "C:/Windows")) / "System32/OpenSSH/ssh.exe"
    return [str(executable) if os.name == "nt" else "ssh", "-T", "-F", "none",
            "-o", "IdentitiesOnly=yes", "-o", "PreferredAuthentications=publickey", "-o", "BatchMode=yes", "-o", "StrictHostKeyChecking=yes",
            "-o", "ConnectTimeout=6", "-i", str(Path.home() / ".ssh/id_ed25519"),
            REMOTE, BASE + command]


def request(action: str = "status", command: dict | None = None) -> dict:
    """Only transport operator parameters on stdin, never as shell fragments."""
    if action not in ("status", "start", "stop"):
        raise ValueError("Invalid operation")
    args = ssh_args(f"exec {PYTHON} - {action}")
    source = Path(__file__).with_name("panel_probe.py").read_bytes()
    if command is not None:
        encoded = repr(json.dumps(command)).encode("ascii")
        source = source.replace(b"OPERATOR_REQUEST = None", b"OPERATOR_REQUEST = json.loads(" + encoded + b")")
    response = subprocess.run(args, input=source,
                              stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, check=True,
                              timeout=22 if action == "status" else 60,
                              creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    return json.loads(response.stdout)


def release(action: str, folder: str, tested: bytes | None) -> tuple[bytes | None, str]:
    """Test a bundle or install exactly the tested bytes. Only return safe report lines."""
    if action == "test":
        root = Path(folder)
        if not folder or not (root / "server4/migrations/004_account_controls.sql").is_file():
            return None, "Select the Server 4 project root containing migration 004."
        payload = bundle(root)
    elif action == "deploy" and tested:
        payload = tested
    else:
        raise ValueError("Test a project before deployment")
    digest = hashlib.sha256(payload).hexdigest()[:16]
    args = ssh_args(f"exec {PYTHON} -c {shlex.quote(UPLOAD)} {action}")
    result = subprocess.run(args, input=payload, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                            timeout=350, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    if result.returncode == 255:
        raise subprocess.CalledProcessError(255, args)
    messages = {42: "Blocked: migration versions do not match server4_dev. No service change.",
                43: "Installation failed. Previous code restored.",
                44: "Rollback could not be verified. Check the service immediately."}
    outcome = messages.get(result.returncode, "Failed. Check tests and service status.")
    if result.returncode == 0:
        outcome = "Tests passed. Ready to deploy." if action == "test" else "Deployment complete. Listener verified."
    lines = []
    for raw in result.stdout.decode("utf-8", "replace").splitlines():
        line = raw.strip()
        if line.startswith(("[OK]", "[FEIL]", "[HOPPET")):
            lines.append(line)
        elif line and line.split()[-1].replace("/", "").isdigit() and "/" in line.split()[-1]:
            lines.extend(["", line])
    return (payload if result.returncode == 0 and action == "test" else None,
            "\n".join([outcome, "Bundle " + digest, ""] + lines))
