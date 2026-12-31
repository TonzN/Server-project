# Server 4

[System architecture](../docs/architecture.md) · [Desktop client](../client/README.md) · [Maintainer workflow in Norwegian](../ARBEIDSFLYT.md)

Run commands from the repository root. The current desktop client requires
the [versioned login flow](docs/authentication.md) and [social API](docs/phase4.md).

What is deployed right now is in the [handoff](../AGENTSNOTES.md).

Before a fresh installation, follow the [read position key setup](docs/session-and-unread.md#setup).
The launcher does not create the key or migrate the live database.

## Windows control panel

Open **Server 4 Control Panel** on the desktop or run `python server_panel.py`
with the client dependencies. The panel uses the existing verified SSH connection.
Start runs the installed code. Stop disconnects clients after confirmation.
Closing the window leaves the service running. The panel checks systemd and
listener ownership separately. It reads project database catalogs, session counts
and filtered event codes. The Users tab separately requests limited account fields. The Ubuntu account needs noninteractive access
to systemctl for server4.service and psql as postgres.

Build locally with `python -m tools.build_panel` using the Windows build environment.
From an installed panel, **Panel → Build newest** tests, builds and start-checks the saved
project files, then switches after approval. The previous EXE stays beside the new one
as `.previous.exe`. See [panel_build.py](../tools/panel_build.py).
The operator EXE stays off the public client release. It checks the host key and
requires noninteractive SSH public-key access as the configured Ubuntu operator
before showing data and on each action. No key is packaged. An SSH failure hides
the dashboard and exits after acknowledgement.

The overview lists connected usernames and session age from the service's
private `.logs/online.sock` (0600). Connection and Login tabs share random
per-connection references. Messages and Warnings filter the same recent 800
events. The VPS tab computes rates between polls on the Ubuntu default interface.
CPU, memory, disk and network are VPS-wide. History lives in the running panel.
The backend requires migrations 001–009 and [the grants](../tools/social_grants.sql). Use the [Migrations tab](#migrations) for an existing database. Deploy the backend before publishing a client that depends on it.

## Git

The Git tab shares the selected project root with Deployment. Review each diff and select whole files before **Commit selected**. Unselected staged files stay staged. Partial staging, conflicts, linked files, files over 8 MiB and common private filenames require separate review outside the panel. Renames appear as a deletion and an addition. Review content for secrets before committing.

**Push to dev-build** fetches the project branch, shows outgoing commit subjects and checks the range again before pushing. It never force-pushes, merges or deploys code. Both origin URLs must match the project's HTTPS URL. Run `python -m unittest tools.test_panel_git -v` for local Git tests.

## Migrations

Select a trusted checkout and choose **Check database**. Review pending files and effective table and column grants for server4_app. **Review and apply** creates a verified encrypted backup, runs the pending migrations and grants in one transaction and verifies the ledger and permissions. **Reapply grants** uses the same backup gate. A grant refresh adds the listed permissions and does not revoke extra privileges.

Deployment uses the tested archive. Release review uses SQL from the pushed build commit. Both pause for database approval when necessary. Inspect SQL with **Show Details**. The helper runs privileged SQL through SSH on server4_dev. Only approve trusted code. It expects an existing contiguous migration ledger, numbered SQL with BEGIN and COMMIT, one matching version insert, supported table/index DDL and the project's GRANT format. Changed installed SQL, gaps and unsupported formats block the workflow. Existing installations have no historical ledger of SQL hashes, so matching IDs alone cannot detect manual schema edits.

Changes commit before the separate installation or publication confirmation. Backups are consistent snapshots while the application may continue accepting writes. Use a maintenance window for incompatible changes. A lost connection requires a fresh database check before retrying.

## Backups and releases

**Backups** creates PostgreSQL custom archives on Ubuntu, encrypts new files with AES-256-GCM and verifies each file before listing it. Verification authenticates encrypted archives and reads the full dump with pg_restore without applying it. Legacy dumps remain in their original format. Preview cleanup uses a configurable age in days, protects the newest three managed archives and requires explicit confirmation. There is no scheduled deletion or restore action.

Store off-host copies of the archives from `~/.local/state/server4/backups`. Secure the separate `~/.config/server4/backup.key` created at first backup and preserve `positions.key` independently. The database dump does not contain these keys or PostgreSQL cluster roles. Rehearse recovery against a disposable database.

[Windows releases](../client/README.md#build-and-publish-on-windows) compare migration IDs and SQL files before publication. Checks cannot detect unrecorded manual schema changes. A separate database approval is required before applying SQL. Publishing never installs server code.

## Deployment and users

Choose the trusted local repository root under **Deployment**. **Run tests** snapshots the server, migrations, selected client modules, tests and tools, including uncommitted files. Test data runs in a disposable PostgreSQL cluster. Uploaded Python runs as the Ubuntu operator, so only select trusted code. The displayed bundle identifier is a shortened SHA-256 digest.

**Deploy tested build** re-tests the same in-memory archive. Later local changes require another test. The installer compares migration IDs with server4_dev before stopping the service. The panel offers a database update before the installation confirmation. The installer retains the previous directory, preserves server-managed state, restarts the service and checks that its PID owns the listener twice. A failed start attempts to restore the previous code and running state. A code rollback never reverts SQL. Verify WSS independently.

**Review & deploy app** publishes `ios/` on its own through [panel_ios.py](../tools/panel_ios.py). It lists the changed files, backs up the live folder to `/root`, swaps it and compares every public file. A mismatch restores the backup. The address is `mobile_origin` from the installed configuration.

**Users** requires a running Server 4. The private owner-only operator socket lists username, ID, global role, ban status and session reference. A ban disconnects the current session and persists until lifted. End session leaves future sign-ins enabled. Changes are audited with encrypted target and operation fields. Losing the read-position master key also breaks ban lookups and audit recovery, so preserve it securely. Basic and admin are account labels. Neither grants SSH privileges or changes space membership.

The same tab opens and closes phone sign-in and phone registration. Both are off by default and stored in `~/.config/server4/mobile-policy.json`. Closing sign-in does not end existing phone sessions. See [phone sign-in](../docs/mobile-login.md).

The [service unit](../tools/server4.service) is installed at
`/etc/systemd/system/server4.service` on one.com. It runs as administrator,
starts at boot and retries failed starts up to the configured limit. An intentional
stop leaves it stopped until manual start or reboot. Stop it before deploying.

## Start the one.com Ubuntu copy from Windows

Requires Python, OpenSSH, the existing SSH key at ~/.ssh/id_ed25519 and a
verified host entry in known_hosts. The launcher enforces host verification.

| Command | Effect |
| --- | --- |
| `python run_server.py --check` | Check SSH and installed imports |
| `python run_server.py --test` | Run local code and tests in a temporary Ubuntu directory |
| `python run_server.py --logs` | Follow server events in a separate Windows console |
| `python run_server.py --follow-logs` | Follow server events in this console |
| `python run_server.py` | Test, install and start the systemd service |

The launcher uploads server code, tests, selected desktop transport modules,
configuration, schema, migrations and launch helpers over SSH. Uncommitted changes are included.
It uses ~/venv/bin/python and the installed PostgreSQL binaries. No Git pull
or package installation occurs. The stable ~/Server-project checkout stays intact.

Stop the old process first in the control panel. Failed tests, an
occupied listener or an active launcher lock prevent installation. On success
the launcher replaces ~/Server-project-dev/server4, retaining the previous
directory as server4.previous until the next install. Only remote users.json
is carried over. Other remote edits are replaced.
Hosts without the systemd unit need the fallback SSH terminal kept open. If startup fails after installation, the new
files remain installed and the previous version remains in server4.previous.

The development listener uses ws://127.0.0.1:8765 on Ubuntu. External TLS and
routing are separate. Server 4 uses server4_dev. The Python environment
and port can overlap with Server 3. Run one version at a time on the same port.
Use a separate database for tests that create or modify accounts or messages.

## Local setup and offline tests

Use Python 3.10 or newer. In Windows PowerShell run

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe tests/server4_report.py
```

On Ubuntu use python3 to create the environment and .venv/bin/python for
the remaining commands. Default discovery skips the integration tests.

## Chat load test

The [benchmark report](../benchmarks/README.md) compares four panel runs with
1,000–5,000 sessions. The [CLI baseline](../benchmarks/chat-benchmark.md)
covers smaller stages and the configured admission limit.

### Control panel

1. Rebuild the Windows panel under **Panel → Build newest**. Set the trusted local
   project under **Deployment**. Saved changes are included even before a commit.
2. Open **Load Testing**. Choose 2–5,000 users, 5–1,800 seconds and 1–20 total
   messages per second (at most one per user per second). Start small. The
   simulator rotates senders. Each message goes to every other user.
3. Set **Login batch** (1–8, default 2). A batch of four or eight exercises the
   two login slots. **Traffic only** replaces Argon2 checks with a random credential
   pair limited to the disposable test database and loopback server. It still
   uses the real socket handshake, token rotation, authorization, sync and history.
   Leave it unchecked to measure real password verification. Compare like modes.
4. Select **Run test** and confirm.
   The timer starts once all users are ready. CPU and memory cover the entire
   host including ramp-up. Latency plots show one-second chat windows.
   The queue table samples the test process about four times per second.
   **Waiting** counts requests and **Oldest** measures the longest current wait.
   Peaks include waits between samples. Average and maximum wait cover admitted
   requests that queued. **Avg work** measures time in the handler, excluding the
   queue. Each sign-in uses two requests. Older runs show dashes for absent data.
5. **Stop test** requests cleanup over SSH. Wait for it to finish before closing.
   Service actions are paused during the run. The resource guard stops a run
   below 768 MiB available RAM or 1 GiB free temp space. Above 90% CPU, the
   generator pauses 75 ms between batches. At least ten additional successful logins
   and the final login reset the CPU guard. Ten consecutive samples above 95%
   CPU without login progress still stop a stalled ramp or a busy chat.
   These safeguards cannot guarantee live performance.
6. Select a run under **History** and choose **Export report** for Markdown.
   Local JSON files live in `%LOCALAPPDATA%/SuperApp/Benchmarks`. They contain
   aggregate samples and a package digest. Only **Passed** confirms all expected
   recipient sets, the final heartbeat and the stored count. A stopped or failed
   run is partial. More than two seconds of scheduling lag aborts the test.
   Sends follow one clock across windows, so each second can start while the
   preceding window is being verified. Up to three windows may overlap.
   Heartbeats are staggered over five seconds. Each group starts independently
   of prior replies. Overload errors identify late sends or a late window
   (heartbeats, acknowledgements or delivery verification). Reports separate
   window completion, which includes pacing, from per-message latency.

Repeat with the same message rate and duration when comparing user counts.
The timed mode sets only the temporary listener's limit to the requested count.
The maximum input is a test ceiling, not verified capacity.
For larger runs the fixture raises its own soft open-file limit to at least
the target plus 256, inherited by the generator. The host hard limit and
live service are unchanged. Long runs renew session tokens during heartbeats.
The overall timeout includes a ramp allowance of 0.65 seconds per user
(minimum 10 minutes). At 5,000 users, 10 messages/s requires 49,990 recipient
deliveries/s. Increase load gradually on a shared host.

### CLI baseline

Run from the repository root with the operator's SSH access. Pick a quiet
period. The low-priority test shares CPU, RAM and disk with the live service.

```powershell
python -m tests.load_chat --ssh
python -m tests.load_chat --ssh --explore
```

The first command uses the local checkout's connection limit (currently 100)
and tests 25, 50 and 100 sessions. The optional second command sets the limit
to 240 in the disposable process only and tests 150 and 240. Both check that
the next socket is rejected. Neither command deploys or edits configuration.

The test starts the integration fixture on a random Ubuntu loopback port
with a temporary PostgreSQL cluster, four pool connections and synthetic
accounts. A separate client process uses distinct loopback addresses and
logs in two users at a time. Ready time includes the WebSocket handshake,
password checks, token rotation, join, sync and global history. Each stage
spreads one message per user over 15 seconds. At the final level, clients
also send 200 messages over 10 seconds, then one user sends ten in sequence,
waiting for each acknowledgement. Application pings check session health.

Each JSON line reports a stage. Latencies are milliseconds from send to
acknowledgement or receipt by another client. The test checks every expected
recipient, detects duplicate deliveries and checks the total stored row count.
Only use results from a run ending in OK. The client shares the host, the
database has fsync disabled and the fixture skips Nginx, TLS and release
approval. This short test measures global chat, not sustained production
capacity, simultaneous login storms or voice.

## Full suite

Run `python run_server.py --test` from Windows, even while the server is running.
On Ubuntu with PostgreSQL binaries under /usr/lib/postgresql, run as a non-root user:

```bash
SERVER4_INTEGRATION=1 python tests/server4_report.py
```

Tests start a disposable PostgreSQL cluster with a private Unix socket and
TCP disabled. Synthetic users and messages use [the base tables](migrations/base/000_users_messages.sql) and all migrations. WebSocket
clients connect over loopback on a random port. Tests redirect legacy file
writes and remove the cluster afterwards. They do not validate the deployed
schema or use the installed application's database. GitHub Actions runs the
suite on pushes and pull requests targeting dev-build without SSH or deployment.
Registration and login are required checks. A failure blocks installation.

## Direct startup

Use a dedicated PostgreSQL database. For an empty database, apply the
[base schema](migrations/base/000_users_messages.sql) followed by
[numbered migrations](migrations/) in order as the schema owner. Check
`server4_migrations` before applying any migration to an existing database.
The application role needs access to the base tables and the
[social tables](../tools/social_grants.sql). The grants file assumes the
development role name. Adapt it for your own installation.
Set SERVER4_DB_HOST, SERVER4_DB_PORT, SERVER4_DB_NAME, SERVER4_DB_USER and
SERVER4_DB_PASSWORD plus SERVER4_JWT_SECRET in the process environment.
For Ubuntu, see [Infisical EU and runtime settings](docs/drift.md).
No .env file is read. Never commit credentials.

```powershell
.\.venv\Scripts\python.exe server4/server_manager.py
```

Startup opens the configured database pool before listening. It does not
validate tables or run migrations. The legacy users.json file is ignored.

## Reference

- [Development standards](docs/standards.md) and [access rules](docs/websocket-access.md)
- [System guide](../docs/architecture.md) and [social operations](docs/phase4.md)
- [Data contracts](docs/data-contracts.md) and [request flow](docs/data-flow.md)
- [Authentication](docs/authentication.md) and [room state](docs/room-refactor.md)
- [Open work](../TODO.md) and [handoff](../AGENTSNOTES.md)
