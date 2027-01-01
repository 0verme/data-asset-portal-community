"""Reviewed, in-place maintenance for the fixed public Demo seed.

This module cannot register a catalog, approve a projection, restore a
protected table or issue a query grant. Never install a copy as the live DB.
"""

from __future__ import annotations

import fcntl
import hashlib
import json
import os
import sqlite3
from contextlib import closing, contextmanager
from dataclasses import dataclass
from pathlib import Path

from sqlite_maintenance import IDENTITY_ERROR, Refused, canonical, database_identity, sidecars


def _digest(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, ensure_ascii=False).encode()).hexdigest()


def _location(directory):
    info = canonical(directory).stat()
    return info.st_dev, info.st_ino


@dataclass(frozen=True)
class RegisteredDemo:
    target: Path
    identities: Path
    search: Path
    proof: str

    @classmethod
    def from_config(cls, config):
        """Missing evidence must never select the unregistered replacement path."""
        from backend.app.settings import get_indicator_search_dir

        if not config.get("metric_identity_dir"):
            from backend.app.services.indicator_admission import managed

            location = get_indicator_search_dir()
            if location and managed(Path(location)):
                raise Refused(IDENTITY_ERROR)
            return None
        try:
            if not get_indicator_search_dir():
                raise Refused(IDENTITY_ERROR)
            pending = cls(canonical(Path(config["database"])), canonical(Path(config["metric_identity_dir"])),
                          canonical(Path(get_indicator_search_dir())), "")
            with closing(sqlite3.connect(pending.target.as_uri() + "?mode=ro", uri=True)) as db:
                db.execute("BEGIN")
                proof = pending._inspect(db)
            return cls(pending.target, pending.identities, pending.search, proof)
        except Refused:
            raise
        except Exception:
            raise Refused(IDENTITY_ERROR) from None

    def _inspect(self, db):
        from backend.app.application.identity import Identity
        from backend.app.db.business_identity_schema import business_history
        from backend.app.db.health_identity import FENCES
        from backend.app.db.metric_identity import GENERATION, verify_catalog
        from backend.app.db.reviewed_admission import read_review, verify_demo_projection
        from backend.app.security.machine_policy import MachineError
        from backend.app.services.typed_indicator_projection import TypedIndicatorProjection
        from demo.seed_loader import ADMIN_USER
        from werkzeug.security import check_password_hash

        physical = database_identity(canonical(self.target))
        sidecars(self.target)
        review = read_review(self.search)
        catalog = review["catalogId"]
        workload = review["workloadId"]
        # Backup validation always checks the external anchor against the live
        # file. A backup's own inode is never accepted or enrolled.
        verify_catalog(self.identities, self.target, catalog, db)
        tuple(business_history(db, db))  # Reject a partial opt-in installation.
        fences = dict(db.execute("SELECT name,sql FROM sqlite_schema WHERE type='trigger' "
                                 "AND (name GLOB 'health_*' OR tbl_name='p_health_binding')"))
        if (fences or db.execute("SELECT 1 FROM p_health_binding LIMIT 1").fetchone()) and fences != FENCES:
            raise Refused("governance identity protection is incomplete")
        config = {"database": str(self.target), "metric_identity_dir": str(self.identities), "type": "sqlite"}
        projection = TypedIndicatorProjection(config, catalog_id=catalog, policy_file=self.search / "projection.json")
        policy = projection.policy(workload)
        try:
            verify_demo_projection(db, self.identities, policy, standard=review.get("mode") == "public-demo/1")
        except MachineError:
            raise Refused("reviewed metric projection changed or retired") from None
        user_id, role, version, created = db.execute(
            "SELECT id,role,session_version,created_at FROM p_admin_user WHERE username=?", (workload,)
        ).fetchone()
        subject = projection.subject(Identity(user=workload, role=role), 5)
        admin = db.execute("SELECT password_hash FROM p_admin_user WHERE username=?",
                           (ADMIN_USER["username"],)).fetchone()
        if admin and check_password_hash(admin[0], ADMIN_USER["password"]):
            raise Refused("the public Demo cannot use the default Community admin credential")
        if database_identity(canonical(self.target)) != physical:
            raise Refused("authorized database was replaced")
        proof = [physical, _location(self.identities), _location(self.search),
                 db.execute(GENERATION).fetchone(), review, policy.model_dump(mode="json"),
                 user_id, role, version, created, sorted(subject["permissions"])]
        if review.get("mode") == "public-demo/1":
            from backend.app.services.indicator_admission import maintenance_binding

            proof.append(maintenance_binding(self.search))
        return _digest(proof)

    def verify(self, db):
        if self._inspect(db) != self.proof:
            raise Refused("registered catalog, workload or review changed")

    @contextmanager
    def writer(self):
        from backend.app.security.machine_policy import private_fd

        fd = private_fd(self.identities / "metric-writers.lock", os.O_CREAT | os.O_RDWR)
        with os.fdopen(fd, "rb") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            with closing(sqlite3.connect(self.target.as_uri() + "?mode=rw", uri=True)) as db, db:
                db.execute("PRAGMA foreign_keys=ON")
                db.execute("BEGIN IMMEDIATE")
                self.verify(db)
                yield db
                self.verify(db)
                if db.execute("PRAGMA foreign_key_check").fetchone():
                    raise Refused("in-place reset failed foreign key checks")


# Entire linked groups are preserved when a member has a durable binding.
# Tables omitted here are always protected, including all source and history
# tables, authorization state, encrypted settings, usage and account secrets.
_GROUPS = (
    ("p_account_activity",),
    ("p_root_category", "p_root_item"),
    ("p_report_asset",),
    ("p_api_asset", "p_api_param", "p_api_response_field", "p_api_relation"),
    ("p_push_system", "p_push_job", "p_push_job_field"),
    ("p_upstream_system", "p_upstream_unload_time", "p_field_mapping_table", "p_field_mapping_field"),
)


def _mutable(db):
    protected = {name for name, in db.execute("SELECT tbl_name FROM sqlite_schema WHERE type='trigger'")}
    links = {kind for kind, in db.execute("SELECT DISTINCT asset_type FROM p_governance_todo_asset")}
    if "api" in links:
        protected.update(("p_api_asset", "p_push_system"))
    if "report" in links:
        protected.update(("p_report_asset", "p_api_asset"))
    if db.execute("SELECT 1 FROM p_mapping_reference LIMIT 1").fetchone():
        protected.add("p_field_mapping_field")
    # An API whose identity is retained may still refer to downstream systems.
    if "p_api_asset" in protected:
        protected.update(("p_push_system", "p_report_asset"))
    return tuple(table for group in _GROUPS if not protected.intersection(group) for table in group)


def _fingerprint(db, tables):
    return _digest([(name, db.execute(f"SELECT * FROM {name} ORDER BY rowid").fetchall()) for name in tables])


def reset_mutable(db, *, previous=None, expected=None):
    """In one transaction, seed only unbound Demo rows or undo just those writes."""
    from demo.seed_loader import community_seed_plan

    tables = _mutable(db)
    if previous is not None and (tables != _mutable(previous) or _fingerprint(db, tables) != expected):
        raise Refused("Demo data changed after startup; preserve both states for reconciliation")
    plan = community_seed_plan()

    def authorize(action, target, _column, schema, trigger):
        if action in (sqlite3.SQLITE_INSERT, sqlite3.SQLITE_DELETE, sqlite3.SQLITE_UPDATE):
            if target not in tables or schema != "main" or trigger:
                return sqlite3.SQLITE_DENY
        return sqlite3.SQLITE_OK

    db.set_authorizer(authorize)
    try:
        for name in reversed(tables):
            db.execute(f"DELETE FROM {name}")
        for name in tables:
            if previous is not None:
                rows = previous.execute(f"SELECT * FROM {name} ORDER BY rowid")
                fields = ", ".join("?" for _ in rows.description)
                db.executemany(f"INSERT INTO {name} VALUES ({fields})", rows)
            elif name != "p_account_activity":
                columns = ", ".join(plan[name]["columns"])
                fields = ", ".join("?" for _ in plan[name]["columns"])
                db.executemany(f"INSERT INTO {name} ({columns}) VALUES ({fields})", plan[name]["rows"])
    finally:
        db.set_authorizer(None)
    return _fingerprint(db, tables)
