"""Local-only bootstrap for the release's synthetic public_demo directory.

Run under the deployment lock. A trusted operator supplies the decision on
stdin and provisions the independent service credential out of band. No
command accepts an approval, a publication receipt, or an identity override.
"""

from __future__ import annotations

import argparse
import fcntl
import hashlib
import json
import os
import secrets
import sqlite3
import sys
from contextlib import closing
from pathlib import Path
from typing import Literal

from pydantic import Field

from backend.app.application.identity import Identity
from backend.app.authorization.core import AuthorizationService
from backend.app.authorization.repository import DatabaseAuthorizationRepository
from backend.app.contracts.catalog_snapshot import canonical_bytes
from backend.app.contracts.typed_indicator_search import decode_wire
from backend.app.contracts.typed_indicator_snapshot import Wire
from backend.app.db import metric_identity
from backend.app.db.facade import clear_engine_cache, get_db_profile, resolve_db_profile_name
from backend.app.db.reviewed_admission import (
    DEMO_FILE, LEGACY_FILE, DemoAdmission, demo_grants, read_review, verify_demo_projection, verify_demo_rows,
)
from backend.app.security.machine_policy import MachineError, private_dir, private_fd, private_read
from backend.app.services import indicator_admission as control
from backend.app.services.indicator_retrieval import _config, _token
from backend.app.services.typed_indicator_projection import (
    MAX_TYPED_BYTES, ReviewedProjection, TypedIndicatorProjection, policy_binding,
)
from backend.app.settings import load_runtime_env
from .sqlite_maintenance import canonical, database_identity, reject_metric_identity, sidecars


class Setup(Wire):
    deployment: DemoAdmission
    users: list[str] = Field(min_length=1, max_length=32)
    purposes: list[Literal["ask", "development"]] = Field(min_length=1, max_length=2)


def require(ok, code):
    if not ok:
        raise MachineError(code)


def _binding(request, physical):
    return hashlib.sha256(canonical_bytes([request.wire(), list(physical)])).hexdigest().encode("ascii")


def _preflight(target, request, *, resume=False):
    deployment = request.deployment
    service = _config()
    require(resolve_db_profile_name() == "public_demo" and service.typed_external_enabled
            and service.retrieval_mode == "external" and deployment.serviceUrl == service.service_url.rstrip("/"),
            "DEMO_TARGET_MISMATCH")
    config = get_db_profile("public_demo")
    require(config["type"] == "sqlite" and Path(config["database"]) == canonical(target),
            "DEMO_TARGET_MISMATCH")
    physical = database_identity(target)
    sidecars(target)
    require(deployment.buildCertificate != deployment.queryCertificate, "DISTINCT_CERTIFICATES_REQUIRED")
    require(len(set(request.users)) == len(request.users) and deployment.workloadId not in request.users
            and len(set(request.purposes)) == len(request.purposes), "DEMO_INVALID_AUDIENCE")
    service_auth = AuthorizationService(DatabaseAuthorizationRepository())
    # A later operator decision supersedes the initial list. Never require
    # permissions from an account that is no longer part of the grant.
    users = request.users
    if config.get("metric_identity_dir"):
        root = canonical(control.directory())
        if os.path.lexists(root / "setup.completed"):
            users = []
    for username in [deployment.workloadId, *users]:
        identity = Identity(role="", user=username)
        require(username == username.strip() and 1 <= len(username) <= 128
                and {"metadata:read", "asset:read", "indicator:read"}.issubset(service_auth.get_permissions(identity)),
                "DEMO_SUBJECT_FORBIDDEN")
    with closing(sqlite3.connect(target.as_uri() + "?mode=ro", uri=True)) as db:
        db.execute("BEGIN")
        items, *_ = verify_demo_rows(db)
        installed = db.execute("SELECT 1 FROM sqlite_schema WHERE name='p_machine_metric_generation'").fetchone()
        if installed:
            require(config.get("metric_identity_dir"), "DEMO_IDENTITY_MISMATCH")
            identities = canonical(Path(config["metric_identity_dir"]))
            try:
                metric_identity.verify_catalog(identities, target, deployment.catalogId, db)
            except FileNotFoundError:
                # Only finish publishing a generation committed by this exact
                # unfinished enrollment. Never recreate a missing live marker.
                if (not resume or os.path.lexists(root / "setup.completed")
                        or os.path.lexists(root / "projection.json")
                        or private_read(root / "setup.pending", 64) != _binding(request, physical)):
                    raise
                [(generation,)] = db.execute(metric_identity.GENERATION + " LIMIT 2")
                metric_identity.registered_generation(identities, target, generation, deployment.catalogId, pending=True)
        else:
            reject_metric_identity(db)
        require(db.execute("PRAGMA quick_check").fetchall() == [("ok",)], "DEMO_INTEGRITY_FAILED")
    require(database_identity(target) == physical, "DEMO_IDENTITY_MISMATCH")
    return config, physical, bool(installed), len(items)


def _register_projection(root, config, deployment, target, identities, *, initial):
    path = root / "projection.json"
    prior = None
    if os.path.lexists(path):
        prior = TypedIndicatorProjection(config, catalog_id=deployment.catalogId, policy_file=path).policy(
            deployment.workloadId)
    elif not initial:
        raise MachineError("DEMO_PROJECTION_MISSING")
    with closing(sqlite3.connect(target.as_uri() + "?mode=ro", uri=True)) as db:
        db.execute("BEGIN")
        metric_identity.verify_catalog(identities, target, deployment.catalogId, db)
        rows = verify_demo_rows(db)
        ledger = dict(db.execute("SELECT indicator_pk,metric_id FROM p_machine_metric_id "
                                 "WHERE indicator_pk IS NOT NULL LIMIT ?", (len(rows[0]) + 1,)))
        policy = ReviewedProjection(
            catalogId=deployment.catalogId, workloadId=deployment.workloadId,
            scopeKey=prior.scopeKey if prior else secrets.token_hex(32),
            revision=prior.revision if prior else 1, **demo_grants(db, ledger, rows=rows),
        )
        verify_demo_projection(db, identities, policy, standard=True)
    if prior == policy:
        return False
    if prior:
        require(control.grant_scope(policy) == control.grant_scope(prior), "DEMO_SCOPE_CHANGED")
        policy = policy.model_copy(update={"revision": prior.revision + 1})
    raw = canonical_bytes(policy.model_dump(mode="json"))
    require(len(raw) <= MAX_TYPED_BYTES, "SNAPSHOT_LIMIT")
    if prior:
        staging = root / (".projection-" + secrets.token_hex(12))
        metric_identity.write_exclusive(staging, raw)
        os.replace(staging, path)
        with metric_identity.closing_fd(os.open(root, os.O_DIRECTORY | os.O_RDONLY)) as fd:
            os.fsync(fd)
    else:
        metric_identity.write_exclusive(path, raw)
    return True


def run(action, target, request):
    config, physical, installed, count = _preflight(target, request, resume=action == "setup")
    if action == "plan":
        return dict(status="PLAN", registered=installed, entities=count)
    require(action in ("setup", "refresh") and config.get("metric_identity_dir"), "DEMO_CONFIG_REQUIRED")
    root = canonical(control.directory())
    identities = canonical(Path(config["metric_identity_dir"]))
    private_dir(root)
    private_dir(identities)
    require(root != identities and not any(os.path.lexists(root / name) for name in (
        LEGACY_FILE, "approval.json", "last-approval.json",
    )), "DEMO_MIXED_ADMISSION")
    require(_token(root), "DISTINCT_TOKEN_REQUIRED")
    deployment = request.deployment
    with os.fdopen(private_fd(root / "setup.lock", os.O_CREAT | os.O_RDWR), "rb") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        pending = root / "setup.pending"
        completed = root / "setup.completed"
        initial = not os.path.lexists(completed)
        require(database_identity(target) == physical, "DEMO_IDENTITY_MISMATCH")
        if initial:
            require(action == "setup", "DEMO_CONFIG_REQUIRED")
            binding = _binding(request, physical)
            if os.path.lexists(pending):
                require(private_read(pending, 64) == binding, "DEMO_BINDING_CHANGED")
            else:
                require(not control.managed(root) and not os.path.lexists(root / "projection.json"),
                        "DEMO_CONFIG_REQUIRED")
                metric_identity.write_exclusive(pending, binding)
            if not os.path.lexists(root / DEMO_FILE):
                metric_identity.write_exclusive(root / DEMO_FILE, canonical_bytes(deployment.wire()))
        else:
            require(installed and not os.path.lexists(pending) and control._read_state(root)[0],
                    "DEMO_IDENTITY_MISMATCH")
        require(read_review(root) == deployment.wire(), "DEMO_BINDING_CHANGED")
        if initial:
            if not installed:
                require(not os.path.lexists(root / "projection.json")
                        and all(p.name == "metric-writers.lock" for p in identities.iterdir()),
                        "DEMO_IDENTITY_MISMATCH")
            clear_engine_cache()
            with os.fdopen(private_fd(identities / "metric-writers.lock", os.O_RDWR | os.O_CREAT), "rb") as writers:
                fcntl.flock(writers, fcntl.LOCK_EX | fcntl.LOCK_NB)
                metric_identity.enroll(target, identities, deployment.catalogId)
        changed = _register_projection(root, config, deployment, target, identities, initial=initial)
        if initial:
            part = control.Partition.read(root)
            # Always use the initial sequence. A stale retry cannot undo a
            # narrower grant, an account retirement or an explicit revocation.
            with control._transaction(root) as db:
                sequence = control._state(db)[0]
            if not sequence:
                control.decide(dict(preview=control._preview_id(0, part), users=request.users,
                                    purposes=request.purposes), actor="deployment/" + deployment.decisionRef)
            os.replace(pending, completed)
            with metric_identity.closing_fd(os.open(root, os.O_DIRECTORY | os.O_RDONLY)) as fd:
                os.fsync(fd)
        part, sequence, revision, grant, receipt = control.current(published=False)
        for user in list(grant["users"]):
            control.verify_user(part, sequence, revision, grant, receipt, user)
        require(control._read_state(root)[0] == sequence and database_identity(target) == physical,
                "DEMO_BINDING_CHANGED")
        return dict(status="INITIALIZED" if initial else "UPDATED" if changed else "NO_CHANGE",
                    entities=len(part.observations), scopeId=policy_binding(part.policy, part.subject)[0],
                    authorizationRevision=revision, purposes=grant["purposes"], accounts=len(grant["users"]),
                    published=receipt is not None)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=["plan", "setup", "refresh"])
    parser.add_argument("--database", type=Path, required=True)
    args = parser.parse_args()
    try:
        load_runtime_env()
        raw = sys.stdin.buffer.read(16385)
        require(len(raw) <= 16384, "DEMO_INPUT_LIMIT")
        result = run(args.action, args.database, Setup.model_validate(decode_wire(raw)))
        print(json.dumps(result))
        return 0
    except MachineError as exc:
        reason = exc.code
    except control.Denied:
        reason = "DEMO_AUTHORIZATION_REQUIRED"
    except (control.Stale, FileNotFoundError):
        reason = "DEMO_BINDING_UNVERIFIED"
    except Exception:
        reason = "DEMO_PRECONDITION_FAILED"
    print(json.dumps(dict(status="BLOCKED", reason=reason)))
    return 3


if __name__ == "__main__":
    raise SystemExit(main())
