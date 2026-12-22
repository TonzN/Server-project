"""Validate incoming WebSocket requests before dispatch."""
import json
from typing import Any, Literal

from pydantic import BaseModel, Field

from data_contracts import RequestPacket


class Packet(BaseModel):
    """Packet schema for server communication.
    \n version: 1
    \n action: The action to be performed.
    \n data: The data to be sent.
    \n tag: A tag for the packet.
    \n token: Optional authentication token."""
    v: Literal[1] = Field(default=1, description="Version of the packet")
    action: str = Field(..., description="Action to be performed")
    data: Any = Field(..., description="Data to be sent")
    tag: str = Field(..., description="Tag for the packet")
    token: str | None = Field(None, description="Token for authentication")


def validate_packet(data: str | bytes, packet_type: type[Packet]) -> Packet | Literal[False]:
    """Validate JSON text or bytes and keep the legacy False result on invalid input."""
    try:
        fields: RequestPacket = json.loads(data.strip())
        return Packet(**fields)
    except (TypeError, ValueError):
        return False
