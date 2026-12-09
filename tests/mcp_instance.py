"""Disposable Linux CI supervisor, never a production credential launcher."""
import json
import os
import socket
import time
from contextlib import contextmanager
from pathlib import Path

import httpx2

DIR = Path('/run/dap-mcp')
SOCKET = DIR / 'catalog.sock'
WORKLOAD = 42001


@contextmanager
def reserved(catalog):
    if os.geteuid() != 0 or socket.if_nameindex() != [(1, 'lo')] or not Path('/.dockerenv').exists():
        raise RuntimeError('requires the disposable --network none test container')
    DIR.mkdir(mode=0o750)  # must be fresh; never adopt or clean an existing instance
    try:
        os.chown(DIR, 0, WORKLOAD)
        manifest = dict(uid=WORKLOAD, gid=WORKLOAD, catalog=catalog,
                        netns=os.stat('/proc/self/ns/net').st_ino,
                        boot=Path('/proc/sys/kernel/random/boot_id').read_text().strip())
        (DIR / 'instance.json').write_text(json.dumps(manifest))
        with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as sock:
            sock.bind(str(SOCKET))
            os.chown(SOCKET, 0, WORKLOAD)
            SOCKET.chmod(0o660)
            sock.listen()
            yield sock
    finally:
        SOCKET.unlink(missing_ok=True)
        (DIR / 'instance.json').unlink(missing_ok=True)
        DIR.rmdir()


def rest(path, token):
    with httpx2.Client(transport=httpx2.HTTPTransport(uds=str(SOCKET)), trust_env=False) as client:
        for _ in range(5):
            response = client.get('http://localhost' + path, headers={'Authorization': 'Bearer ' + token})
            if response.status_code != 429:
                return response.status_code, response.json()
            time.sleep(2.05)
    raise AssertionError('fixture quota did not recover')
