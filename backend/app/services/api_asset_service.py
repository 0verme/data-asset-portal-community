"""API asset metadata ledger backed by the public system master."""

from __future__ import annotations

import os
import re

from sqlalchemy import and_, delete, false, func, insert, or_, select, update

from ..application import AuditActorMixin, actor_aware
from .readiness import incomplete
from ..db.facade import database_transaction, get_db_profile
from ..db.service import CoreAccess
from ..db.tables import (
    api_asset,
    api_param,
    api_relation,
    api_response_field,
    system_table,
)
from ..utils.like_utils import LIKE_ESCAPE_CHAR, escape_like_keyword
from ..utils.pagination import resolve_paging
from .api_asset_page import facet_statement, system_columns, system_page_statement
from .operation_log_service import (
    OPERATION_TYPE_CREATE,
    OPERATION_TYPE_DELETE,
    OPERATION_TYPE_UPDATE,
    operation_log_service,
)

CODE_RE = re.compile(r"^[A-Z][A-Z0-9_-]{2,63}$")
METHODS = {"GET", "POST", "PUT", "PATCH", "DELETE", "HEAD", "OPTIONS"}
RELATION_TYPES = {"table", "indicator", "system"}
BINARY_STATUS_VALUES = {"enabled", "disabled"}


class ApiAssetError(Exception):
    status = 500
    code = "API_ASSET_DATA_SOURCE_ERROR"

    def __init__(self, message, details=None):
        self.message, self.details = message, details or []

    def to_dict(self):
        data = {"code": self.code, "message": self.message}
        if self.details:
            data["details"] = self.details
        return data


class ApiAssetNotFoundError(ApiAssetError):
    status, code = 404, "API_ASSET_NOT_FOUND"


class ApiAssetExistsError(ApiAssetError):
    status, code = 409, "API_ASSET_ALREADY_EXISTS"


class ApiAssetValidationError(ApiAssetError):
    status, code = 422, "API_ASSET_VALIDATION_FAILED"


class ApiAssetService(AuditActorMixin):
    def __init__(self):
        self._profile = os.getenv("ASSET_DB_PROFILE", "").strip()
        self._db = CoreAccess(
            profile_getter=lambda: self._profile,
            error_factory=ApiAssetError,
        )

    def _rows(self, statement):
        return self._db.fetch_rows(statement)

    def _execute(self, statements):
        return self._db.execute_statements(statements)

    def _next(self, table, column):
        return self._db.next_pk(table, column)

    def _exists(self, code):
        return bool(
            self._rows(
                select(api_asset.c.api_code).where(
                    and_(api_asset.c.api_code == code, api_asset.c.is_deleted == "N")
                )
            )
        )

    def _validate_asset(self, payload, include_code=True):
        if not isinstance(payload, dict):
            raise ApiAssetValidationError(
                "Request body must be a JSON object",
                [{"field": "body", "message": "must be object"}],
            )
        item = {
            "code": str(payload.get("code") or "").strip().upper(),
            "name": str(payload.get("name") or "").strip(),
            "method": str(payload.get("method") or "").strip().upper(),
            "path": str(payload.get("path") or "").strip(),
            "version": str(payload.get("version") or "").strip(),
            "systemId": payload.get("systemId", payload.get("downstreamSystemId")),
            "type": str(payload.get("type") or "").strip(),
            "status": str(payload.get("status", "enabled")).strip(),
            "ownerDept": str(payload.get("ownerDept") or "").strip(),
            "ownerName": str(payload.get("ownerName") or "").strip(),
            "maintainerName": str(payload.get("maintainerName") or "").strip(),
            "description": str(payload.get("description") or "").strip(),
            "remark": str(payload.get("remark") or "").strip(),
        }
        errors = []
        text_columns = {
            "name": "api_name", "path": "path_text", "version": "version_text",
            "type": "api_type", "ownerDept": "owner_dept_name", "ownerName": "owner_name",
            "maintainerName": "maintainer_name", "description": "description_text", "remark": "remark_desc",
        }
        for field, column in text_columns.items():
            limit = api_asset.c[column].type.length
            if len(item[field]) > limit:
                errors.append({"field": field, "code": "max_length", "maxLength": limit,
                               "message": "field exceeds maximum length"})
        if include_code and not CODE_RE.fullmatch(item["code"]):
            errors.append({"field": "code", "message": "code format is invalid"})
        if not item["name"]:
            errors.append({"field": "name", "message": "name is required"})
        if item["method"] not in METHODS:
            errors.append({"field": "method", "message": "method is not allowed"})
        if not item["path"].startswith("/"):
            errors.append({"field": "path", "message": "path must start with /"})
        if item["status"] not in BINARY_STATUS_VALUES:
            errors.append({"field": "status", "message": "status is not allowed"})
        for key in ("ownerDept", "ownerName"):
            if not item[key]:
                errors.append({"field": key, "message": f"{key} is required"})
        try:
            item["systemId"] = int(item["systemId"])
        except (TypeError, ValueError):
            errors.append({"field": "systemId", "message": "请选择业务系统"})
        if isinstance(item["systemId"], int):
            systems = self._rows(
                select(system_table.c.system_id).where(
                    and_(
                        system_table.c.system_id == item["systemId"],
                        system_table.c.is_deleted == "N",
                        system_table.c.status_code == "enabled",
                    )
                )
            )
            if not systems:
                errors.append({"field": "systemId", "message": "业务系统不存在或未启用"})
        if errors:
            raise ApiAssetValidationError("API asset validation failed", errors)
        return item

    def _validate_rows(self, rows, kind):
        if not isinstance(rows, list):
            raise ApiAssetValidationError(
                f"{kind} must be an array", [{"field": kind, "message": "must be array"}]
            )
        normalized, seen, errors = [], set(), []
        for index, raw in enumerate(rows):
            row = raw if isinstance(raw, dict) else {}
            if kind == "params":
                name = str(row.get("name") or "").strip()
                location = str(row.get("in") or "").strip()
                dtype = str(row.get("dataType") or "").strip()
                key, valid = (name, location), bool(
                    name and location in {"query", "path", "header", "body"} and dtype
                )
                value = {
                    "name": name,
                    "in": location,
                    "dataType": dtype,
                    "required": bool(row.get("required")),
                    "description": str(row.get("description") or "").strip(),
                    "example": str(row.get("example") or "").strip(),
                }
            elif kind == "responseFields":
                name = str(row.get("name") or "").strip()
                dtype = str(row.get("dataType") or "").strip()
                key, valid = name, bool(name and dtype)
                value = {
                    "name": name,
                    "dataType": dtype,
                    "description": str(row.get("description") or "").strip(),
                    "example": str(row.get("example") or "").strip(),
                }
            else:
                relation_type = str(row.get("type") or "").strip()
                code = str(row.get("targetCode") or "").strip()
                key, valid = (relation_type, code), relation_type in RELATION_TYPES and bool(code)
                value = {
                    "type": relation_type,
                    "targetCode": code,
                    "targetName": str(row.get("targetName") or "").strip(),
                }
            if not valid:
                errors.append({"field": f"{kind}[{index}]", "message": "required fields are invalid"})
            elif key in seen:
                errors.append({"field": f"{kind}[{index}]", "message": "duplicate row"})
            else:
                seen.add(key)
                normalized.append(value)
        if errors:
            raise ApiAssetValidationError("API asset validation failed", errors)
        return normalized

    @staticmethod
    def _asset_columns(*, summary=False):
        return (
            api_asset.c.api_pk,
            api_asset.c.api_code,
            api_asset.c.api_name,
            api_asset.c.method_code,
            api_asset.c.path_text,
            api_asset.c.version_text,
            api_asset.c.system_id,
            api_asset.c.downstream_system_id,
            api_asset.c.api_type,
            api_asset.c.status_code,
            api_asset.c.owner_dept_name,
            api_asset.c.owner_name,
            api_asset.c.maintainer_name,
            *((api_asset.c.description_text, api_asset.c.remark_desc) if not summary else ()),
            api_asset.c.updated_by,
            api_asset.c.updated_at,
        )

    @staticmethod
    def _asset_from():
        return api_asset.outerjoin(
            system_table,
            and_(
                system_table.c.system_id == api_asset.c.system_id,
                system_table.c.is_deleted == "N",
            ),
        )

    def _item(self, row, params=None, fields=None, relations=None):
        code = row["api_code"]
        params = params if params is not None else self._rows(
            select(
                api_param.c.param_name,
                api_param.c.param_in,
                api_param.c.data_type,
                api_param.c.required_flag,
                api_param.c.description_text,
                api_param.c.example_value,
            )
            .where(api_param.c.api_code == code)
            .order_by(api_param.c.sort_no, api_param.c.param_pk)
        )
        fields = fields if fields is not None else self._rows(
            select(
                api_response_field.c.field_name,
                api_response_field.c.data_type,
                api_response_field.c.description_text,
                api_response_field.c.example_value,
            )
            .where(api_response_field.c.api_code == code)
            .order_by(api_response_field.c.sort_no, api_response_field.c.field_pk)
        )
        relations = relations if relations is not None else self._rows(
            select(
                api_relation.c.relation_type,
                api_relation.c.target_code,
                api_relation.c.target_name,
            )
            .where(api_relation.c.api_code == code)
            .order_by(api_relation.c.sort_no, api_relation.c.relation_pk)
        )
        system_id = row.get("system_id")
        system = None if system_id is None else {
            "id": system_id,
            "code": row.get("system_code") or "",
            "name": row.get("system_name") or "",
            "shortName": row.get("system_abbr") or "",
            "type": row.get("system_type") or "",
        }
        return {
            "code": code,
            "name": row["api_name"],
            "method": row["method_code"],
            "path": row["path_text"],
            "version": row.get("version_text") or "",
            "systemId": system_id,
            "system": system,
            "downstreamSystemId": system_id,
            "downstreamSystemName": row.get("system_name") or "",
            "downstreamSystemShortName": row.get("system_abbr") or "",
            "legacyPushSystemId": row.get("downstream_system_id"),
            "type": row.get("api_type") or "",
            "status": row["status_code"],
            "ownerDept": row["owner_dept_name"],
            "ownerName": row["owner_name"],
            "maintainerName": row.get("maintainer_name") or "",
            "description": row.get("description_text") or "",
            "remark": row.get("remark_desc") or "",
            "params": [
                {
                    "name": p["param_name"],
                    "in": p["param_in"],
                    "dataType": p["data_type"],
                    "required": p["required_flag"] == "Y",
                    "description": p.get("description_text") or "",
                    "example": p.get("example_value") or "",
                }
                for p in params
            ],
            "responseFields": [
                {
                    "name": f["field_name"],
                    "dataType": f["data_type"],
                    "description": f.get("description_text") or "",
                    "example": f.get("example_value") or "",
                }
                for f in fields
            ],
            "relations": [
                {
                    "type": r["relation_type"],
                    "targetCode": r["target_code"],
                    "targetName": r.get("target_name") or "",
                }
                for r in relations
            ],
            "updatedBy": row.get("updated_by") or "",
            "updatedAt": str(row.get("updated_at") or ""),
        }

    def _items(self, rows):
        codes = [row["api_code"] for row in rows]
        if not codes:
            return []
        queries = (
            (
                "params",
                select(
                    api_param.c.api_code,
                    api_param.c.param_name,
                    api_param.c.param_in,
                    api_param.c.data_type,
                    api_param.c.required_flag,
                    api_param.c.description_text,
                    api_param.c.example_value,
                )
                .where(api_param.c.api_code.in_(codes))
                .order_by(api_param.c.api_code, api_param.c.sort_no, api_param.c.param_pk),
            ),
            (
                "fields",
                select(
                    api_response_field.c.api_code,
                    api_response_field.c.field_name,
                    api_response_field.c.data_type,
                    api_response_field.c.description_text,
                    api_response_field.c.example_value,
                )
                .where(api_response_field.c.api_code.in_(codes))
                .order_by(api_response_field.c.api_code, api_response_field.c.sort_no, api_response_field.c.field_pk),
            ),
            (
                "relations",
                select(
                    api_relation.c.api_code,
                    api_relation.c.relation_type,
                    api_relation.c.target_code,
                    api_relation.c.target_name,
                )
                .where(api_relation.c.api_code.in_(codes))
                .order_by(api_relation.c.api_code, api_relation.c.sort_no, api_relation.c.relation_pk),
            ),
        )
        grouped = {name: {code: [] for code in codes} for name, _ in queries}
        for name, statement in queries:
            for child in self._rows(statement):
                grouped[name][child["api_code"]].append(child)
        return [
            self._item(
                row,
                grouped["params"][row["api_code"]],
                grouped["fields"][row["api_code"]],
                grouped["relations"][row["api_code"]],
            )
            for row in rows
        ]

    @staticmethod
    def _system_id(value):
        text = str(value).strip()
        if not re.fullmatch(r"[+-]?[0-9]{1,19}", text):
            return None
        key = int(text)
        return key if -(2**63) <= key < 2**63 else None

    @staticmethod
    def _asset_list_filters(keyword=None, status=None, method=None, downstream_system_id=None, readiness=None):
        if status and status not in BINARY_STATUS_VALUES:
            raise ApiAssetValidationError(
                "API asset validation failed",
                [{"field": "status", "message": "status is not allowed"}],
            )
        clauses = [api_asset.c.is_deleted == "N"]
        if readiness == "incomplete":
            clauses.append(incomplete("apiAsset"))
        if status:
            clauses.append(api_asset.c.status_code == status)
        if method:
            clauses.append(api_asset.c.method_code == method)
        if downstream_system_id is not None and downstream_system_id != "":
            # PostgreSQL will not compare bigint to a bound string. An invalid
            # filter must not turn into a match for unassigned or all assets.
            key = ApiAssetService._system_id(downstream_system_id)
            clauses.append(api_asset.c.system_id == key if key is not None else false())
        if keyword:
            escaped = escape_like_keyword(str(keyword).strip().lower())
            pattern = f"%{escaped}%"
            searchable = (
                api_asset.c.api_code,
                api_asset.c.api_name,
                api_asset.c.path_text,
                api_asset.c.description_text,
                api_asset.c.owner_name,
                api_asset.c.owner_dept_name,
                system_table.c.system_name,
                system_table.c.system_abbr,
            )
            clauses.append(
                or_(
                    *(
                        func.lower(func.coalesce(column, "")).like(
                            pattern, escape=LIKE_ESCAPE_CHAR
                        )
                        for column in searchable
                    )
                )
            )
        return clauses

    def _provider(self):
        return get_db_profile(self._db.profile())["type"]

    def _asset_facets(self, filters, *, include_systems):
        facets = {"status": {}, "method": {}, "downstreamSystemId": {}}
        rows = self._rows(facet_statement(self._provider(), filters))
        for row in rows:
            for key in ("status", "method"):
                value = row[f"{key}_code"]
                if value is not None:
                    bucket = facets[key]
                    bucket[value] = bucket.get(value, 0) + int(row["count"])
        if include_systems:
            key = api_asset.c.system_id
            counts = self._rows(
                select(key, func.count().label("count"))
                .where(api_asset.c.is_deleted == "N", key.is_not(None))
                .group_by(key)
            )
            facets["downstreamSystemId"] = {str(r["system_id"]): int(r["count"]) for r in counts}
        total = sum(facets["status"].values())
        matched = sum(int(row["matched"]) for row in rows) if filters else total
        return facets, total, matched

    def get_assets(self, keyword=None, status=None, method=None, downstream_system_id=None, readiness=None):
        clauses = self._asset_list_filters(keyword, status, method, downstream_system_id, readiness=readiness)
        statement = (
            select(
                *self._asset_columns(),
                system_table.c.system_code,
                system_table.c.system_name,
                system_table.c.system_abbr,
                system_table.c.system_type,
            )
            .select_from(self._asset_from())
            .where(*clauses)
            .order_by(api_asset.c.api_code)
        )
        with database_transaction():
            return self._items(self._rows(statement))

    def get_assets_page(
        self, keyword=None, status=None, method=None, downstream_system_id=None,
        page=None, page_size=None, readiness=None, *, view=None, include_system_facets=True,
    ):
        page, page_size = resolve_paging(page, page_size)
        clauses = self._asset_list_filters(keyword, status, method, downstream_system_id, readiness=readiness)
        navigation = view == "navigation"
        summary = view == "summary"
        # A keyword needs the joined system labels. Readiness checks relations.
        # Keep both out of the unfiltered navigation query.
        window_count = bool(keyword or readiness)
        filters = () if navigation or window_count else clauses[1:]
        with database_transaction():
            facets, global_total, total = self._asset_facets(
                filters, include_systems=include_system_facets and not navigation,
            )
            items = []
            if not navigation:
                statement = (
                    select(
                        *self._asset_columns(summary=summary),
                        system_table.c.system_code,
                        system_table.c.system_name,
                        system_table.c.system_abbr,
                        system_table.c.system_type,
                    )
                    .select_from(self._asset_from())
                    .where(*clauses)
                    .order_by(api_asset.c.api_code)
                    .limit(page_size)
                )
                page = min(page, max(1, (total + page_size - 1) // page_size))
                if window_count:
                    # The global total bounds the requested offset. A window avoids
                    # repeating label searches and readiness probes for the count.
                    statement = statement.add_columns(func.count().over().label("matched_total"))
                rows = self._rows(statement.offset((page - 1) * page_size))
                if window_count:
                    if rows or page == 1:
                        total = int(rows[0]["matched_total"]) if rows else 0
                    else:
                        # A filtered offset past the end has no window row. The
                        # established API contract returns the last matching page.
                        counts = self._rows(
                            select(func.count().label("total"))
                            .select_from(self._asset_from() if keyword else api_asset)
                            .where(*clauses)
                        )
                        total = int(counts[0]["total"])
                        page = max(1, (total + page_size - 1) // page_size)
                        rows = self._rows(statement.offset((page - 1) * page_size)) if total else []
                if summary:
                    items = [self._item(row, params=[], fields=[], relations=[]) for row in rows]
                else:
                    items = self._items(rows)
        return {
            "items": items, "total": total, "page": page, "pageSize": page_size,
            "facets": facets, "stats": {"total": global_total},
        }

    def get_downstream_systems_page(
        self, *, page=None, page_size=None, keyword=None, used_only=False, selected_id=None, profile=None,
    ):
        page, page_size = resolve_paging(page, page_size)
        rows = self._rows(system_page_statement(
            keyword=keyword, profile=profile, used_only=used_only, selected_id=self._system_id(selected_id),
            page=page, page_size=page_size,
        ))
        items, selected, total = [], None, 0
        for row in rows:
            count = row.pop("matched_total")
            if row.pop("is_selected"):
                selected = row
            else:
                total = int(count)
                if row["id"] is not None:
                    items.append(row)
        return {"items": items, "selected": selected, "total": total, "page": page, "pageSize": page_size}

    def get_downstream_systems(self, keyword=None):
        clauses = [system_table.c.is_deleted == "N"]
        query = str(keyword or "").strip().lower()
        if query:
            escaped = escape_like_keyword(query)
            pattern = f"%{escaped}%"
            clauses.append(
                or_(
                    func.lower(system_table.c.system_name).like(
                        pattern, escape=LIKE_ESCAPE_CHAR
                    ),
                    func.lower(system_table.c.system_abbr).like(
                        pattern, escape=LIKE_ESCAPE_CHAR
                    ),
                )
            )
        statement = (
            select(*system_columns())
            .where(*clauses)
            .order_by(system_table.c.system_name)
        )
        return self._rows(statement)

    def get_asset(self, code, *, view=None):
        statement = (
            select(
                *self._asset_columns(),
                system_table.c.system_code,
                system_table.c.system_name,
                system_table.c.system_abbr,
                system_table.c.system_type,
            )
            .select_from(self._asset_from())
            .where(
                and_(
                    api_asset.c.api_code == str(code).strip().upper(),
                    api_asset.c.is_deleted == "N",
                )
            )
        )
        rows = self._rows(statement)
        if not rows:
            raise ApiAssetNotFoundError("API asset not found")
        if view == "reader":
            return self._item(rows[0], params=[], fields=[])
        return self._item(rows[0])

    def _insert_asset(self, item, api_pk):
        return insert(api_asset).values(
            api_pk=api_pk,
            api_code=item["code"],
            api_name=item["name"],
            method_code=item["method"],
            path_text=item["path"],
            version_text=item["version"],
            system_id=item["systemId"],
            api_type=item["type"],
            status_code=item["status"],
            owner_dept_name=item["ownerDept"],
            owner_name=item["ownerName"],
            maintainer_name=item["maintainerName"],
            description_text=item["description"],
            remark_desc=item["remark"],
            is_deleted="N",
            created_by=self._default_operator,
            updated_by=self._default_operator,
        )

    @actor_aware
    def create(self, payload):
        payload = payload or {}
        item = self._validate_asset(payload)
        with operation_log_service.audit(
            module_name="API资产",
            operation_type=OPERATION_TYPE_CREATE,
            operation_object=item["code"],
            operation_desc="新增API资产",
        ) as audit:
            if self._exists(item["code"]):
                raise ApiAssetExistsError("API asset already exists")
            self._execute([self._insert_asset(item, self._next(api_asset, api_asset.c.api_pk))])
            for key, kind in (("params", "params"), ("responseFields", "responseFields"), ("relations", "relations")):
                if key in payload:
                    self._replace_rows(item["code"], payload[key], kind)
            result = self.get_asset(item["code"])
            audit.after = result
            return result

    @actor_aware
    def update(self, code, payload):
        payload = payload or {}
        before = self.get_asset(code)
        item = self._validate_asset({**payload, "code": code})
        with operation_log_service.audit(
            module_name="API资产",
            operation_type=OPERATION_TYPE_UPDATE,
            operation_object=item["code"],
            operation_desc="编辑API资产",
        ) as audit:
            values = {
                "api_name": item["name"],
                "method_code": item["method"],
                "path_text": item["path"],
                "version_text": item["version"],
                "system_id": item["systemId"],
                "api_type": item["type"],
                "status_code": item["status"],
                "owner_dept_name": item["ownerDept"],
                "owner_name": item["ownerName"],
                "maintainer_name": item["maintainerName"],
                "description_text": item["description"],
                "remark_desc": item["remark"],
                "updated_by": self._default_operator,
                "updated_at": func.current_timestamp(),
            }
            self._execute([update(api_asset).where(api_asset.c.api_code == item["code"]).values(**values)])
            for key, kind in (("params", "params"), ("responseFields", "responseFields"), ("relations", "relations")):
                if key in payload:
                    self._replace_rows(item["code"], payload[key], kind)
            result = self.get_asset(item["code"])
            audit.before = before
            audit.after = result
            return result

    @actor_aware
    def update_status(self, code, payload):
        before = self.get_asset(code)
        status = str((payload or {}).get("status") or "").strip()
        if status not in BINARY_STATUS_VALUES:
            raise ApiAssetValidationError(
                "API asset validation failed",
                [{"field": "status", "message": "status is not allowed"}],
            )
        with operation_log_service.audit(
            module_name="API资产",
            operation_type=OPERATION_TYPE_UPDATE,
            operation_object=str(code).upper(),
            operation_desc="更新API资产状态",
        ) as audit:
            self._execute([
                update(api_asset)
                .where(api_asset.c.api_code == str(code).upper())
                .values(
                    status_code=status,
                    updated_by=self._default_operator,
                    updated_at=func.current_timestamp(),
                )
            ])
            result = self.get_asset(code)
            audit.before = before
            audit.after = result
            return result

    @actor_aware
    def replace_rows(self, code, rows, kind):
        before = self.get_asset(code)
        with operation_log_service.audit(
            module_name="API资产",
            operation_type=OPERATION_TYPE_UPDATE,
            operation_object=str(code).upper(),
            operation_desc=f"更新API资产{kind}",
        ) as audit:
            result = self._replace_rows(code, rows, kind)
            audit.before = before
            audit.after = result
            return result

    def _replace_rows(self, code, rows, kind):
        self.get_asset(code)
        values = self._validate_rows(rows, kind)
        code = str(code).strip().upper()
        specs = {
            "params": (api_param, api_param.c.param_pk),
            "responseFields": (api_response_field, api_response_field.c.field_pk),
            "relations": (api_relation, api_relation.c.relation_pk),
        }
        table, pk_column = specs[kind]
        next_id = self._next(table, pk_column)
        statements = [delete(table).where(table.c.api_code == code)]
        for index, row in enumerate(values):
            if kind == "params":
                statements.append(
                    insert(table).values(
                        param_pk=next_id + index,
                        api_code=code,
                        param_name=row["name"],
                        param_in=row["in"],
                        data_type=row["dataType"],
                        required_flag="Y" if row["required"] else "N",
                        description_text=row["description"],
                        example_value=row["example"],
                        sort_no=index,
                    )
                )
            elif kind == "responseFields":
                statements.append(
                    insert(table).values(
                        field_pk=next_id + index,
                        api_code=code,
                        field_name=row["name"],
                        data_type=row["dataType"],
                        description_text=row["description"],
                        example_value=row["example"],
                        sort_no=index,
                    )
                )
            else:
                statements.append(
                    insert(table).values(
                        relation_pk=next_id + index,
                        api_code=code,
                        relation_type=row["type"],
                        target_code=row["targetCode"],
                        target_name=row["targetName"],
                        sort_no=index,
                    )
                )
        self._execute(statements)
        return self.get_asset(code)

    @actor_aware
    def delete(self, code):
        before = self.get_asset(code)
        with operation_log_service.audit(
            module_name="API资产",
            operation_type=OPERATION_TYPE_DELETE,
            operation_object=str(code).upper(),
            operation_desc="删除API资产",
        ) as audit:
            self._execute([
                update(api_asset)
                .where(api_asset.c.api_code == str(code).upper())
                .values(
                    is_deleted="Y",
                    updated_by=self._default_operator,
                    updated_at=func.current_timestamp(),
                )
            ])
            audit.before = before


api_asset_service = ApiAssetService()
