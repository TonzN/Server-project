"""Internal Server 4 data contracts.

These definitions are *documentation and compatibility helpers*, not a change to
the WebSocket wire format. All emitted payloads preserve Server 3 shapes.
"""
from __future__ import annotations

import json
from datetime import datetime
from typing import Any, Iterable, Literal, Mapping, TypedDict


class DatabaseUser(TypedDict):
    username: str
    password: str  # Argon2 hash; never a plaintext password.
    id: str
    permission_level: str
    security_mode: str


class SessionProfile(TypedDict):
    name: str
    id: str
    connection_error_count: int
    heartbeat: float
    socket: Any
    subscribed_room: str | None
    rooms_joined: list[list[str]]


class DirectRoom(TypedDict):
    users: list[str]
    active_users: set[str]


class RequestPacket(TypedDict):
    v: Literal[1]
    action: str
    data: Any
    tag: str
    token: str | None


class ResponseEnvelope(TypedDict):
    data: list[Any]


class ChatPayload(TypedDict):
    user: str
    message: str | list[dict[str, Any]]
    signal: Literal["chat"]


class MessageInsert(TypedDict):
    sender: str
    receiver: str
    message: str


class OnlineUsers(TypedDict):
    data: list[str]


class OnlineResponse(TypedDict):
    data: OnlineUsers
    signal: Any


class GroupMember(TypedDict):
    name: str


class RoomJoined(TypedDict):
    status: Literal["success"]
    room_id: str


def user_insert_values(user: DatabaseUser) -> list[str]:
    """Return users INSERT parameters in the existing SQL column order."""
    return [user["username"], user["password"], user["id"],
            user["permission_level"], user["security_mode"]]


def build_chat(user: str, message: str | list[dict[str, Any]]) -> ChatPayload:
    """Construct the inner payload shared by push and history responses."""
    return {"user": user, "message": message, "signal": "chat"}


def build_history(user: str, rows: Iterable[Mapping[str, Any]]) -> ChatPayload:
    """Copy ordered database records, converting timestamps without mutating the rows."""
    messages = []
    for row in rows:
        record = dict(row)
        if isinstance(record.get("timestamp"), datetime):
            record["timestamp"] = record["timestamp"].isoformat()
        messages.append(record)
    return build_chat(user, messages)


def build_session_profile(database_user: DatabaseUser, socket: Any, now: float) -> SessionProfile:
    """Build the same in-memory session profile as Server 3.

    A live socket is internal state and must not be serialized to the client.
    """
    return {
        "name": database_user["username"],
        "id": database_user["id"],
        "connection_error_count": 0,
        "heartbeat": now,
        "socket": socket,
        "subscribed_room": None,
        "rooms_joined": [],
    }


def build_response(data: Any, tag: str, *, group_push: bool = False) -> str:
    """Preserve the legacy JSON envelope and terminating newline exactly."""
    envelope: ResponseEnvelope = {"data": [data, tag]}
    if group_push:
        return json.dumps({**envelope, "signals": "chat"}) + "\n"
    return json.dumps(envelope) + "\n"
