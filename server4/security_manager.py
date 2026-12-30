import logging
from auth_context import authenticated, UserContext
from database_manager import db_get_user_profile
import server_utils as utils

logger = logging.getLogger(__name__)

async def verify_user(user_data, token):
    """Verify the user by checking the username and password against the database."""
    try:
        username = user_data["username"]
        password = user_data["password"]
        token = token

    except Exception as e:
        logger.warning("event=verify_user_failed error=%s", type(e).__name__)
        return 0
    
    try:
        userfile = await db_get_user_profile(username)
        if userfile:
            profile = utils.get_user_profile(token)
            if not profile:
                if await utils.in_hash_thread(utils.verify_password, userfile["password"], password):
                    return 1
                else:
                    return 0
            return 2 # token already in use/user already logged in
    except Exception as e:
        logger.warning("event=verify_user_failed error=%s", type(e).__name__)
    return 0

@authenticated(denied="get_permission_level->Unverfied token")
async def get_permission_level(msg, token, *, auth_user: UserContext):
    """Get the permission level of the user from the database."""
    user = auth_user.session
    if user["id"]:
        try:
            username = user["name"]
            userfile = await db_get_user_profile(username)
            permission_level = userfile["permission_level"]
            return permission_level
        except Exception as e:
            return f"get_permission_level->Error retrieving permission level {e}"
    
    return "change_permission_level->Unverfied token"

@authenticated(denied="change_permission_level->Invalid token")
async def change_persmission_level(data, token, *, auth_user: UserContext):
    """Keep the legacy action key but restrict role changes to SSH operators."""
    return "Not high enough access level to do this"
