# Server 4 handoff

Branch `dev-build`. Phase 1 baseline established. See [TODO](TODO.md) for
next tasks and [setup](server4/README.md) for commands. The owner wants
incremental changes and prior approval for architecture decisions.

| Task | Start in server4/ | Detail |
| --- | --- | --- |
| WebSocket, login, dispatch | server_manager.py, config.json | [Flow](server4/docs/data-flow.md) |
| Packet validation and replies | datapacket_manager.py, data_contracts.py | [Contracts](server4/docs/data-contracts.md) |
| Identity, roles, tokens | auth_context.py, security_manager.py, server_utils.py | [Auth](server4/docs/authentication.md) |
| Ping, room commands | request_manager.py | [Room ownership](server4/docs/room-refactor.md) |
| DM and group state | group_manager.py | [Room ownership](server4/docs/room-refactor.md) |
| Delivery and history | message_manager.py | [Compatibility](server4/docs/compatibility.md) |
| Sessions, SQL, pools | database_manager.py, db_pool_manager.py | [Contracts](server4/docs/data-contracts.md) |

- Run from repo root. loads.py uses relative paths. Tests live in tests/.
- Latest fixes cover auth_user injection, Python 3.10 syntax and startup via
  the configured pool. Importing server_manager no longer starts a listener.
- one.com uses a separate snapshot in ~/Server-project-dev. run_server.py
  starts that snapshot over SSH. Local changes do not sync automatically.
  ~/Server-project is stable Server 3 on unified-main. Leave it untouched.
- Remote check passed through PostgreSQL startup and join_protocol only.
  Both versions may share data and port 8765. No isolated test DB yet.
- Next investigate get_id dispatch and the missing group history handler.
  Confirm intended results before changing client behavior.
