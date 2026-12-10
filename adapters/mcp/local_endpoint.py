"""Admission for the single supported operator-provisioned Linux instance."""
import fcntl
import json
import os
import socket
import stat
from pathlib import Path

INSTANCE = Path('/run/dap-mcp')
ENDPOINT = INSTANCE / 'catalog.sock'


def require(condition):
    if not condition:
        raise ValueError('ineligible local instance')


def admit(catalog):
    # Fixed, root-administered paths only. No symlinks, user-writable ancestors,
    # arbitrary URLs, ports or 'trust this host' switches. Root is trusted.
    for path in (Path('/'), INSTANCE.parent, INSTANCE):
        st = path.lstat()
        require(stat.S_ISDIR(st.st_mode) and st.st_uid == 0 and not st.st_mode & 0o022)
    policy = INSTANCE / 'instance.json'
    st = policy.lstat()
    require(stat.S_ISREG(st.st_mode) and st.st_uid == 0 and not st.st_mode & 0o022 and st.st_size <= 1024)
    with policy.open('rb') as f:
        manifest = json.loads(f.read(1025))
    uid, gid = os.geteuid(), os.getegid()
    require(uid > 0 and gid > 0 and os.getresuid() == (uid,) * 3 and os.getresgid() == (gid,) * 3)
    require(not set(os.getgroups()) - {gid})
    parent = INSTANCE.lstat()
    require(parent.st_gid == gid and stat.S_IMODE(parent.st_mode) == 0o750)
    require(manifest == dict(uid=uid, gid=gid, catalog=catalog,
                             boot=Path('/proc/sys/kernel/random/boot_id').read_text().strip(),
                             netns=os.stat('/proc/self/ns/net').st_ino))
    require([name for _, name in socket.if_nameindex()] == ['lo'])
    fields = dict(line.split(':', 1) for line in Path('/proc/self/status').read_text().splitlines() if ':' in line)
    require(all(int(fields[k], 16) == 0 for k in ('CapEff', 'CapPrm', 'CapInh', 'CapAmb')) and int(fields['NoNewPrivs']) == 1)
    sock = ENDPOINT.lstat()
    require(stat.S_ISSOCK(sock.st_mode) and sock.st_uid == 0 and sock.st_gid == gid
            and stat.S_IMODE(sock.st_mode) == 0o660)
    return sock.st_dev, sock.st_ino


def claim():
    # Linux flock on the non-replaceable instance directory spans the process lifetime.
    fd = os.open(INSTANCE, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        os.close(fd)
        raise
    return fd
