import logging
from auth_context import authenticated, UserContext
from database_manager import db_add_user_data, db_get_user_profile
from loads import config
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
                if utils.verify_password(userfile["password"], password):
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
    """Change the permission level of a user."""
    try: #checks if data is given in the right way
        target_user = data[0]
        new_access_level = data[1]
    except:
        return "change_permission_level->Invalid data"
    target_userfile = await db_get_user_profile(target_user) #gets target user profile
    if not target_userfile:
        return "change_permission_level->Target user does not exist"

    profile = auth_user.session #gets session profile from token
    if profile: 
        username = profile["name"]
        userfile = await db_get_user_profile(username) #gets user profile 
        if userfile: #double checks if user has a server profile
            access_level = userfile["permission_level"] 
            if not "change_to_"+new_access_level in config["access_level"]:
                return "access_level does not exist"
            if access_level in config["access_level"]["change_to_"+new_access_level]:
                updated = await db_add_user_data(target_user, "permission_level", new_access_level)
                if not updated:
                    return "change_permission_level->Database update failed"
                logger.info("event=permission_changed")
                return "Success"
            else:
                return "Not high enough access level to do this"
        else:
            return "change_permission_level->Userprofile is missing"
    else:
        return "change_permission_level->Invalid token"
