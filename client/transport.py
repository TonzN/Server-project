"""Single-reader WSS transport. No GUI or filesystem access."""
import asyncio
from collections.abc import Callable

import websockets

from client import __version__
from client.contracts import ClientError, packet, result, unpack

ENDPOINT = "wss://vps-5510.onecom-cloud.one/ws"


async def session(url: str, user: str, password: str, register: bool,
                  commands: asyncio.Queue, emit: Callable) -> None:
    """Authenticate, serialize requests and route unsolicited events separately."""
    async with websockets.connect(url, open_timeout=8, close_timeout=2, max_size=2**22) as ws:
        token, tag = unpack(await asyncio.wait_for(ws.recv(), 8))
        if tag != "join_protocol" or not token:
            raise ClientError("protocol")
        sequence = 0

        async def receive() -> tuple:
            """Consume refresh signals without losing the outstanding response."""
            while True:
                value, label = unpack(await ws.recv())
                if label in ("social_event", "chat"):
                    emit(label, {})
                else:
                    return value, label

        async def call(action: str, data: object) -> object:
            """Correlate a response by tag with an overall timeout."""
            nonlocal sequence
            sequence += 1
            label = f"desktop-{sequence}"
            await ws.send(packet(action, data, token, label))
            value, received = await asyncio.wait_for(receive(), 8)
            if received != label:
                raise ClientError("protocol")
            if value == "update_required":
                raise ClientError("update_required")
            return value

        credentials = dict(username=user, password=password, client_version=__version__)
        if await call("create_user" if register else "veus", credentials) != "1":
            raise ClientError("registration" if register else "login")
        if await call("set_user", credentials) != "True":
            raise ClientError("in_use")
        del credentials, password
        if await call("join_group_chat", ["global"]) != "join_group_chat->success":
            raise ClientError("global")
        initial = result(await call("social", {"op": "sync"}))
        emit("ready", initial)
        loop = asyncio.get_running_loop()
        heartbeat = loop.time() + 8
        while True:
            if loop.time() >= heartbeat:
                if await call("ping", []) != "pong":
                    raise ClientError("expired")
                heartbeat = loop.time() + 8
            # Wait for either an idle push or the next command, never two readers.
            waiting = asyncio.create_task(commands.get())
            incoming = asyncio.create_task(ws.recv())
            try:
                await asyncio.wait([waiting, incoming], timeout=max(0, heartbeat-loop.time()),
                                   return_when=asyncio.FIRST_COMPLETED)
            finally:
                for task in (waiting, incoming):
                    if not task.done():
                        task.cancel()
                await asyncio.gather(waiting, incoming, return_exceptions=True)
            if not incoming.cancelled():
                _, label = unpack(incoming.result())
                if label in ("social_event", "chat"):
                    emit(label, {})
            if waiting.cancelled():
                continue
            command = waiting.result()
            if command is None:
                return
            op, payload, context = command
            try:
                if op == "global_send":
                    if await call("message_group", ["global", payload["body"]]) != "Sent message to global":
                        raise ClientError("send")
                    value = {}
                else:
                    value = result(await call("social", dict(payload, op=op)))
                emit("reply", dict(op=op, data=value, **context))
            except ClientError as exc:
                if str(exc) in ("unauthorized", "protocol"):
                    raise
                emit("denied", dict(code=str(exc), op=op, **context))
