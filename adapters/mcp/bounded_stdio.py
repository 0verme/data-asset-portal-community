"""Bound the SDK's stdio byte streams; the SDK still owns MCP dispatch and negotiation."""
import asyncio
import json
import os
import stat
import time
from collections import deque
from contextlib import contextmanager

FRAME = 16 * 1024
REPLY = 160 * 1024
IO_SECONDS = 4
REQUEST_SECONDS = 10


class StreamLimit(Exception):
    pass


async def ready(fd, *, write=False):
    loop = asyncio.get_running_loop()
    future = loop.create_future()

    def wake():
        if not future.done():
            future.set_result(None)

    register, remove = (loop.add_writer, loop.remove_writer) if write else (loop.add_reader, loop.remove_reader)
    register(fd, wake)
    try:
        await future
    finally:
        remove(fd)


class Pipes:
    def __init__(self, rx, tx):
        self.rx, self.tx = rx, tx
        self.buf = bytearray()
        self.pending = set()
        self.window = deque()
        self.capacity = asyncio.Event()
        self.capacity.set()

    async def read(self):
        while True:
            await ready(self.rx)
            try:
                return os.read(self.rx, 4096)
            except BlockingIOError:
                continue

    def __aiter__(self):
        return self

    async def __anext__(self):
        # No partial input or output queues behind a slow peer. Idle between
        # complete calls is allowed; assembling one frame has a fixed deadline.
        async with asyncio.timeout(REQUEST_SECONDS):
            await self.capacity.wait()
        if not self.buf:
            self.buf.extend(await self.read())
            if not self.buf:
                raise StopAsyncIteration
        async with asyncio.timeout(IO_SECONDS):
            while (end := self.buf.find(b'\n')) < 0:
                if len(self.buf) >= FRAME:
                    raise StreamLimit
                part = await self.read()
                if not part:
                    raise StreamLimit
                self.buf.extend(part)
        if end >= FRAME:
            raise StreamLimit
        line = bytes(self.buf[:end + 1])
        del self.buf[:end + 1]
        now = time.monotonic()
        while self.window and self.window[0] <= now - 1:
            self.window.popleft()
        if len(self.window) >= 24:
            raise StreamLimit
        self.window.append(now)
        # This server never initiates requests. Account for requests through
        # the final OS pipe write, including discovery/errors, not just HTTP.
        try:
            text = line.decode('utf-8')
            msg = json.loads(text)
        except (ValueError, RecursionError):
            raise StreamLimit from None
        if not isinstance(msg, dict) or not isinstance(msg.get('method'), str):
            raise StreamLimit
        if 'id' in msg:
            key = msg['id']
            if type(key) not in (str, int) or key in self.pending:
                raise StreamLimit
            self.pending.add(key)
            if len(self.pending) == 2:
                self.capacity.clear()
        return text

    async def write(self, text):
        data = memoryview(text.encode())
        if len(data) > REPLY:
            raise StreamLimit
        async with asyncio.timeout(IO_SECONDS):
            while data:
                try:
                    count = os.write(self.tx, data)
                    data = data[count:]
                except BlockingIOError:
                    await ready(self.tx, write=True)
        key = json.loads(text).get('id')
        self.pending.discard(key)
        if len(self.pending) < 2:
            self.capacity.set()

    async def flush(self):
        pass  # os.write above has already completed.


@contextmanager
def pipes():
    if not all(stat.S_ISFIFO(os.fstat(fd).st_mode) for fd in (0, 1)):
        raise StreamLimit
    rx, tx = os.dup(0), os.dup(1)
    try:
        with open(os.devnull, 'r+b') as null:
            os.dup2(null.fileno(), 0)
            os.dup2(null.fileno(), 1)
        for fd in (rx, tx):
            os.set_blocking(fd, False)
        yield Pipes(rx, tx)
    finally:
        os.close(rx)
        os.close(tx)
