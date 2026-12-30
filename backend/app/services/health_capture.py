"""Internal, one-shot table facts. No public credential, storage or delivery API.

The caller owns the approved manifest and its live revocation check. Results are
private inputs for a future publisher, never proof of current visibility.
"""
from __future__ import annotations

from contextlib import contextmanager
from dataclasses import dataclass
from threading import Lock
from time import time
from typing import Annotated, Callable

from pydantic import BaseModel, ConfigDict, Field, model_validator

from ..contracts.open_catalog_types import Digest, Id, Label, Name
from ..db.health_capture import BATCH_SIZE, capture_source, project_tables
from ..db.health_capture_budget import CaptureBudget, CaptureUnavailable, PortalLoad
from ..db.machine_catalog import authorize
from ..security.machine_policy import MachineError
from .health_checks import table_registration_checks


_running: set[str] = set()
_lock = Lock()


@contextmanager
def _reserve(source_pin: str):
    # One trusted capture process per source. Don't queue behind a slow scan.
    with _lock:
        if source_pin in _running:
            raise CaptureUnavailable("CAPTURE_BUSY")
        _running.add(source_pin)
    try:
        yield
    finally:
        with _lock:
            _running.remove(source_pin)


class ApprovedTable(BaseModel):
    model_config = ConfigDict(frozen=True, strict=True, extra="forbid")
    # Internal database key, never serialized as a machine protocol number.
    asset_id: Annotated[int, Field(gt=0, le=2**63 - 1)]
    name: Name
    qualified_name: Annotated[str, Field(min_length=1, max_length=512)]


class TableApproval(BaseModel):
    """Already approved by a trusted operator. Not accepted from a machine request."""
    model_config = ConfigDict(frozen=True, strict=True, extra="forbid")
    catalog: Label
    subject: Label
    role: Label
    revision: Id
    source_pin: Digest
    expires_at: Id
    members: tuple[ApprovedTable, ...] = Field(min_length=1, max_length=100_000)

    @model_validator(mode="after")
    def validate_members(self):
        last = 0
        for member in self.members:
            if member.asset_id <= last:
                raise ValueError("table identities must be strictly increasing")
            if any(not value.strip() or "\0" in value for value in (member.name, member.qualified_name)):
                raise ValueError("invalid approved name")
            last = member.asset_id
        return self


@dataclass(frozen=True, slots=True)
class TableFacts:
    # Only the table registration rules were evaluated, never field completeness.
    observation_started: float
    observation_ended: float
    checked: int
    findings: tuple[tuple[int, tuple[str, ...]], ...]


def _batches(members):
    for start in range(0, len(members), BATCH_SIZE):
        yield members[start:start + BATCH_SIZE]


def _role(conn, approval):
    def read(statement):
        with conn.execute(statement) as rows:
            return list(rows.mappings())

    try:
        authorize(read, approval, "asset:read")
    except MachineError:
        raise CaptureUnavailable("CAPTURE_DENIED") from None


def capture_table_facts(
    config: dict,
    approval: TableApproval,
    *,
    is_current: Callable[[TableApproval], bool],
    audit: Callable[[TableApproval], bool],
    portal_load: PortalLoad,
    budget: CaptureBudget,
) -> TableFacts:
    """Collect a single approved projection. Fail closed; never return a partial batch.

    is_current must check the exact approved scope and its retirement against
    live state, including the identity generation for all members. A policy
    revision alone cannot detect an ID reused during a read transaction.
    A new grant does not revive a retired one. Neither this
    callback nor audit receives the results. Both must explicitly acknowledge.
    The trusted monitor supplies local samples and latches pressure during
    queries via budget.cancelled. Never poll the portal from a batch callback.
    """
    config = dict(config)
    if approval.source_pin != config.get("health_snapshot_pin"):
        raise CaptureUnavailable("CAPTURE_SOURCE_CHANGED")

    def current():
        budget.check()
        if is_current(approval) is not True or time() >= approval.expires_at:
            raise CaptureUnavailable("CAPTURE_DENIED")
        portal_load.check()
        budget.check()

    current()
    with _reserve(approval.source_pin), capture_source(config, budget) as new_view:
        facts = _collect(new_view, approval, current, audit)
    current()
    return facts


def _collect(new_view, approval, current, audit):
    def check_live(*, identities=False):
        current()
        # Never read current authority from the historical observation.
        with new_view() as live:
            _role(live, approval)
            if identities:
                for batch in _batches(approval.members):
                    current()
                    project_tables(live, batch, {})
        current()

    rules = table_registration_checks()
    check_live()
    findings = []
    started = time()
    with new_view() as source:
        _role(source, approval)
        for batch in _batches(approval.members):
            current()
            rows = project_tables(source, batch, rules)
            findings.extend((item.asset_id, rows[item.asset_id]) for item in batch if rows[item.asset_id])
            check_live()
    ended = time()

    # The source transaction has ended before audit. Any DB or policy change
    # during audit must be checked independently before returning to the builder.
    current()
    if audit(approval) is not True:
        raise CaptureUnavailable("CAPTURE_AUDIT_FAILED")
    check_live(identities=True)
    # Recheck on a new connection even when validating the last identity batch
    # took long enough for a concurrent role change to commit.
    check_live()
    return TableFacts(started, ended, len(approval.members), tuple(findings))
