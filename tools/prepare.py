"""Run from a disposable staging directory on Ubuntu."""
import json
import os
from pathlib import Path
import shutil
import socket
import subprocess
import sys
import time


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


def service(action: str) -> None:
    """Operate on the development service only."""
    subprocess.run(["sudo", "-n", "systemctl", action, "server4.service"], check=True,
                   timeout=45, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


def healthy() -> bool:
    """Require a stable listener owned by the systemd process after pool startup."""
    last = ""
    for _ in range(24):
        time.sleep(1)
        pid = subprocess.check_output(["systemctl", "show", "-p", "MainPID", "--value",
                                       "server4.service"], timeout=5, text=True).strip()
        sockets = subprocess.check_output(["ss", "-H", "-ltnp", "sport = :8765"], timeout=5, text=True)
        if pid.isdigit() and pid != "0" and f"pid={pid}," in sockets and "127.0.0.1:8765" in sockets:
            if last == pid:
                return True
            last = pid
        else:
            last = ""
    return False


def schema_ready(stage: Path) -> bool:
    """Compare applied and packaged migration IDs. Never run SQL from the bundle."""
    versions = {int(p.name.split("_")[0]) for p in (stage / "server4/migrations").glob("*.sql")}
    result = subprocess.check_output(["sudo", "-n", "-u", "postgres", "psql", "-XAt",
                                      "-d", "server4_dev", "-c", "SELECT version FROM server4_migrations"],
                                     text=True, timeout=8)
    return bool(versions) and versions == {int(line) for line in result.splitlines()}


def deploy(stage: Path) -> int:
    """Swap after tests and schema checks. Restore previous code if startup fails."""
    import fcntl

    root = stage.parent
    target = root / "server4"
    with (root / ".deployment.lock").open("a") as deployment:
        fcntl.flock(deployment, fcntl.LOCK_EX | fcntl.LOCK_NB)
        if not schema_ready(stage):
            return 42
        swapped = False
        active = subprocess.run(["systemctl", "is-active", "--quiet", "server4.service"]).returncode == 0
        service("stop")
        try:
            with (root / ".server4.lock").open("a") as lock:
                fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
                install(stage, target)
                swapped = True
            service("start")
            if healthy():
                return 0
        except (Exception, SystemExit):
            pass
        try:
            if swapped:
                service("stop")
                target.rename(stage / "rejected")
                (root / "server4.previous").rename(target)
            if active:
                service("reset-failed")
                service("start")
                if not healthy():
                    return 44
            return 43
        except Exception:
            return 44


def main() -> None:
    """Fail before installation if any offline or integration test fails."""
    import fcntl

    stage = Path.cwd()
    if (sys.argv[1:] not in (["test"], ["install"], ["deploy"])
            or stage.parent.name != "Server-project-dev" or not stage.name.startswith("tmp")):
        raise SystemExit("Use run_server.py from the project root.")
    if not (stage / "tests/test_integration.py").is_file():
        raise SystemExit("Missing integration tests")
    env = dict(os.environ, SERVER4_INTEGRATION="1", PYTHONDONTWRITEBYTECODE="1")
    result = subprocess.run([sys.executable, "tests/server4_report.py"],
                            env=env, timeout=120)
    if result.returncode:
        raise SystemExit(result.returncode)
    if sys.argv[1] == "deploy":
        raise SystemExit(deploy(stage))
    if sys.argv[1] == "install":
        with (stage.parent / ".server4.lock").open("a") as lock:
            try:
                fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError:
                raise SystemExit("Server 4 is running. Stop it before syncing.")
            install(stage, stage.parent / "server4")


if __name__ == "__main__":
    main()
