"""Read Server 4 operational metadata over SSH. Run on Ubuntu via stdin."""
from collections import deque
import json
from pathlib import Path
import re
import subprocess
import sys
import shutil
import socket
import time

UNIT = "server4.service"
OPERATOR_REQUEST = None
TABLES = """
SELECT COALESCE(json_agg(schemaname || '.' || tablename ORDER BY schemaname, tablename),'[]')
FROM pg_tables WHERE schemaname NOT IN ('pg_catalog','information_schema')
AND schemaname NOT LIKE 'pg_toast%' AND schemaname NOT LIKE 'pg_temp%';
"""
DATABASES = """
SELECT COALESCE(json_agg(json_build_object(
    'name',datname, 'sessions',sessions, 'app',app) ORDER BY datname),'[]')
FROM (
    SELECT d.datname, count(a.pid) AS sessions,
           count(a.pid) FILTER (WHERE a.usename='server4_app') AS app
    FROM pg_database d LEFT JOIN pg_stat_activity a ON a.datid=d.oid
        AND a.backend_type='client backend' AND a.pid<>pg_backend_pid()
    WHERE NOT d.datistemplate AND d.datallowconn AND d.datname <> 'postgres'
    GROUP BY d.datname
) AS databases;
"""


def run(*args: str, timeout: int = 5) -> str:
    """Run a fixed command and keep diagnostics off the transport."""
    return subprocess.run(args, timeout=timeout, check=True, stdin=subprocess.DEVNULL,
                          stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                          encoding="utf-8").stdout.strip()


def query(name: str, statement: str) -> list:
    """Query catalog metadata only, with a read-only transaction and bounded wait."""
    if not re.fullmatch(r"[a-zA-Z0-9_-]+", name):
        raise ValueError("Unsupported database name")
    return json.loads(run("sudo", "-n", "-u", "postgres", "psql", "-XqAt",
                          "-v", "ON_ERROR_STOP=1", "-d", name, "-c",
                          "BEGIN READ ONLY; SET LOCAL statement_timeout='2s'; " + statement + " COMMIT;"))


def databases() -> list:
    """Separate metadata availability from established application sessions."""
    rows = query("postgres", DATABASES)
    for row in rows:
        try:
            row["tables"] = query(row["name"], TABLES)
        except (ValueError, subprocess.SubprocessError):
            row["tables"] = None
    return rows


def events(path: Path) -> list[str]:
    """Only forward timestamps, severity and event codes from the private log."""
    pattern = re.compile(r"^(\d{4}-\d\d-\d\d \d\d:\d\d:\d\d),\d+ (\w+) [\w.]+ event=([a-z_0-9]+)\b")
    lines = []
    with path.open(encoding="utf-8", errors="replace") as source:
        for line in deque(source, 800):
            match = pattern.match(line)
            if match:
                ref = re.match(r" ref=([a-f0-9]{10})\b", line[match.end():])
                lines.append("   ".join(match.groups()) + ("   " + ref[1] if ref else ""))
    return lines


def online() -> list:
    """Read one private presence snapshot, with no session credentials."""
    with socket.socket(socket.AF_UNIX) as sock:
        sock.settimeout(2)
        sock.connect(".logs/online.sock")
        with sock.makefile("rb") as stream:
            return json.loads(stream.read(524288))


def resources() -> dict:
    """Sample host counters for the default network interface and root filesystem."""
    device = next(row.split()[0] for row in Path("/proc/net/route").read_text().splitlines()[1:]
                  if row.split()[1] == "00000000")
    net = Path("/sys/class/net") / device / "statistics"
    cpu = list(map(int, Path("/proc/stat").read_text().splitlines()[0].split()[1:9]))
    memory = {line.split(":")[0]: int(line.split()[1]) for line in Path("/proc/meminfo").read_text().splitlines()}
    disk = shutil.disk_usage("/")
    return dict(interface=device, time=time.monotonic(), cpu=sum(cpu), idle=cpu[3] + cpu[4],
                rx=int((net / "rx_bytes").read_text()), tx=int((net / "tx_bytes").read_text()),
                memory=memory["MemTotal"] * 1024, used=(memory["MemTotal"] - memory["MemAvailable"]) * 1024,
                disk=disk.total, occupied=disk.used)


def operator(command: dict) -> dict:
    """Send one bounded request over the service's private owner-only socket."""
    with socket.socket(socket.AF_UNIX) as sock:
        sock.settimeout(15)
        sock.connect(".logs/operator.sock")
        sock.sendall(json.dumps(command).encode() + bytes([10]))
        with sock.makefile("rb") as stream:
            return json.loads(stream.read(8_000_000))


def snapshot(action: str) -> dict:
    """Start or stop only the fixed service, then report independent checks."""
    if action not in ("status", "start", "stop"):
        raise ValueError("Invalid operation")
    if action != "status":
        run("sudo", "-n", "systemctl", action, UNIT, timeout=36)
    fields = run("systemctl", "show", UNIT,
                 "--property=ActiveState,MainPID,LoadState,ActiveEnterTimestamp,UnitFileState")
    info = dict(line.split("=", 1) for line in fields.splitlines())
    pid = int(info["MainPID"])
    sockets = run("ss", "-H", "-ltnp", "sport = :8765")
    state = info["ActiveState"] if info["LoadState"] == "loaded" else "missing"
    ready = bool(pid and f"pid={pid}," in sockets and "127.0.0.1:8765" in sockets)
    report = dict(state=state, pid=pid, ready=ready, occupied=bool(sockets),
                  boot=info["UnitFileState"], since=info["ActiveEnterTimestamp"] if pid else "")
    try:
        report["databases"] = databases()
    except (ValueError, OSError, subprocess.SubprocessError):
        report["databases"] = None
    try:
        report["events"] = events(Path(".logs/server4.log"))
    except OSError:
        report["events"] = None
    try:
        report["online"] = online() if ready else None
    except (ValueError, OSError):
        report["online"] = None
    try:
        report["resources"] = resources()
    except (OSError, ValueError, StopIteration, KeyError, IndexError):
        report["resources"] = None
    if OPERATOR_REQUEST is not None and ready:
        try:
            if OPERATOR_REQUEST["action"] in ("client_policy", "activate_minimum"):
                report["policy"] = operator(OPERATOR_REQUEST)
                return report
            if OPERATOR_REQUEST["action"] != "accounts":
                report["operation"] = operator(OPERATOR_REQUEST)["ok"]
            reply = operator({"action": "accounts"})
            report["accounts"], report["mobile"] = reply.get("accounts"), reply.get("mobile")
        except (ValueError, OSError, KeyError):
            report["accounts"] = None
    return report


if __name__ == "__main__":
    print(json.dumps(snapshot(sys.argv[1])))
