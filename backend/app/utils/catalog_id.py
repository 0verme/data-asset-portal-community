"""Lossless numeric keys shared by indicator requests and source validation."""

import re


def positive_catalog_id(value: object) -> int:
    """Parse stable IDs before any coercion can turn a different value into a key."""
    if isinstance(value, str) and re.fullmatch(r"\+?\d+", value.strip()):
        value = int(value)
    elif isinstance(value, float) and value.is_integer() and 0 < value < 2**53:
        value = int(value)
    if isinstance(value, bool) or not isinstance(value, int) or not 0 < value < 2**63:
        raise ValueError("expected a positive BIGINT identifier")
    return value
