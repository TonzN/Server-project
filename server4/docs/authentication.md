# Authentication decorator and user data

See [session and admission rules](session-and-unread.md) and the [WebSocket access review](websocket-access.md) before changing dispatch.

Server 4 uses `auth_context.authenticated` for actions that operate on
**already logged-in** sessions. The WebSocket client still calls handlers
with exactly `(data, token)`.

Since 0.2.1, `veus`, `create_user` and `set_user` require a string
`data.client_version` such as `"0.2.4"`. A missing, malformed or older
version returns `update_required` with the original tag before account access.
The server compares three numeric components against the active login minimum,
with `minimum_client_version` in config.json as a floor. The transport field `v` remains 1. This is a compatibility
check. A custom client can declare another version, so authentication and
authorization must still be enforced independently.

Phones also send `client_type: "mobile"` in all three and use `minimum_mobile_version`.
They can receive `mobile_closed` and `registration_closed`. See [phone sign-in](../../docs/mobile-login.md).

```python
from auth_context import authenticated, UserContext

@authenticated(denied="my_action->invalid token")
def my_action(data, token, *, auth_user: UserContext):
    name = auth_user.username
    user_id = auth_user.id
    room = auth_user.session["subscribed_room"]
    return name
```

`auth_user.session` is a **mutable in-memory** profile, containing:
`name` (str), `id` (str), `socket` (WebSocket),
`heartbeat` (float UNIX timestamp), `subscribed_room` (str or None),
`rooms_joined` (list of [key, room_id] pairs),
`connection_error_count` (int).

Reading/updating:
```python
room = auth_user.session.get("subscribed_room")
auth_user.session["subscribed_room"] = "07862"
```

To retrieve persistent database fields, use the async form:
```python
@authenticated(database=True, denied="my_action->invalid token")
async def my_action(data, token, *, auth_user: UserContext):
    role = auth_user.account["permission_level"]
    return role
```

`auth_user.account` is a PostgreSQL row represented as a dictionary.
Expected fields: `username`, `password` (Argon2 hash),
`id`, `permission_level`, and `security_mode`.
The database is queried once per action only when `database=True`.

This decorator verifies identity, **not authorization**. Actions changing
other users' permissions still need role checks. Avoid passing the
`auth_user` object to client responses because it contains a live socket
and sensitive values.

### Exceptions
Pre-login actions (`veus`, `set_user`, `create_user`) must retain their
special handshake behavior. The decorator cannot be used before a session
exists. Functions handling disconnect/cleanup also have distinct inputs.

### Removed prototypes
Removed unused prototype helpers `message_manage`,
`parse_data_payload`, `logging`, `error_catching`,
`server_security`, `new_message_group`, `_auto_group`,
`old_message_user`, `friend_request`, `show_room_users`,
`_join_room`, `wait_for`, `get_dm_key`,
`update_user_json_profile`, `add_user_json_profile` and
`db_to_json`. Functions registered as public actions, along with
legacy JSON routines still referenced by active code, remain.

Offline tests cover sync and async `auth_user` injection and denied ping.
Integration tests verify login with accounts in a disposable PostgreSQL cluster.
