# SuperApp system architecture

This guide follows **SuperApp 0.6.0** and **Server 4** as they stand on `dev-build`. It covers what happens between opening the Windows client, joining a conversation, sending a message and signing out. See the [handoff](../AGENTSNOTES.md) for what is published and deployed.

[Overview](#system-overview) · [Desktop](#desktop-client) · [Login](#connection-and-identity) · [Messages](#one-message-from-end-to-end) · [Data](#postgresql-model) · [Permissions](#access-rules) · [Operations](#deployment-and-recovery)

## System overview

![Chat, SSH administration and Windows update paths](media/architecture.svg)

The figure shows three paths that share infrastructure. Server 4 runs on the Ubuntu host shown in the middle row. Its database pool handles chat queries. The operator probe reads database metadata separately. The release manager runs inside the Windows control panel. The diagram below expands the desktop connection and startup dependencies.

The word *server* has two meanings in SuperApp. **Server 4** is the Python process serving all clients. **Night Hike**, the server in the [demo](../README.md), is one private community in PostgreSQL. Creating another community adds rows to the database. It needs no new machine, port or Python process.

```mermaid
flowchart LR
    subgraph PC["Windows desktop"]
        UI["PyQt6 window"] <--> State["Local view state"]
        UI <--> Worker["Qt worker and asyncio"]
        Updater["Update check"]
    end
    subgraph Host["Ubuntu on one.com"]
        Proxy["Nginx"] <-->|"WS on loopback"| App["Server 4"]
        App <--> Sessions["Live sessions and rooms"]
        App <--> Pool["asyncpg pool"]
        Pool <--> DB[("PostgreSQL")]
    end
    Worker <-->|"WSS on 443"| Proxy
    App -->|"Settings at startup"| Secrets["Infisical EU"]
    Updater -->|"HTTPS"| Releases["GitHub Releases"]
```

A desktop client opens one WebSocket per session. Nginx terminates TLS for `wss://nord-chat.no/ws` (client 0.6.0 and later) and `wss://vps-5510.onecom-cloud.one/ws` (older clients), and forwards the connection to `127.0.0.1:8765`. The backend opens its database pool before accepting connections. The desktop has no database credentials and never connects directly to PostgreSQL.

| Feature | What the user sees | Where the state lives |
| --- | --- | --- |
| Friends | Requests and online status | Relationships in PostgreSQL, presence in the active process |
| Group chat | One invite-only conversation and a member list | A group space with one channel |
| Community server | A rail icon, multiple text channels and membership controls | A server space with channels and per-space roles |
| Global chat | A common conversation for connected users | Live membership in memory, messages in the original message table |
| Voice channels | Up to eight people, muted on join | Channel names in PostgreSQL, seats in memory, audio in LiveKit |
| Direct messages | Encrypted between two PCs since 0.5.0 | Ciphertext in PostgreSQL, keys in a protected vault on each PC |
| Settings | Compact layout, timestamps and audio devices | Qt settings on the current PC |
| Updates | A choice to update, defer or exit | GitHub release metadata and a verified local cache |

## Desktop client

[The entry point](../client/__main__.py) launches [window.py](../client/window.py). The window owns the session, shared state and network events. Its views are mixins in separate modules: [login and updates](../client/login_view.py), [navigation](../client/navigation_view.py), [chat](../client/chat_view.py), [voice](../client/voice_view.py) and [list pages with settings](../client/list_views.py). [text.py](../client/text.py) holds error messages and role names. The Qt main thread renders views and processes clicks. [widgets.py](../client/widgets.py) defines reusable controls and styles. Text from users is displayed as plain text.

- **Navigation.** S4 opens the home menu. Server icons switch the sidebar to the selected server's channels. Group chats show the conversation and members. The membership page keeps the surrounding space visible.
- **Local state.** [state.py](../client/state.py) tracks the signed-in user, relationships, spaces, selected target and ordered message pages. Selecting another conversation increments a generation counter. An old reply carrying the previous generation cannot populate the new view. A refreshed snapshot removes a conversation if the user has lost access.
- **Thread boundary.** [worker.py](../client/worker.py) runs an asyncio loop in a Qt worker thread. UI actions enter a queue through `call_soon_threadsafe`. Qt signals carry results back to the UI thread.
- **Network boundary.** [transport.py](../client/transport.py) owns the socket and serializes requests. A single reader distinguishes solicited replies from unsolicited events. [contracts.py](../client/contracts.py) encodes packets, unpacks envelopes and turns structured failures into client error codes.

The [iPhone and iPad web app](../ios/README.md) is a separate JavaScript client using the same WebSocket protocol. It has no DMs yet. The server applies its own [limits to phones](mobile-login.md).

The app keeps drafts in memory per conversation. It clears an unchanged submitted draft after acknowledgement. A draft is not an offline delivery queue. A network failure can leave the sender unsure whether a write completed. The client does not replay unconfirmed messages automatically.

## Connection and identity

```mermaid
sequenceDiagram
    participant C as Desktop
    participant S as Server 4
    participant D as PostgreSQL
    C->>S: Open WSS connection
    S-->>C: join_protocol and short-lived JWT
    C->>S: veus or create_user
    S->>S: Check client_version
    S->>D: Verify existing account or insert new account
    S-->>C: Result under original request tag
    C->>S: set_user with credentials and version
    S->>D: Verify credentials and load account
    S->>S: Bind session to receiving WebSocket
    S-->>C: Fresh access JWT and lifetime
    C->>S: join_group_chat for global
    C->>S: social sync
    S-->>C: Links, invitations, joined spaces and unread counts
```

1. The initial JWT identifies a prospective session. Receiving it alone grants no account membership. [server_utils.py](../server4/server_utils.py) signs tokens using HS256 with a five-minute bootstrap lifetime.
2. The client selects exactly one first action. `veus` verifies credentials. `create_user` registers an account with an Argon2 password hash, basic privileges and normal security mode. The desktop checks the repeated password locally.
3. Both first actions and `set_user` require `data.client_version`. The service compares three numeric components with the active SSH-managed minimum, bounded below by `minimum_client_version` in [config.json](../server4/config.json). Missing, malformed or older values produce `update_required` before the action runs. A declared version is a compatibility check, not proof of client integrity.
4. [server_manager.py](../server4/server_manager.py) supplies the actual receiving socket for `set_user`. It rejects a duplicate live login, reclaims stale state and associates the verified account with a fresh one-hour access JWT. Each action checks both the current token and its socket. The online registry maps usernames to active sockets.
5. [auth_context.py](../server4/auth_context.py) supplies identity to authenticated handlers. Social requests also check the incoming socket against the session and the online registry. The requested peer, channel or space never determines the acting account.

The desktop schedules application pings every eight seconds. The server checks for a stale heartbeat against a 30-second threshold. The client sends `renew_token` five minutes before normal expiry. Rotation preserves the live profile and invalidates the old session key. The absolute session limit is 24 hours. On disconnect, the server removes transient rooms, token state and the socket's online entry. Delayed cleanup checks socket ownership so an old connection cannot remove a newer session. Users sign in again after a disconnect or expired session.

## Request routing

[datapacket_manager.py](../server4/datapacket_manager.py) validates the JSON envelope with Pydantic. The transport field `v` is the packet schema version. The desktop release version travels separately in authentication data. A message to a channel looks like this, with a placeholder token and illustrative channel ID.

```json
{"v":1,"action":"social","data":{"op":"send","channel":42,"body":"Meet at the bridge at 7?"},"tag":"desktop-18","token":"<session-token>"}
```

After identity and rate checks, [three bounded FIFO queues](../server4/docs/data-flow.md#bounded-dispatch) admit login, message writes and other requests independently. Requests that wait must pass a fresh session check. Ping and token renewal bypass the queues. The dispatcher resolves `function_keys`, invokes the handler once and awaits an awaitable result. Tests check both async dispatch maps. A successful social response carries a JSON object and echoes the tag.

```json
{"data":[{"ok":true,"result":{"id":810}},"desktop-18"]}
```

A denial looks like `{"data":[{"ok":false,"error":"forbidden"},"desktop-18"]}`. Legacy actions generally return strings, including `"1"` for successful credential verification while successful session setup returns an object with `token`, `expires_in` and `final`. The server appends a newline to the envelope and sends it as bytes. A client must also handle `chat` and `social_event` tags while waiting for its own response.

## One message from end to end

![Maya and Leo discussing a route in Night Hike](media/channels.png)

Suppose Maya selects **Night Hike → #routes** and sends Leo a meeting time. Everyone in Night Hike can see this channel, even if only Leo replies.

```mermaid
sequenceDiagram
    participant M as Maya
    participant S as Social handler
    participant P as PostgreSQL
    participant L as Leo
    M->>S: social send with channel ID
    S->>P: Lock and check Maya's membership
    S->>P: Insert post and resolve member IDs
    P-->>S: Commit and return post ID
    S-->>L: social_event refresh
    S-->>M: Acknowledge post ID
    L->>S: sync then history
    S->>P: Check Leo's current membership and read page
    S-->>L: Ordered posts
```

[The social handler](../server4/social_manager.py) checks membership on every send and history request. A private channel post is stored before notification. After commit, the service sends online recipients a content-free refresh hint. Only sockets that have used the social API receive these hints. [Pushes](../server4/traffic.py) never wait for a slow client. One with more than 8 MiB of unread data is disconnected. The sender receives the post ID and reloads the conversation.

The desktop combines closely spaced hints over 180 ms and refreshes its snapshot at most once a second during a burst. It reloads the visible conversation only when the snapshot reports a newer message, after sending, or after a failed load. Unchanged message cards stay on screen. A periodic sync every 20 seconds also refreshes presence and recovers missed hints. Offline members load the committed rows when they return.

History queries fetch up to 51 rows in descending ID order. The extra row indicates whether another page exists. The response contains up to 50 posts in ascending order. **Load older messages** sends the oldest displayed ID as an exclusive `before` cursor. The client merges by ID.

### Why global chat behaves differently

| Path | Delivery and storage | Access |
| --- | --- | --- |
| Friend DM | `social.send` with `user` writes an encrypted envelope to `posts` even if the peer is offline | An accepted friendship is required to send and read |
| Group or server channel | `social.send` with `channel` writes to `posts` and notifies members | Current membership in the parent space |
| Global chat | `social.global_send` (or `message_group` from older clients) writes to `messages` before pushing to active members. A failed write returns an error and nothing is delivered. A failed push after saving still counts as sent. The desktop reads pages through `social.global_history` | An active global subscription |
| Legacy DM | Old rows remain in storage | [Retired WebSocket actions](../server4/docs/websocket-access.md#retired-websocket-actions) are unavailable |

Global history checks for a username collision with `global` because the older receiver column stores names for several kinds of destinations. New social messages use separate channel and peer references. No migration has merged the legacy inbox into friend DMs.

Each global post creates one stored row and up to one push per other subscriber.
In the [global chat benchmarks](../benchmarks/README.md), 2,500 sessions at
10 posts/s required more deliveries per second than 5,000 sessions at 3 posts/s.
Session count alone cannot predict CPU load.

## PostgreSQL model

The [base schema](../server4/migrations/base/000_users_messages.sql) creates `users` and `messages`. [Migration 001](../server4/migrations/001_social.sql) adds the social tables and records the version in `server4_migrations`. Later migrations build on it. See [read tracking, token rotation and traffic limits](../server4/docs/session-and-unread.md) for 002.

| Migration | Adds |
| --- | --- |
| 002 | Encrypted read positions and shared history cutoffs |
| 003 | Edited and deleted flags, and the deletion audit |
| 004 | Account bans and the operator audit |
| 005, 006 | Server icons and profile pictures |
| 007 | Voice channel names |
| 008 | Signal public bundles and sealed messages |
| 009 | Account IDs assigned by PostgreSQL and unique usernames |

```mermaid
erDiagram
    USERS ||--o{ FRIENDSHIPS : "sends or receives"
    USERS ||--o{ MEMBERSHIPS : holds
    SPACES ||--|{ MEMBERSHIPS : contains
    SPACES ||--o{ INVITATIONS : offers
    USERS ||--o{ INVITATIONS : "invites or receives"
    SPACES ||--|{ CHANNELS : contains
    CHANNELS o|--o{ POSTS : contains
    USERS ||--o{ POSTS : authors
    USERS o|--o{ POSTS : "direct recipient"
```

- **Users.** `users.id` is the primary key. [Migration 009](../server4/migrations/009_account_ids.sql) lets PostgreSQL assign UUIDs to new accounts and enforces unique, case-sensitive usernames. Older IDs stay unchanged.
- **Friendships.** One row stores the sender, recipient and acceptance flag. A unique index on the ordered pair prevents duplicate and crossed requests. Rejecting, cancelling or ending the friendship removes that row.
- **Spaces.** A space has a display name and a kind, `group` or `server`. Creation inserts the owner and the first `general` channel in the same transaction. Display names can repeat across spaces. Channel names are unique within a space.
- **Memberships and invitations.** Both use the space and account as a composite key. An invitation records its issuer. Accepting consumes the invitation and creates membership. Space administration locks the space row to serialize changes.
- **Posts.** A database check requires exactly one destination, either a channel or a direct recipient. Each post has an author, a generated ID, a timestamp and up to 4,000 characters. Membership and friendship checks take shared row locks for private reads and writes.
- **Snapshots.** `sync` uses a repeatable-read transaction to assemble links, invitations, spaces, channels, members and pending invitations. Mutations use read committed isolation. Online status comes from process memory.

## Access rules

| Actor | Allowed actions |
| --- | --- |
| Friend request sender | Cancel a pending request |
| Recipient | Accept or decline a request or invitation |
| Either friend | Send private messages, read shared history or end the friendship |
| Space member | Read the space's full history, post in its channels and leave |
| Space admin | Also invite, revoke invitations, remove ordinary members and create channels in a server |
| Space owner | Also promote and demote admins and remove admins. Ownership transfer and owner departure are not implemented |
| Phone session | Friends, groups, servers, text and voice channels and global chat. No DMs or Signal operations |
| Application admin | Global account label independent of space roles. No management privileges over WebSocket |
| SSH operator | Deploy tested code, stop the service, change account roles, ban or unban an account, end a selected session |

An invitation gives no access until accepted. New members can read earlier channel history. Leaving or removal blocks subsequent requests. The desktop clears a revoked conversation on sync. Previously downloaded content cannot be recalled. Ending a friendship hides its history until the users become friends again. Space roles and the application-wide admin role are separate.

See the [social action reference](../server4/docs/phase4.md) for the operation names and expected fields.

## Deployment and recovery

**Development topology.** Server 4 runs from a separate Ubuntu directory with its own database and application role. Server 3 remains a separate reference checkout. They share a listener port and must not run on that port simultaneously. This is a single-process development service. Horizontal scaling would require coordination of presence, session ownership and event delivery.

**Configuration.** [loads.py](../server4/loads.py) reads settings once per process. The configured service uses a local machine identity to read database settings and a JWT secret from Infisical EU. A failed configured lookup stops startup. The desktop never needs this identity. Runtime values and release signing credentials stay outside Git.

**Operator access.** [Migration 004](../server4/migrations/004_account_controls.sql) adds persistent keyed ban lookups and an encrypted operator audit. The service serializes account changes with final login. Session termination checks the current connection reference, so a selected session cannot silently target its replacement. See [operator workflow](../server4/README.md#deployment-and-users).

**Schema and startup.** The SSH operator can approve a verified backup and versioned SQL in the Migrations tab or during deployment and release review. The service does not migrate the live database on startup. The launcher tests a staged copy in a disposable PostgreSQL cluster before replacing the installed directory. It retains the previous directory. A code rollback and a database restore are different operations. Verify schema compatibility and backups before either.

**Management.** The [Windows operator app](../server4/README.md#windows-control-panel) runs a fixed probe through authenticated SSH. The private Unix socket returns live presence from the service process. Ubuntu counters cover the whole VPS. Neither presence nor administration uses a new public endpoint.

**Message changes.** [Migration 003](../server4/migrations/003_message_changes.sql) adds edited and deleted flags and a deletion audit table. See [authorization and invalidations](../server4/docs/phase4.md#message-changes).

**Monitoring.** `python run_server.py --logs` follows the restricted rotating event log over SSH. Start with `server_ready`, `connection_opened`, `client_update_required`, `login_denied` and `login_accepted`. An open socket alone does not indicate a successful login. Keep credentials, tokens, profile rows and conversation contents out of diagnostic reports.

**Transport and privacy.** TLS protects the network connection to Nginx. [Signal DMs](signal-dms.md) use Rust and PyO3 on Windows to encrypt new private messages and edits. The server stores envelopes and public bundles. Channels, groups, global chat and legacy history remain server-readable. Use synthetic data in this shared test environment.

## Operator workflows

The [control panel](../server_panel.py) checks SSH access before displaying the window. It dispatches work to a Qt thread so a network call does not block the UI. The [Ubuntu probe](../tools/panel_probe.py) reads host counters and filtered events. Local Unix sockets connect it to the running service for presence and [account commands](../server4/operator_controls.py). A community role cannot open these sockets through the chat protocol.

| Operation | Source | Check before changing state |
| --- | --- | --- |
| [Commit and push](../tools/panel_git.py) | Selected whole files for commit, outgoing commits for push | Review each separately. Push stops if the remote has diverged. |
| [Deploy](../server4/README.md#deployment-and-users) | Local snapshot, including uncommitted edits | Retest the same archive against an isolated database. Check migration IDs before stopping the service. |
| [Load Testing](../tools/panel_load.py) | Local code, disposable loopback server and PostgreSQL cluster | Confirm shared VPS usage. The [generator](../tests/load_chat.py) streams aggregate queue and host samples over SSH. Only the temporary listener changes its capacity. |
| [Deploy the iPhone app](../tools/panel_ios.py) | Saved `ios/` files, without tests and documentation | List changed files, then back up, replace and check the public page. A failed check restores the backup. |
| [Back up](../tools/panel_backups.py) | PostgreSQL on Ubuntu | Confirm creation, then verify the encrypted archive. Existing archives can be checked independently. |
| [Publish](../tools/panel_release.py) | Latest pushed commit on `dev-build` | Test and build in a temporary checkout, sign the manifest and review migration differences before publishing. |
| [Update the panel](../tools/panel_build.py) | Saved panel files in the selected project | Test, build and start-check a new EXE, then approve the switch. The previous EXE is kept. |

For example, an uncommitted change to the client can be present in a local test and absent from the published executable. Check the commit shown under Releases. The [database workflow](../tools/panel_migrations.py) offers a verified backup, pending migrations and grants with one explicit approval. Pending SQL or missing privileges stop the workflow if declined. Remaining differences between working, installed and published files require separate review. SQL commits independently of the later installation or publication decision.

If the service fails to start, the installer attempts to restore the previous code. Database recovery is separate. Keep recovery keys and an archive off the VPS and rehearse a restore in isolation. Archive verification alone cannot establish that a restored application can read its data.

## Server voice channels

Migration 007 stores channel names under a server. The social API authorizes membership and returns short-lived LiveKit credentials to the client worker. The worker runs WebRTC independently of the chat heartbeat and closes media on session shutdown. The client selects the devices saved under Voice settings before connecting, or the Windows default sound devices. WebRTC alone would use the default communications device, which can be a silent virtual headset. Echo cancellation and noise suppression run locally. See [media topology, setup and limitations](../ops/livekit/README.md).

## Releases and verification

The Windows executable checks GitHub Releases at launch, including prereleases. [updates.py](../client/updates.py) verifies an Ed25519 signature over the version, minimum version, file size and SHA-256. Downloading a new executable requires explicit approval. Verified versions are cached per Windows user and rechecked before launch. The original executable remains available. A signed update manifest and a Windows Authenticode signature serve different purposes. The current EXE has no Authenticode signature.

The [desktop release guide](../client/README.md) covers the build and publishing steps. After publication the panel checks the public signed manifest and executable digest before activating the reviewed minimum through SSH. The private operator socket saves it in `~/.config/server4/client-policy.json` and applies it to new logins without restarting. Existing sessions continue. The panel can retry activation in the same session without publishing twice. A Git push alone neither deploys the service nor publishes a desktop release.

| Check | What it covers |
| --- | --- |
| [Desktop tests](../client/test_auth.py) | Form selection, Enter, password confirmation and sidebar navigation |
| [Panel tests](../tools/test_managers.py) and [Git tests](../tools/test_panel_git.py) | Backup and release checks, selective commits and push review against disposable remotes |
| [Update tests](../client/test_updates.py) | Consent, manifest validation, numeric ordering, download integrity and cached launch decisions |
| [Voice tests](../client/test_voice.py) and [Signal tests](../client/test_secure_dm.py) | Audio devices, call controls, encryption and the local vault |
| [Phone tests](../ios/test/ios.test.js) | The web app against mock sockets. Not part of GitHub Actions |
| [Server tests](../tests/test_server4.py) | Dispatch, session cleanup, phone limits and logging |
| [Integration tests](../tests/test_integration.py) | Disposable PostgreSQL, real loopback WebSockets, permissions, concurrent requests and the desktop transport |
| [GitHub Actions](../.github/workflows/server4.yml) | Windows client tests and Ubuntu backend suite on pushes and pull requests targeting `dev-build` |

For setup, follow the [backend guide](../server4/README.md). For known gaps, see the [backlog](../TODO.md).
