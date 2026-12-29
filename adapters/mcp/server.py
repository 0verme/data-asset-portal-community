"""Single-workload stdio bridge. No Core imports, database, listener or credentials on argv."""
import asyncio
import json
import logging
import os
import re
import secrets
import sys
from pathlib import Path

import httpx2
from jsonschema import Draft202012Validator
from mcp import types
from mcp.server.lowlevel import Server
from mcp.shared.exceptions import MCPError

# -I excludes the working directory; only add the trusted adapter installation.
sys.path.insert(0, str(Path(__file__).resolve().parent))
from bounded_stdio import pipes
from local_endpoint import ENDPOINT, admit, claim

CONTRACT = json.loads(Path(__file__).with_name('tools.json').read_text())
REST_BYTES = 64 * 1024
RESULT_BYTES = 144 * 1024


def result(body):
    text = json.dumps(body, ensure_ascii=False, separators=(',', ':'), allow_nan=False)
    return types.CallToolResult(content=[types.TextContent(text=text)], structured_content=body,
                                is_error=not body['ok'])


def failure(code):
    return result(dict(ok=False, requestId=secrets.token_hex(12), error=dict(
        code=code, retryable=code in {'BUDGET_EXCEEDED', 'SOURCE_UNAVAILABLE', 'RATE_LIMITED'})))


def same_catalog(value, catalog):
    if isinstance(value, list):
        return all(same_catalog(item, catalog) for item in value)
    if isinstance(value, dict):
        return value.get('catalogId', catalog) == catalog and all(same_catalog(v, catalog) for v in value.values())
    return True


class Adapter:
    def __init__(self):
        self.catalog = os.getenv('DAP_MCP_CATALOG', '')
        self.endpoint = admit(self.catalog)
        self.instance_fd = claim()
        self.socket_fd = os.open(ENDPOINT, os.O_PATH | os.O_NOFOLLOW)
        pinned = os.fstat(self.socket_fd)
        if self.endpoint != (pinned.st_dev, pinned.st_ino):
            raise ValueError('reservation changed')
        self.token = os.environ.pop('DAP_MCP_TOKEN', '')
        enabled = set(os.getenv('DAP_MCP_TOOLS', '').split(','))
        if (not re.fullmatch(r'(?:dapm_|dapw_[1-7])[A-Za-z0-9_-]{43}', self.token) or 'DAP_MCP_PORT' in os.environ
                or not re.fullmatch(r'[A-Za-z0-9_-]{1,64}', self.catalog) or not enabled <= CONTRACT.keys()):
            raise ValueError('invalid configuration')
        self.tools = {}
        self.validators = {}
        for name in sorted(enabled):
            spec = CONTRACT[name]
            write = spec.get('method') == 'POST'
            self.tools[name] = types.Tool(name=name, description=spec['description'], input_schema=spec['inputSchema'],
                                          output_schema=spec['outputSchema'], annotations=types.ToolAnnotations(
                                              read_only_hint=not write, destructive_hint=write,
                                              idempotent_hint=True if write else None, open_world_hint=False))
            self.validators[name] = tuple(Draft202012Validator(spec[key]) for key in ('inputSchema', 'outputSchema'))
        self.slots = asyncio.Semaphore(2)

    async def list_tools(self, ctx, params):
        return types.ListToolsResult(tools=list(self.tools.values()))

    async def call_tool(self, ctx, params):
        name = params.name
        if name not in self.tools:
            raise MCPError(code=-32602, message='Unknown tool')
        args = dict(params.arguments or {})
        input_check, output_check = self.validators[name]
        if not input_check.is_valid(args):
            return failure('INVALID_ARGUMENT')
        if args.pop('catalogId', self.catalog) != self.catalog:
            return failure('NOT_FOUND')
        # JSON Schema integers include 10.0; the machine API expects decimal digits.
        props = self.tools[name].input_schema['properties']
        args = {k: int(v) if props[k].get('type') == 'integer' else v for k, v in args.items()}
        if 'positions' in args:
            args['positions'] = [int(v) for v in args['positions']]
        if 'metricId' in args and not re.fullmatch(props['metricId']['pattern'], args['metricId']):
            return failure('INVALID_ARGUMENT')
        path = CONTRACT[name]['path']
        for key in ('assetId', 'metricId'):
            if key in args:
                path = path.replace('{' + key + '}', str(args.pop(key)))
        method = CONTRACT[name].get('method', 'GET')
        headers = {'Authorization': 'Bearer ' + self.token, 'Accept-Encoding': 'identity'}
        if method == 'POST':
            headers['Content-Type'] = 'application/json'
            try:
                payload = json.dumps(args, ensure_ascii=False, separators=(',', ':'), allow_nan=False).encode()
            except ValueError:
                return failure('INVALID_ARGUMENT')
            if len(payload) > 12 * 1024 or self.token.encode() in payload:
                return failure('INVALID_ARGUMENT')
            options = {'content': payload}
        else:
            options = {'params': {k: v for k, v in args.items() if v is not None}}
        if self.slots.locked():
            return failure('RATE_LIMITED')
        try:
            async with self.slots, asyncio.timeout(4):
                # No client cookie jar or connection is reused between calls. No retries.
                if admit(self.catalog) != self.endpoint:
                    return failure('SOURCE_UNAVAILABLE')
                # Connect to the admitted inode, never re-resolve the published name
                # between validation and credential delivery (Linux procfs magic link).
                transport = httpx2.AsyncHTTPTransport(uds=f'/proc/self/fd/{self.socket_fd}', trust_env=False)
                async with httpx2.AsyncClient(transport=transport, trust_env=False, follow_redirects=False, timeout=3.5) as client:
                    async with client.stream(method, 'http://localhost' + path, headers=headers, **options) as r:
                        if (r.headers.get('content-type', '').split(';')[0] != 'application/json'
                                or r.headers.get('content-encoding', 'identity') != 'identity'
                                or r.status_code not in (200, 401, 403, 404, 409, 422, 429, 503)):
                            return failure('SOURCE_UNAVAILABLE')
                        raw = bytearray()
                        async for chunk in r.aiter_raw():
                            if len(raw) + len(chunk) > REST_BYTES:
                                return failure('BUDGET_EXCEEDED')
                            raw.extend(chunk)
                        body = json.loads(raw)
                        if (not output_check.is_valid(body) or body['ok'] != (r.status_code == 200)
                                or not same_catalog(body, self.catalog)):
                            return failure('SOURCE_UNAVAILABLE')
                        response = result(body)
                        wire = response.model_dump_json(by_alias=True, exclude_none=True)
                        if self.token in wire:
                            return failure('SOURCE_UNAVAILABLE')
                        return response if len(wire.encode()) <= RESULT_BYTES else failure('BUDGET_EXCEEDED')
        except (httpx2.HTTPError, OSError, ValueError, KeyError, RecursionError):
            return failure('SOURCE_UNAVAILABLE')


async def main():
    try:
        adapter = Adapter()
    except (ValueError, KeyError, OSError, AttributeError):
        raise SystemExit('Missing or invalid DAP MCP configuration') from None
    server = Server('dap-catalog', version='1', on_list_tools=adapter.list_tools, on_call_tool=adapter.call_tool)
    try:
        async with pipes() as (receive, send):
            await server.run(receive, send, server.create_initialization_options())
    except Exception:
        raise SystemExit('MCP stdio session closed') from None


if __name__ == '__main__':
    # Never log SDK request payloads, HTTP request targets or validation exceptions.
    logging.disable(logging.CRITICAL)
    asyncio.run(main())
