"""Authorize audio-only LiveKit sessions. No audio or access tokens are stored."""
import asyncio
from dataclasses import dataclass
import json
import logging
from pathlib import Path
import secrets
import time
from urllib.parse import urlparse
from urllib.request import Request, urlopen

import jwt

from loads import private_file

LIMIT = 8
CONFIG = Path.home() / ".config/server4/voice.json"
logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class Seat:
    """Bind one provisional or connected participant to its authenticated chat socket."""
    socket: object
    space: int
    channel: int
    identity: str
    name: str

    @property
    def room(self) -> str:
        """Derive room identity from immutable server-assigned IDs."""
        return f"s4-{self.space}-{self.channel}"


seats: dict[str, Seat] = {}


def settings() -> dict:
    """Keep private credentials outside release archives and reject insecure endpoints."""
    config = private_file(CONFIG)
    url = urlparse(config["url"])
    if (url.scheme != "wss" or not url.hostname or url.username or url.query or url.fragment
            or not config["key"] or len(config["secret"]) < 32):
        raise ValueError("Invalid voice configuration")
    return config


def ticket(config: dict, seat: Seat, grant: dict) -> str:
    """Sign one short-lived LiveKit grant, separate from application authentication."""
    now = int(time.time())
    claims = dict(iss=config["key"], nbf=now-3, exp=now+30, video=grant)
    if grant.get("roomJoin"):
        claims.update(sub=seat.identity, name=seat.name)
    return jwt.encode(claims, config["secret"], algorithm="HS256")


def control(config: dict, seat: Seat, create: bool) -> None:
    """Use only the loopback RoomService endpoint for creation and removal."""
    action = "CreateRoom" if create else "RemoveParticipant"
    grant = {"roomCreate": True} if create else {"roomAdmin": True, "room": seat.room}
    body = (dict(name=seat.room, max_participants=LIMIT, empty_timeout=60) if create
            else dict(room=seat.room, identity=seat.identity))
    request = Request("http://127.0.0.1:7880/twirp/livekit.RoomService/" + action,
                      data=json.dumps(body).encode(), headers={"Content-Type": "application/json",
                      "Authorization": "Bearer " + ticket(config, seat, grant)})
    with urlopen(request, timeout=3) as response:
        result = json.loads(response.read(65536))
    if create and (result.get("name") != seat.room or
                   int(result.get("maxParticipants", result.get("max_participants", 0))) != LIMIT):
        raise ValueError("Invalid room capacity")


def people(channel: int) -> list[str]:
    """Return the current chat-side reservations for one visible channel."""
    return sorted(s.name for s in seats.values() if s.channel == channel)


async def join(profile: dict, space: int, channel: int) -> dict:
    """Reserve capacity before I/O. Caller holds a shared membership lock."""
    name = profile["name"]
    if name in seats:
        return {"error": "voice_busy"}
    if len(people(channel)) >= LIMIT:
        return {"error": "voice_full"}
    seat = Seat(profile["socket"], space, channel, secrets.token_hex(16), name)
    seats[name] = seat
    try:
        config = settings()
        await asyncio.to_thread(control, config, seat, True)
        if seats.get(name) is not seat or getattr(seat.socket, "revoked", False):
            raise ValueError("Session closed")
        grant = dict(roomJoin=True, room=seat.room, canPublish=True, canSubscribe=True,
                     canPublishData=False, canPublishSources=["microphone"])
        return dict(url=config["url"], token=ticket(config, seat, grant), space=space, channel=channel)
    except (Exception, asyncio.CancelledError):
        if seats.get(name) is seat:
            seats.pop(name)
        raise


async def leave(name: str, socket: object = None, space: int | None = None) -> None:
    """Ignore stale disconnects and remove the exact LiveKit identity on exit."""
    seat = seats.get(name)
    if not seat or (socket is not None and seat.socket is not socket) or (space and seat.space != space):
        return
    seats.pop(name)
    try:
        await asyncio.to_thread(control, settings(), seat, False)
    except Exception:
        logger.warning("event=voice_removal_unconfirmed")
