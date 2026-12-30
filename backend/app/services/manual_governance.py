"""Asset-ID based governance. All catalogue and lineage data remain owned by their producers."""

import hashlib
import json
from uuid import uuid4

from sqlalchemy import case, func, insert, or_, select, update
from sqlalchemy.exc import IntegrityError

from ..application import actor_aware, resolve_actor
from ..db.facade import database_transaction
from ..db.mapping_reference import reference
from ..db.manual_governance import registration as reg, standard
from ..db.tables import asset_table as asset, manual_code_table as header, operation_log as log
from ..utils.like_utils import LIKE_ESCAPE_CHAR, escape_like_keyword
from .audit_scope import audit_actor_matches, audit_replay, log_actor_id
from .manual_code_table_service import (
    ManualCodeTableAlreadyExistsError, ManualCodeTableDataSourceError,
    ManualCodeTableService, ManualCodeTableValidationError,
)
from .operation_log_service import OPERATION_TYPE_CREATE, OPERATION_TYPE_UPDATE, operation_log_service

MODULE = "手工码表管理"
IDENTITY = {
    "assetId": "asset_id",
    "sourceKey": "source_key",
    "assetType": "asset_type",
    "externalId": "external_id",
    "catalog": "catalog_name",
    "database": "database_name",
    "schema": "schema_name",
    "tableName": "table_name",
    "qualifiedName": "qualified_name",
}
GOVERNANCE = {
    "governanceKind": "governance_kind",
    "purpose": "purpose",
    "maintenanceSourceKind": "maintenance_source_kind",
    "maintenanceRef": "maintenance_ref",
    "maintainer": "maintainer_principal",
}
JOIN = header.outerjoin(reg, header.c.table_id == reg.c.table_id).outerjoin(
    asset, reg.c.asset_id == asset.c.asset_id
)


class GovernanceError(Exception):
    def __init__(self, status, code, message):
        self.status, self.code = status, code
        super().__init__(message)


def _version_conflict():
    return GovernanceError(409, "VERSION_CONFLICT", "登记已发生变化，请刷新后重试")


def _identity(row):
    return {key: row.get(column) for key, column in IDENTITY.items()}


def _complete_asset():
    return [
        func.length(func.trim(asset.c[name])) > 0
        for name in ("source_key", "asset_type", "external_id", "schema_name", "table_name")
    ]


def _summary(row):
    bound = row["bound_id"] is not None
    return {
        "tableId": row["table_id"],
        "tableCode": row["table_code"],
        "tableName": row["table_name"],
        "status": row["status_code"],
        "assetId": row["bound_id"],
        "version": row["row_version"] or 0,
        "bindingState": ("UNAVAILABLE" if row["is_deleted"] != "N" else "BOUND") if bound else "UNBOUND",
        "identity": _identity({**row, "table_name": row["physical_name"]})
        if bound and row["asset_id"]
        else None,
        **{key: row[column] for key, column in GOVERNANCE.items()},
    }


def _select_summary():
    return select(
        header.c.table_id,
        header.c.table_code,
        header.c.table_name,
        header.c.table_style,
        header.c.owner_name,
        header.c.remark,
        header.c.created_at,
        header.c.updated_at,
        header.c.status_code,
        reg.c.row_version,
        reg.c.asset_id.label("bound_id"),
        *(reg.c[c] for c in GOVERNANCE.values()),
        *(asset.c[c] for c in IDENTITY.values() if c != "table_name"),
        asset.c.table_name.label("physical_name"),
        asset.c.is_deleted,
    ).select_from(JOIN)


class ManualGovernanceService(ManualCodeTableService):
    @staticmethod
    def _search(keyword):
        if not keyword:
            return []
        term = "%" + escape_like_keyword(keyword.strip().lower()) + "%"
        return [
            or_(
                *(
                    func.lower(c).like(term, escape=LIKE_ESCAPE_CHAR)
                    for c in (
                        header.c.table_code,
                        header.c.table_name,
                        header.c.owner_name,
                        header.c.remark,
                        asset.c.table_name,
                        asset.c.source_key,
                        reg.c.purpose,
                        reg.c.maintainer_principal,
                    )
                )
            )
        ]

    def _workspace_query(self, statement, keyword, style, status):
        statement = statement.where(*self._search(keyword))
        if style:
            statement = statement.where(func.coalesce(reg.c.governance_kind, "LEGACY") == style)
        if status:
            statement = statement.where(header.c.status_code == status)
        return statement

    def _workspace_records(self, keyword, style, status):
        return self._workspace_query(_select_summary(), keyword, style, status).order_by(
            header.c.updated_at.desc(), header.c.table_id.desc()
        )

    def export_rows(self, keyword, style, status):
        for row in self._fetch_rows(self._workspace_records(keyword, style, status)):
            item = _summary(row)
            yield (
                item["tableId"],
                item["tableCode"],
                item["tableName"],
                item["assetId"],
                row["physical_name"],
                item["bindingState"],
                item["governanceKind"] or "LEGACY",
                item["maintainer"] or row["owner_name"],
                item["status"],
                item["purpose"] or row["remark"],
            )

    def workspace_page(self, keyword, style, status, page, page_size):
        # Counts exclude their own filter, as in the shared management sidebar.
        def counts(column, kind_filter, status_filter):
            statement = select(column.label("value"), func.count().label("n")).select_from(JOIN)
            rows = self._fetch_rows(
                self._workspace_query(statement, keyword, kind_filter, status_filter).group_by(column)
            )
            return {r["value"]: r["n"] for r in rows}

        kinds = counts(func.coalesce(reg.c.governance_kind, "LEGACY"), "", status)
        statuses = counts(header.c.status_code, style, "")
        total = statuses.get(status, 0) if status else sum(statuses.values())
        page = min(page, max(1, (total + page_size - 1) // page_size))
        rows = self._fetch_rows(
            self._workspace_records(keyword, style, status).limit(page_size).offset((page - 1) * page_size)
        )
        items = []
        for row in rows:
            summary = _summary(row)
            item = self._row_to_item(row)
            item["bindingState"] = (
                ("BOUND" if summary["assetId"] else "UNBOUND") if summary["version"] else "LEGACY"
            )
            items.append({**item, "governance": summary})
        stats = self._fetch_rows(
            select(
                func.count().label("total"),
                func.count(reg.c.asset_id).label("bound"),
                func.count(reg.c.table_id).label("governed"),
                func.count(case((header.c.status_code == "enabled", 1))).label("enabled"),
            ).select_from(header.outerjoin(reg, header.c.table_id == reg.c.table_id))
        )[0]
        standards = self._fetch_rows(
            select(func.count(func.distinct(standard.c.table_id)).label("n")).where(
                standard.c.status == "active"
            )
        )[0]["n"]
        return {
            "items": items,
            "total": total,
            "page": page,
            "pageSize": page_size,
            "stats": {
                **stats,
                "disabled": stats["total"] - stats["enabled"],
                "styleCount": len(kinds),
                "legacy": stats["total"] - stats["governed"],
                "standards": standards,
            },
            "facets": {
                "styles": kinds,
                "styleTotal": sum(kinds.values()),
                "statusTotal": sum(statuses.values()),
                "statuses": {"enabled": statuses.get("enabled", 0), "disabled": statuses.get("disabled", 0)},
            },
        }

    def registrations(self, *, keyword="", kind="", state="", status="", page=1, page_size=20):
        statement = _select_summary()
        statement = statement.where(*self._search(keyword))
        if kind:
            statement = statement.where(reg.c.governance_kind == kind)
        if status:
            statement = statement.where(header.c.status_code == status)
        if state == "UNBOUND":
            statement = statement.where(reg.c.asset_id.is_(None))
        elif state == "BOUND":
            statement = statement.where(asset.c.is_deleted == "N")
        elif state == "UNAVAILABLE":
            statement = statement.where(
                reg.c.asset_id.is_not(None), or_(asset.c.asset_id.is_(None), asset.c.is_deleted != "N")
            )
        total = self._fetch_rows(select(func.count().label("n")).select_from(statement.subquery()))[0]["n"]
        rows = self._fetch_rows(
            statement.order_by(header.c.table_id.desc()).limit(page_size).offset((page - 1) * page_size)
        )
        return {"items": [_summary(r) for r in rows], "total": total, "page": page, "pageSize": page_size}

    def choices(self, keyword, page, size):
        statement = select(*(asset.c[c] for c in IDENTITY.values())).where(
            asset.c.is_deleted == "N", *_complete_asset()
        )
        if keyword:
            term = "%" + escape_like_keyword(keyword.strip().lower()) + "%"
            statement = statement.where(
                or_(
                    *(
                        func.lower(c).like(term, escape=LIKE_ESCAPE_CHAR)
                        for c in (
                            asset.c.table_name,
                            asset.c.table_cn_name,
                            asset.c.source_key,
                            asset.c.external_id,
                        )
                    )
                )
            )
        rows = self._fetch_rows(
            statement.order_by(asset.c.asset_id).limit(size + 1).offset((page - 1) * size)
        )
        return {"items": [_identity(r) for r in rows[:size]], "hasMore": len(rows) > size}

    def detail(self, table_id):
        rows = self._fetch_rows(_select_summary().where(header.c.table_id == table_id))
        if not rows:
            raise GovernanceError(404, "REGISTRATION_NOT_FOUND", "找不到码表登记")
        return _summary(rows[0])

    def standards(self, table_id):
        self.detail(table_id)
        rows = self._fetch_rows(
            select(standard)
            .where(standard.c.table_id == table_id)
            .order_by(standard.c.standard_version_id.desc())
        )
        return [
            {
                "id": r["standard_version_id"],
                "authority": r["authority"],
                "standardCode": r["standard_code"],
                "scheme": r["scheme"],
                "edition": r["edition"],
                "evidenceRef": r["evidence_ref"],
                "effectiveFrom": str(r["effective_from"] or ""),
                "status": r["status"],
            }
            for r in rows
        ]

    def history(self, table_id, page, size, *, read_all=False, user=None):
        item = self.detail(table_id)
        # Legacy audits used the human-editable table code. Only the stable P3
        # object ID can be attributed without guessing after code reuse.
        rows = self._fetch_rows(
            select(
                log.c.id,
                log.c.operation_type,
                log.c.operation_desc,
                log.c.created_at,
                log.c.user_id,
                log.c.user_name,
                log.c.request_params,
            )
            .where(log.c.module_name == MODULE, log.c.operation_object == str(item["tableId"]))
            .order_by(log.c.id.desc())
            .limit(size + 1)
            .offset((page - 1) * size)
        )
        events = []
        for row in rows[:size]:
            snapshot = json.loads(row["request_params"] or "{}").get("after") or {}
            event = {
                "id": row["id"],
                "action": row["operation_type"],
                "summary": row["operation_desc"],
                "at": str(row["created_at"]),
                "version": (snapshot.get("registration") or {}).get("version"),
            }
            if read_all or (user and user == row["user_id"]):
                event.update(author=row["user_name"], reason=snapshot.get("reason"))
            events.append(event)
        return {"items": events, "hasMore": len(rows) > size}

    def _lock_existing(self, table_id, version):
        self._execute(
            [update(header).where(header.c.table_id == table_id).values(table_code=header.c.table_code)]
        )
        before = self.detail(table_id)
        if before["version"] != version:
            raise _version_conflict()
        return before

    def _target(self, asset_id):
        rows = self._fetch_rows(
            select(asset)
            .where(asset.c.asset_id == asset_id, asset.c.is_deleted == "N", *_complete_asset())
            .with_for_update()
        )
        if not rows:
            raise GovernanceError(404, "ASSET_UNAVAILABLE", "物理资产不存在、已停用或来源身份不完整")
        if self._fetch_rows(select(reg.c.table_id).where(reg.c.asset_id == asset_id)):
            raise GovernanceError(409, "ASSET_ALREADY_REGISTERED", "该物理资产已有登记")
        return rows[0]

    @actor_aware
    def change(self, action, body, table_id=None, version=None, *, request_key=None, edition_id=None):
        descriptions = {
            "register": "登记物理资产",
            "bind": "认领物理资产",
            "update": "更新治理信息",
            "unbind": "解除治理关联",
            "standards": "登记标准版次",
            "retire": "退役标准版次",
        }
        target = table_id if table_id is not None else body.assetId
        namespace = "header" if table_id is not None else "asset"

        def receipt(user):
            payload = json.dumps([user, namespace, target, request_key]).encode()
            return "request:" + hashlib.sha256(payload).hexdigest()

        fingerprint = hashlib.sha256(
            json.dumps([action, version, edition_id, body.model_dump(mode="json")], sort_keys=True).encode()
        ).hexdigest()
        try:
            with database_transaction() as transaction:
                remark = body.reason
                if request_key:
                    # Acquire the same object lock before replay lookup and version validation.
                    # A zero-match UPDATE also starts the SQLite writer transaction.
                    self._execute(
                        [
                            update(header)
                            .where(header.c.table_id == (table_id if table_id is not None else -1))
                            .values(table_code=header.c.table_code)
                        ]
                    )
                    if table_id is None:
                        self._fetch_rows(
                            select(asset.c.asset_id).where(asset.c.asset_id == target).with_for_update()
                        )
                    remark, replay = audit_replay(
                        select(log.c.request_params).where(log.c.module_name == MODULE),
                        log.c.remark, resolve_actor().id, receipt,
                        lambda user: audit_actor_matches(log.c.user_id, log_actor_id(user)),
                    )
                    previous = self._fetch_rows(replay.order_by(log.c.id.desc()).limit(1).with_for_update())
                    if previous:
                        saved = json.loads(previous[0]["request_params"])["after"]
                        if saved["fingerprint"] != fingerprint:
                            raise GovernanceError(409, "IDEMPOTENCY_CONFLICT", "该请求标识已用于其他内容")
                        return saved["registration"]
                with operation_log_service.audit(
                    module_name=MODULE,
                    operation_type=OPERATION_TYPE_CREATE if action == "register" else OPERATION_TYPE_UPDATE,
                    operation_desc=descriptions[action],
                    remark=remark,
                    transaction=transaction,
                ) as audit:
                    if action == "standards":
                        result = self._add_standard(table_id, version, body, audit)
                    elif action == "retire":
                        result = self._retire_standard(table_id, version, edition_id, audit)
                    else:
                        result = self._apply_change(action, body, table_id, version, audit)
                    audit.operation_object = str(result["tableId"])
                    audit.after = {
                        "registration": result,
                        "reason": body.reason,
                        "change": audit.after,
                        "fingerprint": fingerprint,
                    }
                    return result
        except ManualCodeTableDataSourceError as exc:
            cause = exc.__cause__
            if (
                isinstance(cause, IntegrityError)
                or getattr(cause, "sqlstate", None) == "23505"
                or (
                    cause
                    and (
                        cause.__class__.__name__ == "IntegrityError"
                        or "unique constraint" in str(cause).lower()
                    )
                )
            ):
                raise GovernanceError(409, "REGISTRATION_CONFLICT", "登记发生并发冲突，请刷新后重试") from exc
            raise

    def _apply_change(self, action, body, table_id, version, audit):
        before = self._lock_existing(table_id, version) if table_id is not None else None
        if action in ("register", "bind"):
            if before and before["assetId"] is not None:
                raise GovernanceError(409, "ALREADY_BOUND", "请先解除当前绑定")
            target = self._target(body.assetId)
        elif not before or not before["version"]:
            raise GovernanceError(409, "UNBOUND_LEGACY", "请先认领历史码表")
        if action == "register":
            table_id = self._next_id()
            # Independent internal header code. Never join physical names to legacy item groups.
            code = "REF_" + uuid4().hex.upper()
            try:
                self._ensure_new_table_code(code)
            except (ManualCodeTableAlreadyExistsError, ManualCodeTableValidationError) as exc:
                raise GovernanceError(409, "REGISTRATION_CONFLICT", "登记编码已被占用，请刷新后重试") from exc
            self._execute(
                [
                    insert(header).values(
                        table_id=table_id,
                        table_code=code,
                        table_name=(target["table_cn_name"] or target["table_name"])[:128],
                        table_style="custom",
                        status_code=body.status,
                        created_by=self._default_operator,
                        updated_by=self._default_operator,
                    )
                ]
            )
        values = {"row_version": (version or 0) + 1}
        if action == "unbind":
            if before["assetId"] is None:
                raise GovernanceError(409, "ALREADY_UNBOUND", "登记已解除绑定")
            self._execute([update(reference).where(
                reference.c.table_id == table_id, reference.c.status == "ACTIVE"
            ).values(status="UNBOUND")])
            values["asset_id"] = None
        else:
            values.update({column: getattr(body, key) for key, column in GOVERNANCE.items()})
            self._execute(
                [
                    update(header)
                    .where(header.c.table_id == table_id)
                    .values(
                        status_code=body.status,
                        updated_by=self._default_operator,
                        updated_at=func.current_timestamp(),
                    )
                ]
            )
        if action in ("register", "bind"):
            values["asset_id"] = body.assetId
        statement = (
            update(reg).where(reg.c.table_id == table_id)
            if version
            else insert(reg).values(table_id=table_id)
        )
        self._execute([statement.values(**values)])
        after = self.detail(table_id)
        audit.before = before
        return after

    def _add_standard(self, table_id, version, body, audit):
        before = self._lock_existing(table_id, version)
        if before["bindingState"] != "BOUND":
            raise GovernanceError(409, "ASSET_UNAVAILABLE", "仅可为在用的物理资产登记版次")
        parts = [body.authority, body.standardCode, body.scheme, body.edition]
        key = hashlib.sha256(json.dumps(parts, ensure_ascii=False).encode()).hexdigest()
        existing = self._fetch_rows(
            select(standard).where(standard.c.table_id == table_id, standard.c.edition_key == key)
        )
        if existing:
            r = existing[0]
            if (
                [r[c] for c in ("authority", "standard_code", "scheme", "edition")] != parts
                or r["evidence_ref"] != body.evidenceRef
                or str(r["effective_from"] or "") != str(body.effectiveFrom or "")
            ):
                raise GovernanceError(409, "EDITION_CONFLICT", "相同版次已登记其他来源")
            audit.operation_desc = "核对已有标准版次"
            return before
        edition_id = self._db.next_pk(standard, standard.c.standard_version_id)
        self._execute(
            [
                insert(standard).values(
                    standard_version_id=edition_id,
                    table_id=table_id,
                    authority=body.authority,
                    standard_code=body.standardCode,
                    scheme=body.scheme,
                    edition=body.edition,
                    edition_key=key,
                    evidence_ref=body.evidenceRef,
                    effective_from=body.effectiveFrom,
                    status="active",
                    created_at=func.current_timestamp(),
                ),
                update(reg).where(reg.c.table_id == table_id).values(row_version=version + 1),
            ]
        )
        audit.after = {"standardVersionId": edition_id, "edition": body.edition, "version": version + 1}
        return self.detail(table_id)

    def _retire_standard(self, table_id, version, edition_id, audit):
        self._lock_existing(table_id, version)
        match = (standard.c.table_id == table_id, standard.c.standard_version_id == edition_id)
        rows = self._fetch_rows(select(standard.c.status).where(*match))
        if not rows:
            raise GovernanceError(404, "EDITION_NOT_FOUND", "找不到指定版次")
        if rows[0]["status"] == "active":
            self._execute(
                [
                    update(standard).where(*match).values(status="retired"),
                    update(reg).where(reg.c.table_id == table_id).values(row_version=version + 1),
                ]
            )
        audit.after = {"standardVersionId": edition_id, "status": "retired"}
        return self.detail(table_id)
