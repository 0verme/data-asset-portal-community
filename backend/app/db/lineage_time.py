"""Select the publication instant without guessing an offset for a legacy row."""

from datetime import datetime, timezone

from sqlalchemy import String, case, func
from sqlalchemy.ext.compiler import compiles
from sqlalchemy.sql.functions import FunctionElement


def utc_clock(value):
    """New timestamps use UTC wall time even if the DB session has a different zone."""
    if value is None:
        return None
    stamp = value if isinstance(value, datetime) else datetime.fromisoformat(value)
    if stamp.tzinfo is None:
        return None
    return stamp.astimezone(timezone.utc).replace(tzinfo=None)


def time_text(value, is_utc):
    if not is_utc or value is None:
        return str(value)
    stamp = value if isinstance(value, datetime) else datetime.fromisoformat(value)
    return stamp.replace(tzinfo=timezone.utc).isoformat()


def publication_time(table):
    return func.coalesce(table.c.generated_at_utc, table.c.generated_at).label("generated_at")


def has_utc_time(table):
    return case((table.c.generated_at_utc.is_not(None), 1), else_=0).label("time_is_utc")


def sqlite_time_key(value):
    """Order mixed ISO formats at microsecond precision, including explicit offsets."""
    if not isinstance(value, str):
        return value
    try:
        stamp = datetime.fromisoformat(value)
        return (utc_clock(stamp) or stamp).isoformat(timespec="microseconds")
    except (ValueError, OverflowError):
        # Leave non-ISO legacy strings in their original lexical order.
        return value


class _TimeKey(FunctionElement):
    inherit_cache = True
    type = String()


@compiles(_TimeKey)
def _native_key(element, compiler, **kw):
    return compiler.process(next(iter(element.clauses)), **kw)


@compiles(_TimeKey, "sqlite")
def _sqlite_key(element, compiler, **kw):
    return compiler.process(func.dap_lineage_time_key(next(iter(element.clauses))), **kw)


def latest_first(table):
    return _TimeKey(publication_time(table)).desc(), table.c.snapshot_id.desc()
