"""Synthetic, healthy foreground signal for database integration tests."""
from time import monotonic_ns

from backend.app.db.health_capture_budget import PortalLoad, PortalSample


def healthy_portal():
    return PortalLoad(10_000_000, lambda: PortalSample(monotonic_ns(), 10_000_000, 0))
