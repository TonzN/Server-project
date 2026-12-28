# Server 4 handoff

Branch `dev-build`. Phase 3 in progress. See [TODO](TODO.md) for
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
- `python run_server.py --test` runs local code on Ubuntu using a temporary
  PostgreSQL cluster and loopback clients. GitHub Actions runs the same suite.
  Grouped test output lives in tests/server4_report.py.
  See [Norwegian workflow guide](ARBEIDSFLYT.md) for manual checks.
- `python run_server.py` tests, replaces ~/Server-project-dev/server4 and
  launches via SSH. Preserve remote users.json and user_count. The running
  pre-upgrade copy can still share DB and port with Server 3. New launches
  use server4_dev. Leave ~/Server-project intact. See [operations](server4/docs/drift.md).
- Dispatch awaits results only when needed. get_id returns #id. Group history
  takes [group] after join. See [contracts](server4/docs/data-contracts.md).
- Disconnect cleanup is socket-specific. See [reconnect tests and lifecycle](server4/docs/room-refactor.md).
- Infisical EU readback, DB role and JWT verified on a temporary copy.
  Next check the real client and TLS after a normal launch. See [December log](server4/docs/2026-12-28.md).
