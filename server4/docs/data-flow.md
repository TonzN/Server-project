# Server 4 request flow

See [the system guide](../../docs/architecture.md) for the full architecture,
storage model and a [channel message trace](../../docs/architecture.md#one-message-from-end-to-end).

```mermaid
sequenceDiagram
    participant C as Client
    participant W as server_manager WebSocket
    participant V as datapacket_manager
    participant R as action handler
    participant S as session cache
    participant D as PostgreSQL pool
    C->>W: JSON {v, action, data, tag, token}
    W->>V: validate_packet(raw)
    V-->>W: Packet or False
    W->>W: check session, policy and rate limits
    W->>W: acquire queue slot and recheck after waiting
    W->>R: config mapping -> handler(data, token)
    R->>S: get_user_profile(token)
    opt DB-backed action
        R->>D: asyncpg query with pooled connection
        D-->>R: result
    end
    R-->>W: return value
    W-->>C: JSON result and original tag, plus newline
```

## Bounded dispatch

The single server process admits work in FIFO order per queue. Limits are
defined in [server_manager.py](../server_manager.py) and enforced by
[WorkQueue](../work_queue.py). Each request stays in its own connection task.

| Queue | Work | Active | Waiting | Max wait |
| --- | --- | ---: | ---: | ---: |
| Login | `veus`, `create_user`, `set_user` | 2 | 24 | 4 s |
| Messages | Social send, global send, edit, delete and legacy `message_group` | 4 | 64 | 2 s |
| Dispatch | Other actions including sync, history and membership | 4 | 64 | 2 s |

Full queues and expired waits return `rate_limited` with the original tag
and the action's usual error envelope. No handler starts in either case.
After waiting, recheck the session, socket and applicable login policy.
Ping, token renewal and disconnect cleanup bypass these queues. One connection
still handles requests sequentially, so ping can wait behind its own request.

Slots cover handler execution, including existing storage and notification
steps. They are released before writing the response. A queue timeout never
cancels an active database operation. Concurrent handlers can finish in
different orders across sockets. These queues do not persist, retry or
acknowledge pending messages. A restart loses waiting work. PostgreSQL
remains the source of stored messages. The queues share CPU and database
connections. Measure again when changing their limits.

## Connection/login sequence
`client_handler` issues a generated JWT in a response with tag
`join_protocol`. The client invokes `veus` (or `create_user`) followed by
`set_user`. Both requests include `username`, `password` and `client_version`
in `data`, with the issued token in the envelope. Packaged Windows clients also
send `build_proof`, and phones send `client_type`. On `set_user` the dispatcher adds the
receiving WebSocket to an internal copy of the data, overriding any legacy
`socket` value. `set_client` validates credentials, creates an in-memory session
profile keyed by JWT `session_key`, and later the main handler stores the
WebSocket in `_online_users`. Ping updates the session `heartbeat`.
On disconnect, the server cleans up rooms, profile, token and connection.

## Desktop conversations

The desktop uses [social operations](phase4.md) for private messages between
friends, group chats and server channels. A successful write commits a post
before refresh notifications. Global chat uses `social.global_send`, or
`message_group` on older servers,
and `social.global_history` for paged reads.

The [retired DM and history commands](websocket-access.md#retired-websocket-actions) are outside the WebSocket dispatch maps.

## Read / write ownership
- `db_pool_manager`: connection pool.
- `database_manager`: PostgreSQL queries, session profiles and online users.
- `group_manager`: groups, DM rooms, pair lookups and invites.
- `security_manager`: credential and permission checks.
- `request_manager`: room membership and heartbeat actions.
- `message_manager`: message delivery and chat history.
- `social_manager`: persistent relationships, access checks, private posts and snapshots.
- `server_manager`: transport, handshake and action dispatch.

`dispatch_action` calls the handler once, awaits an awaitable result and
returns a structured object for `social` or a string for earlier actions.
The message category still delegates
missing-token denials to the handler. Other actions retain the shared
missing-token warning. Tests check both maps against the loaded handlers.
