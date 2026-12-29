"""Translate a business-key race only after the audited write has rolled back."""

from contextlib import contextmanager

from ..application.errors import ApplicationError
from ..db.write_conflicts import is_unique_violation


class ConcurrentWriteError(ApplicationError):
    code = "CONCURRENT_WRITE_CONFLICT"
    status_code = 409

    def __init__(self):
        super().__init__("A concurrent write conflicted with this operation. Refresh and retry.")


class _KeyCollision(Exception):
    def __init__(self, recheck):
        super().__init__("Unique key collision")
        self.recheck = recheck


@contextmanager
def key_write(recheck=None):
    """Scope to business DML. Audit, commit and read failures must propagate."""
    try:
        yield
    except Exception as error:
        if not is_unique_violation(error):
            raise
        raise _KeyCollision(recheck) from error


@contextmanager
def resolve_write_conflicts():
    """Wrap the transaction. A MAX+1 collision alone says nothing about the requested code."""
    try:
        yield
    except _KeyCollision as conflict:
        if conflict.recheck is not None:
            conflict.recheck()
        raise ConcurrentWriteError() from conflict
