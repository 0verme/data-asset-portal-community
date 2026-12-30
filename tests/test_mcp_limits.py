"""Transport budgets and supervisor policy, independent of tool/REST quotas."""
import asyncio
import json
import os
import secrets
import socket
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
            await self.io.frame()
        self.io.partial_deadline = asyncio.get_running_loop().time() + .02
        with self.assertRaises(TimeoutError):
            await self.io.frame()

    async def test_delivery_controls_admission(self):
        def request(k):
            return json.dumps(dict(jsonrpc='2.0', id=k, method='ping'))

        first = await self.io.admit(request(1))
        with self.assertRaises(stdio.StreamLimit):
            await self.io.admit(request('1'))
        await self.io.admit(request(2))
        third = asyncio.create_task(self.io.admit(request(3)))
        await asyncio.sleep(.01)
        self.assertFalse(third.done())
        await first.metadata.on_request_unanswered()
        self.assertEqual((await asyncio.wait_for(third, 1)).message.id, 3)
        await self.io.write(stdio.types.JSONRPCResponse(jsonrpc='2.0', id=2, result={}))
        self.assertEqual(self.io.pending, {3})

    async def test_slow_write_keeps_slot(self):
        self.io.pending.add(1)
        # Simulate the OS reporting backpressure; don't fill a production pipe.
        with patch.object(os, 'write', side_effect=BlockingIOError), patch.object(stdio, 'IO_SECONDS', .02), self.assertRaises(TimeoutError):
            await self.io.write(stdio.types.JSONRPCResponse(jsonrpc='2.0', id=1, result={}))
        self.assertEqual(self.io.pending, {1})

    async def test_buffered_prefix_keeps_deadline(self):
        os.write(self.input, b'{}\n{')
        with patch.object(stdio, 'IO_SECONDS', .02):
            self.assertEqual(await self.io.frame(), b'{}\n')
        deadline = self.io.partial_deadline
        await asyncio.sleep(.03)
        self.assertLess(deadline, asyncio.get_running_loop().time())
        with self.assertRaises(TimeoutError):
            await self.io.frame()

    def test_local_socketpair_stdio(self):
        left, right = socket.socketpair()
        with left, right:
            self.assertTrue(stdio.local_pipe(left.fileno()))
        with socket.socket(socket.AF_INET) as inet:
            self.assertFalse(stdio.local_pipe(inet.fileno()))

    async def test_invalid_envelope_does_not_consume_slot(self):
        with self.assertRaises(ValueError):
            await self.io.admit(b'{}')
        self.assertFalse(self.io.pending)

    async def test_duplicate_write_flag_rejected_before_dispatch(self):
        with self.assertRaises(stdio.StreamLimit):
            await self.io.admit(b'{"jsonrpc":"2.0","id":1,"method":"tools/call","params":'
                                b'{"name":"submit_health_todos","arguments":{"dryRun":true,"dryRun":false}}}')
        self.assertFalse(self.io.pending)

    async def test_rate_and_reply_budgets(self):
        self.io.window.extend([stdio.time.monotonic()] * 24)
        os.write(self.input, b'{"method":"ping","id":1}\n')
        with self.assertRaises(stdio.StreamLimit):
            await self.io.frame()
        with patch.object(stdio, 'REPLY', 4), self.assertRaises(stdio.StreamLimit):
            await self.io.write(stdio.types.JSONRPCResponse(jsonrpc='2.0', id=1, result={}))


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
            # Check the retired setting with otherwise eligible credentials and stdio.
            env = dict(DAP_MCP_TOKEN='dapm_' + secrets.token_urlsafe(32), DAP_MCP_CATALOG='fixture',
                       DAP_MCP_TOOLS='search_assets', DAP_MCP_PORT='15101')
            server = Path(__file__).resolve().parents[1] / 'adapters/mcp/server.py'
            run = subprocess.run(['/usr/bin/setpriv', f'--reuid={WORKLOAD}', f'--regid={WORKLOAD}',
                                  '--clear-groups', '--no-new-privs', os.environ['MCP_TEST_PYTHON'], '-I', str(server)],
                                 env=env, input=b'', capture_output=True, timeout=5)
            self.assertNotEqual(run.returncode, 0)
            self.assertEqual(run.stderr.strip(), b'Missing or invalid DAP MCP configuration')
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
