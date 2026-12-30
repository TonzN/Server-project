"""Wire format shared by the desktop transport and its tests."""
import hashlib
import hmac
import json
from pathlib import Path
from typing import Any


class ClientError(Exception):
    """A code safe for presentation without exposing packet contents."""


def file_mark(path: Path) -> bytes:
    """Compute a release marker from the complete file, distinct from the public manifest digest."""
    digest = hashlib.sha256(b"SuperApp-file-v1\0")
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.digest()


def build_proof(mark: bytes, challenge: str, action: str, version: str, user: str) -> str:
    """Bind a public-file possession check to this handshake, not a device identity."""
    message = json.dumps(["SuperApp-v1", challenge, action, version, user], separators=(",", ":"))
    return hmac.digest(mark, message.encode(), "sha256").hex()


def packet(action: str, data: Any, token: str, tag: str) -> bytes:
    """Encode exactly one request, without retaining credentials."""
    return json.dumps(dict(v=1, action=action, data=data, token=token, tag=tag)).encode()


def unpack(raw: str | bytes) -> tuple[Any, str]:
    """Keep legacy strings and JSON objects separate."""
    pair = json.loads(raw)["data"]
    if not isinstance(pair, list) or len(pair) != 2 or not isinstance(pair[1], str):
        raise ClientError("protocol")
    return pair[0], pair[1]


def result(payload: Any) -> dict:
    """Only accept structured social replies."""
    if not isinstance(payload, dict):
        raise ClientError("protocol")
    if payload.get("ok") is not True:
        raise ClientError(payload.get("error", "protocol"))
    if not isinstance(payload.get("result"), dict):
        raise ClientError("protocol")
    return payload["result"]
