"""One-shot SSH helper. No database contents or credentials leave Ubuntu."""
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import re
import secrets
import subprocess
import tempfile
import time

from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes

ROOT = Path.home() / ".local/state/server4/backups"
KEY = Path.home() / ".config/server4/backup.key"
HEADER = b"Server4-dev-v1"
CHUNK = 1024 * 1024


def key(create: bool) -> bytes:
    """Provision a dedicated owner-only recovery key once, never replace it."""
    if create and not KEY.exists():
        if any(ROOT.glob("*.s4bak")):
            raise ValueError("Missing recovery key")
        with KEY.open("xb") as target:
            target.write(secrets.token_bytes(32))
    info = KEY.lstat()
    if KEY.is_symlink() or info.st_uid != os.getuid() or info.st_mode & 0o077 or info.st_size != 32:
        raise ValueError("Check the recovery key")
    return KEY.read_bytes()


@contextmanager
def opened(path: Path) -> Iterator:
    """Authenticate and decrypt an archive into an unnamed file, ready for pg_restore on stdin."""
    with tempfile.TemporaryFile(dir=ROOT) as temp, path.open("rb") as source:
        archive = source
        if path.suffix == ".s4bak":
            if source.read(len(HEADER)) != HEADER:
                raise ValueError("Invalid header")
            nonce = source.read(12)
            decrypt = Cipher(algorithms.AES(key(False)), modes.GCM(nonce)).decryptor()
            decrypt.authenticate_additional_data(HEADER)
            left = os.fstat(source.fileno()).st_size - source.tell() - 16
            while left > 0:
                block = source.read(min(left, CHUNK))
                if not block:
                    raise ValueError("Truncated backup")
                temp.write(decrypt.update(block))
                left -= len(block)
            temp.write(decrypt.finalize_with_tag(source.read(16)))
            archive = temp
        archive.seek(0)
        yield archive


def verify(path: Path) -> None:
    """Read the full PostgreSQL payload of an authenticated archive."""
    with opened(path) as archive:
        for options in (["--list"], ["--file", "/dev/null"]):
            archive.seek(0)
            subprocess.run(["pg_restore", *options], stdin=archive, stdout=subprocess.DEVNULL,
                           stderr=subprocess.DEVNULL, timeout=240, check=True)


def create_backup() -> str:
    """Write an authenticated custom-format dump and expose it only after verification."""
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    name = f"server4_dev-{stamp}-{secrets.token_hex(4)}.s4bak"
    nonce = secrets.token_bytes(12)
    encrypt = Cipher(algorithms.AES(key(True)), modes.GCM(nonce)).encryptor()
    encrypt.authenticate_additional_data(HEADER)
    with tempfile.TemporaryDirectory(dir=ROOT) as stage:
        path = Path(stage) / name
        with path.open("xb") as target, tempfile.TemporaryFile(dir=stage) as dump:
            subprocess.run(["sudo", "-n", "-u", "postgres", "pg_dump", "-Fc", "-d", "server4_dev"],
                           stdout=dump, stderr=subprocess.DEVNULL, timeout=300, check=True)
            dump.seek(0)
            target.write(HEADER + nonce)
            for block in iter(lambda: dump.read(CHUNK), b""):
                target.write(encrypt.update(block))
            target.write(encrypt.finalize() + encrypt.tag)
            target.flush()
            os.fsync(target.fileno())
        verify(path)
        os.link(path, ROOT / name)
    return name


def schema() -> dict:
    """Compare catalog IDs and installed migration files without running migrations."""
    raw = subprocess.check_output(["sudo", "-n", "-u", "postgres", "psql", "-XAt",
                                   "-d", "server4_dev", "-v", "ON_ERROR_STOP=1",
                                   "-c", "SELECT version FROM server4_migrations ORDER BY version"],
                                  stderr=subprocess.DEVNULL, timeout=10, text=True)
    files = {p.name: hashlib.sha256(p.read_bytes().replace(b"\r\n", b"\n")).hexdigest()
             for p in Path("server4/migrations").glob("*.sql")}
    return {"ids": [int(line) for line in raw.splitlines()], "files": files}


def psql(sql: str) -> str:
    """Send SQL on stdin to one fixed database, never via the shell or logs."""
    result = subprocess.run(["sudo", "-n", "-u", "postgres", "psql", "-XqAt",
                             "-d", "server4_dev", "-v", "ON_ERROR_STOP=1", "-f", "-"],
                            input=sql.encode(), stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                            timeout=180, check=True)
    return result.stdout.decode().strip()


def privileges(grants: str) -> str:
    """Generate catalog checks for the table and column grants used by Server 4."""
    if "\\" in grants or not grants.strip().endswith(";"):
        raise ValueError("Unsupported grant file")
    checks = []
    for line in re.sub(r"--[^\n]*", "", grants).split(";"):
        if not line.strip():
            continue
        match = re.fullmatch(r"GRANT ([A-Z, ]+?)(?: \(([a-z_, ]+)\))? ON ([a-z_, ]+) TO server4_app", line.strip())
        if not match:
            raise ValueError("Unsupported grant")
        actions, columns, tables = match.groups()
        for table in tables.replace(" ", "").split(","):
            for action in actions.replace(" ", "").split(","):
                if action not in {"SELECT", "INSERT", "UPDATE", "DELETE"}:
                    raise ValueError("Unsupported privilege")
                if columns:
                    for col in columns.replace(" ", "").split(","):
                        checks.append(f"has_column_privilege('server4_app','public.{table}','{col}','{action}')")
                else:
                    checks.append(f"has_table_privilege('server4_app','public.{table}','{action}')")
    if not checks:
        raise ValueError("Missing grants")
    return " AND ".join(checks)


def script_body(text: str, number: int) -> str:
    """Unwrap one transaction so all pending files and grants commit together."""
    body = re.sub(r"(?m)^\s*--[^\n]*", "", text).strip()
    if not body.startswith("BEGIN;") or not body.endswith("COMMIT;"):
        raise ValueError("Expected a transaction")
    body = body[6:-7].strip()
    if "\\" in body or not body.endswith(";"):
        raise ValueError("Unsupported SQL")
    marker = rf"INSERT INTO server4_migrations\s*\(version\)\s*VALUES\s*\({number}\)"
    versions = 0
    for statement in body[:-1].split(";"):
        if re.fullmatch(marker, statement.strip(), re.I):
            versions += 1
        elif not re.match(r"(?:CREATE (?:UNIQUE )?(?:TABLE|INDEX)|ALTER TABLE)\s", statement.strip(), re.I):
            raise ValueError("Unsupported migration")
    if versions != 1:
        raise ValueError("Invalid version marker")
    return body


def plan(source: dict) -> dict:
    """Require a contiguous current prefix and unchanged installed migration files."""
    live = schema()
    ids = live["ids"]
    files = source["files"]
    names = sorted(files)
    if not ids or ids != list(range(1, len(ids)+1)) or len(ids) > len(names):
        raise ValueError("Unexpected database versions")
    hashes = {}
    for version, name in enumerate(names, 1):
        if not re.fullmatch(f"{version:03d}_[a-zA-Z0-9_]+[.]sql", name):
            raise ValueError("Unexpected migration ID")
        hashes[name] = hashlib.sha256(files[name].encode()).hexdigest()
    if any(hashes.get(name) != digest for name, digest in live["files"].items()):
        raise ValueError("Installed SQL changed")
    pending = names[len(ids):]
    for version, name in enumerate(pending, len(ids)+1):
        script_body(files[name], version)
    check = privileges(source["grants"])
    return dict(ids=ids, pending=pending, hashes=hashes,
                grants_hash=hashlib.sha256(source["grants"].encode()).hexdigest(),
                grants_needed=bool(pending) or psql("SELECT " + check + ";") != "t")


def transaction(source: dict, approved: dict) -> str:
    """Recheck the ledger under lock and verify the result before commit."""
    ids = approved["ids"]
    before = ",".join(map(str, ids))
    after = ",".join(map(str, range(1, len(source["files"])+1)))
    ledger = "ARRAY(SELECT version FROM public.server4_migrations ORDER BY version)"
    parts = ["BEGIN;", "SET LOCAL lock_timeout='5s'; SET LOCAL statement_timeout='90s';",
             "SET LOCAL search_path=public;", "LOCK TABLE public.server4_migrations IN EXCLUSIVE MODE;",
             f"SELECT 1 / (({ledger} = ARRAY[{before}])::int);"]
    for number, name in enumerate(approved["pending"], len(ids)+1):
        parts.append(script_body(source["files"][name], number))
    grants = source["grants"]
    parts.extend([grants, f"SELECT 1 / (({ledger} = ARRAY[{after}])::int);",
                  "SELECT 1 / ((" + privileges(grants) + ") IS TRUE)::int;", "COMMIT;"])
    return "\n".join(parts)


def apply_plan(task: dict) -> dict:
    """Serialize with deployment and require a new verified archive before writes."""
    source, approved = task["source"], task["approved"]
    if plan(source) != approved:
        return {"error": "changed"}
    sql = transaction(source, approved)
    try:
        archive = create_backup()
    except Exception:
        return {"error": "backup_failed"}
    try:
        if plan(source) != approved:
            return {"error": "changed"}
        psql(sql)
        result = plan(source)
        if result["pending"] or result["grants_needed"]:
            return {"error": "unconfirmed"}
        return {"plan": result, "archive": archive}
    except Exception:
        return {"error": "unconfirmed"}


def cleanup_candidates(paths: dict, days: int) -> list:
    """Keep the newest three managed archives, all legacy dumps and unknown files."""
    if type(days) is not int or not 1 <= days <= 3650:
        raise ValueError("Invalid age")
    files = sorted((p for p in paths.values() if re.fullmatch(
        r"server4_dev-\d{8}T\d{6}Z-[0-9a-f]{8}\.s4bak", p.name)), reverse=True)
    cutoff = time.time() - days * 86400
    candidates = []
    for path in files[3:]:
        stat = path.lstat()
        created = datetime.strptime(path.name[12:28], "%Y%m%dT%H%M%SZ").replace(tzinfo=timezone.utc)
        if max(created.timestamp(), stat.st_mtime) < cutoff and stat.st_nlink == 1:
            candidates.append([path.name, stat.st_ino, stat.st_mtime_ns, stat.st_size])
    return candidates


def archives() -> dict:
    """Ignore symlinks, temporary files and non-archive names."""
    return {p.name: p for p in ROOT.glob("*") if not p.is_symlink() and p.is_file()
            and re.fullmatch(r"[a-zA-Z0-9_-]+\.(?:dump|s4bak)", p.name)}


def execute(task: dict) -> dict:
    """Run one SSH task in the dedicated development environment."""
    import fcntl

    os.umask(0o077)
    kind = task["kind"]
    if kind == "schema":
        return schema()
    if kind == "plan":
        try:
            return {"plan": plan(task["source"])}
        except ValueError:
            return {"error": "mismatch"}
    if kind not in ("backups", "backup", "verify", "apply", "prune", "preview_cleanup"):
        raise ValueError("Unknown task")
    checked = ""
    if kind in ("backup", "apply"):
        ROOT.mkdir(mode=0o700, parents=True, exist_ok=True)
    if ROOT.exists() and (ROOT.is_symlink() or ROOT.stat().st_uid != os.getuid()):
        raise ValueError("Unsafe directory")
    if kind in ("backup", "apply", "prune"):
        with Path(".deployment.lock").open("a") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            ROOT.chmod(0o700)
            if kind == "apply":
                return apply_plan(task)
            if kind == "backup":
                checked = create_backup()
            if kind == "prune":
                paths = archives()
                candidates = cleanup_candidates(paths, task["days"])
                if not candidates or candidates != task["approved"]:
                    return {"error": "changed"}
                latest = max(p for p in paths.values() if re.fullmatch(
                    r"server4_dev-\d{8}T\d{6}Z-[0-9a-f]{8}\.s4bak", p.name))
                verify(latest)
                if cleanup_candidates(archives(), task["days"]) != candidates:
                    return {"error": "changed"}
                for name, *_ in candidates:
                    paths[name].unlink()
    paths = archives()
    if kind == "preview_cleanup":
        return {"candidates": cleanup_candidates(paths, task["days"]), "days": task["days"]}
    if kind == "verify":
        checked = task["name"]
        verify(paths[checked])
    rows = [{"file": p.name, "size": p.stat().st_size, "modified": p.stat().st_mtime}
            for p in paths.values()]
    return {"rows": sorted(rows, key=lambda row: row["modified"], reverse=True), "verified": checked,
            "removed": len(task["approved"]) if kind == "prune" else 0}


if __name__ == "__main__":
    try:
        print(json.dumps(execute(TASK)))
    except Exception:
        print(json.dumps({"error": "Operation failed. Check key, permissions, available space and PostgreSQL."}))
