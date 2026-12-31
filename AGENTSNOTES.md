# Server 4 handoff

[Safari preview](ios/README.md) is served at /app/. Run `node --test ios/test/ios.test.js`. Live minimum 0.5.0 with file checks enforced. Mobile login is blocked there. [Phone-only sign-in](docs/mobile-login.md) is built locally, not deployed. Switches are off by default. No mobile DMs or voice. Run `tests.test_server4.PhoneTests`.

Default branch `dev-build`. Start with the [system guide](docs/architecture.md).
See the [panel gallery](README.md#server-4-control-panel) and [December update](blog/30-12-2026.md). Screenshots use synthetic data.
Server 4 deployed from 5d611ad on 2026-12-30 UTC. Verified backup before 009, migrations 001-009 and grants confirmed. Updated panel installed. [Signal DM preview](docs/signal-dms.md) still needs packaged two-device validation. No key recovery. [Voice setup](ops/livekit/README.md) covers relay checks. Device choice lives in client/voice_settings.py. Settings has a local speaker test and Reconnect muted. A two-person audible call and the packaged app remain unverified.
Verified 0.2.3 update download, live WSS login and private account listing. See [TODO](TODO.md) for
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
| Friends, spaces, invites, channels | social_manager.py, migrations/001_social.sql | [Social contract](server4/docs/phase4.md) |

New PyQt6 desktop app lives in [client/](client/README.md). Run from repo
root with `python -m client`. Views live in client/*_view.py and list_views.py, mixed into Window in window.py. Keep the old main checkout and EXE intact.
Windows build: `python -m tools.build_client` writes a versioned EXE to dist/.
Select affected desktop tests. For the right-hand member panel, start with `client.test_auth.AuthTests.test_sidebar` and `test_space_settings`.
Minimum floor 0.2.4. Local source requires migrations 001–009 and private positions.key.
See [WebSocket access review](server4/docs/websocket-access.md). Seven legacy actions retired. The current Windows file check blocks source clients.
Performance step 1 is local and not deployed. No protocol or schema change. Integration suite not run yet, see [TODO](TODO.md).
See [session and unread rules](server4/docs/session-and-unread.md). See [signed update workflow](client/README.md) before releasing.

- SSH-only accounts: server4/operator_controls.py. [Deployment and roles](server4/README.md#deployment-and-users).
- Owner handles releases and deployment. See [panel workflow](ARBEIDSFLYT.md).
- Git tab: tools/panel_git.py and tools/panel_git_view.py. Run
  python -m unittest tools.test_panel_git -v with disposable local remotes.
- Migrations: tools/panel_migrations.py and panel_backups.py. See [database workflow](ARBEIDSFLYT.md#databaseoppdateringer). Test tools.test_panel_database on isolated Linux.
- Backups and releases: tools/panel_managers.py, panel_backups.py and
  panel_release.py. Test with python -m unittest tools.test_managers -v.
- Operator EXE: python -m tools.build_panel. See server_panel.py and tools/panel_*.py.
- Run from repo root. loads.py uses relative paths. Tests live in tests/.
- `python run_server.py --logs` opens a separate Windows log viewer. Use
  `--follow-logs` in the current terminal. Both are read-only.
- Latest fixes cover auth_user injection, Python 3.10 syntax and startup via
  the configured pool. Importing server_manager no longer starts a listener.
- `python run_server.py --test` runs local code on Ubuntu using a temporary
  PostgreSQL cluster and loopback clients. GitHub Actions runs the same suite.
  Grouped test output lives in tests/server4_report.py.
  See [Norwegian workflow guide](ARBEIDSFLYT.md) for manual checks.
- `python run_server.py` tests, replaces ~/Server-project-dev/server4 and
  starts server4.service via SSH. Stop it first in [the panel](server4/README.md#windows-control-panel). Preserve remote users.json. Server 4 uses
  server4_dev and shares port 8765 with Server 3. Leave ~/Server-project intact.
  See [operations](server4/docs/drift.md).
- Dispatch awaits results only when needed. get_id returns #id. Group history
  takes [group] after join. See [contracts](server4/docs/data-contracts.md).
- Disconnect cleanup is socket-specific. See [reconnect tests and lifecycle](server4/docs/room-refactor.md).
- Verified Infisical EU, external WSS and PyQt on 2026-12-29.
  See [migration and client tests](server4/docs/drift.md).
