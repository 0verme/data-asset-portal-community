"""Translate a business-key race only after the audited write has rolled back."""

from contextlib import contextmanager

from ..application.errors import ApplicationError
from ..db.write_conflicts import KeyWriteConflict, key_write as key_write


class ConcurrentWriteError(ApplicationError):
    code = "CONCURRENT_WRITE_CONFLICT"
    status_code = 409

    def __init__(self):
        super().__init__("A concurrent write conflicted with this operation. Refresh and retry.")


@contextmanager
def resolve_write_conflicts():
    """Wrap the transaction. A MAX+1 collision alone says nothing about the requested code."""
    try:
        yield
    except KeyWriteConflict as conflict:
        if conflict.recheck is not None:
            conflict.recheck()
        raise ConcurrentWriteError() from conflict
