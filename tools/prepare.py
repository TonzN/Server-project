"""Run from a disposable staging directory on Ubuntu."""
import json
import os
from pathlib import Path
import shutil
import socket
import subprocess
import sys


def install(stage: Path, target: Path) -> None:
    """Preserve live state, swap tested code and keep the previous directory."""
    source = stage / "server4"
    current = json.loads((target / "config.json").read_text())
    config = json.loads((source / "config.json").read_text())
    for address in (current, config):
        with socket.socket() as probe:
            probe.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            try:
                probe.bind((address["HOST"], address["PORT"]))
            except OSError as error:
                raise SystemExit(f"Cannot install while port is unavailable. Stop Server 4 first. {error}")

    config["user_count"] = current["user_count"]
    (source / "config.json").write_text(json.dumps(config, indent=4))
    if (target / "users.json").is_file():
        shutil.copy2(target / "users.json", source / "users.json")
    backup = target.with_name("server4.previous")
    if backup.exists():
        backup.rename(stage / "expired")
    target.rename(backup)
    try:
        source.rename(target)
    except BaseException:
        backup.rename(target)
        raise


def main() -> None:
    """Fail before installation if any offline or integration test fails."""
    import fcntl

    stage = Path.cwd()
    if (sys.argv[1:] not in (["test"], ["install"])
            or stage.parent.name != "Server-project-dev" or not stage.name.startswith("tmp")):
        raise SystemExit("Use run_server.py from the project root.")
    if not (stage / "tests/test_integration.py").is_file():
        raise SystemExit("Missing integration tests")
    env = dict(os.environ, SERVER4_INTEGRATION="1", PYTHONDONTWRITEBYTECODE="1")
    result = subprocess.run([sys.executable, "tests/server4_report.py"],
                            env=env, timeout=120)
    if result.returncode:
        raise SystemExit(result.returncode)
    if sys.argv[1] == "install":
        with (stage.parent / ".server4.lock").open("a") as lock:
            try:
                fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError:
                raise SystemExit("Server 4 is running. Stop it before syncing.")
            install(stage, stage.parent / "server4")


if __name__ == "__main__":
    main()
