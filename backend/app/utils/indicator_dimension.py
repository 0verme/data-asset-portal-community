"""One code format for indicator writes, directory reads and reference labels."""

import re


# User-defined dimensions may use any well-formed code fitting the 16-character column.
DIMENSION_CODE_RE = re.compile(r"^[A-Za-z][A-Za-z0-9_]{0,15}$")


def normalize_dimension_code(value) -> str:
    raw = str(value or "").strip()
    return raw.lower() if DIMENSION_CODE_RE.fullmatch(raw) else ""
