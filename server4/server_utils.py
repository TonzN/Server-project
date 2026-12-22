import logging
import datetime
import random
import uuid

from argon2 import PasswordHasher
import jwt

from database_manager import get_profile
from loads import config, runtime_settings

logger = logging.getLogger(__name__)

ph = PasswordHasher()

blacklisted_tokens = {}


def hash_password(password):
    """Hashes a password using Argon2."""
    return ph.hash(password)  # Returns a hashed password

def verify_password(stored_hash, provided_password):
    """Verifies a password against the stored hash."""
    try:
        ph.verify(stored_hash, provided_password)  # Raises error if incorrect
        return True
    except:
        return False

def gen_user_id():
    """Generates a user ID based on the user count in the config file.
       \nThe ID is a 5-digit number, padded with leading zeros if necessary."""
    creation_id = str(config["user_count"])
    id = ""
    for i in range(5-len(creation_id)):
        id += "0"
    id += creation_id
    config["user_count"]
    return id

def get_id(msg: object, token: str) -> str:
    """Ignore client input and return the authenticated ID or the legacy denial."""
    user = get_user_profile(token)
    return f"#{user['id']}" if user else "Unverfied token"


def generate_token():
    """Generate a JWT token for the user.
       \nThe token contains a session key and an expiration time.
       \nThe session key is a unique identifier for the user session.
       \nThe expiration time is set to 1 hour from the current time.
         payload = {
         "session_key": str(uuid.uuid4()), # Unique session key
            "exp": datetime.datetime.now(datetime.timezone.utc) + datetime.timedelta(hours=1)  # Token expires in 1 hour} """
    payload = {
    "session_key": str(uuid.uuid4()),
    "exp": datetime.datetime.now(datetime.timezone.utc) + datetime.timedelta(hours=1)  # Token expires in 1 hour
    }
    # Encode the token
    token = jwt.encode(payload, runtime_settings()["SERVER4_JWT_SECRET"], algorithm='HS256')
    return token

def get_random_room_id():
    """Generates a random ID for a room.
       \nThe ID is a 5-digit number, padded with leading zeros if necessary."""
    id = str(random.randint(0, 99999)).zfill(5)  # Generates a random 5-digit number
    return id

def invalidate_token(token):
    blacklisted_tokens[token] = token

def validate_token(token):
    """Validate the token and check if it is blacklisted.
       \nReturns the payload if valid, otherwise returns None."""
    try:
        if token not in blacklisted_tokens:
            payload = jwt.decode(token, runtime_settings()["SERVER4_JWT_SECRET"], algorithms=["HS256"])
            return payload  # If successful, return the token payload
    except jwt.ExpiredSignatureError:
        logger.debug("event=validate_token_rejected")
        return None
    except jwt.InvalidTokenError:
        logger.debug("event=validate_token_rejected")
        return None

def get_user_profile(token):
    """Get user profile from token if its validated.
       Returns False if token is invalid or expired.
       Token payload gives you the payload used to retrieve the user profile from a session_key"""
    try:
        payload = validate_token(token)
        if payload:
            session_key = payload["session_key"]
            profile = get_profile(session_key)
            if profile:
                return profile
            else:
                return False
        else:
            logger.debug("event=get_user_profile_rejected")
            return False
    except Exception as e:
        logger.warning("event=get_user_profile_failed error=%s", type(e).__name__)
        return False
