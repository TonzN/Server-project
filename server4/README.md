# Server 4

[Norsk guide for utvikling, testing og synkronisering](../ARBEIDSFLYT.md)

Run commands from the repository root. Server 4 keeps the existing WebSocket
protocol while the code is refactored incrementally.

## Start the one.com Ubuntu copy from Windows

Requires Python, OpenSSH, the existing SSH key at ~/.ssh/id_ed25519 and a
verified host entry in known_hosts. The launcher enforces host verification.

| Command | Effect |
| --- | --- |
| `python run_server.py --check` | Check SSH and installed imports |
| `python run_server.py --test` | Run local code and tests in a temporary Ubuntu directory |
| `python run_server.py` | Test, install and launch in the foreground |

The launcher uploads local Python files in server4/ and tests/, config.json
and the launch helpers over SSH. Uncommitted Python changes are included.
It uses ~/venv/bin/python and the installed PostgreSQL binaries. No Git pull
or package installation occurs. The stable ~/Server-project checkout stays intact.

Stop the old process first with Ctrl+C in its terminal. Failed tests, an
occupied listener or an active launcher lock prevent installation. On success
the launcher replaces ~/Server-project-dev/server4, retaining the previous
directory as server4.previous until the next install. Only remote users.json
and config.json's user_count are carried over. Other remote edits are replaced.
Keep the SSH terminal open. If startup fails after installation, the new
files remain installed and the previous version remains in server4.previous.

The development listener uses ws://127.0.0.1:8765 on Ubuntu. External TLS and
routing are separate. Code directories are isolated. Database, Python environment
and port can overlap with Server 3. Run one version at a time on the same port.
Use a separate database for tests that create or modify accounts or messages.

## Local setup and offline tests

Use Python 3.10 or newer. In Windows PowerShell run

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe -m unittest discover -s tests -v
```

On Ubuntu use python3 to create the environment and .venv/bin/python for
the remaining commands. Default discovery skips the integration tests.

## Full suite

Run `python run_server.py --test` from Windows, even while the server is running.
On Ubuntu with PostgreSQL binaries under /usr/lib/postgresql, run as a non-root user:

```bash
SERVER4_INTEGRATION=1 python -m unittest discover -s tests -v -b
```

Tests start a disposable PostgreSQL cluster with a private Unix socket and
TCP disabled. Synthetic users and messages use a minimal test schema. WebSocket
clients connect over loopback on a random port. Tests redirect legacy file
writes and remove the cluster afterwards. They do not validate the deployed
schema or use the installed application's database. GitHub Actions runs the
suite on pushes and pull requests targeting dev-build without SSH or deployment.
Registration and login are required checks. A failure blocks installation.

## Direct startup

For a local server, provide a PostgreSQL database with the existing schema.
Set SERVER4_DB_HOST, SERVER4_DB_PORT, SERVER4_DB_NAME, SERVER4_DB_USER and
SERVER4_DB_PASSWORD in the process environment. SSH runs with the remote
environment. No .env file is read. Legacy defaults remain in source and
must be rotated before production. Never commit credentials.

```powershell
.\.venv\Scripts\python.exe server4/server_manager.py
```

Startup opens the configured database pool before listening. It does not
validate tables or run migrations. users.json remains a legacy fixture.

## Reference

- [Development standards](docs/standards.md) and [compatibility](docs/compatibility.md)
- [Data contracts](docs/data-contracts.md) and [request flow](docs/data-flow.md)
- [Authentication](docs/authentication.md) and [room state](docs/room-refactor.md)
- [Open work](../TODO.md) and [handoff](../AGENTSNOTES.md)
