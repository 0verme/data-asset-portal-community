"""Time and foreground load limits for online capture."""
from dataclasses import dataclass
from math import ceil, isfinite
from threading import Event
from time import monotonic, monotonic_ns
from typing import Callable


class CaptureUnavailable(RuntimeError):
    """The source, authorization or resource guarantees could not be established."""


@dataclass(frozen=True, slots=True)
class PortalSample:
    measured_ns: int  # Same monotonic clock as the trusted collector.
    write_p95_ns: int
    new_write_timeouts: int


@dataclass(frozen=True, slots=True)
class PortalLoad:
    """Fixed no-capture baseline and a nonblocking local sample from the trusted monitor."""
    baseline_p95_ns: int
    latest: Callable[[], PortalSample | None]

    def check(self) -> None:
        try:
            sample = self.latest()
        except Exception:
            raise CaptureUnavailable("CAPTURE_LOAD_UNKNOWN") from None
        if (not isinstance(sample, PortalSample)
                or any(type(n) is not int for n in (self.baseline_p95_ns, sample.measured_ns,
                                                   sample.write_p95_ns, sample.new_write_timeouts))
                or min(self.baseline_p95_ns, sample.write_p95_ns) <= 0 or sample.new_write_timeouts < 0
                or not 0 <= monotonic_ns() - sample.measured_ns <= 2_000_000_000):
            raise CaptureUnavailable("CAPTURE_LOAD_UNKNOWN")
        if sample.new_write_timeouts or sample.write_p95_ns * 10 > self.baseline_p95_ns * 11:
            raise CaptureUnavailable("CAPTURE_PORTAL_PRESSURE")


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
