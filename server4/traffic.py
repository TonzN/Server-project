"""Process-local, bounded admission control and pushes for the single WebSocket server."""
from collections.abc import Iterable
import hmac
from ipaddress import ip_address, ip_network
import logging
import secrets
import time

from websockets.asyncio.server import broadcast

logger = logging.getLogger(__name__)
GUESSES = 60  # Wrong passwords per account and day, counted across all unfamiliar networks.
BACKLOG = 2**23  # Twice the largest message the desktop accepts.


def push(sockets: Iterable, message: bytes) -> None:
    """Queue a message for every client without waiting for slow ones.

    Broadcasting has no backpressure, so a client that stopped reading is
    disconnected before its unsent data can grow without limit. Callers push
    after saving, so a failed notification must never look like a failed save.
    """
    for socket in sockets:
        try:
            if socket.transport.get_write_buffer_size() > BACKLOG:
                socket.transport.abort()
            else:
                broadcast([socket], message)
        except Exception as error:
            logger.warning("event=push_failed error=%s", type(error).__name__)


class Traffic:
    def __init__(self) -> None:
        """Keep opaque identifiers only, with a fresh secret per process."""
        self.secret = secrets.token_bytes(32)
        self.active = {}
        self.buckets = {}
        self.known = {}
        self.misses = {}
        self.sweep = 0.0

    def key(self, value: str) -> bytes:
        """Pseudonymize a network address or account for short-lived counters."""
        return hmac.digest(self.secret, value.encode(), "sha256")

    def source(self, ws: object) -> bytes:
        """Trust only the overwritten header from the local reverse proxy.

        One IPv6 subscriber controls a whole /64, so those addresses share every limit.
        """
        peer = ip_address(ws.remote_address[0])
        if peer.is_loopback:
            headers = ws.request.headers.get_all("X-Real-IP")
            if len(headers) == 1:
                try:
                    peer = ip_address(headers[0])
                except ValueError:
                    pass
        peer = getattr(peer, "ipv4_mapped", None) or peer
        if peer.version == 6:
            peer = ip_network((peer, 64), strict=False)
        return self.key(str(peer))

    def allow(self, kind: str, key: bytes, burst: int, rate: float) -> bool:
        """Spend one token, refilling by elapsed monotonic seconds. Keep slow buckets until full."""
        now = time.monotonic()
        if now >= self.sweep:
            self.buckets = {k: v for k, v in self.buckets.items() if now - v[1] < v[2]}
            self.sweep = now + 30
        index = kind, key
        if index not in self.buckets and len(self.buckets) >= 50000:
            return False
        left, last = self.buckets.get(index, (burst, now))[:2]
        left = min(burst, left + (now - last) * rate)
        self.buckets[index] = (max(0, left - 1) if left >= 1 else left, now, max(300, burst / rate))
        return left >= 1

    def allow_login(self, name: bytes, ip: bytes) -> bool:
        """Limit guesses per account. Strangers cannot use up the allowance of a network that has signed in."""
        pair = name + ip
        if pair in self.known:
            return self.allow("auth_known", pair, 6, 0.1)
        return self.allow("auth_name", name, 6, 0.1) and self.guesses_left(name) >= 1

    def guesses_left(self, name: bytes) -> float:
        """Refill the daily allowance evenly. Short passwords would not survive a limit per minute alone."""
        left, last = self.misses.get(name, (GUESSES, 0.0))
        return min(GUESSES, left + (time.monotonic() - last) * GUESSES / 86400)

    def missed(self, name: bytes, ip: bytes) -> None:
        """Count a wrong password, except from a network that has signed in to this account."""
        if name + ip in self.known:
            return
        left = self.guesses_left(name)
        self.misses.pop(name, None)
        self.misses[name] = max(0, left - 1), time.monotonic()
        if len(self.misses) > 20000:
            del self.misses[next(iter(self.misses))]

    def remember(self, name: bytes, ip: bytes) -> None:
        """Note a correct password from this network. The oldest entries go first, and a restart clears all."""
        self.known.pop(name + ip, None)
        self.known[name + ip] = True
        if len(self.known) > 10000:
            del self.known[next(iter(self.known))]

    def enter(self, ip: bytes) -> bool:
        """Limit connection churn independently from simultaneous sessions."""
        if not self.allow("open", ip, 30, 1) or self.active.get(ip, 0) >= 40:
            return False
        self.active[ip] = self.active.get(ip, 0) + 1
        return True

    def leave(self, ip: bytes) -> None:
        """Release a slot even after a failed handshake."""
        self.active[ip] -= 1
        if not self.active[ip]:
            del self.active[ip]
