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

[Integration tests](../../tests/test_integration.py) use a disposable
PostgreSQL cluster and real loopback WebSockets. They cover profile CRUD,
wrong passwords, login with a legacy socket placeholder, heartbeat, disconnect,
DM and group delivery, storage, offline behavior and malformed packets.
See [test commands](../README.md#full-suite). The fixture schema is minimal.

## Known issues

Two tests are marked `expectedFailure`. They do not block startup. An unexpected
success requires updating the tests. Fixes affecting clients require owner approval.

- Registration reads `securitymode` from a profile containing `security_mode`.
  The resulting NULL fails the fixture's NOT NULL constraint.
- `set_client` reads `data.socket`. Login with a null placeholder succeeds,
  but the session lacks the real socket. The online registry has the connection.

- `get_id` is synchronous but registered for async dispatch.
- `pull_chat_history` points to an absent `pull_group_chat_history`.
- A failed or skipped DM send can skip persistence.
- JWT secrets, DB fallbacks and legacy JSON admin checks need review.

See [open work](../../TODO.md) before changing behavior or deploying.
