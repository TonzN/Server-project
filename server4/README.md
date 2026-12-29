# Server 4

[System architecture](../docs/architecture.md) · [Desktop client](../client/README.md) · [Maintainer workflow in Norwegian](../ARBEIDSFLYT.md)

Run commands from the repository root. The current desktop client requires
the [versioned login flow](docs/authentication.md) and [social API](docs/phase4.md).

Before a fresh installation, follow [migration 002 and read position key setup](docs/session-and-unread.md).
The launcher does not create the key or migrate the live database.

## Start the one.com Ubuntu copy from Windows

Requires Python, OpenSSH, the existing SSH key at ~/.ssh/id_ed25519 and a
verified host entry in known_hosts. The launcher enforces host verification.

| Command | Effect |
| --- | --- |
| `python run_server.py --check` | Check SSH and installed imports |
| `python run_server.py --test` | Run local code and tests in a temporary Ubuntu directory |
| `python run_server.py --logs` | Follow server events in a separate Windows console |
| `python run_server.py --follow-logs` | Follow server events in this console |
| `python run_server.py` | Test, install and launch in the foreground |

The launcher uploads server code, tests, selected desktop transport modules,
configuration, schema, migrations and launch helpers over SSH. Uncommitted changes are included.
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

## Full suite

Run `python run_server.py --test` from Windows, even while the server is running.
On Ubuntu with PostgreSQL binaries under /usr/lib/postgresql, run as a non-root user:

```bash
SERVER4_INTEGRATION=1 python tests/server4_report.py
```

Tests start a disposable PostgreSQL cluster with a private Unix socket and
TCP disabled. Synthetic users and messages use [the shared SQL fixture](../tools/server4_schema.sql). WebSocket
clients connect over loopback on a random port. Tests redirect legacy file
writes and remove the cluster afterwards. They do not validate the deployed
schema or use the installed application's database. GitHub Actions runs the
suite on pushes and pull requests targeting dev-build without SSH or deployment.
Registration and login are required checks. A failure blocks installation.

## Direct startup

Use a dedicated PostgreSQL database. For an empty database, apply the
[base schema](../tools/server4_schema.sql) followed by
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

- [Development standards](docs/standards.md) and [compatibility](docs/compatibility.md)
- [System guide](../docs/architecture.md) and [social operations](docs/phase4.md)
- [Data contracts](docs/data-contracts.md) and [request flow](docs/data-flow.md)
- [Authentication](docs/authentication.md) and [room state](docs/room-refactor.md)
- [Open work](../TODO.md) and [handoff](../AGENTSNOTES.md)
