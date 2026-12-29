"""Bridge the Qt main thread and a single asyncio network loop."""
import asyncio
from websockets.exceptions import ConnectionClosed

from PyQt6.QtCore import QThread, pyqtSignal

from client.contracts import ClientError
from client.transport import session


class Worker(QThread):
    received = pyqtSignal(str, dict)

    def __init__(self, url: str, user: str, password: str, register: bool) -> None:
        """Keep credentials in memory only during sign-in."""
        super().__init__()
        self.credentials = (url, user, password, register)
        self.loop = None

    def run(self) -> None:
        """Report public failure codes instead of exception strings."""
        try:
            asyncio.run(self.connect_server())
        except ClientError as exc:
            self.received.emit("closed", {"code": str(exc)})
        except ConnectionClosed as error:
            reason = error.rcvd.reason if error.rcvd else ""
            code = reason if reason in ("signed_out", "banned", "rate_limited") else "network"
            self.received.emit("closed", {"code": code})
        except Exception:
            self.received.emit("closed", {"code": "network"})

    async def connect_server(self) -> None:
        """Own the command queue from the network thread."""
        self.commands = asyncio.Queue()
        self.loop = asyncio.get_running_loop()
        try:
            running = session(*self.credentials, self.commands, self.received.emit)
            self.credentials = ()
            await running
        finally:
            self.loop = None
            self.credentials = ()

    def submit(self, op: str = "", data: dict | None = None, **context: object) -> None:
        """Enqueue a request, or close the socket if no action is provided."""
        loop = self.loop
        if loop and not loop.is_closed():
            try:
                loop.call_soon_threadsafe(self.commands.put_nowait, (op, data or {}, context) if op else None)
            except RuntimeError:
                pass
