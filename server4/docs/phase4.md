# Social action reference

[System architecture](../../docs/architecture.md) · [Packet format](data-contracts.md) · [Implementation](../social_manager.py)

## Message changes

Use `social` with `op` set to `edit` or `delete`, the message `id` and exactly one destination (`channel`, `user` or `"global":true`). DM edits require `sealed`. Other edits use `body` (1–4,000 characters). The service checks current membership or friendship, authenticated authorship and the target row. Global operations require subscription and a unique sender name. Deleted messages cannot be restored or edited.

History excludes deleted rows before applying the page limit. A targeted refresh removes a missing ID from the local timeline. Deletion overwrites the live body with an empty string and excludes it from unread counts. The same transaction inserts a timestamp and an AES-GCM encrypted tuple of account, source table and message ID into `deletion_audit`. The derived audit key has a separate purpose label under the read position master. Preserve the original master during recovery. No original text is retained in the audit. Backups and PostgreSQL storage history may retain previous versions.

The response includes `id` and `public`. The `changed` refresh hint carries those two fields. Clients re-fetch affected loaded pages under normal authorization. The event log contains only an operation code.

## Operations

After [login](authentication.md), send `action="social"` with a unique request tag and a JSON object in `data`. The actor comes from the session bound to the receiving socket. `user` identifies the other account by exact username. `space` and `channel` are positive integer IDs from the latest snapshot.

| data.op | Other fields in data | Effect |
| --- | --- | --- |
| `sync` | None | Return the caller's links, invitations and joined spaces |
| `request`, `accept`, `reject`, `cancel`, `unfriend` | `user` | Change a friendship or pending request |
| `create` | `name`, `kind` of `group` or `server` | Create a space with its owner and a general channel |
| `channel` | `space`, `name` | Add a channel to a server |
| `rename_space` | `space`, `name` | Owner renames a group or server |
| `rename_channel` | `space`, `channel`, `name` | Owner or admin renames a channel within that server |
| `set_icon` | `space`, `icon` | Server owner sets an icon or removes it with JSON null |
| `get_icon` | `space` | Current server member fetches `icon` and `icon_version` |
| `set_avatar` | `icon` | Set the authenticated account's picture or remove it with JSON null |
| `get_avatars` | `names` | Fetch pictures for up to 12 usernames, subject to current permissions |
| `invite`, `revoke`, `remove` | `space`, `user` | Invite a user, revoke a pending invitation or remove a member |
| `promote`, `demote` | `space`, `user` | Change a member's admin role within the space |
| `join`, `decline`, `leave` | `space` | Accept or decline an invitation, or leave as a member or admin |
| `signal_publish` | Public `bundle` | Register one device for the current account |
| `signal_bundle` | `user` | Retrieve an accepted friend's public bundle |
| `send` | `channel` with `body`, or `user` with `sealed` | Store a channel post or [encrypted DM](../../docs/signal-dms.md) |
| `history` | Either `channel` or `user`, optional `before` | Read up to 50 posts with IDs below the cursor |
| `global_history` | Optional `before` | Read global chat after joining the global room |
| `global_send` | `body` | Post to global chat after joining the global room |
| `edit`, `delete` | `id`, one destination, `body` or `sealed` for edits | Change your own message. See [message changes](#message-changes) |
| `mark_read` | `id` and one destination | Advance your own [read position](session-and-unread.md#reading-and-notifications) |
| `voice_create` | `space`, `name` | Owner or admin adds a voice channel to a server |
| `voice_join`, `voice_leave` | `channel` to join, nothing to leave | Reserve a seat and get a [LiveKit](../../ops/livekit/README.md) ticket, or release it |

Phones may use every operation here except voice, Signal and anything addressed to `user` under `history`, `send`, `mark_read`, `edit` and `delete`.

## Space settings and presence

Each joined space in `sync` includes a nullable `icon_version` and each member has an `online` boolean from the active connection registry. Pending invitations do not expose presence or icons. Names accept 1–64 characters. Renaming preserves IDs, history and read positions.

An icon is 48 × 48 RGBA pixels in row order, 9,216 bytes encoded as 12,288 standard Base64 characters. No original image file is sent. The client caches icons in memory by space ID and revision and drops obsolete entries on sync. An absent icon uses the server initials. Emoji are ordinary Unicode text in existing message payloads.

## Personal profile pictures

[Migration 006](../migrations/006_profile_images.sql) stores one current picture per account, using the same pixel format as a server icon. Uploads accept no account selector. Removal clears the pixels and advances the revision. The server sends a refresh hint to current contacts after commit.

`sync.avatars` maps visible usernames with pictures to revision numbers. The result of `get_avatars` contains an `avatars` object mapping each permitted name to an array of revision and Base64 image. Both queries check the authenticated account, accepted friendships and shared memberships. Pending requests and invitations grant no access. Missing or inaccessible pictures are omitted. Clients discard stale revisions on sync and clear the image cache on logout.

## Example invitation

```json
{"v":1,"action":"social","data":{"op":"invite","space":12,"user":"Leo"},"tag":"desktop-7","token":"<session-token>"}
```

```json
{"data":[{"ok":true,"result":{}},"desktop-7"]}
```

The invitation becomes visible under `invites` in Leo's next `sync`. Leo needs to send `{"op":"join","space":12}` before reading posts. The space owner or an admin can revoke a pending invitation. Removing or demoting an admin also clears outstanding invitations issued by that admin.

## Response shapes

- `sync` returns `links` with acceptance, direction and online status, `invites` with the inviter and space details, and `spaces` with channels, members and the caller's role. Owners and admins also see pending usernames.
- `send` returns the new message `id`. The desktop then requests history. `global_send` takes only `body`, requires a current global subscription and also returns `id`. Other members receive the same `chat` push as before. `sync.global_send = 1` announces support, and the desktop falls back to `message_group` without it.
- History returns `posts` ordered by ascending ID and a `more` flag. Each post contains `id`, `author`, `body` and `sent`.
- A denial returns `ok=false` and an error code such as `forbidden`, `wrong_state` or `conflict`. The desktop maps these codes to English messages.
- After commit, an online peer who has used the social API can receive `{"data":[{"event":"refresh"},"social_event"]}`. This tells the client to fetch current state. It carries no private message text.

## Regression checklist

Use synthetic accounts in the [isolated suite](../../tests/test_integration.py).

1. Send a request while the recipient is offline. Only the recipient can accept. Verify rejection, cancellation, duplicates, simultaneous requests and removal.
2. Invite a second user to a private group. Verify that neither an invitee nor an unrelated user can read history before joining.
3. Create spaces with identical display names and separate channels. Confirm that each channel has its own history.
4. Reconnect and verify membership and message persistence. After removal, verify that new reads and writes fail and stale UI responses cannot restore the old conversation.
5. Check that clients below the minimum are rejected before account creation. Exercise login, global chat, paging and disconnection on the supported client.

See [access rules](../../docs/architecture.md#access-rules) and [remaining work](../../TODO.md).
