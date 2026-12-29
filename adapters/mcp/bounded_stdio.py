"""Bound the SDK's SessionMessage streams; MCP dispatch and negotiation stay in the SDK."""
import asyncio
import json
import os
import socket
import stat
import time
from collections import deque
from contextlib import asynccontextmanager

import anyio
from mcp import types
from mcp.shared.dispatcher import coerce_request_id
from mcp.shared.message import ServerMessageMetadata, SessionMessage

FRAME = 16 * 1024
REPLY = 160 * 1024
IO_SECONDS = 4
REQUEST_SECONDS = 10


class StreamLimit(Exception):
    pass


def unique(pairs):
    obj = dict(pairs)
    if len(obj) != len(pairs):
        raise StreamLimit
    return obj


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
        self.partial_deadline = None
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

    async def frame(self):
        loop = asyncio.get_running_loop()
        while (end := self.buf.find(b'\n')) < 0:
            if len(self.buf) >= FRAME:
                raise StreamLimit
            async with asyncio.timeout_at(self.partial_deadline):
                part = await self.read()
            if not part:
                if self.buf:
                    raise StreamLimit
                return None
            if b'\n' in part or not self.buf:
                self.partial_deadline = None if part.endswith(b'\n') else loop.time() + IO_SECONDS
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
        return line

    def settled(self, key):
        self.pending.discard(key)
        if len(self.pending) < 2:
            self.capacity.set()

    async def admit(self, line):
        # Reject ambiguous frames (including duplicate dryRun) before the
        # SDK normalizes arguments or consumes request capacity.
        json.loads(line, object_pairs_hook=unique)
        msg = types.jsonrpc_message_adapter.validate_json(line, by_name=False)
        if isinstance(msg, types.JSONRPCNotification):
            return SessionMessage(msg)
        if not isinstance(msg, types.JSONRPCRequest):
            raise StreamLimit  # this server never initiates requests
        key = coerce_request_id(msg.id)
        if key in self.pending:
            raise StreamLimit
        await self.capacity.wait()
        self.pending.add(key)
        if len(self.pending) == 2:
            self.capacity.clear()

        async def unanswered():
            # Called by the dispatcher after cancelled work actually finishes.
            self.settled(key)

        return SessionMessage(msg, ServerMessageMetadata(on_request_unanswered=unanswered))

    async def receive_to(self, stream):
        async with stream:
            while (line := await self.frame()) is not None:
                deadline = asyncio.get_running_loop().time() + REQUEST_SECONDS
                if self.partial_deadline is not None:
                    deadline = min(deadline, self.partial_deadline)
                async with asyncio.timeout_at(deadline):
                    await stream.send(await self.admit(line))

    async def write(self, msg):
        data = memoryview((msg.model_dump_json(by_alias=True, exclude_unset=True) + '\n').encode())
        if len(data) > REPLY:
            raise StreamLimit
        async with asyncio.timeout(IO_SECONDS):
            while data:
                try:
                    data = data[os.write(self.tx, data):]
                except BlockingIOError:
                    await ready(self.tx, write=True)
        if isinstance(msg, (types.JSONRPCResponse, types.JSONRPCError)):
            self.settled(coerce_request_id(msg.id))

    async def write_from(self, stream):
        async with stream:
            async for session_message in stream:
                await self.write(session_message.message)


def local_pipe(fd):
    mode = os.fstat(fd).st_mode
    if stat.S_ISFIFO(mode):
        return True
    if not stat.S_ISSOCK(mode):
        return False
    # libuv implements child stdio with unnamed local stream socketpairs.
    with socket.socket(fileno=os.dup(fd)) as sock:
        return (sock.family == socket.AF_UNIX and sock.type == socket.SOCK_STREAM
                and sock.getsockname() == sock.getpeername() == '')


@asynccontextmanager
async def pipes():
    if not all(local_pipe(fd) for fd in (0, 1)):
        raise StreamLimit
    rx, tx = os.dup(0), os.dup(1)
    try:
        with open(os.devnull, 'r+b') as null:
            os.dup2(null.fileno(), 0)
            os.dup2(null.fileno(), 1)
        for fd in (rx, tx):
            os.set_blocking(fd, False)
        io = Pipes(rx, tx)
        incoming, receive = anyio.create_memory_object_stream(0)
        send, outgoing = anyio.create_memory_object_stream(0)
        async with anyio.create_task_group() as group:
            group.start_soon(io.receive_to, incoming)
            group.start_soon(io.write_from, outgoing)
            try:
                yield receive, send
            finally:
                group.cancel_scope.cancel()
    finally:
        os.close(rx)
        os.close(tx)
