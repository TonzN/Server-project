"""Wire format shared by the desktop transport and its tests."""
import json
from typing import Any


class ClientError(Exception):
    """A code safe for presentation without exposing packet contents."""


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
