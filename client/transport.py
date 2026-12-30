"""Single-reader WSS transport. No GUI or filesystem access."""
import asyncio
import os
from pathlib import Path
import sys
from collections.abc import Callable

import websockets
from websockets.exceptions import ConnectionClosed

from client import __version__
from client.contracts import ClientError, build_proof, file_mark, packet, result, unpack
from client.secure_dm import DirectMessages

ENDPOINT = "wss://vps-5510.onecom-cloud.one/ws"


async def session(url: str, user: str, password: str, register: bool,
                  commands: asyncio.Queue, emit: Callable) -> None:
    """Authenticate, serialize requests and route unsolicited events separately."""
    mark = None
    if getattr(sys, "frozen", False):
        try:
            mark = await asyncio.to_thread(file_mark, Path(sys.executable))
        except OSError:
            raise ClientError("build_required") from None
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
                    emit(label, value if label == "social_event" and isinstance(value, dict) else {})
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
            if value in ("update_required", "build_required", "rate_limited", "unauthorized"):
                raise ClientError(value)
            return value

        credentials = dict(username=user, password=password, client_version=__version__)
        action = "create_user" if register else "veus"
        if mark:
            credentials["build_proof"] = build_proof(mark, token, action, __version__, user)
        if await call(action, credentials) != "1":
            raise ClientError("registration" if register else "login")
        loop = asyncio.get_running_loop()

        def rotate(reply: object) -> tuple[str, float, bool]:
            """Refresh early, or let a final short session expire."""
            if not isinstance(reply, dict) or not reply.get("token"):
                raise ClientError("expired")
            ttl = reply["expires_in"]
            delay = ttl if reply.get("final") else ttl - min(300, ttl / 2)
            return reply["token"], loop.time() + delay, bool(reply.get("final"))

        if mark:
            credentials["build_proof"] = build_proof(mark, token, "set_user", __version__, user)
        setup = await call("set_user", credentials)
        if setup == "banned":
            raise ClientError("banned")
        if setup == "False":
            raise ClientError("in_use")
        token, renewal, final = rotate(setup)
        del setup
        del credentials, password
        if await call("join_group_chat", ["global"]) != "join_group_chat->success":
            raise ClientError("global")

        async def social(op: str, values: dict) -> dict:
            """Keep key exchange inside the existing single-reader command queue."""
            return result(await call("social", dict(values, op=op)))

        initial = await social("sync", {})
        direct = DirectMessages(social)
        if initial.get("signal_dm") == 1 and os.name == "nt":
            await direct.enroll(url, user)
        emit("ready", initial)
        heartbeat = loop.time() + 8
        while True:
            if loop.time() >= renewal:
                if final:
                    raise ClientError("expired")
                token, renewal, final = rotate(await call("renew_token", []))
            if loop.time() >= heartbeat:
                if await call("ping", []) != "pong":
                    raise ClientError("expired")
                heartbeat = loop.time() + 8
            # Wait for either an idle push or the next command, never two readers.
            waiting = asyncio.create_task(commands.get())
            incoming = asyncio.create_task(ws.recv())
            try:
                await asyncio.wait([waiting, incoming], timeout=max(0, min(heartbeat, renewal) - loop.time()),
                                   return_when=asyncio.FIRST_COMPLETED)
            finally:
                for task in (waiting, incoming):
                    if not task.done():
                        task.cancel()
                await asyncio.gather(waiting, incoming, return_exceptions=True)
            if not incoming.cancelled():
                value, label = unpack(incoming.result())
                if label in ("social_event", "chat"):
                    emit(label, value if label == "social_event" and isinstance(value, dict) else {})
            if waiting.cancelled():
                continue
            command = waiting.result()
            if command is None:
                return
            op, payload, context = command
            try:
                if op == "global_send" and initial.get("global_send") != 1:
                    # An older server only has the string reply.
                    if await call("message_group", ["global", payload["body"]]) != "Sent message to global":
                        raise ClientError("send")
                    value = {}
                elif "user" in payload and op in ("send", "edit", "delete", "history", "safety_number"):
                    try:
                        value = await direct.process(op, payload, context.get("changed"))
                    except (ClientError, ConnectionClosed):
                        raise
                    except Exception:
                        raise ClientError("device_unavailable") from None
                else:
                    value = await social(op, payload)
                emit("reply", dict(op=op, data=value, **context))
            except ClientError as exc:
                if str(exc) in ("unauthorized", "protocol"):
                    raise
                emit("denied", dict(code=str(exc), op=op, **context))
