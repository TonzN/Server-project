import asyncio
import inspect
import logging
import re
from logging.handlers import RotatingFileHandler
from pathlib import Path
import time
from typing import Any
from websockets.exceptions import ConnectionClosed

import websockets

import datapacket_manager as dp
import server_utils as utils
from data_contracts import DatabaseUser, build_session_profile, build_response, user_insert_values
from database_manager import (add_profile, add_user, db_add_user_profile, db_get_user_profile,
                              get_session_socket, get_user, remove_connection_profiles, remove_user, server_pool)
from group_manager import add_room_invite, disconnect_member
from loads import config, runtime_settings
from message_manager import (message_group, message_user, pull_all_chat_history,
                             pull_group_chat_history, pull_user_chat_history_to_user)
from request_manager import (join_group_chat, join_room, kill_server, leave_group_chat,
                             leave_room, ping, show_online_users, update_users_count)
from security_manager import change_persmission_level, get_permission_level, verify_user
from server_utils import get_id, get_user_profile
from social_manager import social

logger = logging.getLogger(__name__)

HOST = config["HOST"]
PORT = config["PORT"]
client_capacity = config["user_capacity"] #to not connect more users than you can handle
func_keys = config["function_keys"]
async_function_keys = config["async_function_keys"]
message_function_keys = config["message_function_keys"]
recieve_timeout = 9 #timeout time for sending or recieving, gives time for users with high latency but also to not yield for too long
standby_time = 60*5 #time you allow someone to be trying to login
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


async def set_client(userdata: dict, token: str) -> bool:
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
        utils.invalidate_token(token)
    finally:
        await client_socket.close()


async def dispatch_action(action: str, data: Any, token: str | None) -> str | dict:
    """Call a configured action once and stringify its resolved result for legacy clients."""
    if not token and action not in message_function_keys:
        return "WARNING: Missing token, please login again"
    handler = globals()[func_keys[action]]
    result = handler(data, token)
    if inspect.isawaitable(result):
        result = await result
    return result if action == "social" else str(result)


def supported_client(data: object) -> bool:
    """Check the declared desktop release independently of protocol version v."""
    version = data.get("client_version") if isinstance(data, dict) else None
    if not isinstance(version, str) or not re.fullmatch(r"[0-9]{1,6}(?:\.[0-9]{1,6}){2}", version):
        return False
    minimum = tuple(map(int, config["minimum_client_version"].split(".")))
    return tuple(map(int, version.split("."))) >= minimum


async def client_recieve_handler(websocket, loop, recieve_timout):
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
        packet = dp.validate_packet(data, dp.Packet)
        response = None

        if packet:
            function = packet.action
            msg = packet.data
            if function in ("create_user", "veus", "set_user") and not supported_client(msg):
                logger.info("event=client_update_required")
                await websocket.send(build_response("update_required", packet.tag).encode())
                return False
            if function == "set_user" and isinstance(msg, dict):
                # Only the receiving connection can supply the session socket.
                msg = {**msg, "socket": websocket}
            elif function == "kill_server":
                msg = websocket
            tag = packet.tag
            token = packet.token
        else:
            logger.info("event=packet_invalid")
            response = build_response("Invalid packet format", "error")
            await websocket.send(response.encode()) 
            return False

        """Server responses must be a dictionary: {"data": [content, tag]}"""
        if function in func_keys:  #checks if action requested exist as something the client can call for
            try:
                logger.debug("event=dispatch action=%s", function)
                if function == "social":
                    session = get_user_profile(token) if token else None
                    if not session or session["socket"] is not websocket:
                        response = {"ok": False, "error": "unauthorized"}
                    else:
                        response = await dispatch_action(function, msg, token)
                else:
                    response = await dispatch_action(function, msg, token)

            except Exception as e: #sends back error message, this error means something wrong happened while running given function
                logger.warning("event=client_recieve_handler_failed error=%s", type(e).__name__)
                response = build_response("Attempted running function and failed.\n Check if the input passed is right", tag)
                await websocket.send(response.encode())
                return False
        else:
            response = build_response(f"invalid action: {function} | {function in func_keys}", tag)
            await websocket.send(response.encode())
            return False

        if response:
            msg = response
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
    
async def login(websocket, loop):
    """Manages login phase of clients attempting to login, login has 2 phases, it expects verify user to be called first
    or register, then the next call HAS to be set_user to generate a token, if these steps cant be followed login will fail and server
    disconnects client"""
    verified = await client_recieve_handler(websocket, loop, standby_time) #verified either returns False or a list 
    """Verified: [function, status] where "1" is success"""
    if verified:
        if verified == "ping":
            return "ignore"
        
        if verified[0] == "veus" and verified[1] == "1" or verified[0] == "create_user" and verified[1] == "1":
            setup = await client_recieve_handler(websocket, loop, recieve_timeout) #setup [status, token]
            try: 
                if setup[1] == "False":
                    return False
                
                elif setup[0] == "set_user":
                    logger.info("event=login_accepted")
                    return True 
            except Exception as e:
                logger.warning("event=login_failed error=%s", type(e).__name__)
        if verified[0] == "veus":
            logger.info("event=login_denied")
        elif verified != "Client closed" and verified[0] != "create_user":
            logger.info("event=login_incomplete")

    return False

async def create_user(user_data, token): #userdata must be sent from the client as a dictionary with username and password
    """Creates a new user in the database if the user does not already exist."""
    username = user_data["username"]
    password = user_data["password"]
    hashed_password = utils.hash_password(password)
    if utils.validate_token(token):
        user = await db_get_user_profile(username)
        if not user: #checks if user is registered, if not registered create user
            """User data that has to be included when created, dont remove any of it but you can add"""
            profile: DatabaseUser = {
                "username": username,
                "password": hashed_password,
                "id": utils.gen_user_id(),
                "permission_level": "basic",
                "security_mode": "normal",
            }
            insert_result = await db_add_user_profile(user_insert_values(profile))
            if not insert_result:
                logger.warning("event=registration_failed")
                return False
            update_users_count() #this updates user count to make sure next generated id is unique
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
    logger.info("event=connection_opened")
    loop = asyncio.get_running_loop()
    token = utils.generate_token()
    username = None
    try:
        if await send_to_user(websocket, loop, token, "join_protocol", 5) is not True:
            return
        attempts = 3
        while attempts >= 0:
            success = await login(websocket, loop)
            if success == "ignore":
                continue
            if success:
                break
            attempts -= 1
        else:
            return

        profile = get_user_profile(token)
        if not profile or profile["socket"] is not websocket:
            return
        username = profile["name"]
        add_user(username, websocket)
        sleep_interval = 0.1
        while True:
            start_time = time.time()
            action = await client_recieve_handler(websocket, loop, recieve_timeout)
            if action == "Client closed" or time.time() - profile["heartbeat"] >= timeout:
                break
            elapsed_time = time.time() - start_time
            sleep_interval = max(0.01, min(0.1, sleep_interval * (1.1 if elapsed_time < sleep_interval else 0.9)))
            await asyncio.sleep(sleep_interval)
    finally:
        logger.info("event=connection_closed")
        await safe_client_disconnect(websocket, loop, username, token)


async def run_server() -> None:
    """Close the listener and finish connection handlers before releasing the pool."""
    async with websockets.serve(client_handler, HOST, PORT, ping_interval=None) as server:
        logger.info("event=server_ready WebSocket Server running on ws://%s:%s", HOST, PORT)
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
        asyncio.run(main())
    except (OSError, RuntimeError, ValueError, KeyError) as error:
        raise SystemExit(f"Startup failed ({type(error).__name__}). Check runtime settings and listener.") from None
    except KeyboardInterrupt:
        logger.info("event=server_stopped")
