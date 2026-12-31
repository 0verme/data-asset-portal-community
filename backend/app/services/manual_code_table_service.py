# Copyright 2025 Jearhe
#
# Licensed under the Apache License, Version 2.0 (the "License");
# you may not use this file except in compliance with the License.

from __future__ import annotations

import os
import re

from sqlalchemy import case, delete, func, insert, select, update

from ..application import AuditActorMixin, actor_aware
from ..db.code_ownership import ExactCode, HeaderCode
from ..db.service import CoreAccess
from ..contracts.parameter_dictionary import MANUAL_VALUE_PROTECTED_CODES, RESERVED_PARAM_CATEGORY_CODES
from ..db.manual_governance import registration
from ..db.tables import code_category, code_item, manual_code_table
from ..utils.catalog_id import decimal_catalog_id
from ..db.facade import database_read_snapshot
from ..security.public_field_policy import FIELD_CLASS_PERSON, public_field_class_visible, redact_public_text
from .catalog_page import matching_count, visible_keyword
from ..utils.pagination import resolve_paging
from .operation_log_service import (
    OPERATION_TYPE_CREATE,
    OPERATION_TYPE_DELETE,
    OPERATION_TYPE_DISABLE,
    OPERATION_TYPE_ENABLE,
    OPERATION_TYPE_UPDATE,
    operation_log_service,
)
from .write_conflicts import key_write, resolve_write_conflicts


TABLE_CODE_RE = re.compile(r"^[A-Z][A-Z0-9_]{1,63}$")
CODE_VALUE_RE = re.compile(r"^[A-Za-z][A-Za-z0-9_]{0,63}$")
TABLE_STYLES = {"enum", "dim", "status", "map", "custom"}
TABLE_STATUSES = {"enabled", "disabled"}
CODE_VALUE_STATUSES = {"enabled", "disabled"}


def _canonical_enum(column, allowed):
    # Use the same column collation as the CHECK constraint and list filters.
    # MySQL can accept e.g. "ÉNUM" for "enum" on historical imports.
    return case({key: key for key in sorted(allowed)}, value=column, else_=column)


class ManualCodeTableNotFoundError(Exception):
    def __init__(self, table_id):
        self.table_id = str(table_id)
        super().__init__(f"Manual code table not found: {self.table_id}")

    def to_dict(self):
        return {"code": "MANUAL_CODE_TABLE_NOT_FOUND", "message": str(self)}


class ManualCodeTableAlreadyExistsError(Exception):
    def __init__(self, table_code):
        self.table_code = table_code
        super().__init__(f"Manual code table already exists: {table_code}")

    def to_dict(self):
        return {"code": "MANUAL_CODE_TABLE_ALREADY_EXISTS", "message": str(self)}


class ManualCodeValueNotFoundError(Exception):
    def __init__(self, item_id):
        self.item_id = str(item_id)
        super().__init__(f"Manual code value not found: {self.item_id}")

    def to_dict(self):
        return {"code": "MANUAL_CODE_VALUE_NOT_FOUND", "message": str(self)}


class ManualCodeValueAlreadyExistsError(Exception):
    def __init__(self, code):
        self.code_value = code
        super().__init__(f"Manual code value already exists: {code}")

    def to_dict(self):
        return {"code": "MANUAL_CODE_VALUE_ALREADY_EXISTS", "message": str(self)}


class ManualCodeTableValidationError(Exception):
    def __init__(self, details):
        self.details = details
        super().__init__("Manual code table validation failed")

    def to_dict(self):
        return {
            "code": "MANUAL_CODE_TABLE_VALIDATION_FAILED",
            "message": "Manual code table validation failed",
            "details": self.details,
        }


class ManualCodeTableDataSourceError(Exception):
    def __init__(self, message):
        self.message = message
        super().__init__(message)

    def to_dict(self):
        return {"code": "MANUAL_CODE_TABLE_DATA_SOURCE_ERROR", "message": self.message}


class ManualCodeTableService(AuditActorMixin):
    def __init__(self):
        self._db_profile = os.getenv("ASSET_DB_PROFILE", "").strip()
        self._db = CoreAccess(
            profile_getter=lambda: self._db_profile,
            error_factory=ManualCodeTableDataSourceError,
        )

    def _fetch_rows(self, statement):
        return self._db.fetch_rows(statement)

    def _execute(self, statements):
        return self._db.execute_statements(statements)

    def _write(self, statements, *, recheck=None):
        with key_write(recheck):
            self._execute(statements)

    @staticmethod
    def _parse_id(table_id):
        key = decimal_catalog_id(table_id)
        if key is None:
            raise ManualCodeTableNotFoundError(table_id)
        return key

    def _next_id(self):
        return self._db.next_pk(manual_code_table, manual_code_table.c.table_id)

    def _next_code_value_id(self):
        return self._db.next_pk(code_item, code_item.c.item_id)

    @staticmethod
    def _parse_code_value_id(item_id):
        key = decimal_catalog_id(item_id)
        if key is None:
            raise ManualCodeValueNotFoundError(item_id)
        return key

    @staticmethod
    def _normalize_payload(payload):
        if not isinstance(payload, dict):
            raise ManualCodeTableValidationError(
                [{"field": "body", "message": "请求体必须是 JSON 对象"}]
            )

        item = {
            "tableCode": str(payload.get("tableCode") or "").strip().upper(),
            "tableName": str(payload.get("tableName") or "").strip(),
            "style": str(payload.get("style") or "").strip().lower(),
            "owner": str(payload.get("owner") or "").strip(),
            "status": str(payload.get("status") or "enabled").strip().lower(),
            "remark": str(payload.get("remark") or "").strip(),
        }
        details = []
        if not TABLE_CODE_RE.fullmatch(item["tableCode"]):
            details.append(
                {
                    "field": "tableCode",
                    "message": "表编码须以大写字母开头，只能包含大写字母、数字和下划线，长度为 2–64 位",
                }
            )
        if not item["tableName"]:
            details.append({"field": "tableName", "message": "表名称不能为空"})
        elif len(item["tableName"]) > 128:
            details.append({"field": "tableName", "message": "表名称不能超过 128 个字符"})
        if item["style"] not in TABLE_STYLES:
            details.append({"field": "style", "message": "表样式无效"})
        if item["status"] not in TABLE_STATUSES:
            details.append({"field": "status", "message": "状态无效"})
        if len(item["owner"]) > 64:
            details.append({"field": "owner", "message": "负责人不能超过 64 个字符"})
        if len(item["remark"]) > 1000:
            details.append({"field": "remark", "message": "说明不能超过 1000 个字符"})
        if details:
            raise ManualCodeTableValidationError(details)
        return item

    @staticmethod
    def _row_to_item(row):
        return {
            "id": str(row["table_id"]),
            "bindingState": row.get("binding_state") or "LEGACY",
            "tableCode": row["table_code"],
            "tableName": row["table_name"],
            "style": row["table_style"],
            "owner": row.get("owner_name") or "",
            "status": row["status_code"],
            "remark": row.get("remark") or "",
            "createdBy": row.get("created_by") or "",
            "createdAt": str(row.get("created_at") or ""),
            "updatedBy": row.get("updated_by") or "",
            "updatedAt": str(row.get("updated_at") or ""),
        }

    @staticmethod
    def _row_to_code_value(row):
        return {
            "id": str(row["item_id"]),
            "code": row["item_code"],
            "label": row["item_name"],
            "description": row.get("item_desc") or "",
            "status": "enabled" if str(row.get("is_active") or "").upper() == "Y" else "disabled",
            "updatedAt": str(row.get("updated_at") or ""),
        }

    @staticmethod
    def _normalize_code_value_payload(payload):
        if not isinstance(payload, dict):
            raise ManualCodeTableValidationError(
                [{"field": "body", "message": "请求体必须是 JSON 对象"}]
            )
        item = {
            "code": str(payload.get("code") or "").strip().upper(),
            "label": str(payload.get("label") or "").strip(),
            "description": str(payload.get("description") or "").strip(),
            "status": str(payload.get("status") or "enabled").strip().lower(),
        }
        details = []
        if not CODE_VALUE_RE.fullmatch(item["code"]):
            details.append({"field": "code", "message": "条目编码须以英文字母开头，只能包含字母、数字和下划线，长度为 1–64 位"})
        if not item["label"]:
            details.append({"field": "label", "message": "条目名称不能为空"})
        elif len(item["label"]) > 128:
            details.append({"field": "label", "message": "条目名称不能超过 128 个字符"})
        if len(item["description"]) > 512:
            details.append({"field": "description", "message": "条目说明不能超过 512 个字符"})
        if item["status"] not in CODE_VALUE_STATUSES:
            details.append({"field": "status", "message": "状态无效"})
        if details:
            raise ManualCodeTableValidationError(details)
        return item

    @staticmethod
    def _code_value_columns():
        return (
            code_item.c.item_id,
            code_item.c.item_code,
            code_item.c.item_name,
            code_item.c.item_desc,
            code_item.c.is_active,
            code_item.c.updated_at,
        )

    @staticmethod
    def _code_value_filters(table_code):
        return [
            code_item.c.category_code == table_code,
            func.upper(func.trim(code_item.c.category_code)).not_in(RESERVED_PARAM_CATEGORY_CODES),
        ]

    @staticmethod
    def _normalize_code_value_filters(keyword=None, status=None):
        normalized_status = str(status or "").strip().lower()
        if normalized_status and normalized_status not in CODE_VALUE_STATUSES:
            raise ManualCodeTableValidationError(
                [{"field": "status", "message": "状态无效"}]
            )
        return str(keyword or "").strip(), normalized_status

    def _ensure_manual_value_group(self, table_code):
        if (
            not TABLE_CODE_RE.fullmatch(table_code)
            or table_code in MANUAL_VALUE_PROTECTED_CODES
            or self._fetch_rows(
                select(code_category.c.category_id).where(
                    HeaderCode(code_category.c.category_code) == table_code
                ).limit(1)
            )
        ):
            raise ManualCodeTableValidationError(
                [{"field": "tableCode", "message": "门户参数、专属配置和历史共享码值仅供兼容读取"}]
            )

    def _code_value_group(self, table_id, *, for_write=False):
        table = self._lock_table(table_id) if for_write else self.get_table(table_id)
        raw_code = table["tableCode"]
        table_code = raw_code.strip().upper()
        if table_code in RESERVED_PARAM_CATEGORY_CODES:
            raise ManualCodeTableValidationError(
                [{"field": "tableCode", "message": "系统保留码值组不能通过手工码值表读取"}]
            )
        if for_write:
            self._ensure_manual_value_group(raw_code)
            self._ensure_header_owner(table_code, exclude=int(table["id"]))
            # Keep the original database group boundary, then reject *any*
            # non-identical spelling without returning the whole group.
            if self._fetch_rows(
                select(code_item.c.item_id).where(
                    ExactCode(code_item.c.category_code) != table_code,
                    func.upper(func.trim(code_item.c.category_code)) == table_code,
                ).limit(1)
            ):
                raise ManualCodeTableValidationError(
                    [{"field": "tableCode", "message": "历史码值归属存在冲突，暂时只读"}]
                )
        return table_code

    def _ensure_header_owner(self, table_code, *, exclude=None):
        statement = select(manual_code_table.c.table_id).where(
            HeaderCode(manual_code_table.c.table_code) == table_code
        )
        if exclude is not None:
            statement = statement.where(manual_code_table.c.table_id != exclude)
        if self._fetch_rows(statement.limit(1)):
            raise ManualCodeTableValidationError(
                [{"field": "tableCode", "message": "历史码值归属存在冲突，暂时只读"}]
            )

    def _ensure_table_available(self, table_code, *, exclude=None):
        statement = select(manual_code_table.c.table_id).where(manual_code_table.c.table_code == table_code)
        if exclude is not None:
            statement = statement.where(manual_code_table.c.table_id != exclude)
        if self._fetch_rows(statement.limit(1)):
            raise ManualCodeTableAlreadyExistsError(table_code)

    def _ensure_new_table_code(self, table_code, *, exclude=None):
        # Create reports an occupied code first. Rename must reject an existing
        # group of values first, even when it already has a header.
        if exclude is None:
            self._ensure_table_available(table_code)
        self._ensure_manual_value_group(table_code)
        if self._fetch_rows(
            select(code_item.c.item_id).where(
                func.upper(func.trim(code_item.c.category_code)) == table_code
            ).limit(1)
        ):
            raise ManualCodeTableValidationError(
                [{"field": "tableCode", "message": "该编码已有历史条目，请先核对归属"}]
            )
        if exclude is not None:
            self._ensure_table_available(table_code, exclude=exclude)
        self._ensure_header_owner(table_code, exclude=exclude)

    def _ensure_item_available(self, table_code, code, *, exclude=None):
        statement = select(code_item.c.item_id).where(
            code_item.c.category_code == table_code, code_item.c.item_code == code,
        )
        if exclude is not None:
            statement = statement.where(code_item.c.item_id != exclude)
        if self._fetch_rows(statement.limit(1)):
            raise ManualCodeValueAlreadyExistsError(code)

    def _has_code_values(self, table_code):
        return bool(self._fetch_rows(
            select(code_item.c.item_id).where(*self._code_value_filters(table_code)).limit(1)
        ))

    @database_read_snapshot()
    def get_code_values_page(
        self, table_id, *, keyword=None, status=None, page=None, page_size=None, profile="internal"
    ):
        table_code = self._code_value_group(table_id)
        keyword, status = self._normalize_code_value_filters(keyword, status)
        page, page_size = resolve_paging(page, page_size)
        group = self._code_value_filters(table_code)
        c = code_item.c
        filters = []
        if status:
            # A legacy flag is enabled exactly when its uppercase spelling is Y.
            active = ExactCode(func.upper(func.coalesce(c.is_active, ""))) == "Y"
            filters.append(active if status == "enabled" else ~active)
        if keyword:
            filters.append(visible_keyword((c.item_code, c.item_name, c.item_desc), keyword, profile))
        counts = select(func.count().label("total")).select_from(code_item).where(*group)
        if filters:
            counts = counts.add_columns(matching_count(filters).label("matched"))
        stats = self._fetch_rows(counts)[0]
        total = int(stats["matched"] if filters else stats["total"])
        page = min(page, max(1, (total + page_size - 1) // page_size))
        rows = self._fetch_rows(
            select(*self._code_value_columns())
            .where(*group, *filters)
            .order_by(c.display_order, c.item_code, c.item_id)
            .limit(page_size)
            .offset((page - 1) * page_size)
        ) if total else []
        return {
            "items": [self._row_to_code_value(row) for row in rows],
            "total": total,
            "page": page,
            "pageSize": page_size,
            "stats": {"total": int(stats["total"])},
        }

    @database_read_snapshot()
    def get_code_value(self, table_id, item_id):
        table_code = self._code_value_group(table_id)
        return self._code_value_for_group(table_code, item_id)

    def _code_value_for_group(self, table_code, item_id):
        normalized_id = self._parse_code_value_id(item_id)
        rows = self._fetch_rows(
            select(*self._code_value_columns()).where(
                *self._code_value_filters(table_code),
                code_item.c.item_id == normalized_id,
            )
        )
        if not rows:
            raise ManualCodeValueNotFoundError(item_id)
        return self._row_to_code_value(rows[0])

    @staticmethod
    def _columns():
        return (
            manual_code_table.c.table_id,
            select(case((registration.c.asset_id.is_(None), "UNBOUND"), else_="BOUND"))
            .where(registration.c.table_id == manual_code_table.c.table_id)
            .correlate(manual_code_table).scalar_subquery().label("binding_state"),
            manual_code_table.c.table_code,
            manual_code_table.c.table_name,
            _canonical_enum(manual_code_table.c.table_style, TABLE_STYLES).label("table_style"),
            manual_code_table.c.owner_name,
            _canonical_enum(manual_code_table.c.status_code, TABLE_STATUSES).label("status_code"),
            manual_code_table.c.remark,
            manual_code_table.c.created_by,
            manual_code_table.c.created_at,
            manual_code_table.c.updated_by,
            manual_code_table.c.updated_at,
        )

    @staticmethod
    def _build_filters(keyword=None, style=None, status=None, *, profile="internal"):
        clauses = []
        c = manual_code_table.c
        if style:
            clauses.append(c.table_style == style)
        if status:
            clauses.append(c.status_code == status)
        if keyword:
            searchable = [c.table_code, c.table_name, c.remark]
            if public_field_class_visible(FIELD_CLASS_PERSON, profile):
                searchable.append(c.owner_name)
            clauses.append(visible_keyword(searchable, keyword, profile))
        return clauses

    @staticmethod
    def _normalize_list_filters(keyword=None, style=None, status=None):
        normalized_style = str(style or "").strip().lower()
        normalized_status = str(status or "").strip().lower()
        if normalized_style and normalized_style not in TABLE_STYLES:
            raise ManualCodeTableValidationError(
                [{"field": "style", "message": "表样式无效"}]
            )
        if normalized_status and normalized_status not in TABLE_STATUSES:
            raise ManualCodeTableValidationError(
                [{"field": "status", "message": "状态无效"}]
            )
        return str(keyword or "").strip(), normalized_style, normalized_status

    def get_tables(self, keyword=None, style=None, status=None, *, profile="internal"):
        keyword, normalized_style, normalized_status = self._normalize_list_filters(
            keyword, style, status
        )
        statement = (
            select(*self._columns())
            .where(*self._build_filters(keyword, normalized_style, normalized_status, profile=profile))
            .order_by(
                manual_code_table.c.updated_at.desc(),
                manual_code_table.c.table_code,
                manual_code_table.c.table_id,
            )
        )
        return [self._row_to_item(row) for row in self._fetch_rows(statement)]

    def _table_counts(self, keyword, style, status, profile):
        # Each group carries both its global size and the keyword hit count.
        # Only enum pairs cross the DB boundary. Each facet ignores itself.
        c = manual_code_table.c
        query = select(
            _canonical_enum(c.table_style, TABLE_STYLES).label("style"),
            _canonical_enum(c.status_code, TABLE_STATUSES).label("status"),
            func.count().label("total"),
        ).group_by(c.table_style, c.status_code)
        if keyword:
            matches = matching_count(self._build_filters(keyword, profile=profile))
            query = query.add_columns(matches.label("matched"))
        stats = {"total": 0, "enabled": 0, "disabled": 0}
        styles, statuses, all_styles = {}, {"enabled": 0, "disabled": 0}, set()
        total = 0
        for row in self._fetch_rows(query):
            kind, state, count = row["style"], row["status"], int(row["total"])
            name = redact_public_text(kind, profile)
            all_styles.add(name)
            stats["total"] += count
            if state in TABLE_STATUSES:
                stats[state] += count
            hits = int(row["matched"]) if keyword else count
            if not hits:
                continue
            if not status or status == state:
                styles[name] = styles.get(name, 0) + hits
                if not style or style == kind:
                    total += hits
            if not style or style == kind:
                statuses[state] = statuses.get(state, 0) + hits
        stats["styleCount"] = len(all_styles)
        facets = {
            "styleTotal": sum(styles.values()), "styles": styles,
            "statusTotal": sum(statuses.values()),
            "statuses": {key: statuses[key] for key in ("enabled", "disabled")},
        }
        return total, stats, facets

    @database_read_snapshot()
    def get_tables_page(
        self, keyword=None, style=None, status=None, page=None, page_size=None, *, profile="internal"
    ):
        keyword, style, status = self._normalize_list_filters(keyword, style, status)
        page, page_size = resolve_paging(page, page_size)
        total, stats, facets = self._table_counts(keyword, style, status, profile)
        page = min(page, max(1, (total + page_size - 1) // page_size))
        c = manual_code_table.c
        rows = self._fetch_rows(
            select(*self._columns())
            .where(*self._build_filters(keyword, style, status, profile=profile))
            .order_by(c.updated_at.desc(), c.table_code, c.table_id)
            .limit(page_size)
            .offset((page - 1) * page_size)
        ) if total else []
        return {
            "items": [self._row_to_item(row) for row in rows],
            "total": total, "page": page, "pageSize": page_size, "stats": stats, "facets": facets,
        }

    def get_table(self, table_id):
        normalized_id = self._parse_id(table_id)
        statement = select(*self._columns()).where(
            manual_code_table.c.table_id == normalized_id
        )
        rows = self._fetch_rows(statement)
        if not rows:
            raise ManualCodeTableNotFoundError(table_id)
        return self._row_to_item(rows[0])

    def _lock_table(self, table_id):
        # Serialize row edits with table rename/deletion in the audited
        # transaction, using the same portable UPDATE lock as AI settings.
        normalized_id = self._parse_id(table_id)
        self._write([
            update(manual_code_table)
            .where(manual_code_table.c.table_id == normalized_id)
            .values(table_code=manual_code_table.c.table_code)
        ])
        table = self.get_table(normalized_id)
        if table.get("bindingState", "LEGACY") != "LEGACY":
            raise ManualCodeTableValidationError(
                [{"field": "tableId", "message": "已认领的码表请通过治理登记维护，历史明细仅供读取"}]
            )
        return table

    @actor_aware
    def create_code_value(self, table_id, payload):
        item = self._normalize_code_value_payload(payload)
        with resolve_write_conflicts(), operation_log_service.audit(
            module_name="码值条目维护",
            operation_type=OPERATION_TYPE_CREATE,
            operation_object=f"{table_id}/{item['code']}",
            operation_desc="新增码值条目",
        ) as audit:
            table_code = self._code_value_group(table_id, for_write=True)
            self._ensure_item_available(table_code, item["code"])
            item_id = self._next_code_value_id()
            self._write(
                [
                    insert(code_item).values(
                        item_id=item_id,
                        category_code=table_code,
                        item_code=item["code"],
                        item_name=item["label"],
                        item_desc=item["description"],
                        display_order=999,
                        is_active="Y" if item["status"] == "enabled" else "N",
                        created_by=self._default_operator,
                        updated_by=self._default_operator,
                    )
                ],
                recheck=lambda: self._ensure_item_available(table_code, item["code"]),
            )
            created = self._code_value_for_group(table_code, item_id)
            audit.operation_object = f"{table_code}/{created['code']}"
            audit.after = created
            return created

    @actor_aware
    def update_code_value(self, table_id, item_id, payload):
        item = self._normalize_code_value_payload(payload)
        normalized_id = self._parse_code_value_id(item_id)
        with resolve_write_conflicts(), operation_log_service.audit(
            module_name="码值条目维护",
            operation_type=OPERATION_TYPE_UPDATE,
            operation_object=f"{table_id}/{normalized_id}",
            operation_desc="编辑码值条目",
        ) as audit:
            table_code = self._code_value_group(table_id, for_write=True)
            before = self._code_value_for_group(table_code, normalized_id)
            if item["code"] != before["code"]:
                self._ensure_item_available(table_code, item["code"], exclude=normalized_id)
            self._write(
                [
                    update(code_item)
                    .where(
                        code_item.c.category_code == table_code,
                        code_item.c.item_id == normalized_id,
                    )
                    .values(
                        item_code=item["code"],
                        item_name=item["label"],
                        item_desc=item["description"],
                        is_active="Y" if item["status"] == "enabled" else "N",
                        updated_by=self._default_operator,
                        updated_at=func.current_timestamp(),
                    )
                ],
                recheck=lambda: self._ensure_item_available(table_code, item["code"], exclude=normalized_id),
            )
            after = self._code_value_for_group(table_code, normalized_id)
            audit.operation_object = f"{table_code}/{after['code']}"
            audit.before = before
            audit.after = after
            return after

    @actor_aware
    def update_code_value_status(self, table_id, item_id, status):
        normalized_status = str(status or "").strip().lower()
        if normalized_status not in CODE_VALUE_STATUSES:
            raise ManualCodeTableValidationError(
                [{"field": "status", "message": "状态无效"}]
            )
        operation_type = (
            OPERATION_TYPE_ENABLE
            if normalized_status == "enabled"
            else OPERATION_TYPE_DISABLE
        )
        normalized_id = self._parse_code_value_id(item_id)
        with resolve_write_conflicts(), operation_log_service.audit(
            module_name="码值条目维护",
            operation_type=operation_type,
            operation_object=f"{table_id}/{normalized_id}",
            operation_desc="更新码值条目状态",
        ) as audit:
            table_code = self._code_value_group(table_id, for_write=True)
            before = self._code_value_for_group(table_code, normalized_id)
            self._write(
                [
                    update(code_item)
                    .where(
                        code_item.c.category_code == table_code,
                        code_item.c.item_id == normalized_id,
                    )
                    .values(
                        is_active="Y" if normalized_status == "enabled" else "N",
                        updated_by=self._default_operator,
                        updated_at=func.current_timestamp(),
                    )
                ]
            )
            after = self._code_value_for_group(table_code, normalized_id)
            audit.operation_object = f"{table_code}/{after['code']}"
            audit.before = before
            audit.after = after
            return after

    @actor_aware
    def delete_code_value(self, table_id, item_id):
        normalized_id = self._parse_code_value_id(item_id)
        with resolve_write_conflicts(), operation_log_service.audit(
            module_name="码值条目维护",
            operation_type=OPERATION_TYPE_DELETE,
            operation_object=f"{table_id}/{normalized_id}",
            operation_desc="删除码值条目",
        ) as audit:
            table_code = self._code_value_group(table_id, for_write=True)
            before = self._code_value_for_group(table_code, normalized_id)
            self._write(
                [
                    delete(code_item).where(
                        code_item.c.category_code == table_code,
                        code_item.c.item_id == normalized_id,
                    )
                ]
            )
            audit.operation_object = f"{table_code}/{before['code']}"
            audit.before = before
            return before

    @actor_aware
    def create_table(self, payload):
        with resolve_write_conflicts(), operation_log_service.audit(
            module_name="码值表维护",
            operation_type=OPERATION_TYPE_CREATE,
            operation_desc="新增手工码值表",
        ) as audit:
            item = self._normalize_payload(payload)
            self._ensure_new_table_code(item["tableCode"])
            table_id = self._next_id()
            self._write(
                [
                    insert(manual_code_table).values(
                        table_id=table_id,
                        table_code=item["tableCode"],
                        table_name=item["tableName"],
                        table_style=item["style"],
                        owner_name=item["owner"],
                        status_code=item["status"],
                        remark=item["remark"],
                        created_by=self._default_operator,
                        updated_by=self._default_operator,
                    )
                ],
                recheck=lambda: self._ensure_table_available(item["tableCode"]),
            )
            created = self.get_table(table_id)
            audit.operation_object = created["tableCode"]
            audit.after = created
            return created

    @actor_aware
    def update_table(self, table_id, payload):
        with resolve_write_conflicts(), operation_log_service.audit(
            module_name="码值表维护",
            operation_type=OPERATION_TYPE_UPDATE,
            operation_object=str(table_id),
            operation_desc="编辑手工码值表",
        ) as audit:
            normalized_id = self._parse_id(table_id)
            before = self._lock_table(normalized_id)
            item = self._normalize_payload(payload)
            if item["tableCode"] != before["tableCode"]:
                self._ensure_manual_value_group(before["tableCode"])
                if self._has_code_values(before["tableCode"]):
                    raise ManualCodeTableValidationError(
                        [{"field": "tableCode", "message": "该码值表已有条目，不能修改表编码"}]
                    )
                self._ensure_new_table_code(item["tableCode"], exclude=normalized_id)
            self._write(
                [
                    update(manual_code_table)
                    .where(manual_code_table.c.table_id == normalized_id)
                    .values(
                        table_code=item["tableCode"],
                        table_name=item["tableName"],
                        table_style=item["style"],
                        owner_name=item["owner"],
                        status_code=item["status"],
                        remark=item["remark"],
                        updated_by=self._default_operator,
                        updated_at=func.current_timestamp(),
                    )
                ],
                recheck=lambda: self._ensure_table_available(item["tableCode"], exclude=normalized_id),
            )
            after = self.get_table(normalized_id)
            audit.operation_object = after["tableCode"]
            audit.before = before
            audit.after = after
            return after

    @actor_aware
    def update_status(self, table_id, status):
        normalized_status = str(status or "").strip().lower()
        if normalized_status not in TABLE_STATUSES:
            raise ManualCodeTableValidationError(
                [{"field": "status", "message": "状态无效"}]
            )
        operation_type = (
            OPERATION_TYPE_ENABLE
            if normalized_status == "enabled"
            else OPERATION_TYPE_DISABLE
        )
        with resolve_write_conflicts(), operation_log_service.audit(
            module_name="码值表维护",
            operation_type=operation_type,
            operation_object=str(table_id),
            operation_desc="更新手工码值表状态",
        ) as audit:
            normalized_id = self._parse_id(table_id)
            before = self._lock_table(normalized_id)
            self._write(
                [
                    update(manual_code_table)
                    .where(manual_code_table.c.table_id == normalized_id)
                    .values(
                        status_code=normalized_status,
                        updated_by=self._default_operator,
                        updated_at=func.current_timestamp(),
                    )
                ]
            )
            after = self.get_table(normalized_id)
            audit.operation_object = after["tableCode"]
            audit.before = before
            audit.after = after
            return after

    @actor_aware
    def delete_table(self, table_id):
        with resolve_write_conflicts(), operation_log_service.audit(
            module_name="码值表维护",
            operation_type=OPERATION_TYPE_DELETE,
            operation_object=str(table_id),
            operation_desc="删除手工码值表",
        ) as audit:
            normalized_id = self._parse_id(table_id)
            before = self._lock_table(normalized_id)
            self._ensure_manual_value_group(before["tableCode"])
            if self._has_code_values(before["tableCode"]):
                raise ManualCodeTableValidationError(
                    [{"field": "tableCode", "message": "请先处理该表的码值条目，再删除码值表"}]
                )
            self._write(
                [delete(manual_code_table).where(manual_code_table.c.table_id == normalized_id)]
            )
            audit.operation_object = before["tableCode"]
            audit.before = before


manual_code_table_service = ManualCodeTableService()
