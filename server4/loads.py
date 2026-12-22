"""Load Server 4 configuration."""
from functools import lru_cache
import json
import os
from pathlib import Path

from infisical_eu import KEYS, fetch_settings

config_path = "server4/config.json"


def load_object(path: str) -> dict:
    """Read a required JSON object without exposing its contents in diagnostics."""
    try:
        with open(path, encoding="utf-8") as source:
            value = json.load(source)
    except (OSError, ValueError) as error:
        raise RuntimeError(f"Cannot load {path} ({type(error).__name__})") from None
    if not isinstance(value, dict):
        raise RuntimeError(f"Expected a JSON object in {path}")
    return value


config = load_object(config_path)


def private_file(path: Path) -> dict:
    """Require a private, user-owned file on Ubuntu."""
    info = path.stat()
    if os.name == "posix" and (info.st_uid != os.getuid() or info.st_mode & 0o077):
        raise RuntimeError(f"Check ownership and use chmod 600 on {path.name}")
    return load_object(str(path))


def validate_settings(values: dict) -> dict[str, str]:
    """Fail closed before connecting to PostgreSQL or accepting clients."""
    for key in KEYS:
        if not isinstance(values.get(key), str) or not values[key].strip():
            raise RuntimeError(f"Missing {key}")
    port = values["SERVER4_DB_PORT"]
    if not port.isdecimal() or not 1 <= int(port) <= 65535:
        raise RuntimeError("Invalid SERVER4_DB_PORT")
    if len(values["SERVER4_JWT_SECRET"].encode()) < 32:
        raise RuntimeError("SERVER4_JWT_SECRET requires at least 32 bytes")
    return {key: values[key] for key in KEYS}


@lru_cache(maxsize=1)
def runtime_settings() -> dict[str, str]:
    """Load exactly one source at startup. Never fall back on an Infisical failure."""
    folder = Path.home() / ".config/server4"
    identity = folder / "infisical.json"
    if identity.exists():
        return validate_settings(fetch_settings(private_file(identity)))
    if any(key in os.environ for key in KEYS):
        return validate_settings(dict(os.environ))
    return validate_settings(private_file(folder / "runtime.json"))
