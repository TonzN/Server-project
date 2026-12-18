# Server 4

Run commands from the repository root. Server 4 keeps the existing WebSocket
protocol while the code is refactored incrementally.

## Start the one.com Ubuntu copy from Windows

Requires Python, OpenSSH, the existing SSH key at ~/.ssh/id_ed25519 and a
verified host entry in known_hosts. The launcher enforces host verification.

```powershell
python run_server.py --check
python run_server.py
```

The check verifies SSH and Python imports only. The second command runs
~/venv/bin/python in ~/Server-project-dev over SSH in the foreground.
Wait for the WebSocket listening message. Keep the terminal open and use
Ctrl+C to stop. A second start on an occupied port fails. Never kill an
unknown listener to free the port.

The remote server4/ directory is a snapshot. The launcher does not copy
files, pull Git changes or restart services. Update the snapshot explicitly
after testing changes. Keep the stable ~/Server-project checkout on
unified-main untouched. run_aws_server.py is the older interactive SSH shortcut.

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
the remaining commands. Tests use unittest and mocks and require no SSH or DB.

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
