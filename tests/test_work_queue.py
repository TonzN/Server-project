"""Offline queue admission, routing and cancellation checks."""
import asyncio
import json
from pathlib import Path
import sys
import unittest
from unittest.mock import AsyncMock, Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "server4"))

import server_manager as server
from work_queue import QueueBusy, WorkQueue


class QueueTests(unittest.IsolatedAsyncioTestCase):
    def test_routes(self) -> None:
        """Use separate budgets and preserve both keepalive paths."""
        for action in server.AUTH:
            self.assertIs(server.action_queue(action, {}), server.LOGIN_QUEUE)
        for action in server.KEEPALIVE:
            self.assertIsNone(server.action_queue(action, {}))
        for op in ("send", "global_send", " edit ", "delete"):
            self.assertIs(server.action_queue("social", dict(op=op)), server.MESSAGE_QUEUE)
        self.assertIs(server.action_queue("message_group", []), server.MESSAGE_QUEUE)
        for op in ("sync", "global_history", "history", "mark_read", []):
            self.assertIs(server.action_queue("social", dict(op=op)), server.DISPATCH_QUEUE)

    async def test_fifo(self) -> None:
        """Reject excess work and hand slots to surviving waiters in order."""
        queue = WorkQueue(1, 3, 1)
        order = []

        async def run(number: int) -> None:
            async with queue.slot() as waited:
                self.assertTrue(waited)
                order.append(number)

        async with queue.slot():
            tasks = [asyncio.create_task(run(i)) for i in range(3)]
            await asyncio.sleep(0)
            with self.assertRaises(QueueBusy):
                await run(3)
            tasks[1].cancel()
            with self.assertRaises(asyncio.CancelledError):
                await tasks[1]
        await asyncio.gather(tasks[0], tasks[2])
        self.assertEqual(order, [0, 2])
        self.assertEqual(queue.active, 0)
        self.assertFalse(queue.waiters)

    async def test_handoff_cancel(self) -> None:
        """Cancellation after wakeup must not leak or duplicate a slot."""
        queue = WorkQueue(1, 1, 1)

        async def run() -> None:
            async with queue.slot():
                self.fail("Cancelled work started")

        async with queue.slot():
            task = asyncio.create_task(run())
            await asyncio.sleep(0)
        task.cancel()
        with self.assertRaises(asyncio.CancelledError):
            await task
        self.assertEqual(queue.active, 0)

    async def test_wait_timeout(self) -> None:
        """Expire queued work only and recover from handler exceptions."""
        queue = WorkQueue(1, 1, .01)
        with self.assertRaises(ValueError):
            async with queue.slot():
                with self.assertRaises(QueueBusy):
                    async with queue.slot():
                        self.fail("Expired work started")
                self.assertFalse(queue.waiters)
                raise ValueError
        self.assertEqual(queue.active, 0)

    async def test_revoked_waiter(self) -> None:
        """A session revoked or replaced while waiting cannot run a write."""
        for revoked in (True, False):
            request = dict(action="social", data=dict(op="send"), token="fixture", tag="test")
            ws = Mock(revoked=False, close_code=None, send=AsyncMock(),
                      recv=AsyncMock(return_value=json.dumps(request)))
            guard = server.Session(b"ip", "fixture", account=b"account", deadline=2**40)
            queue = WorkQueue(1, 1, 1)
            with patch.object(server, "MESSAGE_QUEUE", queue), \
                    patch.object(server.utils, "validate_token", return_value=True), \
                    patch.object(server, "traffic", server.Traffic()), \
                    patch.object(server, "get_user_profile", return_value={"socket": ws}) as profile, \
                    patch.object(server, "dispatch_action", new_callable=AsyncMock) as dispatch:
                async with queue.slot():
                    task = asyncio.create_task(server.client_recieve_handler(ws, None, 1, guard))
                    for _ in range(20):
                        if queue.waiters:
                            break
                        await asyncio.sleep(0)
                    self.assertTrue(queue.waiters)
                    ws.revoked = revoked
                    profile.return_value = None
                await task
                dispatch.assert_not_awaited()
                if revoked:
                    ws.send.assert_not_awaited()
                else:
                    self.assertEqual(json.loads(ws.send.call_args.args[0])["data"][0]["error"], "unauthorized")
