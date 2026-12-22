"""DAP-owned, explicitly reviewed business facts. No portal result is an export grant."""

from __future__ import annotations

import hashlib
import hmac
import os
import re
from dataclasses import asdict, dataclass
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from threading import Event
from time import monotonic

from pydantic import Field, model_validator
from sqlalchemy import column, func, literal, select, table

from ..application import Identity
from ..authorization.core import AuthorizationService
from ..contracts.catalog_snapshot import canonical_bytes, content_hash
from ..contracts.parameter_dictionary import MANUAL_VALUE_PROTECTED_CODES
from ..contracts.typed_business import Digest, Entity, Identity as AssetIdentity, Kind, Label, PROTOCOL, Wire
from ..contracts.typed_indicator_search import decode_wire
from ..db.business_identity import verify_business
from ..db.facade import get_db_profile
from ..db.machine_catalog import MachineCatalog, MetricCatalogInvalid
from ..db.metric_identity import is_retired, write_exclusive
from ..db.tables import admin_user, api_asset, code_category, manual_code_table, report_asset, root_item, system_table
from ..security.machine_policy import private_dir, private_fd, private_read
from .typed_indicator_projection import _attribute_is_safe, _ViewAuthorizationRepository

_PERMISSIONS = {
    "report": {"metadata:read", "report:read"},
    "root": {"metadata:read", "root:read"},
    "code_table": {"metadata:read", "code_table:read"},
    "api": {"metadata:read", "api_asset:read", "asset:read"},
}
_UNSAFE = re.compile(
    r"[/\\@=;{}<>]|(?:^|[^a-z0-9])(?:password|secret|token|api[_ -]?key|authorization|bearer|"
    r"select|insert|drop|truncate|alter|delete|update|exec|jdbc)\b|(?:\d{1,3}\.){3}\d{1,3}|"
    r"密钥|令牌|密码|口令|https?[:：]|[a-z0-9-]+\.[a-z]{2,}\b",
    re.IGNORECASE,
)


class Denied(Exception):
    def __init__(self, reason):
        self.reason = reason
        super().__init__(reason)


class Grant(Wire):
    entityId: AssetIdentity
    codeHash: Digest
    nameHash: Digest
    summaryHash: Digest | None


class ApiGrant(Grant):
    parentId: AssetIdentity


class Policy(Wire):
    catalogId: Label
    workloadId: Label
    workloadPk: int = Field(gt=0)
    roleCode: Label
    scopeKey: Digest = Field(repr=False)
    entityType: Kind
    revision: int = Field(ge=1)
    grants: list[Grant | ApiGrant] = Field(max_length=100)

    @model_validator(mode="after")
    def check_grants(self):
        if any((self.entityType == "api") != isinstance(grant, ApiGrant) for grant in self.grants):
            raise ValueError("invalid parent approval")
        if self.entityType == "code_table" and any(g.summaryHash is not None for g in self.grants):
            raise ValueError("only manual headers can be approved")
        return self


def retire(directory, key):
    try:
        write_exclusive(directory / ("withdrawn-" + key), b"retired\n")
    except FileExistsError:
        pass


def withdrawn(directory, key):
    try:
        (directory / ("withdrawn-" + key)).lstat()
    except FileNotFoundError:
        return False
    return True


def control(directory, name, model):
    """Pin the most recent operator document. Removing it never restores an earlier one."""
    import fcntl

    private_dir(directory)
    if not directory.is_absolute() or directory.resolve(strict=True) != directory:
        raise Denied("unavailable")
    fd = private_fd(directory / ("observed-" + name), os.O_CREAT | os.O_RDWR)
    with os.fdopen(fd, "r+b") as state:
        fcntl.flock(state, fcntl.LOCK_EX)
        prior = state.read(65).decode("ascii")
        if prior and not re.fullmatch(r"[0-9a-f]{64}", prior):
            raise Denied("unavailable")
        try:
            parsed = model.model_validate(decode_wire(private_read(directory / (name + ".json"), 131072)))
            key = content_hash([name, parsed.wire()])
        except Exception:
            if prior:
                retire(directory, prior)
            raise
        if prior != key:
            if prior:
                retire(directory, prior)
            state.seek(0)
            state.write(key.encode("ascii"))
            state.flush()
            os.fsync(fd)
        if withdrawn(directory, key):
            raise Denied("stale")
        return parsed, key


@dataclass(frozen=True)
class Facts:
    binding: dict
    items: tuple[Entity, ...]
    coverage: dict

    def matches(self, receipt):
        return (receipt.binding.live() and self.coverage == receipt.coverageByType
                and all(receipt.binding.wire()[k] == v for k, v in self.binding.items())
                and receipt.entityCount == len(self.items)
                and receipt.chunkCount == sum(1 + int(i.summary is not None) for i in self.items))


def _api_row(read, directory, policy, grant):
    if is_retired(directory, grant.parentId):
        raise Denied("stale")
    ledger = table("p_machine_api_id", column("entity_id"), column("source_pk"))
    owners = table("p_machine_system_id", column("entity_id"), column("source_pk"))
    target, system = api_asset.c, system_table.c
    summary = target.description_text if grant.summaryHash else literal(None)
    rows = read(select(target.api_code, target.api_name, summary).select_from(
        ledger.join(api_asset, ledger.c.source_pk == target.api_pk)
        .join(system_table, target.system_id == system.system_id)
        .join(owners, owners.c.source_pk == system.system_id)
    ).where(
        ledger.c.entity_id == grant.entityId, target.is_deleted == "N", target.status_code == "enabled",
        owners.c.entity_id == grant.parentId, system.is_deleted == "N", system.status_code == "enabled",
    ).limit(2))
    if len(rows) != 1:
        raise Denied("stale")
    parent = dict(catalogId=policy.catalogId, entityType="system", entityId=grant.parentId)
    code, name, approved = rows[0].values()
    return code, name, approved, parent


def _header_row(read, grant):
    ledger = table("p_machine_code_table_id", column("entity_id"), column("source_pk"))
    header = manual_code_table.c
    rows = read(select(header.table_code, header.table_name).select_from(
        ledger.join(manual_code_table, ledger.c.source_pk == header.table_id)
    ).where(ledger.c.entity_id == grant.entityId, header.status_code == "enabled").limit(2))
    if len(rows) != 1 or rows[0]["table_code"] in MANUAL_VALUE_PROTECTED_CODES:
        raise Denied("stale")
    return rows[0]["table_code"], rows[0]["table_name"], None, None


def _check_header_groups(read, items):
    # At most 100 approved codes. Check ownership once per view, never fetch values.
    codes = [item.code for item in items]
    if not codes:
        return
    blanks = " \t\n\r\v\f"
    category = func.upper(func.trim(code_category.c.category_code, blanks))
    header = func.upper(func.trim(manual_code_table.c.table_code, blanks))
    if (read(select(literal(1)).where(category.in_(codes)).limit(1))
            or read(select(literal(1)).where(header.in_(codes)).group_by(header).having(func.count() > 1).limit(1))):
        raise Denied("stale")


def _root_row(read, grant):
    ledger = table("p_machine_root_id", column("entity_id"), column("source_pk"))
    target = root_item.c
    summary = target.root_desc if grant.summaryHash else literal(None)
    rows = read(select(target.root_abbr, target.root_cn_name, summary).select_from(
        ledger.join(root_item, ledger.c.source_pk == target.root_id)
    ).where(ledger.c.entity_id == grant.entityId, target.is_deleted == "N").limit(2))
    if len(rows) != 1:
        raise Denied("stale")
    code, name, approved = rows[0].values()
    return code, name, approved, None


def _report_row(read, grant):
    ledger = table("p_machine_report_id", column("entity_id"), column("source_pk"))
    target = report_asset.c
    summary = target.purpose_desc if grant.summaryHash else literal(None)
    rows = read(select(
        target.report_code, target.report_name, summary, target.effective_date, target.expire_date,
    ).select_from(ledger.join(report_asset, ledger.c.source_pk == target.report_pk)).where(
        ledger.c.entity_id == grant.entityId, target.is_deleted == "N", target.status_code == "enabled",
    ).limit(2))
    if len(rows) != 1:
        raise Denied("stale")
    code, name, approved, start, end = rows[0].values()
    today = datetime.now(timezone(timedelta(hours=8))).date()
    if any(v and (not isinstance(v, str) or date.fromisoformat(v).isoformat() != v) for v in (start, end)):
        raise Denied("stale")
    if (start and date.fromisoformat(start) > today) or (end and date.fromisoformat(end) < today):
        raise Denied("stale")
    return code, name, approved, None


def _read_item(read, directory, policy, grant):
    if is_retired(directory, grant.entityId):
        raise Denied("stale")
    if policy.entityType == "api":
        code, name, summary, parent = _api_row(read, directory, policy, grant)
    elif policy.entityType == "code_table":
        code, name, summary, parent = _header_row(read, grant)
    elif policy.entityType == "root":
        code, name, summary, parent = _root_row(read, grant)
    else:
        code, name, summary, parent = _report_row(read, grant)
    for value, approved in ((code, grant.codeHash), (name, grant.nameHash), (summary, grant.summaryHash)):
        if approved is None and value is None:
            continue
        if (not isinstance(value, str) or content_hash(value) != approved
                or _UNSAFE.search(value) or not _attribute_is_safe("name", value)):
            raise Denied("stale")
    item = dict(ref=dict(catalogId=policy.catalogId, entityType=policy.entityType, entityId=grant.entityId),
                parentRef=parent, code=code, name=name, summary=summary)
    return Entity(**item, sourceVersion=content_hash(item))


def _subject(read, policy):
    auth = AuthorizationService(_ViewAuthorizationRepository(read))
    identity = Identity(user=policy.workloadId, role=policy.roleCode)
    decision = auth.authenticate(identity)
    permissions = auth.get_permissions(identity, authentication=decision)
    if (not decision.allowed or decision.subject.role_code != policy.roleCode
            or not _PERMISSIONS[policy.entityType].issubset(permissions)
            or not read(select(admin_user.c.id).where(
                admin_user.c.username == policy.workloadId, admin_user.c.id == policy.workloadPk,
            ))):
        raise Denied("unauthorized")
    return [asdict(decision.subject), permissions]


def capture(profile, directory: Path, subject, kind, *, catalog=None, cancel_event=None):
    """One bounded authoritative read, shared by export, admission, evidence and navigation."""
    config = get_db_profile(profile)
    if config.get("type") != "sqlite" or not config.get("metric_identity_dir"):
        raise Denied("unsupported_type")
    policy, key = control(directory, "projection", Policy)
    if (not subject or policy.workloadId != subject.user or policy.entityType != kind
            or catalog is not None and policy.catalogId != catalog):
        raise Denied("unauthorized")
    db = MachineCatalog(config)
    location = Path(config["metric_identity_dir"]).expanduser().resolve(strict=True)
    try:
        with db.view(monotonic() + 5, cancel_event or Event()) as read:
            db.verify_metric_catalog(read, location, policy.catalogId)
            verify_business(read, kind)
            if kind == "api":
                verify_business(read, "system")
            access = _subject(read, policy)
            items = tuple(_read_item(read, location, policy, grant) for grant in sorted(
                policy.grants, key=lambda g: g.entityId
            ))
            if kind == "code_table":
                _check_header_groups(read, items)
            if len({item.ref.entityId for item in items}) != len(items):
                raise Denied("unverified")
        if (db.identity != db.file_identity() or get_db_profile(profile) != config
                or control(directory, "projection", Policy)[1] != key):
            raise Denied("stale")
    except Denied:
        retire(directory, key)
        raise
    except (MetricCatalogInvalid, ValueError):
        retire(directory, key)
        raise Denied("stale") from None
    if subject.role and subject.role != policy.roleCode:
        raise Denied("unauthorized")
    scope = content_hash([PROTOCOL, kind, policy.catalogId, policy.workloadId, policy.scopeKey])
    revision = hmac.new(bytes.fromhex(policy.scopeKey), canonical_bytes([access, key]), hashlib.sha256).hexdigest()
    coverage = {kind: "complete" if items else "empty"}
    data = content_hash([PROTOCOL, kind, policy.catalogId, scope, revision, coverage,
                         [item.sourceVersion for item in items]])
    return Facts(dict(
        catalogId=policy.catalogId, entityType=kind, workloadId=policy.workloadId,
        scopeId=scope, policyRevision=revision, dataRevision=data,
    ), items, coverage)
