"""Bounded FIFO admission for the single Server 4 event loop."""
import asyncio
from collections import deque
from contextlib import asynccontextmanager
from typing import AsyncIterator


class QueueBusy(Exception):
    """No work started. The caller can return the existing rate limit response."""


class WorkQueue:
    def __init__(self, slots: int, capacity: int, timeout: float) -> None:
        """Limit concurrent handlers, waiting callers and seconds spent waiting."""
        self.slots = slots
        self.capacity = capacity
        self.timeout = timeout
        self.active = 0
        self.waiters = deque()

    def release(self) -> None:
        """Transfer the occupied slot directly so newcomers cannot jump the queue."""
        while self.waiters:
            waiter = self.waiters.popleft()
            if not waiter.done():
                waiter.set_result(True)
                return
        self.active -= 1

    @asynccontextmanager
    async def slot(self) -> AsyncIterator[bool]:
        """Keep work in the caller's task. Yield whether it waited for admission."""
        waited = self.active >= self.slots
        if not waited:
            self.active += 1
        else:
            if len(self.waiters) >= self.capacity:
                raise QueueBusy
            loop = asyncio.get_running_loop()
            waiter = loop.create_future()
            self.waiters.append(waiter)
            deadline = loop.time() + self.timeout

            def expire() -> None:
                """Expire only a waiting request, never cancel a running write."""
                if not waiter.done():
                    waiter.set_result(False)

            timer = loop.call_at(deadline, expire)
            try:
                if not await waiter:
                    raise QueueBusy
            except BaseException:
                # Cancellation can race with a slot already handed to this task.
                if waiter.done() and not waiter.cancelled() and waiter.result():
                    self.release()
                elif waiter in self.waiters:
                    self.waiters.remove(waiter)
                raise
            finally:
                timer.cancel()
        try:
            if waited and loop.time() >= deadline:
                raise QueueBusy
            yield waited
        finally:
            self.release()
