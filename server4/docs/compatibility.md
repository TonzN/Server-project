# Compatibility notes and inherited issues

## Compatibility boundary

Minimum desktop version 0.2.4. Successful `set_user` replies now carry a fresh token. See [rotation and read positions](session-and-unread.md). See [authentication](authentication.md) for
the required version field and the new rejection before login.

The additional [social action](phase4.md) uses structured JSON inside the
existing envelope. Only clients using it receive social refresh events.
The [retired WebSocket actions](websocket-access.md#retired-websocket-actions) are a breaking change for older clients. The desktop already uses the replacement operations. Remaining actions retain their payloads, reply framing and delivery order.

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

- Global history suppresses ambiguous rows when an account is named global. Historical collisions after account deletion cannot be distinguished from group messages.
- The stable Server 3 checkout still requires separate legacy credential rotation.

See [open work](../../TODO.md) before changing behavior or deploying.
