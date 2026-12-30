# Room ownership and compatible fixes

Legacy DM and global room state belongs to `group_manager.py`.
[Persistent social memberships](phase4.md) are separate from these registries.

| Registry | Key | Stored value |
| --- | --- | --- |
| `_groups` | group name | `GroupChat` instance containing a `users` dictionary |
| `_rooms` | room ID | `{"users": list[str], "active_users": set[str]}` |
| `_user_room2` | `str(sorted([sender, receiver]))` | room ID |
| `_room_invites` | username | dict mapping invite keys to room IDs |

Only global group join and leave are exposed as room commands. Legacy two-user room functions remain internal. Current DMs use the [friendship and post model](phase4.md).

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
- Server 4 loads credentials at startup. See [operations](drift.md).
- The shutdown action checks the current account role in PostgreSQL and
  requires the socket that owns the session. It closes the listener so
  remaining sessions can finish cleanup.
