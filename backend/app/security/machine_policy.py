"""Single-process machine authority. A cold start always requires new credentials."""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import os
import re
import secrets
import stat
import time
from pathlib import Path

from ..contracts.open_catalog import Policy


class MachineError(Exception):
    def __init__(self, code="SOURCE_UNAVAILABLE", status=503):
        super().__init__(code)
        self.code = code
        self.status = status


def private_dir(directory: Path):
    info = directory.lstat()
    if not stat.S_ISDIR(info.st_mode) or info.st_uid != os.geteuid() or info.st_mode & 0o077:
        raise MachineError()


def private_fd(path, flags, mode=0o600):
    private_dir(path.parent)
    fd = os.open(path, flags | os.O_NOFOLLOW | os.O_NONBLOCK, mode)
    info = os.fstat(fd)
    if (
        not stat.S_ISREG(info.st_mode)
        or info.st_uid != os.geteuid()
        or info.st_mode & 0o077
        or info.st_nlink != 1
    ):
        os.close(fd)
        raise MachineError()
    return fd


def private_read(path, limit):
    with os.fdopen(private_fd(path, os.O_RDONLY), "rb") as source:
        data = source.read(limit + 1)
    if len(data) > limit:
        raise MachineError()
    return data


def token_digest(epoch, token):
    return hashlib.sha256((epoch + ":" + token).encode("ascii")).hexdigest()


def issue(epoch, scopes, days=30):
    if not re.fullmatch("[0-9a-f]{64}", epoch) or not 1 <= days <= 30:
        raise ValueError("invalid epoch or lifetime")
    secret = "dapm_" + secrets.token_urlsafe(32)
    now = int(time.time())
    return secret, dict(
        keyId=secrets.token_hex(8),
        digest=token_digest(epoch, secret),
        issuedAt=now,
        expiresAt=now + days * 86400,
        scopes=scopes,
    )


class Authority:
    """Owned by the event loop; activation is an explicit, acknowledged local action."""

    def __init__(self, directory, catalog):
        self.directory = directory
        self.catalog = catalog
        self.epoch = secrets.token_hex(32)
        self.signing_key = secrets.token_bytes(32)
        self.revision = 0
        self.policy = None
        self.lineage_alias_key = None
        self.digest = b""
        self.retired = set()
        self.credentials = {}
        self.started_wall = time.time()
        self.started_mono = time.monotonic()
        self.last_wall = self.started_wall

    def activate(self, raw):
        candidate = Policy.model_validate_json(raw)
        digest = hashlib.sha256(raw).digest()
        if candidate.epoch != self.epoch or candidate.catalogId != self.catalog:
            raise MachineError()
        if candidate.revision == self.revision and digest == self.digest:
            return self.revision
        if candidate.revision <= self.revision:
            raise MachineError()
        if (self.lineage_alias_key is not None and candidate.lineageAliasKey is not None
                and candidate.lineageAliasKey != self.lineage_alias_key):
            raise MachineError()
        credentials = {t.digest: (a, t) for a in candidate.accounts for t in a.tokens}
        if self.retired.intersection(credentials):
            raise MachineError()
        for key in self.credentials.keys() & credentials.keys():
            old_account, old_token = self.credentials[key]
            account, token = credentials[key]
            if account.subject != old_account.subject or token != old_token:
                raise MachineError()
        if len(self.retired) + len(self.credentials.keys() - credentials.keys()) > 8192:
            raise MachineError()
        self.retired.update(self.credentials.keys() - credentials.keys())
        self.credentials = credentials
        self.lineage_alias_key = candidate.lineageAliasKey or self.lineage_alias_key
        self.policy = candidate
        self.digest = digest
        self.revision = candidate.revision
        return self.revision

    def verify_file(self, expected_digest):
        raw = private_read(self.directory / "policy.json", 1024 * 1024)
        if not hmac.compare_digest(hashlib.sha256(raw).digest(), expected_digest):
            raise MachineError()

    def authenticate(self, token):
        if not token or not re.fullmatch(r"dapm_[A-Za-z0-9_-]{43}", token):
            raise MachineError("UNAUTHENTICATED", 401)
        if self.policy is None:
            raise MachineError()
        key = token_digest(self.epoch, token)
        entry = self.credentials.get(key)
        now = max(self.last_wall, time.time(), self.started_wall + time.monotonic() - self.started_mono)
        self.last_wall = now
        if entry is None or not entry[1].issuedAt <= now < entry[1].expiresAt:
            raise MachineError("UNAUTHENTICATED", 401)
        return entry

    @staticmethod
    def require_scope(credential, scope):
        if scope not in credential.scopes:
            raise MachineError("SCOPE_DENIED", 403)

    def cursor(self, binding, field_id, expires=None):
        if expires is None:
            expires = int(time.monotonic()) + 120
        payload = json.dumps([binding, field_id, expires], separators=(",", ":")).encode()
        value = payload + hmac.digest(self.signing_key, payload, "sha256")
        return base64.urlsafe_b64encode(value).rstrip(b"=").decode()

    def after(self, cursor, binding):
        if cursor is None:
            return 0
        try:
            if not re.fullmatch(r"[A-Za-z0-9_-]{1,512}", cursor):
                raise ValueError
            value = base64.urlsafe_b64decode(cursor + "=" * (-len(cursor) % 4))
            payload, signature = value[:-32], value[-32:]
            if base64.urlsafe_b64encode(value).rstrip(b"=").decode() != cursor or not hmac.compare_digest(
                signature, hmac.digest(self.signing_key, payload, "sha256")
            ):
                raise ValueError
            signed, after, expiry = json.loads(payload)
            if binding != signed or time.monotonic() >= expiry:
                raise ValueError
            return after
        except (ValueError, TypeError, UnicodeError):
            raise MachineError("CURSOR_STALE", 409) from None
