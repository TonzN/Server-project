import logging
import asyncio

from auth_context import authenticated, UserContext
from data_contracts import (ChatPayload, MessageInsert, SessionProfile, build_chat,
                            build_history, build_response)
from database_manager import (db_add_message, db_find_user_profile, db_get_all_messages_from,
                              db_get_all_messages_from_group, db_get_messages_from_user_to,
                              get_user)
import group_manager as gm
from group_manager import get_group
from traffic import push

logger = logging.getLogger(__name__)


#----------------requests-----------------
"""Expected incoming data format:
    [recieving, message, message_type, channel_id/room_id= None]
    message_type can be "dm", "group", or "room" (multi user chat)
    """

@authenticated(denied="message_user->invalid token")
async def message_user(data, token, *, auth_user: UserContext):
    """Send a message to a user.
       \nThe data should be in the format: [username, message]
       \n Store first, then deliver, when the recipient is active in the same room."""
    """Returns a message indicating whether the message was sent successfully or not."""
    try:
        profile = auth_user.session
        if profile:
            sending_username = profile["name"]
            room_id = profile["subscribed_room"]
            recieving_username = data[0]
            msg = data[1]
            recieving_user = get_user(recieving_username)
            
            if recieving_user:
                room = gm.automated_room_asignment(profile, sending_username, recieving_username, "dm", room_id)
                logger.debug("event=dm_room_resolved")
                recieving_client_socket = None
                if isinstance(room, list):  
                    for user in room:
                        if user == recieving_username:
                            recieving_client_socket = get_user(recieving_username)
                            break
                else:
                    return f"Was not able to find a room for {sending_username} and {recieving_username}"
            else:
                return f"{recieving_username} is not online"
            
            if recieving_client_socket:
                response = build_response(build_chat(sending_username, msg), "chat")
            else:
                return f"{recieving_username} is not in the room"
            
            try:
               await logg_message(profile, recieving_username, msg)
            except Exception as e:
                logger.warning("event=message_user_failed error=%s", type(e).__name__)
                return "message_user->Did not log message"

            await recieving_client_socket.send(response.encode()) #to send other users messages you need their socket

            return f"Sent message to {recieving_username}"
        else:
            return "message_user->invalid token"
    
    except asyncio.TimeoutError:
        logger.warning("event=dm_timeout")
        return "message_user->Did not send message"
    
    except Exception as e:
        logger.warning("event=message_user_failed error=%s", type(e).__name__)
        return "message_user->Did not send message"
    
def push_group(group: gm.GroupChat, sender: str, msg: str) -> None:
    """Deliver a stored message to the other members, dropping those who have disconnected."""
    sockets = []
    for user in tuple(group.users):
        if user == sender:
            continue
        client_socket = get_user(user)
        if client_socket is None or client_socket.close_code is not None:
            group.remove_user(user)
        else:
            sockets.append(client_socket)
    push(sockets, build_response(build_chat("[global]" + sender, msg), "chat", group_push=True).encode())


#legacy code, replaced by social global_send in updated clients
@authenticated(denied="message_group->invalid token")
async def message_group(data, token, *, auth_user: UserContext):
    try:
        profile = auth_user.session
        if profile:
            group = data[0]
            msg = data[1]
            room_id = profile["subscribed_room"]
            group = get_group(group)
            if group and room_id == group.name:
                if msg and (not isinstance(msg, str) or len(msg) > 4000 or "\x00" in msg):
                    return "message_group->Did not send message"  # Same limit as social.global_send.
                await logg_message(profile, group.name, msg)
                push_group(group, profile["name"], msg)
                logger.info("event=message_sent")
                return f"Sent message to {group.name}"
            else:
                return f"message_group->invalid group | {room_id} or {group.name if group else 'None'}"
        else:
            return "message_group->invalid token"
    
    except asyncio.TimeoutError:
        logger.warning("event=group_timeout")
        return "message_group->Did not send message"
    
    except Exception as e:
        logger.warning("event=message_group_failed error=%s", type(e).__name__)
        return "message_group->Did not send message"
    
#---------------------mix----------------------------
@authenticated(denied="pull_all_chat_history->invalid token")
async def pull_all_chat_history(data: object, token: str, *, auth_user: UserContext) -> ChatPayload | str:
    """Read global history for the legacy action, retaining the requesting user's label."""
    try:
        rows = await db_get_all_messages_from("global")
        return build_history(auth_user.username, rows)
    except Exception:
        return "pull_all_chat_history->Did not send request"


@authenticated(denied="pull_group_chat_history->invalid token")
async def pull_group_chat_history(data: object, token: str, *, auth_user: UserContext) -> ChatPayload | str:
    """Read [group] for a current member. Return ordered chat data or a denial without writes."""
    if not isinstance(data, list) or len(data) != 1 or not isinstance(data[0], str) or not data[0]:
        return "pull_group_chat_history->invalid data"

    name = data[0]
    group = get_group(name)
    if (not group or auth_user.session.get("subscribed_room") != name
            or not group.find_user(auth_user.username)):
        return "pull_group_chat_history->not in group"

    try:
        # A DM and a group share the receiver column. Never return ambiguous history.
        if await db_find_user_profile(name) is not False:
            return "pull_group_chat_history->Did not send request"
        rows = await db_get_all_messages_from_group(name)
        return build_history(name, rows)
    except Exception:
        return "pull_group_chat_history->Did not send request"


@authenticated(denied="pull_user_chat_history_to_user->invalid token")
async def pull_user_chat_history_to_user(data: list[str], token: str, *,
                                         auth_user: UserContext) -> ChatPayload | str:
    """Read both directions of the authenticated user's conversation with data[0]."""
    try:
        username = data[0]
        user = await db_find_user_profile(username)
        if not user:
            return f"{user} is not online"
        rows = await db_get_messages_from_user_to(auth_user.username, username)
        return build_history(username, rows)
    except Exception:
        return "pull_user_chat_history_to_user->Did not send request"


async def logg_message(profile: SessionProfile, target_user: str, msg: str) -> None:
    """Before delivery, insert the sender, receiver and message. Raise if nothing was stored."""
    if not (profile and target_user and msg):
        raise ValueError("Incomplete message")
    row = MessageInsert(sender=profile["name"], receiver=target_user, message=msg)
    await db_add_message([row["sender"], row["receiver"], row["message"]])
