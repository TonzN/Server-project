# Room ownership and compatible fixes

All DM and group state now belongs to `group_manager.py`:

| Registry | Key | Stored value |
| --- | --- | --- |
| `_groups` | group name | `GroupChat` instance containing a `users` dictionary |
| `_rooms` | room ID | `{"users": list[str], "active_users": set[str]}` |
| `_user_room2` | `str(sorted([sender, receiver]))` | room ID |
| `_room_invites` | username | dict mapping invite keys to room IDs |

`request_manager.py` still exposes the **same** externally dispatched
`join_room`, `leave_room`, `join_group_chat`, `leave_group_chat`
handlers, but imports room primitives from `group_manager.py`. This retains
all positional request formats and return values. `message_manager.py`
uses `group_manager` for group lookups and automated DM assignments.
`database_manager.py` focuses on online sessions and PostgreSQL.

## Disconnect and recovery

The connection handler uses finally to clean up by socket identity, even
after token expiration. Cleanup removes group memberships, active DM status
and invites before writing legacy files. Empty DM rooms are removed when
a participant disconnects. Active peers keep their room. Group delivery uses
a snapshot so membership changes during awaits cannot invalidate iteration.

After verifying credentials, set_client checks the online registry and
session profiles. A live owner blocks a duplicate login. A closed socket
is reclaimed before creating a new session. A delayed cleanup from the
old socket cannot remove the replacement's membership. A normal listener
shutdown waits for client handlers before closing the database pool.
A process kill cannot run finally. The in-memory registries disappear with
the process and are never loaded from users.json.

[Integration tests](../../tests/test_integration.py) include a transport abort
with cleanup intentionally skipped, a delayed disconnect, a concurrent login,
a group-to-DM switch and shutdown of a listener with a connected client.

## Fixed locally
- `create_user` persists `security_mode` and checks the awaited insert result.
- `change_persmission_level`: actually persist allowed role updates to
  PostgreSQL rather than mutating a temporary row dictionary.
- `set_client`: use the retrieved DB profile, not mere truthiness of
  legacy `users.json`, to guard session creation.
- Avoid printing raw tokens in normal diagnostics.
- Database connection arguments can be overridden with
  `SERVER4_DB_HOST`, `SERVER4_DB_PORT`, `SERVER4_DB_NAME`,
  `SERVER4_DB_USER`, `SERVER4_DB_PASSWORD`. Old development defaults are
  retained only to avoid an unexpected connection change.

## Security limitations (still outstanding)
- Legacy hard-coded JWT signing secret and fallback DB credentials
  must be **rotated/removed in a controlled deployment**, not silently.
- `kill_server` still relies on an older JSON-based admin check.
- Automated tests use synthetic clients and an isolated PostgreSQL fixture.
- The login sequence is unchanged. The dispatcher resolves sync and async results.

Protocol contract remains **frozen** until the user approves migration.
