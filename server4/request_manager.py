import json
import logging
import time

from auth_context import authenticated, UserContext
from data_contracts import OnlineResponse, RoomJoined
from database_manager import get_all_online_users, get_user
from group_manager import (create_2user_room, get_2user_room_id, get_group,
                           leave_2user_room, switch2_user_room)
from loads import config, config_path

logger = logging.getLogger(__name__)


@authenticated(database=True, denied="kill_server->Unverfied token")
async def kill_server(socket: object, token: str, *, auth_user: UserContext) -> str:
    """Ignore client data. Only the current PostgreSQL admin connection may stop this listener."""
    account = auth_user.account
    if (socket is not auth_user.session["socket"] or get_user(auth_user.username) is not socket
            or not account or account["id"] != auth_user.id):
        return "kill_server->Unverfied token"
    if account["permission_level"] != "admin":
        return "kill_server->Not high enough access level"
    logger.warning("event=shutdown_requested")
    socket.server.close()
    return "Server shutting down"


@authenticated(denied="show_online_users->invalid token")
def show_online_users(msg, token, *, auth_user: UserContext):
    """Returns a list of all online users
       return: {"data": users, "signal": signal}"""
    return OnlineResponse(data={"data": list(get_all_online_users())}, signal=msg)


def update_users_count(amount = 1):
    """Updates the user count in the config file"""
    config["user_count"] += amount
    with open(config_path, "w") as file:
        json.dump(config, file, indent=4)  

@authenticated(denied="join_group_chat->invalid token")
def join_group_chat(group_name, token, *, auth_user: UserContext):
    """Join a group chat by name."""
    try:
        payload = auth_user.session
        if not payload:
            return "join_group_chat->invalid token"

        current_room = payload.get("subscribed_room")
        username = payload["name"]
        group_chat = get_group(group_name[0])
        
        if not group_chat:
            return f"join_group_chat->group chat not found {group_name}"

        if current_room and current_room != group_chat.name:
            if get_group(current_room):
                leave_group_chat(current_room, token)
            else:
                leave_room(payload, token)

        if not group_chat.add_user({"name": username}):
            payload["subscribed_room"] = group_chat.name  #incase user leaves and rejoins the group chat, update the subscribed room to the group chat name
            return "join_group_chat->user already in group chat"

        payload["subscribed_room"] = group_chat.name  # Update the user's subscribed room to the group chat name
        logger.debug("event=group_joined")
        return "join_group_chat->success"

    except Exception as e:
        logger.warning("event=join_group_chat_failed error=%s", type(e).__name__)
        return "join_group_chat->error"

@authenticated(denied="join_room->invalid token")
def join_room(receiving_username, token, *, auth_user: UserContext):
    """Join or create a persistent DM room between two users."""

    try:
        payload = auth_user.session

        if not payload:
            return "join_room->invalid token"

        current_room = payload.get("subscribed_room")
        if current_room and get_group(current_room):
            leave_group_chat(current_room, token)
        # Request currently sends username as a list
        receiving_username = receiving_username[0]

        sending_username = payload["name"]

        if sending_username == receiving_username:
            return "join_room->cannot chat with yourself"

        # Make sure receiving user exists
        if not get_user(receiving_username):
            return "join_room->user not found"

        # Find existing room
        room_id = get_2user_room_id(
            sending_username,
            receiving_username
        )

        # No room exists -> create it
        if room_id is None:

            result = create_2user_room(
                sending_username,
                receiving_username
            )

            if not result:
                return "join_room->failed to create room"

            status, room_id = result

        # Switch from current room to the DM room
        if not switch2_user_room(payload, room_id):
            return "join_room->failed to switch room"

        logger.debug("event=dm_joined")

        return RoomJoined(status="success", room_id=room_id)

    except Exception as e:
        logger.warning("event=join_room_failed error=%s", type(e).__name__)
        return "join_room->error"

@authenticated(denied="leave_room->invalid token")
def leave_room(msg, token, *, auth_user: UserContext):
    """Leave the current room without deleting it."""

    try:
        payload = auth_user.session

        if not payload:
            return "leave_room->invalid token"

        room_id = payload.get("subscribed_room")
        
        if not room_id:
            return "leave_room->no room joined"

        username = payload["name"]

        # Remove user from active users
        if not leave_2user_room(username, room_id):
            return "leave_room->failed"

            
        # User is no longer subscribed to this room
        payload["subscribed_room"] = None

        logger.debug("event=dm_left")

        return "leave_room->success"

    except Exception as e:
        logger.warning("event=leave_room_failed error=%s", type(e).__name__)
        return "leave_room->error"

@authenticated(denied="leave_group_chat->invalid token")
def leave_group_chat(group_name, token, *, auth_user: UserContext):
    """Leave a group chat by name."""
    try:
        payload = auth_user.session
        if not payload:
            return "leave_group_chat->invalid token"

        username = payload["name"]
        group_chat = get_group(group_name)

        if not group_chat:
            return "leave_group_chat->group chat not found"

        user = group_chat.find_user(username)
        if not user:
            return "leave_group_chat->user not in group chat"

        if not group_chat.remove_user(username):
            return "leave_group_chat->user not in group chat"

        payload["subscribed_room"] = None  # Update the user's subscribed room to None
        logger.debug("event=group_left")
        return "leave_group_chat->success"

    except Exception as e:
        logger.warning("event=leave_group_chat_failed error=%s", type(e).__name__)
        return "leave_group_chat->error"
    
@authenticated(denied=False)
def ping(msg, token=None, *, auth_user: UserContext): #updates users heartbeat time to maintain status health
    """Updates the heartbeat time of the user to maintain status health"""
    """Returns "pong" if the user is online and the heartbeat time is updated"""
    if token:
        try:
            user = auth_user.session
            if user:
                user["heartbeat"] = time.time()
                return "pong"
        except Exception as e:
            logger.warning("event=ping_failed error=%s", type(e).__name__)
            return False