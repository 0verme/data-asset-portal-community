"""Certified file-SQLite read boundary. One fresh, interruptible connection per read view."""

import sqlite3
import time
from contextlib import contextmanager
from pathlib import Path
from threading import Lock

from sqlalchemy import bindparam, create_engine, select, text
from sqlalchemy.pool import NullPool

from ..application.identity import Identity
from ..authorization.core import AuthorizationService, AuthorizationSubject
from ..security.machine_policy import MachineError
from .metric_identity import GENERATION, OBJECTS, registered_generation
from .metadata import LOGICAL_SCHEMA
from .tables import rbac_permission, rbac_role, rbac_role_permission


class MachineRoleRepository:
    def __init__(self, read):
        self.read = read

    def get_subject(self, identity):
        role = rbac_role.c
        found = self.read(select(role.role_code, role.enabled).where(role.role_code == identity.role).limit(1))
        if not found or found[0]["role_code"] != identity.role:
            return None
        return AuthorizationSubject(
            username=identity.user, role_code=identity.role, role_enabled=found[0]["enabled"] == "Y"
        )

    def get_permissions(self, role_code):
        mapping = rbac_role_permission.c
        # Only explicit workload and restricted operational read grants apply.
        return [
            r["permission_code"]
            for r in self.read(
                select(mapping.role_code, mapping.permission_code,
                       rbac_permission.c.permission_code.label("registered_code"))
                .select_from(
                    rbac_role_permission.join(
                        rbac_permission, mapping.permission_code == rbac_permission.c.permission_code
                    )
                )
                .where(mapping.role_code == role_code, mapping.permission_code.in_(
                    ("metadata:read", "upstream:read", "push:read",
                     "governance_todo:read", "governance_todo:write", "governance_todo:batch:write")
                ))
                .limit(6)
            )
            if r["role_code"] == role_code and r["permission_code"] == r["registered_code"]
        ]


def authorize(read, account, permission="asset:read"):
    service = AuthorizationService(MachineRoleRepository(read))
    identity = Identity(user="machine/" + account.subject, role=account.role)
    decision = service.authenticate(identity)
    permissions = service.get_permissions(identity, authentication=decision)
    if not decision.allowed or "metadata:read" not in permissions or permission not in permissions:
        raise MachineError("SCOPE_DENIED", 403)
    return permissions


class MetricCatalogInvalid(MachineError):
    """Enrollment or identity ledger is not valid, distinct from a failed SQL read."""


class MachineCatalog:
    def __init__(self, config):
        if config.get("type") != "sqlite" or config.get("database") == ":memory:":
            raise MachineError()
        self.path = Path(config["database"]).expanduser().resolve(strict=True)
        if not self.path.is_file():
            raise MachineError()
        self.identity = self.file_identity()
        self.governance_write_lock = Lock()
        self.engine = create_engine(
            "sqlite://", creator=self.connect, poolclass=NullPool, hide_parameters=True
        ).execution_options(schema_translate_map={LOGICAL_SCHEMA: None})

    def file_identity(self):
        info = self.path.stat()
        return info.st_dev, info.st_ino

    def connect(self):
        if self.file_identity() != self.identity:
            raise MachineError()
        db = sqlite3.connect(self.path.as_uri() + "?mode=ro", uri=True, timeout=0.05)
        db.setlimit(sqlite3.SQLITE_LIMIT_LENGTH, 1024 * 1024)
        # Use the exact registration rule for historical parameter and header codes.
        # SQLite upper()/trim() alone miss Unicode equivalents.
        db.create_function("dap_group_code", 1, lambda value: value.strip().upper(), deterministic=True)
        return db

    def verify_metric_catalog(self, read, directory, catalog):
        objects = text("SELECT name, sql FROM sqlite_master WHERE name IN :names").bindparams(
            bindparam("names", tuple(OBJECTS), expanding=True)
        )
        if {row["name"]: row["sql"] for row in read(objects)} != OBJECTS:
            raise MetricCatalogInvalid()
        generations = read(text(GENERATION + " LIMIT 2"))
        if len(generations) != 1:
            raise MetricCatalogInvalid()
        try:
            registered_generation(directory, self.path, generations[0]["generation"], catalog)
        except (MachineError, OSError, ValueError, TypeError, KeyError):
            raise MetricCatalogInvalid() from None

    @contextmanager
    def view(self, deadline, cancelled):
        def stopped():
            return cancelled.is_set() or time.monotonic() >= deadline

        if stopped():
            raise MachineError("BUDGET_EXCEEDED")
        with self.engine.connect() as connection:
            raw = connection.connection.driver_connection
            raw.set_progress_handler(stopped, 128)
            try:
                raw.execute("PRAGMA query_only=ON")
                raw.execute("BEGIN")

                def read(statement):
                    if stopped():
                        raise MachineError("BUDGET_EXCEEDED")
                    return connection.execute(statement).mappings().all()

                yield read
                if stopped():
                    raise MachineError("BUDGET_EXCEEDED")
            except Exception:
                if stopped():
                    raise MachineError("BUDGET_EXCEEDED") from None
                raise
            finally:
                raw.set_progress_handler(None, 0)
                raw.rollback()
