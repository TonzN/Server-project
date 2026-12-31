# SuperApp handoff

Read this first, then [AGENTS.md](AGENTS.md). The only place that tracks release and deployment status. Verify it against Git and the panel. Open work is in [TODO.md](TODO.md).

## Status, 2026-12-31

| Part | State |
| --- | --- |
| Next version | Must be above 0.6.5. `client/__init__.py` still says 0.6.0, but the panel sets the version when building |
| Published client | [0.6.5](https://github.com/TonzN/Server-project/releases/tag/v0.6.5), built from `01c31ef`, uses nord-chat.no. Its signed minimum is 0.6.0. 0.6.0 came from `32656ce` and uses the old address |
| Live login policy | Minimum 0.6.0 according to the signed releases, check it in the panel, with file checks enforced. Source clients cannot sign in to the live service |
| Server | `3941e2f`, deployed by the owner on 2026-12-31 at 02:32 UTC. Includes phone voice, IPv6 grouping, registration limits, name rules and login lockout |
| Security limits | Built locally, not deployed: at least four password characters for new accounts, one account limit shared by Windows and phones, a daily limit on wrong passwords, message and history [limits](server4/docs/session-and-unread.md#traffic-limits) and PostgreSQL timeouts. The clear password message also needs the iPhone app and a new Windows build |
| Dispatch | Local [FIFO queues](server4/docs/data-flow.md#bounded-dispatch) for login, message writes and other actions. No migration. Isolated Ubuntu suite passed all 114 tests including security limits. The capacity baseline predates these queues. |
| Nginx | Limits per address since 2026-12-31, set in `/etc/nginx/conf.d/limits.conf`. Refused requests get status 429 |
| SSH | Keys only since 2026-12-31, set in `/etc/ssh/sshd_config.d/10-keys-only.conf` |
| Migrations | 001–009. Nothing newer is pending |
| Phones | [Phone sign-in](docs/mobile-login.md), registration and voice were open on 2026-12-31. The [web app](ios/README.md) at `/app/` matches `3941e2f`. The owner confirmed sign-in, messages, nord-chat.no and the fixed top edge on a real iPhone. No DMs |
| Phone voice | Deployed. The owner had a clear call between two iPhones on 2026-12-31. A call between iPhone and Windows is untested |
| Address | nord-chat.no is live on the same server (85.190.97.54) with its own certificate, for `/app/` and `/ws`. vps-5510.onecom-cloud.one must stay for older clients and Home Screen icons |
| Unverified | A call that includes a Windows PC, [Signal DMs](docs/signal-dms.md) on two PCs, restore of a real archive |

`minimum_client_version` in `server4/config.json` is a floor of 0.2.4, not the live minimum. The panel sets the live one per release. Raising it blocks older clients and it cannot be lowered. Phones have a separate version, `VERSION` in `ios/protocol.js`, checked against `minimum_mobile_version`.

## Where to look

[CLAUDE.md](CLAUDE.md#where-to-make-a-change) maps features to files. The [system guide](docs/architecture.md) explains how they fit together. Server details:

| Task | Start in server4/ | Detail |
| --- | --- | --- |
| WebSocket, login, dispatch | server_manager.py, config.json | [Flow](server4/docs/data-flow.md), [access rules](server4/docs/websocket-access.md) |
| Packets and replies | datapacket_manager.py, data_contracts.py | [Contracts](server4/docs/data-contracts.md) |
| Identity, roles, tokens | auth_context.py, security_manager.py, server_utils.py | [Auth](server4/docs/authentication.md), [sessions and limits](server4/docs/session-and-unread.md) |
| Friends, spaces, channels, DMs | social_manager.py | [Social operations](server4/docs/phase4.md) |
| Global room and disconnects | request_manager.py, group_manager.py, message_manager.py | [Room ownership](server4/docs/room-refactor.md) |
| SQL and pools | database_manager.py, db_pool_manager.py, migrations/ | [Database workflow](ARBEIDSFLYT.md#databaseoppdateringer) |
| Accounts, phone switches, login minimum | operator_controls.py, tools/panel_admin.py | [Deployment and users](server4/README.md#deployment-and-users) |

## Traps

- Run from the repository root. `loads.py` uses relative paths.
- Bare `python run_server.py` replaces the remote code and starts the service. `--test` only uses a temporary database on Ubuntu.
- The panel deploys the local folder, uncommitted edits included. It builds clients from pushed `dev-build` and sets the version from the **Version** field.
- A server deployment does not include `ios/`. The owner publishes `/app/` under **Deployment → Review & deploy app** in the panel. It needs a panel built with `tools/panel_ios.py`.
- After changes to `server_panel.py` or `tools/panel_*.py`, the owner rebuilds the operator EXE under **Panel → Build newest**. The installed EXE needs one manual `python -m tools.build_panel` first to get that tab.
- Server 4 uses `server4_dev` and shares port 8765 with the stable Server 3 in `~/Server-project`. Leave that checkout alone. Preserve remote `users.json`.
- `server3/users.json` is untracked local account data. Keep it out of Git.
- `positions.key` also protects bans and audit records. Never overwrite it.
- Never delete a Signal vault to fix login. There is no key recovery.

## Tests

Pick what the change touches. Full setup in the [server guide](server4/README.md#full-suite).

| Area | Command |
| --- | --- |
| Desktop | `python -m unittest client.test_auth client.test_updates client.test_voice client.test_secure_dm -v` |
| Server, offline | `python tests/server4_report.py` |
| Phone rules | `python -m unittest tests.test_server4.PhoneTests -v` |
| Phone web app | `node --test ios/test/ios.test.js` |
| Panel | `python -m unittest tools.test_managers tools.test_panel_git tools.test_panel_build tools.test_panel_ios -v` |
| PostgreSQL and WebSocket suite | `python run_server.py --test` (Ubuntu over SSH) |
| Chat capacity | [Four panel runs and CLI baseline](benchmarks/README.md). Traffic only verified 5,000 sessions at 3 posts/s and 2,500 at 10 posts/s for 35 s. [Load Testing](server4/README.md#chat-load-test) changes only the disposable listener. Configured limit remains 100. |
| Panel database | `tools.test_panel_database` on isolated Linux |
