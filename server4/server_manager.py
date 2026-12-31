import asyncio
from contextlib import nullcontext
from dataclasses import dataclass
import inspect
import logging
import re
from logging.handlers import RotatingFileHandler
from pathlib import Path
import time
import unicodedata
from typing import Any
from websockets.exceptions import ConnectionClosed

import websockets

import datapacket_manager as dp
import server_utils as utils
from data_contracts import build_session_profile, build_response
from database_manager import (add_profile, add_user, db_add_user_profile, db_get_user_profile, db_name_taken,
                              get_session_socket, get_user, remove_connection_profiles, remove_user, remove_profile, server_pool)
from group_manager import add_room_invite, disconnect_member
from loads import config, runtime_settings
from message_manager import message_group
from request_manager import join_group_chat, kill_server, leave_group_chat, ping
from security_manager import change_persmission_level, get_permission_level, verify_user
from server_utils import get_id, get_user_profile
from social_manager import social
from traffic import Traffic
from work_queue import QueueBusy, WorkQueue
from operations import presence_socket
import operator_controls
import voice_manager
import secrets
import read_positions

traffic = Traffic()
ACCESS_SECONDS = 3600
SESSION_SECONDS = 86400
AUTH = ("veus", "create_user", "set_user")
KEEPALIVE = ("ping", "renew_token")
# Each of these leaves a lasting row, some of them in other accounts' snapshots.
LASTING = frozenset(("create", "channel", "voice_create", "invite", "request"))
# Stored messages are pushed to every member, and history pages are the largest replies.
WRITES = frozenset(("send", "global_send", "edit", "delete"))
LOGIN_QUEUE = WorkQueue(slots=2, capacity=24, timeout=4)
MESSAGE_QUEUE = WorkQueue(slots=4, capacity=64, timeout=2)
DISPATCH_QUEUE = WorkQueue(slots=4, capacity=64, timeout=2)
PAGES = frozenset(("history", "global_history"))
PASSWORD_MIN = 4  # New accounts only. Older accounts keep their passwords.
RESERVED = frozenset(("global", "admin", "administrator", "moderator", "owner", "server", "superapp", "support", "system"))
CONVERSATION = frozenset(("history", "send", "mark_read", "edit", "delete"))
# Everything a phone may do. New operations stay closed until reviewed for phones.
MOBILE_OPS = CONVERSATION | {
    "sync", "global_history", "global_send", "request", "accept", "reject", "cancel", "unfriend",
    "create", "join", "decline", "leave", "invite", "revoke", "remove", "promote", "demote",
    "rename_space", "channel", "rename_channel", "set_icon", "get_icon", "set_avatar", "get_avatars",
    "voice_create", "voice_join", "voice_leave"}


def mobile_allowed(action: str, data: object) -> bool:
    """Decide what a phone session may do. Friends only talk in private on Windows."""
    if action == "social":
        op = data.get("op") if isinstance(data, dict) else None
        return isinstance(op, str) and op in MOBILE_OPS and not (op in CONVERSATION and "user" in data)
    return action in KEEPALIVE or (action == "join_group_chat" and data == ["global"])


def mobile_snapshot(snapshot: dict) -> None:
    """Leave out what phones cannot open: private message counts and Signal."""
    snapshot.pop("signal_dm", None)
    snapshot["unread"] = {k: v for k, v in snapshot["unread"].items() if not k.startswith("dm:")}


@dataclass
class Session:
    """One connection owns exactly one currently acceptable credential."""
    ip: bytes
    token: str
    verified: str = ""
    account: bytes = b""
    deadline: int = 0
    mobile: bool = False
    version: str = ""

    def admit(self, ws: object, action: str, data: object) -> str:
        """Fix the client type when a login attempt starts. Phones are never proof of an official app."""
        mobile = isinstance(data, dict) and "client_type" in data
        if mobile:
            origins = ws.request.headers.get_all("Origin")
            allowed = (config["mobile_origin"], *config.get("mobile_extra_origins", ()))
            if data["client_type"] != "mobile" or len(origins) != 1 or origins[0] not in allowed:
                return "unauthorized"
            if not supported_client(data, config["minimum_mobile_version"]):
                return "update_required"
            if not operator_controls.mobile["login"]:
                return "mobile_closed"
            if action == "create_user" and not operator_controls.mobile["register"]:
                return "registration_closed"
        elif not supported_client(data):
            return "update_required"
        version = data["client_version"] if mobile else ""
        if action == "set_user":
            return "" if (mobile, version) == (self.mobile, self.version) else "unauthorized"
        self.verified = ""
        self.mobile, self.version = mobile, version
        return ""

    def valid_session(self, ws: object, token: str) -> bool:
        """Recheck identity after a queue wait without spending traffic credits twice."""
        if token != self.token or not utils.validate_token(token):
            return False
        if not self.account:
            return True
        profile = get_user_profile(token)
        return bool(time.time() < self.deadline and profile and profile["socket"] is ws)

    def recheck(self, ws: object, action: str, token: str, data: object) -> str:
        """Reject an expired identity or changed login policy after waiting."""
        if not self.valid_session(ws, token):
            return "unauthorized"
        if action not in AUTH:
            return ""
        error = self.admit(ws, action, data)
        if not error and not self.mobile and not operator_controls.approved_client(data, token, action):
            return "build_required"
        return error

    def check(self, ws: object, action: str, token: str, data: object) -> str:
        """Reject stale, cross-socket and out-of-order requests before dispatch."""
        if not self.valid_session(ws, token):
            return "unauthorized"
        if self.account:
            if action in AUTH:
                return "unauthorized"
            # A busy chat must never use up the allowance that keeps the session alive.
            limit = ("session", self.account, 10, 1) if action in KEEPALIVE else ("account", self.account, 30, 5)
            if not traffic.allow(*limit):
                return "rate_limited"
            op = data.get("op") if action == "social" and isinstance(data, dict) else None
            op = op.strip() if isinstance(op, str) else ""
            if ((op in LASTING and not traffic.allow("lasting", self.account, 30, 1 / 20))
                    or ((op in WRITES or action == "message_group") and not traffic.allow("writes", self.account, 15, 1))
                    or (op in PAGES and not traffic.allow("pages", self.account, 20, 2))):
                return "rate_limited"
            return ""
        name = data.get("username") if isinstance(data, dict) else None
        if action not in AUTH or not isinstance(name, str) or not name:
            return "unauthorized"
        if action == "set_user":
            return "" if self.verified == name else "unauthorized"
        self.verified = ""
        if (not traffic.allow("auth_ip", self.ip, 20, 1)
                or not traffic.allow_login(traffic.key(name.casefold()), self.ip)):
            return "rate_limited"
        return ""

    def renew(self) -> dict:
        """Move the same profile atomically without disturbing room membership."""
        seconds = min(ACCESS_SECONDS, self.deadline - int(time.time()))
        if seconds <= 0:
            return {"error": "expired"}
        profile = get_user_profile(self.token)
        fresh = utils.generate_token(seconds)
        remove_profile(utils.validate_token(self.token)["session_key"])
        add_profile(utils.validate_token(fresh)["session_key"], profile)
        self.token = fresh
        return {"token": fresh, "expires_in": seconds, "final": seconds < ACCESS_SECONDS}


logger = logging.getLogger(__name__)

HOST = config["HOST"]
PORT = config["PORT"]
client_capacity = config["user_capacity"] #to not connect more users than you can handle
func_keys = config["function_keys"]
async_function_keys = config["async_function_keys"]
message_function_keys = config["message_function_keys"]
recieve_timeout = 9 #timeout time for sending or recieving, gives time for users with high latency but also to not yield for too long
standby_time = 30 #time an unauthenticated connection may wait, clients send the login as soon as they connect
timeout = 30 #heartbeat timout time, if a user doesnt ping the server within this time it disconnects


def clear_connection(socket: object, username: str | None) -> None:
    """Release socket-owned sessions and memberships without evicting a newer login."""
    names = remove_connection_profiles(socket)
    if username:
        names.add(username)
    for name in names:
        owner = get_user(name)
        if owner is socket or owner is None:
            remove_user(name)
            disconnect_member(name)


async def set_client(userdata: dict, token: str) -> bool | str:
    """Verify credentials, reject duplicate connections and start a clean session."""
    if not isinstance(userdata, dict) or "username" not in userdata or "socket" not in userdata:
        return False
    username = userdata["username"]
    socket = userdata["socket"]
    if await verify_user(userdata, token) != 1:
        return False

    userfile = await db_get_user_profile(username)
    payload = utils.validate_token(token)
    if not payload or not userfile:
        return False

    async with operator_controls.account_lock:
        if await operator_controls.banned(userfile["id"]):
            return "banned"
        socket.account_id = userfile["id"]
        # Check ownership after the final await. A closed connection may still be unwinding.
        previous = get_user(username) or get_session_socket(username)
        if previous is not None:
            if getattr(previous, "close_code", None) is None:
                return False
            clear_connection(previous, username)
        else:
            disconnect_member(username)

        profile = build_session_profile(userfile, socket, time.time())
        add_profile(payload["session_key"], profile)
        add_room_invite(username)
        return True


async def safe_client_disconnect(client_socket, loop, username, token):
    """Release in-memory state before closing the socket, even for expired tokens."""
    try:
        clear_connection(client_socket, username)
    finally:
        await client_socket.close()


def action_queue(action: str, data: object) -> WorkQueue | None:
    """Classify admitted packets using the same write operations as traffic control."""
    if action in KEEPALIVE:
        return None
    if action in AUTH:
        return LOGIN_QUEUE
    op = data.get("op") if action == "social" and isinstance(data, dict) else None
    if action in message_function_keys or (isinstance(op, str) and op.strip() in WRITES):
        return MESSAGE_QUEUE
    return DISPATCH_QUEUE


async def dispatch_action(action: str, data: Any, token: str | None) -> str | dict:
    """Call a configured action once and stringify its resolved result for legacy clients."""
    if not token and action not in message_function_keys:
        return "WARNING: Missing token, please login again"
    handler = globals()[func_keys[action]]
    result = handler(data, token)
    if inspect.isawaitable(result):
        result = await result
    return result if action == "social" else str(result)


def supported_client(data: object, minimum: str = "") -> bool:
    """Check the declared release independently of protocol version v. Defaults to the desktop minimum."""
    version = data.get("client_version") if isinstance(data, dict) else None
    if not isinstance(version, str) or not re.fullmatch(r"[0-9]{1,6}(?:\.[0-9]{1,6}){2}", version):
        return False
    floor = operator_controls.release_number(minimum or operator_controls.active_minimum)
    return tuple(map(int, version.split("."))) >= floor


async def client_recieve_handler(websocket, loop, recieve_timout, guard: Session):
    """
    Handles messages from a client websocket connection.
    \nListens for incoming messages, processes the data, and responds based on the requested action.
    Args:
        websocket (websockets.WebSocketServerProtocol): The client websocket connection.
        loop (asyncio.AbstractEventLoop): Event loop for running async tasks.
        recieve_timout (int): Timeout duration for receiving messages.

    Returns:
    \t      (str or list): The processed action name, or [action, message] for specific cases.
    \n\t\t Returns "Client closed" if the connection is closed,
    \n\t\t or "lost client" on timeout or other exceptions.

    Raises:
        websockets.exceptions.ConnectionClosed: If the connection is closed.
        asyncio.TimeoutError: On receive timeout.
        Exception: For other receive/send errors.
    """

    try:
        data = await asyncio.wait_for(websocket.recv(), timeout=recieve_timout) #format: action: ... data: ...
        if getattr(websocket, "revoked", False) is True:
            return "Client closed"
        if not traffic.allow("packets", guard.ip, 300, 100):
            await websocket.close(1008, "rate_limited")
            return "Client closed"
        packet = dp.validate_packet(data, dp.Packet)
        response = None

        if packet:
            function = packet.action
            msg = packet.data
            if function in AUTH and not guard.account and (denied := guard.admit(websocket, function, msg)):
                logger.info("event=client_%s ref=%s", denied, websocket.trace)
                await websocket.send(build_response(denied, packet.tag).encode())
                return False
            if function == "set_user" and isinstance(msg, dict):
                # Only the receiving connection can supply the session socket.
                msg = {**msg, "socket": websocket}
            elif function == "kill_server":
                msg = websocket
            tag = packet.tag
            token = packet.token
            error = guard.check(websocket, function, token, msg)
            if not error and guard.mobile:
                if guard.account and not mobile_allowed(function, msg):
                    error = "forbidden"
                elif function == "create_user" and not traffic.allow("mobile_register", guard.ip, 3, 1 / 1200):
                    error = "rate_limited"
            elif not error and function in AUTH and not operator_controls.approved_client(msg, guard.token, function):
                guard.verified = ""
                error = "build_required"
            # Both client types share this one, since a program can claim to be either.
            if not error and function == "create_user" and not traffic.allow("register", guard.ip, 10, 1 / 600):
                error = "rate_limited"
            if error:
                if error == "rate_limited":
                    logger.warning("event=connection_throttled ref=%s", websocket.trace)
                denied = {"ok": False, "error": error} if function == "social" else error
                await websocket.send(build_response(denied, tag).encode())
                return False
            if function == "renew_token":
                await websocket.send(build_response(guard.renew(), tag).encode())
                return function
        else:
            logger.info("event=packet_invalid")
            response = build_response("Invalid packet format", "error")
            await websocket.send(response.encode()) 
            return False

        """Server responses must be a dictionary: {"data": [content, tag]}"""
        if function in func_keys:  #checks if action requested exist as something the client can call for
            try:
                logger.debug("event=dispatch action=%s", function)
                queue = action_queue(function, msg)
                async with queue.slot() if queue else nullcontext(False) as waited:
                    if waited:
                        if (getattr(websocket, "revoked", False) is True
                                or isinstance(getattr(websocket, "close_code", None), int)):
                            return "Client closed"
                        error = guard.recheck(websocket, function, token, msg)
                    if not error:
                        if function == "set_user":
                            guard.verified = ""
                            token = utils.generate_token(min(ACCESS_SECONDS, SESSION_SECONDS))
                        response = await dispatch_action(function, msg, token)
                        if function == "social" and guard.mobile and msg["op"] == "sync" and response["ok"]:
                            mobile_snapshot(response["result"])

            except QueueBusy:
                logger.warning("event=queue_busy action=%s", function)
                error = "rate_limited"
            except Exception as e: #sends back error message, this error means something wrong happened while running given function
                logger.warning("event=client_recieve_handler_failed error=%s", type(e).__name__)
                response = build_response("Attempted running function and failed.\n Check if the input passed is right", tag)
                await websocket.send(response.encode())
                return False
        else:
            response = build_response(f"invalid action: {function} | {function in func_keys}", tag)
            await websocket.send(response.encode())
            return False

        if error:
            if function in AUTH:
                guard.verified = ""
            denied = {"ok": False, "error": error} if function == "social" else error
            await websocket.send(build_response(denied, tag).encode())
            return False

        if response:
            msg = response
            if function in ("veus", "create_user") and response == "1":
                guard.verified = packet.data["username"]
                traffic.remember(traffic.key(guard.verified.casefold()), guard.ip)
            elif function == "veus":
                traffic.missed(traffic.key(packet.data["username"].casefold()), guard.ip)
            if function == "set_user" and response == "True":
                guard.account = traffic.key(packet.data["username"])
                guard.deadline = int(time.time()) + SESSION_SECONDS
                guard.token = token
                websocket.mobile = guard.mobile
                response = {"token": token, "expires_in": min(ACCESS_SECONDS, SESSION_SECONDS),
                            "final": SESSION_SECONDS <= ACCESS_SECONDS}
            response = build_response(response, tag)
            await websocket.send(response.encode())
            #for login sequence
            if function == "veus" or function == "set_user" or function == "create_user":
                return [function, msg]
         
            return function #returns function name back incase its needed
        
    except ConnectionClosed:
        logger.debug("event=connection_closed")
        return "Client closed"

    except asyncio.TimeoutError:
        return "lost client"
    
    except Exception as e:
        logger.warning("event=client_recieve_handler_failed error=%s", type(e).__name__)
        return "Lost client"

async def send_to_user(websocket, loop, message, tag, timeout):
    """Sends a message to the client over the WebSocket connection."""
    try:
        response = build_response(message, tag)
        await websocket.send(response.encode())
        return True

    except asyncio.TimeoutError:
        logger.warning("event=send_timeout")
        return "Lost client"
    
    except Exception as e:
        logger.warning("event=send_to_user_failed error=%s", type(e).__name__)
        return "Lost client"
    
async def login(websocket, loop, guard: Session):
    """Manages login phase of clients attempting to login, login has 2 phases, it expects verify user to be called first
    or register, then the next call HAS to be set_user to generate a token, if these steps cant be followed login will fail and server
    disconnects client"""
    verified = await client_recieve_handler(websocket, loop, standby_time, guard)
    if verified in ("Client closed", "lost client", "Lost client"):
        return False
    if verified not in (["veus", "1"], ["create_user", "1"]):
        logger.info("event=login_denied ref=%s", websocket.trace)
        return False
    setup = await client_recieve_handler(websocket, loop, recieve_timeout, guard)
    if setup == ["set_user", "True"]:
        logger.info("event=login_accepted ref=%s", websocket.trace)
        return True
    logger.info("event=login_setup_failed ref=%s", websocket.trace)
    guard.verified = ""
    return False

async def create_user(user_data, token): #userdata must be sent from the client as a dictionary with username and password
    """Creates a new user in the database if the user does not already exist."""
    username = user_data["username"]
    password = user_data["password"]
    if (not isinstance(username, str) or username != username.strip() or not username.isprintable()
            or not 0 < len(username) <= 200 or username.casefold() in RESERVED
            or username.startswith("[") or unicodedata.normalize("NFKC", username) != username
            or not isinstance(password, str) or len(password) < PASSWORD_MIN):
        logger.info("event=registration_denied")
        return False  # The clients check this too, but an unofficial one may not.
    hashed_password = await utils.in_hash_thread(utils.hash_password, password)
    if utils.validate_token(token):
        user = await db_name_taken(username)
        if not user: #checks if user is registered, if not registered create user
            insert_result = await db_add_user_profile([username, hashed_password, "basic", "normal"])
            if not insert_result:
                logger.warning("event=registration_failed")
                return False
            logger.info("event=registration_created")
            return 1
        else:
            logger.info("event=registration_duplicate")
            return False
    else:
        logger.info("event=registration_denied")
        return False

async def client_handler(websocket, path=None):
    """
    Handles a new WebSocket client connection.

    Parameters:
    websocket (websockets.WebSocketServerProtocol): The WebSocket connection to the client.
    path (str, optional): The path of the WebSocket connection. Defaults to None.

    Returns:
    None
    Whenever you disconnect the client for whatever reason use safe client disconnect and await it since its async.
    Login sequence HAS to go thru to make sure only registered users enters the main loop.
    """
    websocket.trace = secrets.token_hex(5)
    logger.info("event=connection_opened ref=%s", websocket.trace)
    loop = asyncio.get_running_loop()
    ip = traffic.source(websocket)
    guard = Session(ip, "")
    if sum(traffic.active.values()) >= client_capacity or not traffic.enter(ip):
        logger.info("event=connection_limited ref=%s", websocket.trace)
        await websocket.close(1008, "rate_limited")
        return
    username = None
    try:
        guard.token = utils.generate_token(300)
        if await send_to_user(websocket, loop, guard.token, "join_protocol", 5) is not True:
            return
        attempts = 3
        while attempts >= 0:
            success = await login(websocket, loop, guard)
            if websocket.close_code is not None or not utils.validate_token(guard.token):
                return
            if success:
                break
            if operator_controls.approved_builds:
                return  # A new login attempt needs a fresh bootstrap challenge.
            attempts -= 1
        else:
            return

        profile = get_user_profile(guard.token)
        if not profile or profile["socket"] is not websocket:
            return
        username = profile["name"]
        websocket.signed_in = time.monotonic()
        add_user(username, websocket)
        while time.time() < guard.deadline and utils.validate_token(guard.token):
            action = await client_recieve_handler(websocket, loop, recieve_timeout, guard)
            if action == "Client closed" or time.time() - profile["heartbeat"] >= timeout:
                break
            await asyncio.sleep(0)  # Let other clients run. The traffic limits bound the request rate.
    finally:
        logger.info("event=connection_closed ref=%s", websocket.trace)
        traffic.leave(ip)
        await voice_manager.leave(username, websocket)
        await safe_client_disconnect(websocket, loop, username, guard.token)


async def run_server() -> None:
    """Close the listener and finish connection handlers before releasing the pool."""
    async with websockets.serve(client_handler, HOST, PORT, ping_interval=None, max_size=65536, max_queue=16) as server:
        logger.info("event=server_ready WebSocket Server running on ws://%s:%s", HOST, PORT)
        async with presence_socket(Path(".logs")), operator_controls.control_socket(Path(".logs")):
            await server.wait_closed()


async def main() -> None:
    """Start serving only after the configured PostgreSQL pool is ready."""
    await server_pool.initialize()
    pool = server_pool.get_pool("main_pool")
    if pool is None:
        raise SystemExit("Could not connect to PostgreSQL. Check SERVER4_DB_* settings.")

    try:
        await run_server()
    finally:
        await pool.close()


def event_log(directory: Path) -> RotatingFileHandler:
    """Keep a bounded, private log of application events outside the synced code."""
    directory.mkdir(mode=0o700, exist_ok=True)
    directory.chmod(0o700)
    handler = RotatingFileHandler(directory / "server4.log", maxBytes=1_000_000,
                                  backupCount=2, encoding="utf-8")
    handler.addFilter(lambda record: str(record.msg).startswith("event="))
    handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(name)s %(message)s"))
    return handler


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
    logging.getLogger("websockets").setLevel(logging.WARNING)
    logging.getLogger().addHandler(event_log(Path(".logs")))
    try:
        runtime_settings()
        operator_controls.load_policy()
        read_positions.master()
        asyncio.run(main())
    except (OSError, RuntimeError, ValueError, KeyError) as error:
        raise SystemExit(f"Startup failed ({type(error).__name__}). Check runtime settings and listener.") from None
    except KeyboardInterrupt:
        logger.info("event=server_stopped")
