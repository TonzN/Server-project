"""One-time setup on Ubuntu. Credentials are entered only in the SSH terminal."""
from getpass import getpass
import json
import os
from pathlib import Path
import sys
from tempfile import NamedTemporaryFile

from infisical_eu import KEYS, fetch_settings, login, request


def activate(folder: Path, reader: dict, writer: dict | None = None) -> None:
    """Create missing dev secrets, confirm exact readback, then switch the local source."""
    identity = folder / "infisical.json"
    source = folder / "runtime.json"
    if identity.exists():
        raise RuntimeError("Infisical is already configured")
    if os.name == "posix" and (source.stat().st_mode & 0o077 or source.stat().st_uid != os.getuid()):
        raise RuntimeError("Check runtime.json ownership and permissions")
    values = json.loads(source.read_text())
    current = fetch_settings(reader)
    if any(current[key] != values[key] for key in current):
        raise RuntimeError("Conflicting values in Infisical. Nothing overwritten")
    missing = [key for key in KEYS if key not in current]
    if missing:
        if writer is None:
            raise RuntimeError("A temporary writer is required for initial import")
        request("/api/v4/secrets/batch", {
            "projectId": reader["projectId"], "environment": "dev", "secretPath": "/",
            "secrets": [{"secretKey": key, "secretValue": values[key]} for key in missing],
        }, login(writer))
    if fetch_settings(reader) != {key: values[key] for key in KEYS}:
        raise RuntimeError("Readback failed. Local settings retained")
    with NamedTemporaryFile(mode="w", dir=folder) as temp:
        json.dump(reader, temp)
        temp.flush()
        os.fsync(temp.fileno())
        os.link(temp.name, identity)
    source.unlink()


def main() -> None:
    """Read Universal Auth credentials without echo or shell history."""
    if not sys.stdin.isatty():
        raise SystemExit("An interactive SSH terminal is required")
    folder = Path.home() / ".config/server4"
    if (folder / "infisical.json").exists():
        raise SystemExit("Infisical is already configured")
    print("Infisical Cloud EU / dev / root. Use a dedicated Server 4 project.")
    reader = {"projectId": input("Project ID: ").strip(),
              "clientId": input("Reader client ID: ").strip(),
              "clientSecret": getpass("Reader client secret: ").strip()}
    if not all(reader.values()):
        raise SystemExit("Missing reader settings")
    writer = None
    if len(fetch_settings(reader)) < len(KEYS):
        writer = {"clientId": input("Temporary writer client ID: ").strip(),
                  "clientSecret": getpass("Temporary writer client secret: ").strip()}
        if writer["clientId"] == reader["clientId"]:
            raise SystemExit("Use separate reader and writer identities")
    activate(folder, reader, writer)
    print("Verified Infisical EU. Revoke the temporary writer in Infisical now.")


if __name__ == "__main__":
    try:
        main()
    except Exception as error:
        raise SystemExit(f"Setup failed ({type(error).__name__}). Check project, permissions and network.") from None
