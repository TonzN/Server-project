"""Owner-only, read-only live presence. No names are written to disk."""
import asyncio
from contextlib import asynccontextmanager
import json
import os
from pathlib import Path
import time

from database_manager import get_all_online_users


async def presence(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
    """Return the current live names and session age without reading commands."""
    try:
        now = time.monotonic()
        users = [{"name": name, "seconds": max(0, int(now - ws.signed_in))}
                 for name, ws in tuple(get_all_online_users().items()) if ws.close_code is None]
        writer.write(json.dumps(users, ensure_ascii=False).encode())
        await asyncio.wait_for(writer.drain(), 2)
    except (OSError, asyncio.TimeoutError):
        pass
    finally:
        writer.close()


@asynccontextmanager
async def presence_socket(folder: Path):
    """Restrict the local socket to the service owner and remove it at shutdown."""
    folder.mkdir(mode=0o700, exist_ok=True)
    if folder.is_symlink() or folder.stat().st_uid != os.getuid():
        raise RuntimeError("Unsafe presence directory")
    folder.chmod(0o700)
    path = folder / "online.sock"
    server = await asyncio.start_unix_server(presence, path=path)
    try:
        path.chmod(0o600)
        async with server:
            yield
    finally:
        path.unlink(missing_ok=True)
