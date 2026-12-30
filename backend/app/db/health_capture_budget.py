"""Elapsed-time budget shared by the snapshot and its independent authorization reads."""
from math import ceil, isfinite
from threading import Event
from time import monotonic


class CaptureUnavailable(RuntimeError):
    """The source, authorization or resource guarantees could not be established."""


class CaptureBudget:
    def __init__(self, timeout_seconds: float = 30, cancelled: Event | None = None):
        if not isfinite(timeout_seconds) or not 0 < timeout_seconds <= 30:
            raise ValueError("capture timeout must be in (0, 30]")
        self.cancelled = cancelled if cancelled is not None else Event()
        self.deadline = monotonic() + timeout_seconds

    def check(self) -> None:
        self.remaining_ms()

    def remaining_ms(self) -> int:
        if self.cancelled.is_set():
            raise CaptureUnavailable("CAPTURE_CANCELLED")
        remaining = self.deadline - monotonic()
        if remaining <= 0:
            raise CaptureUnavailable("CAPTURE_TIMEOUT")
        return min(2000, ceil(remaining * 1000))
