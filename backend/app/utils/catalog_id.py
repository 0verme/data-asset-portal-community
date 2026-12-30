"""Lossless numeric keys for catalog requests and stored references."""

import re
from decimal import Decimal


def decimal_catalog_id(value: object) -> int | None:
    """Legacy paths accept Unicode decimal digits, including padded zero."""
    digits = str(value).strip()
    if not digits.isdecimal():
        return None
    try:
        key = int(digits)
    except ValueError:  # Unreasonably long integer strings.
        return None
    return key if key < 2**63 else None


def stored_catalog_id(value: object) -> int | None:
    """Preserve signed legacy keys. Never truncate a damaged SQLite reference."""
    # SQLite may retain Unicode digits or padding in an INTEGER column as
    # TEXT. Its joins do not match those strings to the numeric primary key.
    if isinstance(value, str) and re.fullmatch(r"[+-]?[0-9]+", value):
        try:
            value = int(value)
        except ValueError:
            return None
    elif isinstance(value, (float, Decimal)) and -(2**53) < value < 2**53 and value == int(value):
        value = int(value)
    if isinstance(value, bool) or not isinstance(value, int) or not -(2**63) <= value < 2**63:
        return None
    return value


def stored_source_ids(asset: object, field: object) -> tuple[int | None, int | None]:
    """A broken half must not turn a field into a table or infer another owner."""
    asset_id = stored_catalog_id(asset)
    field_id = stored_catalog_id(field)
    if (asset is not None and asset_id is None) or (field is not None and field_id is None):
        return None, None
    return asset_id, field_id


def positive_catalog_id(value: object) -> int:
    """Parse stable IDs before any coercion can turn a different value into a key."""
    key = stored_catalog_id(value.strip() if isinstance(value, str) else value)
    if key is None or key <= 0:
        raise ValueError("expected a positive BIGINT identifier")
    return key
