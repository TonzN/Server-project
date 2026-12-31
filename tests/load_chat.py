"""Opt-in chat benchmark. Run python -m tests.load_chat --ssh from the repo root."""
import argparse
import asyncio
from contextlib import asynccontextmanager
import json
import math
from pathlib import Path
import shlex
import subprocess
import sys
from time import monotonic
from typing import AsyncIterator


def prepare_sockets(target: int) -> None:
    """Reserve descriptor headroom in this Linux fixture and its future child only."""
    import resource
    soft, hard = resource.getrlimit(resource.RLIMIT_NOFILE)
    needed = target + 256
    if soft == resource.RLIM_INFINITY or soft >= needed:
        return
    try:
        if hard != resource.RLIM_INFINITY and hard < needed:
            raise ValueError("Insufficient descriptor limit")
        resource.setrlimit(resource.RLIMIT_NOFILE, (needed, hard))
    except (OSError, ValueError):
        print(json.dumps(dict(phase="failure", stage="open file limit")), file=sys.__stdout__, flush=True)
        raise


class QueueProbe:
    """Measure the real FIFO in the disposable server, without collecting requests."""

    def __init__(self, queue: object) -> None:
        self.queue = queue
        self.pending = {}
        self.peak = self.queued = self.completed = self.rejected = 0
        self.wait = self.longest = self.work = 0.0

    @asynccontextmanager
    async def slot(self) -> AsyncIterator[bool]:
        """Time admission separately from work inside a slot."""
        from work_queue import QueueBusy
        ticket = object()
        start = monotonic()
        if self.queue.active >= self.queue.slots and len(self.queue.waiters) < self.queue.capacity:
            self.pending[ticket] = start
            self.peak = max(self.peak, len(self.pending))
        try:
            async with self.queue.slot() as waited:
                self.pending.pop(ticket, None)
                entered = monotonic()
                if waited:
                    self.queued += 1
                    self.wait += entered - start
                    self.longest = max(self.longest, entered - start)
                try:
                    yield waited
                finally:
                    self.work += monotonic() - entered
                    self.completed += 1
        except QueueBusy:
            self.rejected += 1
            raise
        finally:
            self.pending.pop(ticket, None)

    def snapshot(self) -> dict:
        """Include short waits that started and finished between samples."""
        oldest = monotonic() - min(self.pending.values()) if self.pending else 0
        return dict(active=self.queue.active, slots=self.queue.slots, waiting=len(self.pending),
                    peak=self.peak, oldest_ms=round(oldest * 1000, 2),
                    wait_ms=round(self.wait * 1000 / max(1, self.queued), 2),
                    max_ms=round(self.longest * 1000, 2), queued=self.queued,
                    work_ms=round(self.work * 1000 / max(1, self.completed), 2),
                    completed=self.completed, rejected=self.rejected)


def emit_queues(probes: dict) -> None:
    """Send only aggregates through the existing test stream."""
    if probes:
        data = {name: probe.snapshot() for name, probe in probes.items()}
        print(json.dumps(dict(phase="queues", queues=data)), file=sys.__stdout__, flush=True)


def p95(times: list[float]) -> float:
    """Nearest-rank latency in milliseconds."""
    return round(sorted(times)[math.ceil(len(times) * .95) - 1] * 1000, 2)


def check(ok: bool, stage: str) -> None:
    """Never include packets, credentials or assertions with local values in logs."""
    if not ok:
        raise RuntimeError(stage)


class User:
    def __init__(self, index: int) -> None:
        """Create one synthetic account and its reply queue."""
        self.index = index
        self.name = f"bench{index}"
        self.replies = asyncio.Queue()
        self.request_lock = asyncio.Lock()
        self.received = {}

    async def receive(self) -> None:
        """Measure deliveries independently of request acknowledgements."""
        async for raw in self.ws:
            payload, tag = json.loads(raw)["data"]
            if tag == "chat":
                key = (payload["user"], payload["message"])
                check(key not in self.received, "duplicate push")
                self.received[key] = monotonic()
            elif tag != "social_event":
                await self.replies.put((payload, tag))

    async def call(self, action: str, data: object) -> object:
        """Keep one request in flight per socket across overlapping windows."""
        async with self.request_lock:
            reply = await self.exchange(action, data)
            if action == "renew_token":
                check(reply["token"] != self.token, "rotation")
                self.token = reply["token"]
                self.renew_at = monotonic() + reply["expires_in"] - 60
            return reply

    async def exchange(self, action: str, data: object) -> object:
        """Send a tagged request and wait for the matching response."""
        await self.ws.send(json.dumps(dict(v=1, action=action, token=self.token,
                                           data=data, tag=action)))
        reply, tag = await asyncio.wait_for(self.replies.get(), 10)
        check(tag == action, "reply tag")
        if action == "social":
            check(isinstance(reply, dict) and reply.get("ok"), data["op"])
            return reply["result"]
        return reply

    async def login(self, port: int, version: str, password: str) -> float:
        """Open a distinct Linux loopback connection and load the initial chat."""
        import websockets
        start = monotonic()
        self.ws = await websockets.connect(f"ws://127.0.0.1:{port}", close_timeout=2,
                                           local_addr=(f"127.1.{self.index // 250}.{self.index % 250 + 1}", 0))
        self.token, tag = json.loads(await asyncio.wait_for(self.ws.recv(), 5))["data"]
        check(tag == "join_protocol", "handshake")
        self.reader = asyncio.create_task(self.receive())
        creds = dict(username=self.name, password=password, client_version=version)
        check(await self.call("veus", creds) == "1", "verify")
        session = await self.call("set_user", creds)
        check(session["token"] != self.token, "rotation")
        self.token = session["token"]
        self.renew_at = monotonic() + session["expires_in"] - 60
        joined = await self.call("join_group_chat", ["global"])
        check(joined == "join_group_chat->success", "join")
        await self.call("social", dict(op="sync"))
        await self.call("social", dict(op="global_history"))
        return monotonic() - start

    async def ping(self) -> None:
        """Keep early arrivals authenticated across long ramps and timed runs."""
        if monotonic() >= self.renew_at:
            await self.call("renew_token", [])
        check(await self.call("ping", "ping") == "pong", "heartbeat")


async def chat(users: list[User], phase: str, count: int, interval: float,
               offset: int = 0, scheduled: float | None = None) -> dict:
    """Check every sender receipt and every other participant's push."""
    starts, acks, deliveries = {}, [], []
    begin = monotonic() if scheduled is None else scheduled
    lag = []

    async def send(i: int) -> None:
        """Record send and persistence acknowledgement times."""
        user = users[(i + offset) % len(users)] if interval else users[0]
        body = f"Benchmark {phase} {i} — test message from a simulated user."
        key = ("[global]" + user.name, body)
        async with user.request_lock:
            starts[key] = monotonic()
            if scheduled is not None:
                lag.append(max(0, starts[key] - (begin + interval * i)))
                check(lag[-1] < 2, "send schedule overload")
            reply = await user.exchange("social", dict(op="global_send", body=body))
        check(bool(reply["id"]), "missing id")
        acks.append(monotonic() - starts[key])

    pending = []
    try:
        for i in range(count):
            if interval:
                await asyncio.sleep(max(0, begin + interval * i - monotonic()))
                pending.append(asyncio.create_task(send(i)))
            else:
                await send(i)
        await asyncio.gather(*pending)
        elapsed = monotonic() - begin
    finally:
        for task in pending:
            task.cancel()
        await asyncio.gather(*pending, return_exceptions=True)
    if scheduled is None:
        await asyncio.gather(*(user.ping() for user in users))
    deadline = monotonic() + 3
    for user in users:
        sender = "[global]" + user.name
        for key, sent in starts.items():
            if key[0] == sender:
                continue
            while key not in user.received:
                check(monotonic() < deadline, "delivery timeout")
                await asyncio.sleep(.005)
            deliveries.append(user.received.pop(key) - sent)
        if scheduled is None:
            check(not user.received, "delivery mismatch")
    result = dict(phase=phase, users=len(users), sent=count, delivered=len(deliveries),
                  ack_p95_ms=p95(acks), delivery_p95_ms=p95(deliveries),
                  slowest_ms=round(max(deliveries)*1000, 2), seconds=round(elapsed, 3))
    if scheduled is None:
        print(json.dumps(result))
    else:
        result["send_lag_ms"] = round(max(lag) * 1000, 2)
        result["verified_ms"] = round((monotonic() - begin) * 1000, 2)
    return result


def resources() -> tuple[int, int, int, int]:
    """Read host CPU counters and available memory on Linux."""
    ticks = list(map(int, Path("/proc/stat").read_text().splitlines()[0].split()[1:9]))
    mem = {line.split()[0]: int(line.split()[1]) for line in Path("/proc/meminfo").read_text().splitlines()}
    return sum(ticks), ticks[3] + ticks[4], mem["MemTotal:"], mem["MemAvailable:"]


async def heartbeats(users: list[User], second: int, start: float) -> float:
    """Schedule each group on its own deadline, independent of previous replies."""
    async def tick(index: int) -> None:
        """Keep one ping per client every five seconds."""
        await asyncio.sleep(max(0, start + second + index / 10 - monotonic()))
        batch = users[(second % 5) * 10 + index::50]
        await asyncio.gather(*(user.ping() for user in batch))

    await asyncio.gather(*(tick(i) for i in range(10)))
    return (monotonic() - start - second) * 1000


async def timed_chat(users: list[User], duration: int, rate: int, ready: list) -> None:
    """Schedule from a fixed clock while earlier deliveries are still being verified."""
    await asyncio.gather(*(u.ping() for u in users))
    start = monotonic()
    total, idle, _, _ = resources()

    pending = {}
    try:
        for second in range(duration):
            # Bound memory even if the server stops responding.
            for n in range(second, min(second + 3, duration)):
                if n not in pending:
                    pending[n] = asyncio.gather(chat(users, str(n), rate, 1 / rate, n * rate, start + n),
                                                heartbeats(users, n, start))
            row, ping_ms = await pending[second]
            del pending[second]
            row["heartbeat_ms"] = round(ping_ms, 2)
            delay = start + second + 1 - monotonic()
            if delay <= -2:
                if ping_ms >= row["verified_ms"]:
                    raise RuntimeError("heartbeat window overload")
                if row["seconds"] >= 3:
                    raise RuntimeError("acknowledgement window overload")
                raise RuntimeError("delivery verification overload")
            await asyncio.sleep(max(0, delay))
            now, free, size, available = resources()
            row.update(phase="chat", elapsed=second + 1, ready=p95(ready),
                       cpu=round(100 * (1 - (free - idle) / max(1, now - total)), 1),
                       ram=round(100 * (1 - available / size), 1))
            total, idle = now, free
            print(json.dumps(row))
    finally:
        for window in pending.values():
            window.cancel()
        await asyncio.gather(*pending.values(), return_exceptions=True)
    await asyncio.gather(*(u.ping() for u in users))
    check(not any(u.received for u in users), "delivery mismatch")


async def simulate(settings: dict) -> None:
    """Ramp with bounded batches and verify the configured admission limit."""
    import websockets
    users = []
    duration = settings.get("duration")
    parallel = settings.get("parallel", 2)
    try:
        for target in settings["levels"]:
            times = []
            begin = monotonic()
            ramp = begin
            while len(users) < target:
                if duration:
                    total, idle, _, _ = resources()
                batch = [User(i) for i in range(len(users), min(target, len(users)+parallel))]
                users.extend(batch)
                times.extend(await asyncio.gather(*(u.login(settings["port"], settings["version"],
                                                             settings["password"]) for u in batch)))
                if duration:
                    print(json.dumps(dict(phase="login", users=len(users), ready=p95(times),
                                          ramp_seconds=round(monotonic() - ramp, 3))))
                if duration and len(users) < target:
                    now, free, _, _ = resources()
                    if now > total and (free - idle) / (now - total) < .10:
                        # Leave headroom between Argon2 batches, outside measured login latency.
                        await asyncio.sleep(.075)
                if monotonic() - begin > 5:
                    await asyncio.gather(*(u.ping() for u in users))
                    begin = monotonic()
            if duration:
                await timed_chat(users, duration, settings["rate"], times)
                return
            print(json.dumps(dict(users=target, new_logins=len(times), ready_p95_ms=p95(times))))
            if target == settings["capacity"]:
                async with websockets.connect(f"ws://127.0.0.1:{settings['port']}") as extra:
                    await asyncio.wait_for(extra.wait_closed(), 3)
                    check(extra.close_code == 1008 and extra.close_reason == "rate_limited", "capacity")
                    print(json.dumps(dict(rejected=target+1)))
            await chat(users, f"normal-{target}", target, 15 / target)
        await chat(users, "busy", 200, .05)
        await chat(users, "single-sender", 10, 0)
    except Exception as exc:
        if duration:
            stage = "login" if len(users) < settings["capacity"] else "session"
            if isinstance(exc, asyncio.TimeoutError):
                stage = "timeout"
            elif isinstance(exc, RuntimeError) and str(exc) in (
                    "delivery mismatch", "duplicate push", "delivery timeout",
                    "send schedule overload", "heartbeat window overload", "acknowledgement window overload",
                    "delivery verification overload", "heartbeat", "global_send", "verify", "rotation", "join"):
                stage = str(exc)
            print(json.dumps(dict(phase="failure", stage=stage)))
        raise
    finally:
        await asyncio.gather(*(u.ws.close() for u in users if hasattr(u, "ws")))
        await asyncio.gather(*(u.reader for u in users if hasattr(u, "reader")))


async def monitor(proc: asyncio.subprocess.Process, progress: asyncio.Event, probes: dict | None = None) -> None:
    """Watch SSH EOF, memory, CPU and temporary storage independently of clients."""
    import select
    import shutil
    total, idle, _, _ = resources()
    busy = 0
    while proc.returncode is None:
        emit_queues(probes or {})
        reason = ""
        if select.select([sys.stdin], [], [], 0)[0]:
            reason = "Stopped"
        now, free, size, available = resources()
        if now > total:
            sample = dict(phase="host", cpu=round(100 * (1 - (free-idle)/(now-total)), 1),
                          ram=round(100 * (1 - available/size), 1))
            sys.__stdout__.write(json.dumps(sample) + "\n")
        # Only completed login batches signal progress. Chat traffic never resets the guard.
        if progress.is_set():
            busy = 0
            progress.clear()
        elif now > total:
            busy = busy + 1 if (free - idle) / (now - total) < .05 else 0
        total, idle = now, free
        if not reason and (available < 768 * 1024 or shutil.disk_usage("/tmp").free < 1024 ** 3 or busy >= 10):
            stage = "low memory" if available < 768 * 1024 else "high CPU" if busy >= 10 else "low disk"
            print(json.dumps(dict(phase="failure", stage=stage)), file=sys.__stdout__, flush=True)
            reason = "Resource guard"
        if reason:
            print(json.dumps(dict(phase=reason)), file=sys.__stdout__, flush=True)
            raise RuntimeError(reason)
        if probes:
            for _ in range(3):
                await asyncio.sleep(.25)
                emit_queues(probes)
            await asyncio.sleep(.25)
        else:
            await asyncio.sleep(1)


def isolated(explore: bool = False, target: int = 0, duration: int = 0, rate: int = 0,
             parallel: int = 2, traffic_only: bool = False) -> None:
    """Use only the temporary PostgreSQL cluster and ephemeral listener from integration tests."""
    import logging
    import secrets
    import unittest
    from unittest.mock import patch
    from tests.test_integration import IntegrationTests, server

    logging.disable(logging.CRITICAL)

    class Benchmark(IntegrationTests):
        async def measure(self) -> None:
            """Run clients in another interpreter on the same host."""
            asyncio.get_running_loop().set_debug(False)
            probes = {}
            if duration:
                check(2 <= target <= 5000 and 5 <= duration <= 1800 and
                      1 <= rate <= min(20, target) and 1 <= parallel <= min(8, target), "settings")
                prepare_sockets(target)
                server.client_capacity = target
                for name in ("login", "message", "dispatch"):
                    attr = name.upper() + "_QUEUE"
                    probes[name] = QueueProbe(getattr(server, attr))
                    setattr(server, attr, probes[name])
            elif explore:
                # This process only serves the integration fixture on a random loopback port.
                server.client_capacity = 240
            capacity = server.client_capacity
            check(2 <= capacity <= (5000 if duration else 240), "unsupported capacity")
            levels = [150, 240] if explore else sorted({min(n, capacity) for n in (25, 50, capacity)})
            if duration:
                levels = [target]
            password = secrets.token_urlsafe()
            if traffic_only:
                check(bool(duration) and self.url.startswith("ws://127.0.0.1:"), "fixture only")
                hashed = secrets.token_urlsafe()

                def fixture_password(stored: str, supplied: str) -> bool:
                    """Only the random credential pair in this temporary cluster can match."""
                    return stored == hashed and supplied == password

                verifier = patch.object(server.utils, "verify_password", fixture_password)
                verifier.start()
                self.addCleanup(verifier.stop)
            else:
                hashed = server.utils.hash_password(password)
            await self.pool.executemany("""
                INSERT INTO users(username,password,permission_level,security_mode)
                VALUES ($1,$2,'basic','normal')""", [(f"bench{i}", hashed) for i in range(capacity)])
            settings = dict(capacity=capacity, levels=levels, password=password, duration=duration, rate=rate,
                            parallel=parallel,
                            port=self.listener.sockets[0].getsockname()[1],
                            version=server.config["minimum_client_version"])
            proc = await asyncio.create_subprocess_exec(
                sys.executable, "-Bu", "-c",
                "from tests.load_chat import simulate, asyncio, json, sys; asyncio.run(simulate(json.load(sys.stdin)))",
                stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.PIPE)
            progress = asyncio.Event()

            async def relay() -> None:
                """Serialize complete lines with the host monitor."""
                checkpoint = 0
                async for line in proc.stdout:
                    if duration:
                        row = json.loads(line)
                        if row.get("phase") == "login" and (row["users"] >= checkpoint + 10 or row["users"] == target):
                            checkpoint = row["users"]
                            progress.set()
                    sys.__stdout__.write(line.decode())
                    sys.__stdout__.flush()

            proc.stdin.write(json.dumps(settings).encode())
            await proc.stdin.drain()
            proc.stdin.close()
            tasks = [proc.wait(), relay()]
            if duration:
                tasks.append(monitor(proc, progress, probes))
            try:
                ramp_budget = max(600, math.ceil(target * .65))
                await asyncio.wait_for(asyncio.gather(*tasks), duration + ramp_budget if duration else 240)
            except asyncio.TimeoutError:
                print(json.dumps(dict(phase="failure", stage="test deadline")), file=sys.__stdout__, flush=True)
                raise
            finally:
                emit_queues(probes)
                if proc.returncode is None:
                    proc.kill()
                    await proc.wait()
            check(proc.returncode == 0, "client failed")
            stored = await self.pool.fetchval("SELECT count(*) FROM messages")
            check(stored == (duration * rate if duration else sum(levels) + 210), "storage mismatch")
            print(json.dumps(dict(stored=stored)), file=sys.__stdout__, flush=True)

    result = unittest.TextTestRunner().run(unittest.TestSuite([Benchmark("measure")]))
    sys.exit(int(not result.wasSuccessful() or bool(result.skipped)))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--ssh", action="store_true", required=True,
                        help="Run low-priority isolated fixtures on the project Ubuntu host")
    parser.add_argument("--explore", action="store_true",
                        help="Set only the temporary listener's admission limit to 240")
    args = parser.parse_args()
    from run_server import ROOT, PYTHON, bundle
    from tools.panel_ssh import ssh_args

    script = """
import io, os, sys, tempfile, zipfile
with tempfile.TemporaryDirectory() as tmp:
    zipfile.ZipFile(io.BytesIO(sys.stdin.buffer.read())).extractall(tmp)
    os.chdir(tmp)
    sys.path.insert(0, tmp)
    os.environ['SERVER4_INTEGRATION'] = '1'
    from tests.load_chat import isolated
    isolated(sys.argv[1] == 'explore')
"""
    cmd = ssh_args("exec nice -n 15 " + PYTHON + " -c " + shlex.quote(script))
    cmd[-1] += " explore" if args.explore else " configured"
    sys.exit(subprocess.run(cmd, input=bundle(ROOT)).returncode)
