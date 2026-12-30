# Copyright 2025 Jearhe
#
# Licensed under the Apache License, Version 2.0 (the "License");
# you may not use this file except in compliance with the License.
# You may obtain a copy of the License at
#
#     http://www.apache.org/licenses/LICENSE-2.0
#
# Unless required by applicable law or agreed to in writing, software
# distributed under the License is distributed on an "AS IS" BASIS,
# WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
# See the License for the specific language governing permissions and
# limitations under the License.

from __future__ import annotations

import logging
import os
import time
from contextlib import closing
from datetime import date, datetime
from typing import Any

from sqlalchemy import (  # pyright: ignore[reportMissingImports]
    String,
    and_,
    case,
    func,
    insert,
    select,
    update,
)

from ..application import AuditActorMixin, actor_aware
from ..contracts.field_mapping import (  # pyright: ignore[reportMissingImports]
    FieldMappingImportError,
    FieldMappingImportItemRequest,
    FieldMappingImportItemResult,
    FieldMappingImportRequest,
    FieldMappingImportResponse,
    FieldMappingImportSummary,
)
from ..db.code_ownership import ExactCode, HeaderCode
from ..db.facade import (
    active_transaction_connection,
    database_transaction,
    resolve_db_profile_name,
)
from ..db.mapping_identity import import_system_lock_probe, mapping_name_matches
from ..db.service import CoreAccess
from ..db.tables import data_source, mapping_field, mapping_table, upstream_system
from ..settings import get_page_size_limits
from ..utils.service_perf import log_slow_service_call
from .field_mapping_queries import (
    MappingFilters,
    active_mappings,
    field_order,
    field_page,
    mapping_stats,
    source_options_page,
    source_order,
    table_page,
    text_order,
)
from .readiness import present
from .operation_log_service import (
    OPERATION_TYPE_IMPORT,
    OperationLogService,
    operation_log_service,
)

LOGGER = logging.getLogger(__name__)

FIELD_SORT_COLUMNS = {
    "srcSystem": upstream_system.c.system_name,
    "srcTable": mapping_table.c.source_table_name,
    "srcField": mapping_field.c.source_field_name,
    "srcType": mapping_field.c.source_field_type,
    "srcComment": mapping_field.c.source_field_comment,
    "targetTable": mapping_table.c.target_table_name,
    "targetField": mapping_field.c.target_field_name,
    "mappingRule": mapping_field.c.mapping_rule,
}
FIELD_MAPPING_EXPORT_BATCH_SIZE = 200


def _mapping_updated_at():
    # Keep driver values for _format_date, including legacy SQLite text.
    # Result typing alone avoids ISO parsing without casting or changing MAX.
    return func.coalesce(
        mapping_field.c.updated_at, mapping_table.c.updated_at, func.current_timestamp(),
        type_=String(),
    )


class FieldMappingDataSourceError(Exception):
    def __init__(self, message):
        self.message = message
        super().__init__(message)

    def to_dict(self):
        return {"code": "FIELD_MAPPING_DATA_SOURCE_ERROR", "message": self.message}


class FieldMappingImportItemError(ValueError):
    """A business error that can be reported without aborting other items."""

    def __init__(self, code: str, message: str):
        self.code = code
        self.message = message
        super().__init__(message)


_ENABLED_DATA_SOURCE_STATUSES = frozenset(
    {"Y", "YES", "TRUE", "1", "ACTIVE", "ENABLED"}
)
_IMPORT_BATCH_SIZE = 100
_TABLE_COMPARE_KEYS = (
    "upstream_system_id",
    "data_source_id",
    "source_table_name",
    "source_table_cn",
    "target_layer_code",
    "target_table_name",
    "load_mode",
    "field_total_count",
    "mapped_field_count",
    "table_desc",
)
_FIELD_COMPARE_KEYS = (
    "source_field_name",
    "source_field_type",
    "source_field_comment",
    "target_field_name",
    "mapping_rule",
    "field_order",
)


class FieldMappingService(AuditActorMixin):
    def __init__(
        self,
        *,
        db: CoreAccess | None = None,
        operation_logs: OperationLogService | None = None,
        db_profile: str | None = None,
    ):
        self._db_profile = (db_profile or os.getenv("ASSET_DB_PROFILE", "")).strip()
        self._db = db or CoreAccess(
            profile_getter=lambda: self._db_profile,
            error_factory=FieldMappingDataSourceError,
        )
        self._operation_logs = operation_logs or operation_log_service

    def _profile(self) -> str:
        return self._db_profile or resolve_db_profile_name()

    def _fetch_rows(self, statement):
        return self._db.fetch_rows(statement)

    def _fetch_rows_logged(
        self, statement, *, purpose, method, page=None, page_size=None, keyword=None
    ):
        started_at = time.perf_counter()
        try:
            return self._fetch_rows(statement)
        finally:
            log_slow_service_call(
                LOGGER,
                service="FieldMappingService",
                method=method,
                purpose=purpose,
                started_at=started_at,
                page=page,
                page_size=page_size,
                keyword=keyword,
            )

    @staticmethod
    def _format_date(value):
        if isinstance(value, datetime):
            return value.strftime("%Y-%m-%d")
        if isinstance(value, date):
            return value.strftime("%Y-%m-%d")
        text = str(value or "").strip()
        return text[:10] if len(text) >= 10 else text

    @staticmethod
    def _build_where(params=None):
        return MappingFilters.from_params(params).joined()

    def _resolve_paging(self, params=None):
        default_page_size, max_page_size = get_page_size_limits(50)
        params = params or {}
        try:
            page = int(params.get("page") or 1)
        except (TypeError, ValueError):
            page = 1
        try:
            page_size = int(
                params.get("pageSize") or params.get("limit") or default_page_size
            )
        except (TypeError, ValueError):
            page_size = default_page_size
        return max(1, page), max(1, min(max_page_size, page_size))

    @staticmethod
    def _is_active(value: Any) -> bool:
        return str(value or "").strip().upper() == "N"

    @staticmethod
    def _is_enabled_status(value: Any) -> bool:
        return str(value or "").strip().upper() in _ENABLED_DATA_SOURCE_STATUSES

    @staticmethod
    def _optional_text(value: Any) -> str | None:
        if value is None:
            return None
        normalized = str(value).strip()
        return normalized or None

    @staticmethod
    def _safe_int(value: Any, default: int = 0) -> int:
        try:
            return int(value)
        except (TypeError, ValueError, OverflowError):
            return default

    @staticmethod
    def _same_value(key: str, left: Any, right: Any) -> bool:
        if key in {
            "source_table_name",
            "target_table_name",
            "source_field_name",
            "target_field_name",
            "target_layer_code",
        }:
            return (
                str(left or "").strip().casefold()
                == str(right or "").strip().casefold()
            )
        if key in {
            "source_table_cn",
            "table_desc",
            "source_field_type",
            "source_field_comment",
        }:
            left_text = "" if left is None else str(left).strip()
            right_text = "" if right is None else str(right).strip()
            return left_text == right_text
        return left == right

    @staticmethod
    def _provided(model: Any, field_name: str) -> bool:
        return field_name in getattr(model, "model_fields_set", set())

    def _load_import_data_source(self, data_source_id: int, *, for_update: bool) -> None:
        statement = select(
            data_source.c.source_id,
            data_source.c.status_code,
            data_source.c.is_deleted,
        ).where(data_source.c.source_id == data_source_id)
        rows = self._fetch_rows(self._db.for_update(statement) if for_update else statement)
        if not rows:
            raise FieldMappingImportItemError(
                "DATA_SOURCE_NOT_FOUND", "数据源不存在或已删除"
            )
        row = rows[0]
        if not self._is_active(row.get("is_deleted")) or not self._is_enabled_status(
            row.get("status_code")
        ):
            raise FieldMappingImportItemError(
                "DATA_SOURCE_NOT_AVAILABLE", "数据源不存在或未启用"
            )

    @staticmethod
    def _eligible_systems(data_source_id: int):
        c = upstream_system.c
        # Two eligible rows prove ambiguity. Apply the same spelling and
        # whitespace rules as the explicit-ID path before limiting.
        return (
            select(c.system_pk, c.data_source_id, c.is_deleted, c.status_code)
            .where(
                c.data_source_id == data_source_id,
                ExactCode(HeaderCode(c.is_deleted)) == "N",
                ExactCode(HeaderCode(c.status_code)).in_(sorted(_ENABLED_DATA_SOURCE_STATUSES)),
            )
            .order_by(c.system_pk)
            .limit(2)
        )

    def _import_owner_hint(self, item: FieldMappingImportItemRequest) -> int | None:
        if item.source_system_id is not None or item.data_source_id is None:
            return None
        statement = import_system_lock_probe(
            self._db.provider(), self._eligible_systems(item.data_source_id)
        )
        if statement is None:
            return None
        rows = self._fetch_rows(statement)
        if not rows:
            self._load_import_data_source(item.data_source_id, for_update=False)
            raise FieldMappingImportItemError(
                "UPSTREAM_SYSTEM_NOT_AVAILABLE", "上游系统不存在或未启用"
            )
        return int(rows[0]["system_pk"])

    def _load_import_source_system(
        self, item: FieldMappingImportItemRequest, *, for_update: bool, owner_hint: int | None
    ) -> tuple[int, int | None]:
        requested_source_system_id = item.source_system_id
        requested_data_source_id = item.data_source_id
        lock_id = requested_source_system_id if owner_hint is None else owner_hint
        if lock_id is not None:
            c = upstream_system.c
            statement = select(c.system_pk, c.data_source_id, c.is_deleted, c.status_code).where(
                c.system_pk == lock_id
            )
        elif requested_data_source_id is not None:
            statement = self._eligible_systems(requested_data_source_id)
        else:
            raise FieldMappingImportItemError(
                "UPSTREAM_SYSTEM_NOT_FOUND", "必须提供有效的上游系统标识"
            )

        # Lock one candidate before its data source, in upstream edit order.
        # MySQL uses a primary-key probe to avoid a secondary-index lock first.
        if for_update and requested_source_system_id is None:
            statement = statement.with_only_columns(upstream_system.c.system_pk).limit(1)
        rows = self._fetch_rows(self._db.for_update(statement) if for_update else statement)
        if requested_data_source_id is not None:
            self._load_import_data_source(requested_data_source_id, for_update=for_update)
            if for_update and requested_source_system_id is None:
                # Waiting for the source lock can also expose a second owner
                # under READ COMMITTED. Recheck without reversing lock order.
                locked_id = rows[0]["system_pk"] if rows else None
                rows = self._fetch_rows(self._eligible_systems(requested_data_source_id))
                if len(rows) == 1 and rows[0]["system_pk"] != locked_id:
                    rows = []
        if requested_source_system_id is not None and not rows:
            raise FieldMappingImportItemError(
                "UPSTREAM_SYSTEM_NOT_FOUND", "上游系统不存在或已删除"
            )
        if len(rows) > 1:
            raise FieldMappingImportItemError(
                "UPSTREAM_SYSTEM_AMBIGUOUS",
                "数据源对应多个有效上游系统，请改用 sourceSystemId",
            )
        if not rows or not self._is_active(rows[0]["is_deleted"]) or not self._is_enabled_status(
            rows[0]["status_code"]
        ):
            raise FieldMappingImportItemError(
                "UPSTREAM_SYSTEM_NOT_AVAILABLE", "上游系统不存在或未启用"
            )
        owner = rows[0]
        resolved_source_system_id = self._safe_int(owner["system_pk"])
        if resolved_source_system_id <= 0:
            raise FieldMappingImportItemError(
                "UPSTREAM_SYSTEM_NOT_FOUND", "上游系统主键无效"
            )
        owner_data_source_id = owner["data_source_id"]
        if owner_data_source_id is not None:
            owner_data_source_id = int(owner_data_source_id)
        if (
            requested_data_source_id is not None
            and owner_data_source_id != requested_data_source_id
        ):
            raise FieldMappingImportItemError(
                "IDENTITY_MISMATCH", "sourceSystemId 与 dataSourceId 不属于同一上游系统"
            )
        if owner_data_source_id is not None and requested_data_source_id is None:
            self._load_import_data_source(owner_data_source_id, for_update=for_update)
        return resolved_source_system_id, owner_data_source_id

    @classmethod
    def _mapping_business_identity(
        cls,
        source_system_id: Any,
        source_table: Any,
        target_layer: Any,
        target_table: Any,
        load_mode: Any,
    ) -> tuple[Any, ...]:
        def normalized(value: Any) -> str | None:
            text = cls._optional_text(value)
            return text.casefold() if text else None

        return (
            cls._safe_int(source_system_id),
            normalized(source_table),
            normalized(target_layer) or "dwf",
            normalized(target_table),
            normalized(load_mode),
        )

    @staticmethod
    def _raise_duplicate_mapping_identity(rows: list[dict[str, Any]]) -> None:
        table_pks = sorted(
            FieldMappingService._safe_int(row.get("table_pk")) for row in rows
        )
        raise FieldMappingImportItemError(
            "DUPLICATE_MAPPING_IDENTITY",
            "完整表映射业务身份对应多条记录，需先人工核对："
            f"table_pk={table_pks}",
        )

    def _matching_import_tables(
        self, values: dict[str, Any], *, excluding_table_pk: int | None = None
    ) -> list[dict[str, Any]]:
        def identity(row):
            return self._mapping_business_identity(
                row["upstream_system_id"],
                row["source_table_name"],
                row["target_layer_code"],
                row["target_table_name"],
                row["load_mode"],
            )

        wanted = identity(values)
        owner, source, layer, target, mode = wanted
        c = mapping_table.c
        # Retired rows can be restored. Include them and preserve the complete
        # conflict list, but never fetch descriptions for an exclusion check.
        if excluding_table_pk is None:
            statement = select(c.table_pk, c.is_deleted, *(c[key] for key in _TABLE_COMPARE_KEYS))
        else:
            statement = select(
                c.table_pk, c.upstream_system_id, c.source_table_name,
                c.target_layer_code, c.target_table_name, c.load_mode,
            ).where(c.table_pk != excluding_table_pk)
        rows = self._fetch_rows(statement.where(
            c.upstream_system_id == owner,
            mapping_name_matches(c.source_table_name, source),
            mapping_name_matches(c.target_layer_code, layer, default="dwf"),
            mapping_name_matches(c.target_table_name, target),
            mapping_name_matches(c.load_mode, mode),
        ))
        return [row for row in rows if identity(row) == wanted]

    def _load_import_table(
        self,
        source_system_id: int,
        source_table: str,
        *,
        target_layer: str,
        target_table: str | None,
        load_mode: str | None,
        table_pk: int | None = None,
    ) -> dict[str, Any] | None:
        if table_pk is not None:
            c = mapping_table.c
            rows = self._fetch_rows(
                select(c.table_pk, c.is_deleted, *(c[key] for key in _TABLE_COMPARE_KEYS))
                .where(c.upstream_system_id == source_system_id, c.table_pk == table_pk)
            )
            # The owner and primary key are exact. Check the name in Python so
            # an accent-insensitive collation cannot grant access to a namesake.
            if not rows or not self._same_value(
                "source_table_name", rows[0]["source_table_name"], source_table
            ):
                raise FieldMappingImportItemError(
                    "TABLE_MAPPING_NOT_FOUND",
                    "tablePk 不属于指定的上游系统和源表映射",
                )
            return rows[0]

        matches = self._matching_import_tables({
            "upstream_system_id": source_system_id,
            "source_table_name": source_table,
            "target_layer_code": target_layer,
            "target_table_name": target_table,
            "load_mode": load_mode,
        })
        if len(matches) > 1:
            self._raise_duplicate_mapping_identity(matches)
        return matches[0] if matches else None

    def _load_import_fields(
        self, table_pk: int
    ) -> dict[tuple[str, str], dict[str, Any]]:
        rows = self._fetch_rows(
            select(
                mapping_field.c.field_pk,
                mapping_field.c.is_deleted,
                *(mapping_field.c[key] for key in _FIELD_COMPARE_KEYS),
            )
            .where(mapping_field.c.table_pk == table_pk)
            .order_by(mapping_field.c.field_pk.asc())
        )
        result: dict[tuple[str, str], dict[str, Any]] = {}
        for row in rows:
            key = self._field_identity(
                row.get("source_field_name"), row.get("target_field_name")
            )
            previous = result.get(key)
            if previous is None:
                result[key] = row
                continue
            if self._is_active(previous.get("is_deleted")) and self._is_active(
                row.get("is_deleted")
            ):
                raise FieldMappingImportItemError(
                    "DUPLICATE_FIELD_IDENTITY",
                    "同一表映射存在重复的源字段和目标字段",
                )
            if not self._is_active(previous.get("is_deleted")) and self._is_active(
                row.get("is_deleted")
            ):
                result[key] = row
        return result

    @staticmethod
    def _field_identity(source_field: Any, target_field: Any) -> tuple[str, str]:
        return (
            str(source_field or "").strip().casefold(),
            str(target_field or "").strip().casefold(),
        )

    @staticmethod
    def _field_values_from_row(row: dict[str, Any]) -> dict[str, Any]:
        return {key: row.get(key) for key in _FIELD_COMPARE_KEYS}

    def _normalize_import_field(
        self,
        field: FieldMappingImportItemRequest,
        current: dict[str, Any] | None,
    ) -> dict[str, Any]:
        values = {
            "source_field_name": field.source_field,
            "source_field_type": field.source_type,
            "source_field_comment": field.source_comment,
            "target_field_name": field.target_field,
            "mapping_rule": field.mapping_rule,
            "field_order": field.field_order,
        }
        if current is not None:
            for model_name, column_name in (
                ("source_type", "source_field_type"),
                ("source_comment", "source_field_comment"),
                ("target_field", "target_field_name"),
                ("mapping_rule", "mapping_rule"),
            ):
                if not self._provided(field, model_name):
                    values[column_name] = current.get(column_name)
            values["source_field_name"] = (
                current.get("source_field_name") or field.source_field
            )
        values["source_field_name"] = str(values["source_field_name"]).strip()
        values["source_field_type"] = self._optional_text(values["source_field_type"])
        values["source_field_comment"] = self._optional_text(
            values["source_field_comment"]
        )
        values["target_field_name"] = self._optional_text(values["target_field_name"])
        values["mapping_rule"] = str(values["mapping_rule"] or "待补充").strip()
        values["field_order"] = self._safe_int(values["field_order"])
        if values["field_order"] < 1:
            raise FieldMappingImportItemError(
                "INVALID_FIELD_ORDER", "字段顺序必须是正整数"
            )
        return values

    @classmethod
    def _field_content_equal(
        cls, current: dict[str, Any], desired: dict[str, Any]
    ) -> bool:
        return all(
            cls._same_value(key, current.get(key), desired.get(key))
            for key in _FIELD_COMPARE_KEYS
        )

    @classmethod
    def _table_content_equal(
        cls, current: dict[str, Any], desired: dict[str, Any]
    ) -> bool:
        return all(
            cls._same_value(key, current.get(key), desired.get(key))
            for key in _TABLE_COMPARE_KEYS
        )

    def _prepare_import_item(
        self, index: int, item: FieldMappingImportItemRequest, *,
        for_update: bool = False, owner_hint: int | None = None,
    ) -> dict[str, Any]:
        source_system_id, data_source_id = self._load_import_source_system(
            item, for_update=for_update, owner_hint=owner_hint
        )
        source_table = item.source_table.strip()
        provided = getattr(item, "model_fields_set", set())
        # Preserve the identity of dotless i and other exceptional Unicode
        # spellings. Case conversions may also expand beyond VARCHAR(32).
        layer = item.target_layer.strip()
        requested_target_layer = layer.upper()
        if len(requested_target_layer) > 32 or requested_target_layer.casefold() != layer.casefold():
            requested_target_layer = layer
        requested_target_table = self._optional_text(item.target_table)
        requested_load_mode = self._optional_text(item.load_mode)
        if requested_load_mode and len(folded := requested_load_mode.casefold()) <= 32:
            requested_load_mode = folded
        current_table = self._load_import_table(
            source_system_id,
            source_table,
            target_layer=requested_target_layer,
            target_table=requested_target_table,
            load_mode=requested_load_mode,
            table_pk=item.table_pk,
        )
        current_fields = (
            self._load_import_fields(self._safe_int(current_table.get("table_pk")))
            if current_table is not None
            else {}
        )
        field_actions: list[dict[str, Any]] = []
        final_fields = {
            key: row
            for key, row in current_fields.items()
            if self._is_active(row.get("is_deleted"))
        }
        seen_incoming: set[tuple[str, str]] = set()
        for field in item.fields:
            identity = self._field_identity(field.source_field, field.target_field)
            if identity in seen_incoming:
                raise FieldMappingImportItemError(
                    "DUPLICATE_FIELD_IDENTITY",
                    "请求中存在重复的源字段和目标字段",
                )
            seen_incoming.add(identity)
            current = current_fields.get(identity)
            desired = self._normalize_import_field(field, current)
            if current is None:
                action = "create"
            elif not self._is_active(
                current.get("is_deleted")
            ) or not self._field_content_equal(current, desired):
                action = "update"
            else:
                action = "unchanged"
            field_actions.append(
                {"action": action, "current": current, "values": desired}
            )
            final_fields[identity] = desired

        if current_table is None or "source_table_cn" in provided:
            source_table_cn = item.source_table_cn
        else:
            source_table_cn = current_table.get("source_table_cn")
        if current_table is None and "source_table_cn" not in provided:
            source_table_cn = source_table
        if current_table is None or "target_layer" in provided:
            target_layer = requested_target_layer
        else:
            target_layer = self._optional_text(current_table.get("target_layer_code")) or "DWF"
        if current_table is None or "target_table" in provided:
            target_table = requested_target_table
        else:
            target_table = self._optional_text(current_table.get("target_table_name"))
        if current_table is None or "load_mode" in provided:
            load_mode = requested_load_mode
        else:
            # Do not silently turn an unknown historical code into an active
            # one when updating unrelated fields. Explicit values are canonical.
            load_mode = current_table.get("load_mode")
        if current_table is None or "table_desc" in provided:
            table_desc = self._optional_text(item.table_desc)
        else:
            table_desc = self._optional_text(current_table.get("table_desc"))

        table_values = {
            "upstream_system_id": source_system_id,
            "data_source_id": data_source_id,
            "source_table_name": current_table.get("source_table_name")
            if current_table is not None
            else source_table,
            "source_table_cn": self._optional_text(source_table_cn),
            "target_layer_code": target_layer,
            "target_table_name": target_table,
            "load_mode": load_mode,
            "field_total_count": len(final_fields),
            "mapped_field_count": sum(
                bool(str(values.get("target_field_name") or "").strip())
                for values in final_fields.values()
            ),
            "table_desc": table_desc,
        }
        # Without a primary key the complete identity has already been checked.
        # With a key, merge omitted values before checking the other rows.
        if item.table_pk is not None:
            conflicts = self._matching_import_tables(
                table_values, excluding_table_pk=item.table_pk
            )
            if conflicts:
                self._raise_duplicate_mapping_identity(conflicts)
        table_changed = (
            current_table is None
            or not self._is_active(current_table.get("is_deleted"))
            or not self._table_content_equal(current_table, table_values)
        )
        field_changed = any(
            action["action"] in {"create", "update"} for action in field_actions
        )
        action = (
            "created"
            if current_table is None
            else "updated"
            if table_changed or field_changed
            else "unchanged"
        )
        identity = {
            "sourceSystemId": source_system_id,
            "upstreamSystemId": source_system_id,
            # Historical non-positive links still need validation and storage.
            # The optional public alias only accepts positive IDs.
            "dataSourceId": data_source_id if data_source_id is not None and data_source_id > 0 else None,
            "sourceTable": table_values["source_table_name"],
            "targetLayer": table_values["target_layer_code"],
            "targetTable": table_values["target_table_name"],
            "loadMode": table_values["load_mode"],
        }
        before = None
        if for_update and current_table is not None and action == "updated":
            before = {
                "table": {key: current_table.get(key) for key in _TABLE_COMPARE_KEYS},
                "fields": [
                    self._field_values_from_row(row)
                    for row in current_fields.values()
                    if self._is_active(row.get("is_deleted"))
                ],
            }
        return {
            "index": index,
            "table_values": table_values,
            "field_actions": field_actions,
            "table_pk": self._safe_int(current_table["table_pk"])
            if current_table is not None
            else None,
            "action": action,
            "identity": identity,
            "field_count": len(final_fields),
            "created_field_count": sum(
                field_action["action"] == "create" for field_action in field_actions
            ),
            "updated_field_count": sum(
                field_action["action"] == "update" for field_action in field_actions
            ),
            "unchanged_field_count": sum(
                field_action["action"] == "unchanged" for field_action in field_actions
            ),
            "before": before,
        }

    @staticmethod
    def _import_item_result(prepared: dict[str, Any]) -> dict[str, Any]:
        identity = {
            **prepared["identity"],
            "tablePk": prepared.get("table_pk"),
        }
        return FieldMappingImportItemResult(
            index=prepared["index"],
            identity=identity,
            action=prepared["action"],
            field_count=prepared["field_count"],
            created_field_count=prepared["created_field_count"],
            updated_field_count=prepared["updated_field_count"],
            unchanged_field_count=prepared["unchanged_field_count"],
        ).model_dump(by_alias=True, exclude_none=True)

    def _persist_import_item(self, prepared: dict[str, Any]) -> None:
        table_pk = prepared["table_pk"]
        table_values = prepared["table_values"]
        operator = self._default_operator
        if table_pk is None:
            table_pk = self._db.next_pk(mapping_table, mapping_table.c.table_pk)
            prepared["table_pk"] = table_pk
            self._db.execute(
                insert(mapping_table).values(
                    table_pk=table_pk,
                    **table_values,
                    is_deleted="N",
                    created_by=operator,
                    created_at=func.current_timestamp(),
                    updated_by=operator,
                    updated_at=func.current_timestamp(),
                    latest_mapping_time=func.current_timestamp(),
                )
            )
        else:
            self._db.execute(
                update(mapping_table)
                .where(mapping_table.c.table_pk == table_pk)
                .values(
                    **table_values,
                    is_deleted="N",
                    updated_by=operator,
                    updated_at=func.current_timestamp(),
                    latest_mapping_time=func.current_timestamp(),
                )
            )

        # Keep ID assignment in input order. All batches and the required
        # audit belong to the same item transaction. Do not retry failed DML.
        creates = []
        updates = []
        for action in prepared["field_actions"]:
            if action["action"] == "unchanged":
                continue
            values = {**action["values"], "is_deleted": "N", "updated_by": operator}
            if action["action"] == "create":
                creates.append({**values, "table_pk": table_pk, "created_by": operator})
            else:
                updates.append({**values, "field_pk": action["current"]["field_pk"]})

        if creates:
            # All four baselines supply CURRENT_TIMESTAMP on insertion.
            start = self._db.next_pk(mapping_field, mapping_field.c.field_pk)
            for field_pk, row in enumerate(creates, start):
                row["field_pk"] = field_pk
            for offset in range(0, len(creates), _IMPORT_BATCH_SIZE):
                self._db.insert_rows(mapping_field, creates[offset:offset + _IMPORT_BATCH_SIZE])
        for offset in range(0, len(updates), _IMPORT_BATCH_SIZE):
            batch = updates[offset:offset + _IMPORT_BATCH_SIZE]
            self._db.update_rows(mapping_field, batch, timestamp=mapping_field.c.updated_at)

    def _preview_import_item(
        self, index: int, item: FieldMappingImportItemRequest
    ) -> dict[str, Any]:
        with database_transaction():
            prepared = self._prepare_import_item(index, item)
        return self._import_item_result(prepared)

    def _import_one_item(
        self, index: int, item: FieldMappingImportItemRequest
    ) -> dict[str, Any]:
        hint = self._import_owner_hint(item)
        with database_transaction():
            prepared = self._prepare_import_item(index, item, for_update=True, owner_hint=hint)
            result = self._import_item_result(prepared)
            if prepared["action"] == "unchanged":
                return result

            self._persist_import_item(prepared)
            result = self._import_item_result(prepared)
            connection = active_transaction_connection(self._profile())
            if connection is None:
                raise RuntimeError(
                    "Required field mapping audit did not use a database connection"
                )
            self._operation_logs.record_required_audit(
                connection=connection,
                module_name="字段映射",
                operation_type=OPERATION_TYPE_IMPORT,
                operation_object=(
                    f"{prepared['identity'].get('sourceSystemId')}:{item.source_table}"
                ),
                before=prepared["before"],
                after=result,
                operation_desc="导入字段映射",
            )
            return result

    @staticmethod
    def _failed_import_item(
        index: int,
        item: FieldMappingImportItemRequest,
        error: FieldMappingImportItemError,
    ) -> dict[str, Any]:
        return FieldMappingImportItemResult(
            index=index,
            identity={
                "sourceSystemId": item.source_system_id,
                "upstreamSystemId": item.source_system_id,
                "dataSourceId": item.data_source_id,
                "sourceTable": item.source_table,
                "targetLayer": item.target_layer,
                "targetTable": item.target_table,
                "loadMode": item.load_mode,
                "tablePk": item.table_pk,
            },
            action="failed",
            field_count=0,
            error=FieldMappingImportError(code=error.code, message=error.message),
        ).model_dump(by_alias=True, exclude_none=True)

    @actor_aware
    def import_mappings(self, request: FieldMappingImportRequest) -> dict[str, Any]:
        if not isinstance(request, FieldMappingImportRequest):
            request = FieldMappingImportRequest.model_validate(request)
        results: list[dict[str, Any]] = []
        for index, item in enumerate(request.items):
            try:
                result = (
                    self._preview_import_item(index, item)
                    if request.dry_run
                    else self._import_one_item(index, item)
                )
            except FieldMappingImportItemError as error:
                result = self._failed_import_item(index, item, error)
            except Exception:
                LOGGER.exception(
                    "Field mapping import item failed: index=%s data_source_id=%s source_table=%s",
                    index,
                    item.data_source_id,
                    item.source_table,
                )
                result = self._failed_import_item(
                    index,
                    item,
                    FieldMappingImportItemError(
                        "IMPORT_FAILED", "字段映射导入失败，请查看服务日志"
                    ),
                )
            results.append(result)

        summary_values = {
            "received": len(request.items),
            "created": sum(item["action"] == "created" for item in results),
            "updated": sum(item["action"] == "updated" for item in results),
            "unchanged": sum(item["action"] == "unchanged" for item in results),
            "failed": sum(item["action"] == "failed" for item in results),
            "field_count": sum(item.get("fieldCount", 0) for item in results),
            "created_field_count": sum(
                item.get("createdFieldCount", 0) for item in results
            ),
            "updated_field_count": sum(
                item.get("updatedFieldCount", 0) for item in results
            ),
            "unchanged_field_count": sum(
                item.get("unchangedFieldCount", 0) for item in results
            ),
        }
        return FieldMappingImportResponse(
            mode=request.mode,
            dry_run=request.dry_run,
            summary=FieldMappingImportSummary(**summary_values),
            items=results,
        ).model_dump(by_alias=True, exclude_none=True)

    @staticmethod
    def _table_default_order_terms():
        return [
            *source_order(),
            *text_order(mapping_table.c.target_table_name),
            mapping_table.c.table_pk.asc(),
        ]

    @staticmethod
    def _field_select():
        return (
            mapping_field.c.field_pk,
            mapping_table.c.table_pk.label("table_pk"),
            data_source.c.source_id.label("data_source_id"),
            mapping_table.c.upstream_system_id.label("source_system_id"),
            mapping_table.c.upstream_system_id.label("upstream_system_id"),
            upstream_system.c.system_abbr.label("system_code"),
            upstream_system.c.system_name.label("system_name"),
            upstream_system.c.system_abbr.label("system_abbr"),
            mapping_table.c.source_table_name,
            mapping_table.c.source_table_cn,
            func.coalesce(mapping_table.c.target_layer_code, "").label(
                "target_layer_code"
            ),
            func.coalesce(mapping_table.c.target_table_name, "").label(
                "target_table_name"
            ),
            func.coalesce(mapping_table.c.load_mode, "").label("load_mode"),
            mapping_field.c.source_field_name,
            func.coalesce(mapping_field.c.source_field_type, "").label(
                "source_field_type"
            ),
            func.coalesce(mapping_field.c.source_field_comment, "").label(
                "source_field_comment"
            ),
            func.coalesce(mapping_field.c.target_field_name, "").label(
                "target_field_name"
            ),
            func.coalesce(mapping_field.c.mapping_rule, "待补充").label("mapping_rule"),
            _mapping_updated_at().label("updated_at"),
        )

    def _row_to_field_mapping(self, row):
        source_system_id = row.get("source_system_id", row.get("upstream_system_id"))
        data_source_id = row.get("data_source_id", source_system_id)
        system_name = row.get("system_name", row.get("src_system"))
        system_code = row.get("system_code", row.get("system_abbr"))
        return {
            "tablePk": row["table_pk"],
            "fieldPk": row.get("field_pk"),
            "dataSourceId": data_source_id,
            "sourceSystemId": source_system_id,
            "upstreamSystemId": source_system_id,
            "systemName": system_name,
            "systemCode": system_code,
            "srcSystem": system_name,
            "systemAbbr": row.get("system_abbr", system_code),
            "srcTable": row["source_table_name"],
            "srcTableCn": row["source_table_cn"] or row["source_table_name"],
            "srcField": row["source_field_name"],
            "srcType": row["source_field_type"],
            "srcComment": row["source_field_comment"],
            "targetLayer": row["target_layer_code"],
            "targetTable": row["target_table_name"],
            "loadMode": row["load_mode"],
            "targetField": row["target_field_name"],
            "mappingRule": row["mapping_rule"],
            "updatedAt": self._format_date(row["updated_at"]),
        }

    def get_source_options(self, params, *, profile):
        page, size = self._resolve_paging(params)
        offset = (page - 1) * size
        rows = self._fetch_rows_logged(
            source_options_page(params, profile, size, offset),
            purpose="mapping source options",
            method="get_source_options",
            page=page,
            page_size=size,
            keyword=params.get("keyword"),
        )
        total = int(rows[0]["total"]) if rows else 0
        items = [
            {
                "id": row["system_pk"],
                "sourceSystemId": row["system_pk"],
                "name": row["system_name"],
                "systemCode": row["system_abbr"],
            }
            for row in rows if offset < total
        ]
        return {"items": items, "page": page, "pageSize": size, "total": total}

    def get_source_systems(self):
        statement = (
            select(
                upstream_system.c.system_pk.label("source_system_id"),
                data_source.c.source_id.label("data_source_id"),
                upstream_system.c.system_name.label("system_name"),
                upstream_system.c.system_abbr.label("system_code"),
                func.count().label("count"),
            )
            .select_from(active_mappings())
            .group_by(
                upstream_system.c.system_pk,
                data_source.c.source_id,
                upstream_system.c.system_name,
                upstream_system.c.system_abbr,
            )
            .order_by(
                upstream_system.c.system_name,
                upstream_system.c.system_abbr,
                upstream_system.c.system_pk,
            )
        )
        return [
            {
                "id": row["source_system_id"],
                "sourceSystemId": row["source_system_id"],
                "upstreamSystemId": row["source_system_id"],
                "dataSourceId": row["data_source_id"],
                "name": row["system_name"],
                "systemName": row["system_name"],
                "systemCode": row["system_code"],
                "systemAbbr": row["system_code"],
                "count": self._safe_int(row.get("count")),
            }
            for row in self._fetch_rows_logged(
                statement,
                purpose="mapping source systems",
                method="get_source_systems",
            )
        ]

    def get_stats(self, params=None):
        statement = mapping_stats(MappingFilters.from_params(params))
        row = (
            self._fetch_rows_logged(
                statement,
                purpose="mapping stats",
                method="get_stats",
                keyword=(params or {}).get("keyword"),
            )
            or [{}]
        )[0]
        total_count = self._safe_int(row.get("field_count"))
        table_count = self._safe_int(row.get("source_table_count"))
        mapped_count = self._safe_int(row.get("mapped_field_count"))
        configured_table_count = self._safe_int(row.get("configured_table_count"))
        empty_comment_count = self._safe_int(row.get("empty_comment_count"))
        result = {
            "sourceSystemCount": self._safe_int(row.get("source_system_count")),
            "sourceTableCount": table_count,
            "fieldCount": total_count,
            "mappedFieldCount": mapped_count,
            "unmappedFieldCount": total_count - mapped_count,
            "configuredTableCount": configured_table_count,
            "incompleteTableCount": table_count - configured_table_count,
            "emptyCommentCount": empty_comment_count,
            "emptyCommentRate": round(empty_comment_count * 100 / total_count)
            if total_count
            else 0,
            "coverage": round(mapped_count * 100 / total_count)
            if total_count
            else None,
            "tableConfigCoverage": round(configured_table_count * 100 / table_count)
            if table_count
            else None,
        }
        return result

    def get_field_mappings(self, params=None):
        with database_transaction():
            return self._get_field_mappings(params)

    def _get_field_mappings(self, params=None):
        page, page_size = self._resolve_paging(params)
        statement = field_page(
            MappingFilters.from_params(params),
            self._field_select(),
            self._custom_field_order(params),
            page_size,
            (page - 1) * page_size,
        )
        rows = self._fetch_rows_logged(
            statement,
            purpose="mapping field page",
            method="get_field_mappings",
            page=page,
            page_size=page_size,
            keyword=(params or {}).get("keyword"),
        )
        total = self._safe_int(rows[0].get("total")) if rows else 0
        items = [
            self._row_to_field_mapping(row) for row in rows
            if row["field_pk"] is not None
        ]
        return {"items": items, "total": total, "page": page, "pageSize": page_size}

    def _export_batches(self, statement, project, *, method, params):
        size = FIELD_MAPPING_EXPORT_BATCH_SIZE
        with closing(self._db.iter_row_batches(statement, size)) as batches:
            while True:
                # Include query startup on the first fetch. Exclude CSV writing
                # and time spent suspended in the consumer between fetches.
                started_at = time.perf_counter()
                try:
                    rows = next(batches, None)
                finally:
                    log_slow_service_call(
                        LOGGER, service="FieldMappingService", method=method,
                        purpose="mapping export fetch", started_at=started_at,
                        page_size=size, keyword=(params or {}).get("keyword"),
                    )
                if rows is None:
                    return
                yield [project(row) for row in rows]

    def iter_field_mapping_export_batches(self, params=None):
        statement = (
            select(*self._field_select())
            .select_from(active_mappings())
            .where(*self._build_where(params))
            .order_by(*self._resolve_field_order(params))
        )
        yield from self._export_batches(
            statement, self._row_to_field_mapping, method="iter_field_mapping_export_batches", params=params,
        )

    @staticmethod
    def _custom_field_order(params=None):
        params = params or {}
        sort_key = str(params.get("sortKey") or "").strip()
        sort_direction = (
            "DESC"
            if str(params.get("sortDirection") or "").strip().lower() == "desc"
            else "ASC"
        )
        sort_column = FIELD_SORT_COLUMNS.get(sort_key)
        return [] if sort_column is None else text_order(sort_column, sort_direction)

    def _resolve_field_order(self, params=None):
        return field_order(self._custom_field_order(params))

    def _resolve_table_export_order(self, params=None, sort_columns=None):
        params = params or {}
        sort_column = (sort_columns or {}).get(
            str(params.get("sortKey") or "").strip()
        )
        if sort_column is None:
            return self._table_default_order_terms()
        direction = str(params.get("sortDirection") or "").strip().lower()
        sort_term = sort_column.desc() if direction == "desc" else sort_column.asc()
        return [sort_term, *self._table_default_order_terms()]

    def get_table_mappings(self, params=None):
        with database_transaction():
            return self._get_table_mappings(params)

    def _table_projection(self, *, export_params=None):
        source_table_cn = func.coalesce(
            mapping_table.c.source_table_cn, mapping_table.c.source_table_name
        ).label("source_table_cn")
        field_count_expression = func.count(mapping_field.c.field_pk)
        mapped_count_expression = func.sum(
            case(
                (
                    present(mapping_field.c.target_field_name),
                    1,
                ),
                else_=0,
            )
        )
        empty_comment_count_expression = func.sum(
            case(
                (
                    func.coalesce(
                        func.length(func.trim(mapping_field.c.source_field_comment)), 0
                    )
                    == 0,
                    1,
                ),
                else_=0,
            )
        )
        empty_comment_rate_expression = func.round(
            empty_comment_count_expression * 100.0
            / func.nullif(field_count_expression, 0)
        )
        table_sort_columns = {
            "srcSystem": func.coalesce(upstream_system.c.system_name, ""),
            "srcTable": func.coalesce(mapping_table.c.source_table_name, ""),
            "srcTableCn": source_table_cn,
            "targetLayer": func.coalesce(mapping_table.c.target_layer_code, ""),
            "targetTable": func.coalesce(mapping_table.c.target_table_name, ""),
            "loadMode": func.coalesce(mapping_table.c.load_mode, ""),
            "mappedCount": mapped_count_expression,
            "emptyCommentRate": empty_comment_rate_expression,
        }
        order_terms = (
            self._resolve_table_export_order(export_params, table_sort_columns)
            if export_params is not None
            else self._table_default_order_terms()
        )
        statement = (
            select(
                mapping_table.c.table_pk.label("table_pk"),
                data_source.c.source_id.label("data_source_id"),
                mapping_table.c.upstream_system_id.label("source_system_id"),
                mapping_table.c.upstream_system_id.label("upstream_system_id"),
                upstream_system.c.system_abbr.label("system_code"),
                upstream_system.c.system_name.label("system_name"),
                upstream_system.c.system_abbr.label("system_abbr"),
                mapping_table.c.source_table_name,
                source_table_cn,
                func.coalesce(mapping_table.c.target_layer_code, "").label(
                    "target_layer_code"
                ),
                func.coalesce(mapping_table.c.target_table_name, "").label(
                    "target_table_name"
                ),
                func.coalesce(mapping_table.c.load_mode, "").label("load_mode"),
                field_count_expression.label("field_count"),
                mapped_count_expression.label("mapped_count"),
                empty_comment_count_expression.label("empty_comment_count"),
                func.max(_mapping_updated_at()).label("updated_at"),
            )
            .group_by(
                data_source.c.source_id,
                mapping_table.c.table_pk,
                mapping_table.c.upstream_system_id,
                upstream_system.c.system_pk,
                upstream_system.c.system_abbr,
                upstream_system.c.system_name,
                mapping_table.c.source_table_name,
                mapping_table.c.source_table_cn,
                mapping_table.c.target_layer_code,
                mapping_table.c.target_table_name,
                mapping_table.c.load_mode,
            )
            .order_by(*order_terms)
        )
        return statement, order_terms

    def _get_table_mappings(self, params=None):
        page, page_size = self._resolve_paging(params)
        offset = (page - 1) * page_size
        statement, order_terms = self._table_projection()
        tree, count = table_page(MappingFilters.from_params(params), order_terms, page_size, offset)
        statement = statement.add_columns(count).select_from(tree)
        rows = self._fetch_rows_logged(
            statement,
            purpose="mapping table page",
            method="get_table_mappings",
            page=page,
            page_size=page_size,
            keyword=(params or {}).get("keyword"),
        )
        total = self._safe_int(rows[0]["total"]) if rows else 0
        items = [self._row_to_table_mapping(row) for row in rows] if offset < total else []
        return {"items": items, "total": total, "page": page, "pageSize": page_size}

    def _row_to_table_mapping(self, row):
        source_system_id = row.get(
            "source_system_id", row.get("upstream_system_id")
        )
        data_source_id = row.get("data_source_id", source_system_id)
        system_name = row.get("system_name", row.get("src_system"))
        system_code = row.get("system_code", row.get("system_abbr"))
        field_count = self._safe_int(row.get("field_count"))
        empty_comment_count = self._safe_int(row.get("empty_comment_count"))
        return {
            "tablePk": row["table_pk"],
            "dataSourceId": data_source_id,
            "sourceSystemId": source_system_id,
            "upstreamSystemId": source_system_id,
            "systemName": system_name,
            "systemCode": system_code,
            "srcSystem": system_name,
            "systemAbbr": row.get("system_abbr", system_code),
            "srcTable": row["source_table_name"],
            "srcTableCn": row["source_table_cn"],
            "targetLayer": row["target_layer_code"],
            "targetTable": row["target_table_name"],
            "loadMode": row["load_mode"],
            "fieldCount": field_count,
            "mappedCount": self._safe_int(row.get("mapped_count")),
            "emptyCommentCount": empty_comment_count,
            "emptyCommentRate": round(empty_comment_count * 100 / field_count)
            if field_count
            else 0,
            "updatedAt": self._format_date(row["updated_at"]),
        }

    def iter_table_mapping_export_batches(self, params=None):
        # Aggregate and sort across the full match once, even for a sort by rate.
        statement, _ = self._table_projection(export_params=params or {})
        statement = statement.select_from(active_mappings()).where(*self._build_where(params))
        yield from self._export_batches(
            statement, self._row_to_table_mapping, method="iter_table_mapping_export_batches", params=params,
        )


field_mapping_service = FieldMappingService()
