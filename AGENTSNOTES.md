# SuperApp handoff

Read this first, then [AGENTS.md](AGENTS.md). The only place that tracks release and deployment status. Verify it against Git and the panel. Open work is in [TODO.md](TODO.md).

## Status, 2026-12-31

| Part | State |
| --- | --- |
| Next version | 0.6.0, set in `client/__init__.py`. Not built or published. Adds client performance work and message box themes. The server gains phone sign-in |
| Published client | [0.5.0](https://github.com/TonzN/Server-project/releases/tag/v0.5.0), built from `6a1db57`. Its signed minimum is 0.5.0 |
| Live login policy | Minimum 0.5.0 with file checks enforced. Source clients cannot sign in to the live service |
| Server | Deployed by the owner on 2026-12-31 at 02:25 UTC from the local folder: `01c31ef` plus the uncommitted phone voice and login timing edits |
| Security limits | Built locally after that deployment, not deployed. IPv6 grouping, Windows registration limit, name rules, login lockout and [other limits](server4/docs/session-and-unread.md#traffic-limits). Offline suite passed, PostgreSQL suite not run. No migration |
| SSH | Keys only since 2026-12-31, set in `/etc/ssh/sshd_config.d/10-keys-only.conf` |
| Migrations | 001–009. Nothing newer is pending |
| Phones | [Phone sign-in](docs/mobile-login.md) is on the server, and the [web app](ios/README.md) at `/app/` was published on 2026-12-31 and matches `3c5b99e`. The owner still saw a blurred top. A follow-up fix for the top and the page height was published at 01:36 UTC from uncommitted `ios/app.js`, `ios/style.css` and `ios/index.html`, without the nord-chat.no edits. Not confirmed on the iPhone yet. The owner signed in and sent messages from a real iPhone on 2026-12-31. No DMs or voice. That test was before the current files, which add swiping, touch highlights, box themes and fixes for scrolling, the blurred top and the account bar |
| Phone voice | The server part is deployed, the iPhone app may not be published. The server opens `voice_create`, `voice_join` and `voice_leave` to phones, and `ios/` handles sound, screen lock and dropped calls. No migration. Real iPhone audio is untested |
| Address | nord-chat.no is live on the same server (85.190.97.54) since 2026-12-31 with its own certificate. `/app/` and the `/ws` handshake work there. The server accepts phone sign-in from nord-chat.no since the deployment at 02:25 UTC, not yet confirmed on a phone. Client 0.6.0 uses nord-chat.no. vps-5510.onecom-cloud.one must stay |
| Unverified | Two-person audible call, [Signal DMs](docs/signal-dms.md) on two PCs, the current `ios/` changes on a real iPhone, restore of a real archive |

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
| Panel database | `tools.test_panel_database` on isolated Linux |
