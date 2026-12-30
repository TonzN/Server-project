# SuperApp handover for Claude

SuperApp is a Windows chat client, a Python WebSocket service called Server 4, and a separate Windows control panel. Users have friends, DMs, private groups, servers with text and voice channels, and global chat. The owner usually writes in Norwegian. Reply in Norwegian and keep UI copy and technical documentation in English.

## Start every session

1. Read [AGENTSNOTES.md](AGENTSNOTES.md) for current status, then [AGENTS.md](AGENTS.md) for the working agreement. Check [TODO.md](TODO.md) for open work. The backlog does not authorize changes.
2. From the repository root, run the read-only checks below. Work on `dev-build`. Preserve staged, unstaged and untracked work. If the branch is unexpected, check with the owner before switching.
3. Read the relevant diff, source and closest tests. Use the map below to keep context small. Consult the [architecture guide](docs/architecture.md) for cross-component work.
4. Read the last lines of local `TEAM.md` for Codex handoffs. Follow the [parallel work agreement](AGENTS.md#parallel-work-with-claude-and-codex). Offer work to whichever assistant can best complete and verify it with the tools available. Coordinate directly in that file and keep entries short.

```powershell
git status -sb
git diff --stat
git diff --cached --stat
git ls-files --others --exclude-standard
git log -3 --oneline
```

## Decisions reserved for the owner

- Explain the reason and impact, then wait for approval before changing architecture, module responsibilities, services, storage, database schema or the wire protocol. Preserve action names, positional payloads, login sequence, errors and delivery order. Add tests for approved protocol changes.
- Leave commits, pushes, backups, migrations, deployments, packaged builds, signing and publication to the owner unless explicitly requested for this task. Keep the older client checkout and installed apps intact.
- Use isolated data. Never log or share credentials, tokens, private keys, profile rows or message content. Keep secrets and local vaults out of Git. Never use a real account to test key enrollment.

## Where to make a change

| Area | Start here | Follow through |
| --- | --- | --- |
| Desktop UI | `client/window.py`, `widgets.py`, `message_actions.py` under `client/` | `client/state.py` and `client/test_auth.py` cover navigation, settings and chat behavior |
| Client networking | `client/worker.py` runs asyncio, `client/transport.py` owns the single WSS reader | Keep Qt updates on the UI thread. Use the command queue and `client/contracts.py` |
| Login and routing | `server4/server_manager.py`, `server4/config.json` | Check both async dispatch maps, packet validation and [WebSocket access](server4/docs/websocket-access.md) |
| Friends, DMs, groups and channels | `server4/social_manager.py` handles the `social` action by `op` | [Social operations](server4/docs/phase4.md), [sessions and unread state](server4/docs/session-and-unread.md) |
| Global chat and disconnects | `server4/request_manager.py`, `server4/group_manager.py`, `server4/message_manager.py` | [Room lifecycle](server4/docs/room-refactor.md). Cleanup belongs to the disconnecting socket |
| Voice | `client/voice.py`, `server4/voice_manager.py` | [Self-hosted LiveKit and TURN](ops/livekit/README.md). Audio only, eight participants, muted on join |
| PostgreSQL | `server4/database_manager.py`, `server4/migrations/`, `tools/social_grants.sql` | Check grants, migration ordering and the panel's deployment file list in `run_server.py` |
| SSH control panel | `server_panel.py`, `tools/panel_*.py`, `server4/operator_controls.py` | [Operator workflow](ARBEIDSFLYT.md). Keep administrative controls private |
| Updates | `client/updates.py`, `tools/build_client.py`, `tools/panel_release.py` | [Client guide](client/README.md). Updates require consent. A mandatory minimum can block login |

Follow [coding standards](server4/docs/standards.md) and [wire contracts](server4/docs/data-contracts.md). Match nearby Python with four spaces, type hints and short docstrings. Validate client data, derive identity from the authenticated socket and check resource permissions separately. A version or release-file check cannot establish that a running client is trustworthy.

## Current handoff at local commit `26d867e` plus working tree

Recheck this snapshot against Git and the latest handoff. A fresh GitHub clone may lack the Signal work. At handoff, the Rust crate, Python bridge helpers, tests, guide and migration were untracked alongside tracked edits. If missing, ask for the owner's working tree before recreating them.

- **Local preview** — [Signal DMs](docs/signal-dms.md) use Rust libsignal directly through PyO3 in [lib.rs](client/native/src/lib.rs). [secure_dm.py](client/secure_dm.py) manages Windows DPAPI-protected local state and safety numbers. One Windows profile per account. No recovery or reset. Never delete the vault to fix login.
- **Scope** — New friend DM sends and edits require encrypted envelopes. Keep old plaintext history readable and never silently retry in plaintext. Groups, server channels, global chat and voice are outside this feature.
- **Pending** — The last recorded database state is 001–007. [008_signal_dm.sql](server4/migrations/008_signal_dm.sql) and [grants](tools/social_grants.sql) still require owner action after a verified backup, as does [009_account_ids.sql](server4/migrations/009_account_ids.sql). Verify live status separately before rollout. Use an updated panel so the deployment archive includes the new Python module and the release workflow builds the Rust extension.
- **Next validation** — Review key lifecycle, recovery, first-contact trust and upstream distribution terms. Test two packaged Windows clients on separate PCs with disposable accounts, compare safety numbers, then exercise send, edit, delete, offline delivery and reconnect. Coordinate a mandatory client update with the backend. The first mandatory release with file verification can block Python source clients.

## Local development and tests

Use PowerShell from the repository root. Reuse the project environment. For a fresh Windows checkout, create it with `py -m venv .venv` and install the dependencies for the component you need. See [server setup](server4/README.md) for backend requirements.

```powershell
$python = ".\.venv\Scripts\python.exe"
& $python -m pip install -r client/requirements.txt
```

For native DM tests, follow the [Windows prerequisites](docs/signal-dms.md). With MSVC and rustup installed, these commands compile the local Python extension. The generated `.pyd` stays outside Git.

```powershell
rustup toolchain install 1.98.1 --profile minimal
& $python -m client.build_signal
& $python -m unittest client.test_secure_dm client.test_auth.AuthTests.test_dm_safety -v
```

Select only affected tests with `& $python -m unittest <module.or.case> -v`. Expand coverage for shared changes. Useful targets include `client.test_auth.AuthTests.test_sidebar`, `client.test_voice`, `client.test_updates`, `tests.test_server4.DispatchAndRoomTests.test_registered_contracts`, `tools.test_panel_git` and `tools.test_managers`. Use isolated Linux/PostgreSQL fixtures for integration and panel database tests.

**Commands with external effects** — `python -m client` defaults to the real WSS endpoint. `python server_panel.py` uses SSH. `python run_server.py --test` uses Ubuntu with a temporary database and loopback clients. Bare `python run_server.py` replaces remote code and starts the service. Keep these separate from local unit tests.

## Finish a task

Review the diff and new files. Update relevant docs, TODO and the short handoff when behavior or status changes. Report what changed, tests run, unverified paths, required migrations and owner actions. Distinguish local edits, pushed commits, deployed code and published builds. The panel deploys a tested local snapshot and builds releases from pushed `dev-build`.
