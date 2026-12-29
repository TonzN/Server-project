"""One-shot SSH helper. No database contents or credentials leave Ubuntu."""
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import re
import secrets
import subprocess
import tempfile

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


def verify(path: Path) -> None:
    """Authenticate encrypted archives, then read the full PostgreSQL payload."""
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


def execute(task: dict) -> dict:
    """List, create or check existing files. No restore or delete operation."""
    os.umask(0o077)
    kind = task["kind"]
    if kind == "schema":
        return schema()
    if kind not in ("backups", "backup", "verify"):
        raise ValueError("Unknown task")
    checked = ""
    if kind == "backup":
        ROOT.mkdir(mode=0o700, parents=True, exist_ok=True)
    if ROOT.exists():
        if ROOT.is_symlink() or ROOT.stat().st_uid != os.getuid():
            raise ValueError("Unsafe directory")
        if kind == "backup":
            ROOT.chmod(0o700)
            checked = create_backup()
    paths = {p.name: p for p in ROOT.glob("*") if not p.is_symlink() and p.is_file()
             and re.fullmatch(r"[a-zA-Z0-9_-]+\.(?:dump|s4bak)", p.name)}
    if kind == "verify":
        checked = task["name"]
        verify(paths[checked])
    rows = [{"file": p.name, "size": p.stat().st_size, "modified": p.stat().st_mtime}
            for p in paths.values()]
    return {"rows": sorted(rows, key=lambda row: row["modified"], reverse=True), "verified": checked}


if __name__ == "__main__":
    try:
        print(json.dumps(execute(TASK)))
    except Exception:
        print(json.dumps({"error": "Operation failed. Check key, permissions, available space and PostgreSQL."}))
