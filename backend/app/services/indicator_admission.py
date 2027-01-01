"""Opt-in, online admission for one registered file-backed demonstration partition.

The deployment binding and projection are private operator inputs. The
portal owns scope decisions, one-use tickets and publication history outside
the replaceable application database. Neither a session nor a service token
can authorize an export or revive a retired generation.
"""
from __future__ import annotations

import hashlib
import hmac
import os
import secrets
import sqlite3
import time
from contextlib import closing, contextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import Literal

from pydantic import Field

from ..application.identity import Identity
from ..contracts.open_catalog import MAX_METRIC_SOURCES
from ..contracts.catalog_snapshot import canonical_bytes, content_hash
from ..contracts.typed_indicator_search import Publication, chunk_parts, decode_wire
from ..contracts.typed_indicator_snapshot import Digest, Wire, data_revision
from ..db.facade import get_db_profile, resolve_db_profile_name
from ..db.reviewed_admission import DEMO_FILE, LEGACY_FILE, DemoContentChanged, grant_scope, read_review
from ..security.machine_policy import private_fd, private_read
from ..settings import get_indicator_search_dir
from .typed_indicator_projection import ReviewedProjection, TypedIndicatorProjection, policy_binding
from .catalog_snapshot_service import SnapshotError

PROTOCOL = "indicator-admission/1"
# All admitted demo indicators require at least one source. This is also
# bounded by the total grant budget, the live capture deadline and byte size.
MAX_LIVE_BYTES = 1024 * 1024


class Denied(Exception):
    """A user, purpose or ticket is outside the current grant."""


class Stale(Exception):
    """A verified binding no longer matches the active generation."""


class Decision(Wire):
    preview: Digest
    users: list[str] = Field(max_length=32)
    purposes: list[Literal["ask", "development"]] = Field(max_length=2)


class Challenge(Wire):
    protocol: Literal["indicator-admission/1"]
    phase: Literal["recall", "rank", "deliver"]
    ticket: Digest
    indexGeneration: Digest
    authorizationRevision: Digest
    requestDigest: Digest


def directory():
    location = get_indicator_search_dir()
    if not location:
        raise FileNotFoundError()
    return Path(location)


def managed(root):
    # A missing review can never downgrade an already managed installation.
    markers = DEMO_FILE, LEGACY_FILE, "admission.sqlite3", "setup.pending", "setup.completed"
    return any(os.path.lexists(root / name) for name in markers) or any(root.glob("admission-[0-9]*"))


@contextmanager
def _transaction(root):
    path = root / "admission.sqlite3"
    os.close(private_fd(path, os.O_RDWR | os.O_CREAT))
    with closing(sqlite3.connect(path, timeout=3)) as db, db:
        db.execute("PRAGMA trusted_schema=OFF")
        db.execute("BEGIN IMMEDIATE")
        db.execute("CREATE TABLE IF NOT EXISTS history (sequence INTEGER PRIMARY KEY, at INTEGER, "
                   "actor TEXT, action TEXT, revision TEXT, generation TEXT, decision BLOB, receipt BLOB)")
        db.execute("CREATE UNIQUE INDEX IF NOT EXISTS published ON history(generation) WHERE action='publish'")
        db.execute("CREATE TABLE IF NOT EXISTS tickets (key TEXT PRIMARY KEY, generation TEXT, revision TEXT, "
                   "digest TEXT, username TEXT, purpose TEXT, phase TEXT, expires REAL)")
        db.execute("CREATE TABLE IF NOT EXISTS leases (snapshot TEXT PRIMARY KEY, revision TEXT, expires REAL)")
        before = _state(db)
        _verify_anchor(root, before)
        yield db
        after = _state(db)
        if after[0] != before[0]:
            fd = private_fd(root / f"admission-{after[0]}", os.O_WRONLY | os.O_CREAT | os.O_EXCL)
            with os.fdopen(fd, "wb") as output:
                output.write(_checkpoint(after))
                output.flush()
                os.fsync(fd)
            directory_fd = os.open(root, os.O_RDONLY)
            try:
                os.fsync(directory_fd)
            finally:
                os.close(directory_fd)


def _verify_anchor(root, before):
    # Anchor each committed decision outside the SQLite file. A restored
    # pre-revocation database or interrupted commit requires reconciliation.
    if before[0]:
        marker = root / f"admission-{before[0]}"
        if private_read(marker, 64) != _checkpoint(before):
            raise Stale()
    if os.path.lexists(root / f"admission-{before[0] + 1}"):
        raise Stale()


def _read_state(root):
    path = root / "admission.sqlite3"
    os.close(private_fd(path, os.O_RDONLY))
    with closing(sqlite3.connect(path.as_uri() + "?mode=ro", uri=True, timeout=3)) as db:
        db.execute("PRAGMA trusted_schema=OFF")
        db.execute("BEGIN")
        state = _state(db)
        _verify_anchor(root, state)
        return state


def maintenance_binding(root):
    """Pin durable decisions, including revocation, without creating a missing ledger."""
    if os.path.lexists(root / "setup.pending"):
        raise Stale()
    installation = private_read(root / "setup.completed", 64)
    state = _read_state(root)
    if len(installation) != 64 or not state[0]:
        raise Stale()
    return hashlib.sha256(installation + _checkpoint(state)).hexdigest()


def _checkpoint(state):
    sequence, revision, decision, receipt = state
    return content_hash([sequence, revision, decision, receipt.wire() if receipt else None]).encode()


def _state(db):
    row = db.execute("SELECT sequence,revision,decision,receipt FROM history ORDER BY sequence DESC LIMIT 1").fetchone()
    if not row:
        return 0, "", {}, None
    return row[0], row[1], decode_wire(row[2]), Publication.model_validate(decode_wire(row[3])) if row[3] else None


def _record(db, actor, action, revision, decision, receipt=None, *, generation=None):
    db.execute("INSERT INTO history(at,actor,action,revision,generation,decision,receipt) VALUES(?,?,?,?,?,?,?)",
               (int(time.time()), actor, action, revision, receipt.indexGeneration if receipt else generation,
                canonical_bytes(decision), canonical_bytes(receipt.wire()) if receipt else None))
    db.execute("DELETE FROM tickets")
    db.execute("DELETE FROM leases")


def _retire(root, sequence, reason):
    with _transaction(root) as db:
        current, revision, decision, receipt = _state(db)
        if sequence == current and decision:
            _record(db, "system", reason, revision, {}, generation=receipt.indexGeneration if receipt else None)


def _config():
    from .indicator_retrieval import _config as current
    return current()


def verify_demo_projection(db, directory, policy, *, standard=False):
    from ..db.reviewed_admission import verify_demo_projection as verify
    verify(db, directory, policy, standard=standard)


def _account(config, username):
    with closing(sqlite3.connect(Path(config["database"]).as_uri() + "?mode=ro", uri=True)) as db:
        rows = db.execute("SELECT id,username,role,session_version,created_at FROM p_admin_user WHERE username=?",
                          (username,)).fetchall()
    if len(rows) != 1 or rows[0][1] != username:
        raise Denied()
    return rows[0]


@dataclass
class Partition:
    root: Path
    review: dict
    config: dict
    url: str
    projection: TypedIndicatorProjection
    policy: ReviewedProjection
    subject: dict
    observations: tuple
    binding: str

    @classmethod
    def read(cls, root):
        review = read_review(root)
        profile = resolve_db_profile_name()
        config = get_db_profile(profile)
        if profile != review["profile"] or config["type"] != "sqlite" or not config.get("metric_identity_dir"):
            raise Stale()
        service = _config()
        if not service.typed_external_enabled:
            raise Stale()
        url = service.service_url.rstrip("/")
        if review.get("mode") and (service.retrieval_mode != "external" or review["serviceUrl"] != url):
            raise Stale()
        projection = TypedIndicatorProjection(config, catalog_id=review["catalogId"],
                                              policy_file=root / "projection.json")
        policy = projection.policy(review["workloadId"])
        if len(policy.metrics) > MAX_METRIC_SOURCES:
            raise SnapshotError("SNAPSHOT_LIMIT")
        if not policy.metrics or any(
            not {"code", "name"} <= set(item.attributes) for item in policy.metrics
        ):
            raise Stale()
        with closing(sqlite3.connect(Path(config["database"]).as_uri() + "?mode=ro", uri=True)) as db:
            db.execute("BEGIN")
            verify_demo_projection(db, Path(config["metric_identity_dir"]), policy,
                                   standard=review.get("mode") == "public-demo/1")
        issuer = Identity(user=policy.workloadId, role="")
        subject = projection.subject(issuer, 5)
        records, coverage = projection.capture_with_sources(
            policy, issuer=issuer, subject=subject, timeout=5,
            max_documents=MAX_METRIC_SOURCES, max_bytes=MAX_LIVE_BYTES,
        )
        if coverage != "complete" or len(records) != len(policy.metrics):
            raise Stale()
        # Scope includes stable identities and dependency edges. Reviewed value
        # digests and registration revisions bind each publication separately.
        scope = grant_scope(policy)
        binding = content_hash([review, url, subject, scope, _account(config, issuer.user)])
        return cls(root, review, config, url, projection, policy, subject, tuple(records), binding)

    def user(self, username, role=None):
        if not username or username == self.policy.workloadId:
            raise Denied()
        account = _account(self.config, username)
        if role is not None and account[2] != role:
            raise Denied()
        identity = Identity(user=username, role=account[2])
        subject = self.projection.subject(identity, 5)
        records, coverage = self.projection.capture_with_sources(
            self.policy, issuer=identity, subject=subject, timeout=5,
            max_documents=MAX_METRIC_SOURCES, max_bytes=MAX_LIVE_BYTES,
        )
        if (coverage != "complete" or tuple(records) != self.observations
                or self.projection.subject(identity, 5) != subject or account != _account(self.config, username)):
            raise Denied()
        return content_hash([account, subject])

    def check(self, receipt):
        binding = receipt.binding
        entities = [item.entity for item in self.observations]
        if ((binding.catalogId, binding.workloadId) != (self.policy.catalogId, self.policy.workloadId)
                or (binding.scopeId, binding.policyRevision) != policy_binding(self.policy, self.subject)
                or receipt.modelRevision != self.review["modelRevision"]
                or receipt.coverageByType.indicator != "complete" or receipt.entityCount != len(entities)
                or receipt.chunkCount != sum(len(chunk_parts(entity)) for entity in entities)
                or data_revision(binding.wire(), "complete", entities) != binding.dataRevision):
            raise Stale()


def _preview_id(sequence, partition):
    return content_hash([sequence, partition.binding if partition else None])


def _published_at(db, receipt):
    from datetime import UTC, datetime

    if not receipt:
        return {}
    row = db.execute("SELECT at FROM history WHERE action='publish' AND generation=?",
                     (receipt.indexGeneration,)).fetchone()
    if not row:
        raise Stale()
    return dict(publishedAt=datetime.fromtimestamp(row[0], UTC).isoformat(),
                entityCount=receipt.entityCount, chunkCount=receipt.chunkCount)


def preview():
    empty = dict(users=[], purposes=[], metrics=[], tables=[])
    try:
        root = directory()
    except FileNotFoundError:
        return dict(status="unconfigured", **empty)
    if not managed(root):
        return dict(status="review_required", **empty)
    with _transaction(root) as db:
        sequence, _, grant, receipt = _state(db)
        publication = _published_at(db, receipt)
    try:
        part = Partition.read(root)
        if grant and grant["binding"] != part.binding:
            raise Stale()
        if receipt:
            try:
                part.check(receipt)
            except Stale:
                _withdraw(root, sequence)
                return {**preview(), "indexReason": "stale"}
    except Exception:
        # Offer revocation even if the origin is offline or the target changed.
        # This token cannot authorize a new binding or update any live grant.
        if grant:
            empty.update(preview=_preview_id(sequence, None), users=sorted(grant["users"]),
                         purposes=grant["purposes"])
        return dict(status="unavailable", **empty)
    attributes = {item.metricId: sorted(item.attributes) for item in part.policy.metrics}
    return dict(
        status="published" if receipt else "authorized" if grant else "pending",
        preview=_preview_id(sequence, part), serviceUrl=part.url, catalogId=part.policy.catalogId,
        users=sorted(grant.get("users", {})), purposes=grant.get("purposes", []),
        metrics=[dict(code=row.entity.code, name=row.entity.name, attributes=attributes[row.entity.ref.entityId])
                 for row in part.observations],
        tables=[dict(name=table.name, fields=[field.name for field in table.fields]) for table in part.policy.tables],
        **({"indexGeneration": receipt.indexGeneration, **publication} if receipt else {}),
    )


def decide(payload, *, actor):
    decision = Decision.model_validate(payload)
    users, purposes = decision.users, decision.purposes
    if (bool(users) != bool(purposes) or len(set(users)) != len(users) or len(set(purposes)) != len(purposes)
            or any(len(user) > 128 or not user.strip() or user != user.strip() for user in users)):
        raise Denied()
    root = directory()
    if not managed(root):
        raise Denied()
    if not users:
        with _transaction(root) as db:
            sequence, _, prior, _ = _state(db)
            if prior and decision.preview in (_preview_id(sequence, None), content_hash([sequence, prior["binding"]])):
                _record(db, actor, "revoke", secrets.token_hex(32), {})
            else:
                raise Stale()
        return preview()
    part = Partition.read(root)
    grant = dict(binding=part.binding, users={user: part.user(user) for user in users},
                 purposes=sorted(purposes))
    with _transaction(root) as db:
        sequence, _, prior, _ = _state(db)
        if decision.preview != _preview_id(sequence, part) or (prior and prior["binding"] != part.binding):
            raise Stale()
        if prior != grant:
            _record(db, actor, "authorize", secrets.token_hex(32), grant)
    return preview()


def _withdraw(root, sequence):
    with _transaction(root) as db:
        state, revision, grant, receipt = _state(db)
        if state == sequence and receipt:
            _record(db, "system", "content_changed", revision, grant, generation=receipt.indexGeneration)


def current(*, published=True):
    root = directory()
    with _transaction(root) as db:
        sequence, revision, decision, receipt = _state(db)
    if not decision:
        raise Denied()
    if published and not receipt:
        raise FileNotFoundError()
    try:
        part = Partition.read(root)
        if decision["binding"] != part.binding:
            raise Stale()
    except (OSError, sqlite3.OperationalError) as error:
        if isinstance(error, FileNotFoundError):
            _retire(root, sequence, "binding_lost")
            raise Stale() from None
        raise
    except DemoContentChanged:
        # Only the trusted release values changed. A concurrent reader must
        # reject the old publication without cancelling the operator's scope.
        _withdraw(root, sequence)
        raise Stale() from None
    except SnapshotError as error:
        if error.code in {"CAPTURE_TIMEOUT", "SNAPSHOT_UNAVAILABLE"}:
            raise
        _retire(root, sequence, "authority_changed")
        raise Stale() from None
    except Exception:
        _retire(root, sequence, "binding_failed")
        raise Stale() from None
    if receipt:
        try:
            part.check(receipt)
        except Stale:
            _withdraw(root, sequence)
            if published:
                raise
            return current(published=False)
    with _transaction(root) as db:
        if _state(db)[0] != sequence:
            raise Stale()
    return part, sequence, revision, decision, receipt


def bind_export(lease, revision):
    root = directory()
    with _transaction(root) as db:
        _, current_revision, grant, _ = _state(db)
        if current_revision != revision or not grant:
            raise Denied()
        db.execute("DELETE FROM leases WHERE expires<=?", (time.time(),))
        db.execute("INSERT INTO leases VALUES(?,?,?)",
                   (lease.binding["snapshotId"], revision, lease.expires_at.timestamp()))


def check_export(snapshot):
    part, sequence, revision, _, _ = current(published=False)
    with _transaction(part.root) as db:
        if _state(db)[0] != sequence or not db.execute(
            "SELECT 1 FROM leases WHERE snapshot=? AND revision=? AND expires>?",
            (snapshot, revision, time.time()),
        ).fetchone():
            raise Denied()
    return part, sequence, revision


def accept(service, receipt, proof):
    binding = receipt.binding
    part, sequence, revision = check_export(binding.snapshotId)
    part.check(receipt)
    with _transaction(part.root) as db:
        _, _, decision, _ = _state(db)
    if not decision or not decision["purposes"] or not decision["users"]:
        raise Denied()
    for username, fingerprint in decision["users"].items():
        if part.user(username) != fingerprint:
            raise Denied()
    manifest = service.confirm_manifest(
        catalog_id=binding.catalogId, scope_id=binding.scopeId, snapshot_id=binding.snapshotId,
        workload_id=binding.workloadId, proof=proof,
    )
    if (manifest["binding"] != binding.wire() or manifest["entityCount"] != receipt.entityCount
            or manifest["coverageByType"] != receipt.coverageByType.wire()):
        raise Stale()
    with _transaction(part.root) as db:
        state, _, grant, _ = _state(db)
        if state != sequence or not db.execute(
            "SELECT 1 FROM leases WHERE snapshot=? AND revision=? AND expires>?",
            (binding.snapshotId, revision, time.time()),
        ).fetchone():
            raise Denied()
        _record(db, binding.workloadId, "publish", revision, grant, receipt)
    return dict(protocol=PROTOCOL, indexGeneration=receipt.indexGeneration, authorizationRevision=revision)


def publication_status(*, read_only=False):
    if read_only:
        root = directory()
        sequence, revision, grant, receipt = _read_state(root)
        if not grant:
            raise Denied()
        if not receipt:
            raise FileNotFoundError()
        part = Partition.read(root)
        if grant["binding"] != part.binding:
            raise Denied()
        part.check(receipt)
        if _read_state(root)[0] != sequence:
            raise Stale()
    else:
        _, _, revision, _, receipt = current()
    return dict(protocol=PROTOCOL, indexGeneration=receipt.indexGeneration, authorizationRevision=revision)


def verify_user(part, sequence, revision, grant, receipt, username):
    """Retire an observed invalid subject in both reads and maintenance."""
    try:
        if part.user(username) != grant["users"][username]:
            raise Denied()
    except (sqlite3.OperationalError, OSError):
        raise
    except Exception as error:
        if isinstance(error, SnapshotError) and error.code in {"CAPTURE_TIMEOUT", "SNAPSHOT_UNAVAILABLE"}:
            raise
        # Observed account revocation cannot be undone by restoring old values.
        with _transaction(part.root) as db:
            if _state(db)[0] == sequence:
                del grant["users"][username]
                _record(db, "system", "subject_revoked", revision, grant if grant["users"] else {},
                        receipt if grant["users"] else None)
        raise Denied() from None


def authorized(identity, purpose):
    part, sequence, revision, grant, receipt = current()
    if purpose not in grant["purposes"] or identity.user not in grant["users"]:
        raise Denied()
    verify_user(part, sequence, revision, grant, receipt, identity.user)
    if identity.role and _account(part.config, identity.user)[2] != identity.role:
        raise Denied()
    with _transaction(part.root) as db:
        if _state(db)[0] != sequence:
            raise Denied()
    return part, revision, receipt


def ticket(identity, purpose, generation, body):
    part, revision, receipt = authorized(identity, purpose)
    if receipt.indexGeneration != generation:
        raise Denied()
    nonce = secrets.token_hex(32)
    with _transaction(part.root) as db:
        _, live_revision, grant, live = _state(db)
        if live != receipt or live_revision != revision or identity.user not in grant["users"]:
            raise Denied()
        db.execute("DELETE FROM tickets WHERE expires<=?", (time.time(),))
        db.execute("INSERT INTO tickets VALUES(?,?,?,?,?,?,?,?)", (
            hashlib.sha256(nonce.encode()).hexdigest(), generation, revision, hashlib.sha256(body).hexdigest(),
            identity.user, purpose, "recall", time.time() + 30,
        ))
    return nonce


def challenge(request):
    key = hashlib.sha256(request.ticket.encode()).hexdigest()
    parameters = (key, request.indexGeneration, request.authorizationRevision, request.requestDigest, request.phase)
    root = directory()
    condition = "key=? AND generation=? AND revision=? AND digest=? AND phase=? AND expires>?"
    with _transaction(root) as db:
        row = db.execute("SELECT username,purpose FROM tickets WHERE " + condition,
                         (*parameters, time.time())).fetchone()
    if not row:
        raise Denied()
    _, revision, receipt = authorized(Identity(user=row[0], role=""), row[1])
    if revision != request.authorizationRevision or receipt.indexGeneration != request.indexGeneration:
        raise Denied()
    with _transaction(root) as db:
        if request.phase == "deliver":
            result = db.execute("DELETE FROM tickets WHERE " + condition, (*parameters, time.time()))
        else:
            phase = "rank" if request.phase == "recall" else "deliver"
            result = db.execute("UPDATE tickets SET phase=? WHERE " + condition, (phase, *parameters, time.time()))
        if result.rowcount != 1:
            raise Denied()
    return request.wire()


def delivery_binding():
    """Capture only a local generation marker. Ordinary catalog asks never go online here."""
    if not get_indicator_search_dir() or not managed(directory()):
        return None
    try:
        from ..contracts.rag_search import resolve_retrieval_mode
        if resolve_retrieval_mode(_config()) != "external":
            return None
        _, revision, _, receipt = _read_state(directory())
        return revision, receipt.indexGeneration if receipt else None
    except Exception:
        return "", None


def references(identity, purpose, session, binding=None):
    from ..settings import get_session_secret
    if not session or not identity or not identity.user:
        raise Denied()
    part, revision, receipt = authorized(identity, purpose)
    if binding is not None and binding != (revision, receipt.indexGeneration):
        raise Denied()
    prefix = ["indicator-evidence/1", session, identity.user, purpose, revision, receipt.indexGeneration]
    return {
        row.entity.code: hmac.digest(get_session_secret().encode(),
                                     canonical_bytes([*prefix, row.entity.ref.entityId, row.entity.code]),
                                     "sha256").hex()
        for row in part.observations
    }


def validate_delivery(data, identity, purpose, binding, session):
    """Attach session-bound locators only to the verified final answer."""
    def visit(node):
        if isinstance(node, list):
            for item in node:
                yield from visit(item)
        elif isinstance(node, dict):
            if node.get("assetType") == "indicator" and node.get("source") == "dap_catalog":
                yield node
            else:
                for value in node.values():
                    yield from visit(value)

    try:
        response = data.get("data", {}).get("response", {})
        citations = list(visit(response))
        if not citations and "development" not in response:
            return True
        if delivery_binding() != binding:
            return False
        if binding is None:
            return True
        refs = references(identity, purpose, session, binding)
        for row in citations:
            row["indicatorReference"] = refs[row["assetId"]]
        return True
    except Exception:
        return False
