# Compatibility notes and inherited issues

## Compatibility boundary

Minimum desktop version 0.2.2. Successful `set_user` replies now carry a fresh token. See [rotation and read positions](session-and-unread.md). See [authentication](authentication.md) for
the required version field and the new rejection before login.

The additional [social action](phase4.md) uses structured JSON inside the
existing envelope. Only clients using it receive social refresh events.
Other compatibility guarantees cover:
- `config.json` action keys;
- request JSON fields or response envelope, including newline framing;
- JWT handshake order or client-facing action names;
- handler positional `data` layouts or observed return strings;
- DM/group routing logic, send-before-log order, or history representation.

## Current baseline

Server 4 builds response envelopes and sessions in `data_contracts.py`.
The authentication decorator passes `auth_user` to sync and async handlers.
See [room ownership and persistence changes](room-refactor.md).

[Integration tests](../../tests/test_integration.py) use a disposable
PostgreSQL cluster and real loopback WebSockets. They cover profile CRUD,
registration, wrong passwords, login without a socket field, heartbeat, disconnect,
DM and group delivery, storage, offline behavior and malformed packets.
See [test commands](../README.md#full-suite). Tests use the Server 4 SQL baseline.

## Known issues

- The new group history action requires active membership. The legacy
  `pull_all_chat_history` still reads global history for authenticated sessions.
  The database stores both DM usernames and group names in receiver. The new
  action rejects an existing account with the same name. Historical collisions
  after account deletion cannot be distinguished from group messages.
- A failed or skipped DM send can skip persistence.
- The stable Server 3 checkout still requires separate legacy credential rotation.

See [open work](../../TODO.md) before changing behavior or deploying.
