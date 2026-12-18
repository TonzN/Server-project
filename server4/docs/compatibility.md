# Compatibility notes and inherited issues

## Explicitly frozen
No changes to:
- `config.json` action keys or dispatch categories;
- request JSON fields or response envelope, including newline framing;
- JWT handshake order or client-facing action names;
- handler positional `data` layouts or observed return strings;
- DM/group routing logic, send-before-log order, or history representation.

## Current baseline

Server 4 builds response envelopes and sessions in `data_contracts.py`.
The authentication decorator passes `auth_user` to sync and async handlers.
See [room ownership and persistence changes](room-refactor.md).

Offline tests cover ping dispatch and framing, session isolation, group
membership, missing groups, authentication and pool startup failure/cleanup.
A one.com smoke test opened the configured PostgreSQL pool, started the
listener and received a WebSocket `join_protocol` packet. This does not
verify login, schema compatibility or delivery with a real client.

## Known issues

- `get_id` is synchronous but registered for async dispatch.
- `pull_chat_history` points to an absent `pull_group_chat_history`.
- A failed or skipped DM send can skip persistence.
- JWT secrets, DB fallbacks and legacy JSON admin checks need review.

See [open work](../../TODO.md) before changing behavior or deploying.
