"""Transport budgets and supervisor policy, independent of tool/REST quotas."""
import asyncio
import json
import os
import subprocess
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

from adapters.mcp import bounded_stdio as stdio
from mcp_instance import DIR, SOCKET, WORKLOAD, reserved


class Limits(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        rx, self.input = os.pipe()
        self.output, tx = os.pipe()
        for fd in (rx, tx, self.input, self.output):
            os.set_blocking(fd, False)
            self.addCleanup(os.close, fd)
        self.io = stdio.Pipes(rx, tx)

    async def test_size_and_partial_frame_deadline(self):
        os.write(self.input, b'12345678')
        with patch.object(stdio, 'FRAME', 8), self.assertRaises(stdio.StreamLimit):
            await anext(self.io)
        with patch.object(stdio, 'IO_SECONDS', .02), self.assertRaises(TimeoutError):
            await anext(self.io)

    async def test_delivery_controls_admission(self):
        frames = [json.dumps({'id': k, 'method': 'ping'}) + '\n' for k in (1, 2, 3)]
        os.write(self.input, ''.join(frames).encode())
        self.assertEqual(await anext(self.io), frames[0])
        self.assertEqual(await anext(self.io), frames[1])
        third = asyncio.create_task(anext(self.io))
        await asyncio.sleep(.01)
        self.assertFalse(third.done())
        await self.io.write('{"id":1,"result":{}}\n')
        self.assertEqual(await asyncio.wait_for(third, 1), frames[2])
        self.assertEqual(self.io.pending, {2, 3})

    async def test_slow_write_keeps_slot(self):
        self.io.pending.add(1)
        # Simulate the OS reporting backpressure; don't fill a production pipe.
        with patch.object(os, 'write', side_effect=BlockingIOError), patch.object(stdio, 'IO_SECONDS', .02), self.assertRaises(TimeoutError):
            await self.io.write('{"id":1,"result":{}}\n')
        self.assertEqual(self.io.pending, {1})

    async def test_rate_and_reply_budgets(self):
        self.io.window.extend([stdio.time.monotonic()] * 24)
        os.write(self.input, b'{"method":"ping","id":1}\n')
        with self.assertRaises(stdio.StreamLimit):
            await anext(self.io)
        with patch.object(stdio, 'REPLY', 4), self.assertRaises(stdio.StreamLimit):
            await self.io.write('{"id":1}')


class Admission(unittest.TestCase):
    def test_kernel_identity_reservation_and_exclusivity(self):
        from adapters.mcp.local_endpoint import claim
        # Probe only admission; never issue a credential or make an HTTP request.
        script = "import sys; sys.path.insert(0,sys.argv[1]); from local_endpoint import admit,claim; admit('fixture'); claim()"
        args = [sys.executable, '-I', '-c', script, str(Path(__file__).resolve().parents[1] / 'adapters/mcp')]

        def allowed(uid=WORKLOAD):
            cmd = ['setpriv', f'--reuid={uid}', f'--regid={WORKLOAD}', '--clear-groups', '--no-new-privs', *args]
            return subprocess.run(cmd, capture_output=True, timeout=5).returncode == 0

        with reserved('fixture'):
            self.assertTrue(allowed())
            self.assertFalse(allowed(WORKLOAD + 1))
            lock = claim()
            try:
                self.assertFalse(allowed())
            finally:
                os.close(lock)
            manifest = DIR / 'instance.json'
            original = manifest.read_bytes()
            manifest.write_text(json.dumps({**json.loads(original), 'netns': 0}))
            self.assertFalse(allowed())
            manifest.write_bytes(original)
            SOCKET.chmod(0o666)
            self.assertFalse(allowed())
            SOCKET.chmod(0o660)
            DIR.chmod(0o770)
            self.assertFalse(allowed())
