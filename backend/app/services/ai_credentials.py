"""Write-only portal credentials. Do not include them in preferences, exports or audit data."""
from __future__ import annotations

import base64
import hashlib
import os

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.hkdf import HKDF
from sqlalchemy import delete, insert, select

from ..db.service import CoreAccess
from ..db.tables import ai_credential
from ..settings import get_session_secret

UNCHANGED = object()


class CredentialError(ValueError):
    """Only fixed, safe messages may be shown to the administrator."""


def valid_credential(value: object) -> bool:
    return isinstance(value, str) and 1 <= len(value) <= 4096 and all("!" <= ch <= "~" for ch in value)


def exposed_in(secret, *fields):
    # Guard against pasting the same key into a non-secret setting.
    return len(secret) >= 8 and any(secret in field for field in fields if isinstance(field, str))


def split_credential(payload, address_field):
    if not isinstance(payload, dict) or "credential" not in payload:
        return payload, UNCHANGED
    fields = dict(payload)
    value = fields.pop("credential")
    if value is not None:
        if not valid_credential(value):
            raise CredentialError("密钥应为 1–4096 个可打印的 ASCII 字符，不含空格。")
        if not isinstance(fields.get(address_field), str) or not fields[address_field].strip():
            raise CredentialError("请同时填写密钥对应的服务地址。")
    return fields, value


def _cipher(kind: str, salt: bytes):
    # Dedicated, versioned HKDF domain. Neither the signing key nor the derived
    # key is stored in the database. The application's root secret must be stable.
    if kind not in ("llm", "rag"):
        raise ValueError("Unknown credential type")
    info = b"dap/ai-credentials/aes-gcm/v1/" + kind.encode("ascii")
    key = HKDF(algorithm=hashes.SHA256(), length=32, salt=salt, info=info).derive(get_session_secret().encode())
    return AESGCM(key)


def _binding(address):
    return hashlib.sha256(address.strip().rstrip("/").encode()).digest()


def _seal(kind, address, value):
    salt, nonce = os.urandom(16), os.urandom(12)
    binding = _binding(address)
    encrypted = _cipher(kind, salt).encrypt(nonce, value.encode("ascii"), binding)
    return "v1." + base64.b64encode(salt + nonce + binding + encrypted).decode("ascii")


def _read(kind, address):
    db = CoreAccess(profile_getter=lambda: None, error_factory=RuntimeError)
    rows = db.fetch_rows(select(ai_credential.c.ciphertext).where(ai_credential.c.kind == kind))
    if not rows:
        return ""
    value = rows[0]["ciphertext"]
    if not isinstance(value, str) or not value.startswith("v1.") or len(value) > 6000:
        raise ValueError("Unknown AI credential format")
    raw = base64.b64decode(value[3:], validate=True)
    salt, nonce, binding = raw[:16], raw[16:28], raw[28:60]
    if address is not None and binding != _binding(address):
        return ""
    return _cipher(kind, salt).decrypt(nonce, raw[60:], binding).decode("ascii")


def lookup(kind: str, address: str) -> str:
    if not address:
        return ""
    try:
        return _read(kind, address)
    except (ValueError, InvalidTag, RuntimeError):
        # An absent table during rollout, a replaced root or tampering must
        # disable dispatch, but must not prevent replacing/removing a bad key.
        return ""


def matches_rag_token(candidate: str) -> bool:
    """Keep independent business and indicator service tokens isolated."""
    try:
        return candidate == _read("rag", None)
    except (ValueError, InvalidTag, RuntimeError):
        return True


def effective(kind, before_address, address, change):
    if change is not UNCHANGED:
        return change or ""
    if _binding(before_address) != _binding(address) and lookup(kind, before_address):
        raise CredentialError("服务地址已变更，请重新输入对应的密钥，或先移除原密钥。")
    return lookup(kind, address)


def write(db, kind, address, change):
    """Called under the parent settings row lock in the audited transaction."""
    if change is UNCHANGED:
        return
    if change is not None and (not address or not valid_credential(change)):
        raise CredentialError("密钥或服务地址无效。")
    db.execute(delete(ai_credential).where(ai_credential.c.kind == kind))
    if change is not None:
        db.execute(insert(ai_credential).values(kind=kind, ciphertext=_seal(kind, address, change)))
