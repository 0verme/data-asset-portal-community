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

import json
import logging
import os
import re
from copy import deepcopy
from time import perf_counter

from pydantic import ValidationError
from sqlalchemy import String, and_, cast, delete, func, insert, or_, select, update

from ..application import AuditActorMixin, actor_aware
from ..contracts.models import UNLOAD_TIME_PATTERN, UnloadInterval
from .system_page import system_counts, system_page
from .business_option_catalog import get_business_option_catalog
from .common_code_service import (
    CommonCodeCategoryNotFoundError,
    CommonCodeDataSourceError,
    common_code_service,
)
from ..db.facade import database_transaction
from ..db.service import CoreAccess
from ..db.tables import (
    data_source,
    mapping_table,
    upstream_change_log,
    upstream_system,
    upstream_unload_time,
)
from ..security.public_field_policy import (
    FIELD_CLASS_CONNECTION,
    FIELD_CLASS_PERSON,
    public_field_class_visible,
)
from ..settings import get_page_size_limits
from ..utils.service_perf import log_slow_service_call
from ..utils.like_utils import LIKE_ESCAPE_CHAR, escape_like_keyword
from .operation_log_service import (
    OPERATION_TYPE_CREATE,
    OPERATION_TYPE_DELETE,
    OPERATION_TYPE_DISABLE,
    OPERATION_TYPE_ENABLE,
    OPERATION_TYPE_UPDATE,
    operation_log_service,
)


SYSTEM_ID_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")
TIME_RE = re.compile(UNLOAD_TIME_PATTERN)
DEFAULT_UPSTREAM_STATUS = {"enabled", "disabled"}
# Keep the service usable while an older installation is waiting for the
# dictionary migration; an existing catalog still remains the source of truth.
DEFAULT_UPSTREAM_DB_TYPES = {
    "POSTGRESQL": "PostgreSQL",
    "MYSQL": "MySQL",
    "ORACLE": "Oracle",
    "SQL_SERVER": "SQL Server",
    "MONGODB": "MongoDB",
    "KAFKA": "Kafka",
    "OBJECT_STORAGE": "Object Storage",
    "OTHER": "其他",
}
DEFAULT_UPSTREAM_DEPTS = {
    "PRODUCT_OPERATIONS": "商品运营部",
    "MEMBER_OPERATIONS": "会员运营部",
    "TRADE_OPERATIONS": "交易运营部",
    "STORE_OPERATIONS": "门店运营部",
    "SUPPLY_CHAIN": "供应链部",
    "MARKETING": "市场营销部",
    "FULFILLMENT": "履约运营部",
    "CUSTOMER_SERVICE": "客户服务部",
}
LOGGER = logging.getLogger(__name__)


class UpstreamSystemNotFoundError(Exception):
    def __init__(self, system_id):
        self.system_id = system_id
        super().__init__(f"Upstream system not found: {system_id}")

    def to_dict(self):
        return {"code": "UPSTREAM_SYSTEM_NOT_FOUND", "message": f"Upstream system not found: {self.system_id}"}


class UpstreamSystemAlreadyExistsError(Exception):
    def __init__(self, system_id):
        self.system_id = system_id
        super().__init__(f"Upstream system already exists: {system_id}")

    def to_dict(self):
        return {"code": "UPSTREAM_SYSTEM_ALREADY_EXISTS", "message": f"Upstream system already exists: {self.system_id}"}


class UpstreamSystemReferencedError(Exception):
    def __init__(self, system_id):
        self.system_id = system_id
        super().__init__(
            f"Cannot delete upstream system {system_id}: field mappings still reference it"
        )

    def to_dict(self):
        return {
            "code": "UPSTREAM_SYSTEM_REFERENCED",
            "message": str(self),
        }


class UpstreamValidationError(Exception):
    def __init__(self, details):
        self.details = details
        super().__init__("Upstream validation failed")

    def to_dict(self):
        return {"code": "UPSTREAM_VALIDATION_FAILED", "message": "Upstream validation failed", "details": self.details}


class UpstreamDataSourceError(Exception):
    def __init__(self, message):
        self.message = message
        super().__init__(message)

    def to_dict(self):
        return {"code": "UPSTREAM_DATA_SOURCE_ERROR", "message": self.message}


def _normalize_schedule(payload, current, details):
    times = payload.get("unloadTimes", [])
    interval = payload.get("unloadInterval")
    # An older client may echo [] or omit times while editing other fields.
    # Require an explicit null before accepting a switch back to fixed times.
    if "unloadInterval" not in payload and current and current.get("unloadInterval"):
        if times != []:
            details.append({"field": "unloadInterval", "message": "set unloadInterval to null to use fixed times"})
        return [], current["unloadInterval"]

    if interval is not None:
        if times != []:
            details.append({"field": "unloadInterval", "message": "omit unloadTimes or use [] with an interval"})
        try:
            interval = UnloadInterval.model_validate(interval).model_dump()
        except ValidationError as error:
            for issue in error.errors(include_input=False):
                # Unknown keys have no input of their own in the editor.
                field = "unloadInterval"
                if issue["loc"] and issue["loc"][0] in UnloadInterval.model_fields:
                    field += "." + issue["loc"][0]
                details.append({"field": field, "message": issue["msg"]})
        return [], interval

    if not isinstance(times, list) or not times:
        details.append({"field": "unloadTimes", "message": "unloadTimes must contain at least one time"})
        return [], None
    normalized = set()
    for index, value in enumerate(times):
        if not isinstance(value, str) or not TIME_RE.fullmatch(value.strip()):
            details.append({"field": f"unloadTimes[{index}]", "message": "time format must be HH:mm"})
        else:
            normalized.add(value.strip())
    return sorted(normalized), None


def _schedule_columns(item):
    interval = item["unloadInterval"] or {}
    count = UnloadInterval.model_validate(interval).daily_count() if interval else len(item["unloadTimes"])
    return {
        "unload_count": count,
        "unload_interval_minutes": interval.get("minutes"),
        "unload_start_time": interval.get("startTime"),
        "unload_end_time": interval.get("endTime"),
    }


class UpstreamService(AuditActorMixin):
    def __init__(self):
        self._db_profile = os.getenv("ASSET_DB_PROFILE", "").strip()
        self._db = CoreAccess(
            profile_getter=lambda: self._db_profile,
            error_factory=UpstreamDataSourceError,
        )

    def _fetch_rows(self, statement):
        return self._db.fetch_rows(statement)

    def _fetch_rows_logged(self, sql, *, purpose, method, page=None, page_size=None, keyword=None):
        started_at = perf_counter()
        try:
            return self._fetch_rows(sql)
        finally:
            log_slow_service_call(
                LOGGER,
                service="UpstreamService",
                method=method,
                purpose=purpose,
                started_at=started_at,
                page=page,
                page_size=page_size,
                keyword=keyword,
            )

    def _execute(self, statements):
        return self._db.execute_statements(statements)

    def _next_id(self, table, column):
        return self._db.next_pk(table, column)

    @staticmethod
    def _coerce_db_integer(value, field):
        try:
            return int(value)
        except (TypeError, ValueError) as error:
            raise UpstreamDataSourceError(f"数据库字段 {field} 不是有效整数") from error

    def _get_allowed_status_values(self):
        try:
            return {value for value in common_code_service.get_item_values("SYSTEM_STATUS") if value}
        except CommonCodeDataSourceError as error:
            raise UpstreamDataSourceError("业务码表数据源不可用，请稍后重试") from error
        except CommonCodeCategoryNotFoundError:
            return set(DEFAULT_UPSTREAM_STATUS)

    def _get_option_contract(self, category_code, fallback):
        try:
            items = common_code_service.get_items(category_code)
        except CommonCodeDataSourceError as error:
            raise UpstreamDataSourceError("业务码表数据源不可用，请稍后重试") from error
        except CommonCodeCategoryNotFoundError:
            items = None
        return self._option_contract(items, fallback)

    @staticmethod
    def _option_contract(items, fallback):
        if items is None:
            if isinstance(fallback, dict):
                items = [
                    {"code": str(code), "name": str(value), "value": str(value)}
                    for code, value in fallback.items()
                    if value
                ]
            else:
                items = [
                    {"code": str(value), "name": str(value), "value": str(value)}
                    for value in fallback
                    if value
                ]

        values = set()
        aliases = {}
        for item in items:
            if not isinstance(item, dict):
                continue
            value = str(item.get("value") or item.get("name") or "").strip()
            if not value:
                continue
            values.add(value)
            for alias in (value, item.get("name"), item.get("code")):
                alias_key = str(alias or "").strip().casefold()
                if alias_key:
                    aliases.setdefault(alias_key, value)
        return values, aliases

    def _page_aliases(self):
        try:
            catalog = get_business_option_catalog(["UPSTREAM_DB_TYPE", "UPSTREAM_DEPT"])
        except CommonCodeDataSourceError as error:
            raise UpstreamDataSourceError("业务码表数据源不可用，请稍后重试") from error
        display = {
            key: self._option_contract(catalog["categories"][code], set())[1]
            for key, code in (("dbType", "UPSTREAM_DB_TYPE"), ("dept", "UPSTREAM_DEPT"))
        }
        # Missing (pre-migration) DB types accept legacy filter aliases. An
        # existing but empty category intentionally has no configured aliases.
        filters = display["dbType"]
        if "UPSTREAM_DB_TYPE" in catalog["missingCategories"]:
            filters = self._option_contract(None, DEFAULT_UPSTREAM_DB_TYPES)[1]
        return display, filters

    def _get_allowed_values(self, category_code, fallback):
        values, _aliases = self._get_option_contract(category_code, fallback)
        return values

    @staticmethod
    def _normalize_option_value(value, aliases):
        normalized = str(value or "").strip()
        return aliases.get(normalized.casefold(), normalized)

    def _display_option_value(self, category_code, value, aliases=None):
        if aliases is None:
            _values, aliases = self._get_option_contract(category_code, set())
        return self._normalize_option_value(value, aliases)

    def _normalize_payload(self, payload, current=None):
        details = []
        if not isinstance(payload, dict):
            raise UpstreamValidationError([{"field": "body", "message": "Request body must be a JSON object"}])

        system_id = str(payload.get("id") or "").strip()
        abbr = str(payload.get("abbr") or "").strip()
        name = str(payload.get("name") or "").strip()
        host = str(payload.get("host") or "").strip()
        db_type = str(payload.get("dbType") or "").strip()
        dept = str(payload.get("dept") or "").strip()
        status = str(payload.get("status") or "").strip()
        allowed_status = self._get_allowed_status_values()
        allowed_db_types, db_type_aliases = self._get_option_contract(
            "UPSTREAM_DB_TYPE", DEFAULT_UPSTREAM_DB_TYPES
        )
        allowed_depts, dept_aliases = self._get_option_contract(
            "UPSTREAM_DEPT", set()
        )
        db_type = self._normalize_option_value(db_type, db_type_aliases)
        dept = self._normalize_option_value(dept, dept_aliases)

        if not system_id:
            details.append({"field": "id", "message": "id is required"})
        elif not SYSTEM_ID_RE.fullmatch(system_id):
            details.append({"field": "id", "message": "id format is invalid"})
        if not abbr:
            details.append({"field": "abbr", "message": "abbr is required"})
        if not name:
            details.append({"field": "name", "message": "name is required"})
        if not db_type:
            details.append({"field": "dbType", "message": "dbType is required"})
        elif db_type not in allowed_db_types and (current or {}).get("dbType") != db_type:
            details.append({"field": "dbType", "message": f"“{db_type}”不是有效选项"})
        if not host:
            details.append({"field": "host", "message": "host is required"})
        if dept and dept not in allowed_depts and (current or {}).get("dept") != dept:
            details.append({"field": "dept", "message": f"“{dept}”不是有效选项"})
        if status not in allowed_status:
            details.append({"field": "status", "message": f"status is not allowed: {status}"})
        unload_times, interval = _normalize_schedule(payload, current, details)
        if details:
            raise UpstreamValidationError(details)

        return {
            "id": system_id,
            "abbr": abbr.upper(),
            "name": name,
            "dbType": db_type,
            "host": host,
            "db": str(payload.get("db") or "").strip(),
            "schema": str(payload.get("schema") or "").strip(),
            "unloadTimes": unload_times,
            "unloadInterval": interval,
            "status": status,
            "owner": str(payload.get("owner") or "").strip(),
            "dept": dept,
            "desc": str(payload.get("desc") or "").strip(),
        }

    def _resolve_paging(self, page=None, page_size=None):
        default_page_size, max_page_size = get_page_size_limits(20)
        try:
            normalized_page = int(page or 1)
        except (TypeError, ValueError):
            normalized_page = 1
        try:
            normalized_page_size = int(page_size or default_page_size)
        except (TypeError, ValueError):
            normalized_page_size = default_page_size
        normalized_page = max(1, normalized_page)
        normalized_page_size = max(1, min(max_page_size, normalized_page_size))
        return normalized_page, normalized_page_size

    def _build_system_where(self, keyword=None, status=None, db_type=None, profile=None, literal_keyword=False,
                            db_aliases=None):
        clauses = [upstream_system.c.is_deleted == "N"]
        if status:
            clauses.append(upstream_system.c.status_code == str(status).strip())
        if db_type:
            # Older rows may store a dictionary code, while the UI receives its
            # display value. Filter both forms before COUNT and LIMIT.
            aliases = db_aliases
            if aliases is None:
                _values, aliases = self._get_option_contract("UPSTREAM_DB_TYPE", DEFAULT_UPSTREAM_DB_TYPES)
            value = self._normalize_option_value(db_type, aliases)
            candidates = {str(db_type).strip().casefold(), value.casefold()}
            candidates.update(alias for alias, target in aliases.items() if target == value)
            clauses.append(func.lower(upstream_system.c.db_type).in_(sorted(candidates)))
        normalized_keyword = str(keyword or "").strip().lower()
        if normalized_keyword:
            pattern = f"%{escape_like_keyword(normalized_keyword) if literal_keyword else normalized_keyword}%"
            escape = LIKE_ESCAPE_CHAR if literal_keyword else None
            columns = [
                upstream_system.c.system_id,
                upstream_system.c.system_abbr,
                upstream_system.c.system_name,
                upstream_system.c.dept_name,
                upstream_system.c.system_desc,
                cast(upstream_system.c.unload_interval_minutes, String),
                upstream_system.c.unload_start_time,
                upstream_system.c.unload_end_time,
            ]
            # Person identity and connection locators follow the same public
            # catalog profile as response projection, so a hidden field cannot
            # be used as a keyword search side channel.
            if public_field_class_visible(FIELD_CLASS_PERSON, profile):
                columns.append(upstream_system.c.owner_name)
            if public_field_class_visible(FIELD_CLASS_CONNECTION, profile):
                columns.extend([
                    upstream_system.c.host_name,
                    upstream_system.c.db_name,
                    upstream_system.c.schema_name,
                ])
            clauses.append(or_(
                *[
                    func.lower(func.coalesce(column, "")).like(pattern, escape=escape)
                    for column in columns
                ],
                select(1).where(
                    upstream_system.c.unload_interval_minutes.is_(None),
                    upstream_unload_time.c.system_pk == upstream_system.c.system_pk,
                    upstream_unload_time.c.is_deleted == "N",
                    func.lower(func.coalesce(upstream_unload_time.c.unload_time, "")).like(pattern, escape=escape),
                ).exists(),
            ))
        return clauses

    @staticmethod
    def _schedule_select():
        c = upstream_system.c
        return (c.system_pk, c.system_id, c.data_source_id, c.unload_interval_minutes,
                c.unload_start_time, c.unload_end_time)

    def _scheduled_rows(self, rows, *, purpose, method):
        # Intervals are complete in the first read. For fixed systems, read
        # the mode and its children in ONE statement, even when a concurrent
        # switch deleted the last child between the two READ COMMITTED reads.
        systems = {self._coerce_db_integer(row["system_pk"], "system_pk"): row for row in rows}
        fixed = [pk for pk, row in systems.items() if row["unload_interval_minutes"] is None]
        if not fixed:
            return [(row, []) for row in rows]
        system, point = upstream_system.c, upstream_unload_time.c
        snapshots = self._fetch_rows_logged(
            select(*self._schedule_select(), system.status_code, point.unload_time)
            .select_from(upstream_system.outerjoin(upstream_unload_time, and_(
                system.system_pk == point.system_pk,
                system.unload_interval_minutes.is_(None),
                point.is_deleted == "N",
            )))
            .where(system.system_pk.in_(fixed), system.is_deleted == "N")
            .order_by(system.system_pk, point.unload_time),
            purpose=purpose, method=method,
        )
        times = {}
        for snapshot in snapshots:
            pk = self._coerce_db_integer(snapshot["system_pk"], "system_pk")
            original = systems[pk]
            # A concurrent delete/recreate can reuse a numeric key. Do not
            # attach another system's schedule to the old public projection.
            if (original["system_id"], original["data_source_id"]) != (
                snapshot["system_id"], snapshot["data_source_id"]
            ):
                continue
            if pk not in times:
                systems[pk] = {**original, **snapshot}
                times[pk] = []
            if snapshot["unload_time"] is not None:
                times[pk].append(snapshot["unload_time"])
        return [
            (row, times.get(pk, [])) for pk, row in systems.items()
            if row["unload_interval_minutes"] is not None or pk in times
        ]

    def _row_to_system(self, row, unload_times=None, include_connection=False, include_person=True, option_aliases=None):
        option_aliases = option_aliases or {}
        interval = None
        if row.get("unload_interval_minutes") is not None:
            interval = {
                "minutes": self._coerce_db_integer(row["unload_interval_minutes"], "unload_interval_minutes"),
                "startTime": row["unload_start_time"],
                "endTime": row["unload_end_time"],
            }
        system = {
            "upstreamSystemId": self._coerce_db_integer(row["system_pk"], "system_pk"),
            "id": row["system_id"],
            "abbr": row["system_abbr"],
            "name": row["system_name"],
            "dbType": self._display_option_value("UPSTREAM_DB_TYPE", row["db_type"], option_aliases.get("dbType")),
            "unloadTimes": list(unload_times or []),
            "unloadInterval": interval,
            "status": row["status_code"],
            "dept": self._display_option_value("UPSTREAM_DEPT", row.get("dept_name"), option_aliases.get("dept")),
            "desc": row.get("system_desc") or "",
        }
        if include_person:
            system["owner"] = row.get("owner_name") or ""
        if include_connection:
            system.update({
                "host": row["host_name"],
                "db": row.get("db_name") or "",
                "schema": row.get("schema_name") or "",
            })
        return system

    @classmethod
    def _system_select(cls, include_connection=False):
        columns = [
            *cls._schedule_select(), upstream_system.c.system_abbr,
            upstream_system.c.system_name, upstream_system.c.db_type,
        ]
        if include_connection:
            columns.extend([
                upstream_system.c.host_name, upstream_system.c.db_name, upstream_system.c.schema_name,
            ])
        columns.extend([
            upstream_system.c.status_code, upstream_system.c.owner_name,
            upstream_system.c.dept_name, upstream_system.c.system_desc,
        ])
        return columns

    @staticmethod
    def _system_order(sort_key=None, sort_direction=None):
        column = {
            "id": upstream_system.c.system_id,
            "abbr": upstream_system.c.system_abbr,
            "name": upstream_system.c.system_name,
            "dbType": upstream_system.c.db_type,
            "status": upstream_system.c.status_code,
        }.get(sort_key, upstream_system.c.system_abbr)
        primary = column.desc() if sort_direction == "desc" else column.asc()
        return primary, upstream_system.c.system_id.asc(), upstream_system.c.system_pk.asc()

    def _system_rows(self, filters, *, keyword, profile, page, page_size, sort_key=None, sort_direction=None,
                     with_total=False):
        include_connection = public_field_class_visible(FIELD_CLASS_CONNECTION, profile)
        statement = select(*self._system_select(include_connection=include_connection)).order_by(
            *self._system_order(sort_key, sort_direction)
        )
        if with_total:
            statement = system_page(statement, filters, keyword=keyword, page=page, page_size=page_size)
        else:
            statement = statement.where(*filters)
            if page is not None or page_size is not None:
                page, page_size = self._resolve_paging(page=page, page_size=page_size)
                statement = statement.limit(page_size).offset((page - 1) * page_size)
        return self._fetch_rows_logged(
            statement, purpose="upstream system list", method="_system_rows",
            page=page, page_size=page_size, keyword=keyword,
        )

    def _system_items(self, rows, profile, option_aliases=None):
        include_connection = public_field_class_visible(FIELD_CLASS_CONNECTION, profile)
        include_person = public_field_class_visible(FIELD_CLASS_PERSON, profile)
        scheduled = self._scheduled_rows(rows, purpose="upstream system unload times", method="_system_items")
        if rows and option_aliases is None:
            option_aliases = {
                "dbType": self._get_option_contract("UPSTREAM_DB_TYPE", set())[1],
                "dept": self._get_option_contract("UPSTREAM_DEPT", set())[1],
            }
        return [
            self._row_to_system(
                row, times,
                include_connection=include_connection,
                include_person=include_person,
                option_aliases=option_aliases,
            )
            for row, times in scheduled
        ]

    def _get_system_row(self, system_id, include_connection=False, *, for_update=False):
        statement = (
            select(*self._system_select(include_connection))
            .where(upstream_system.c.is_deleted == "N", upstream_system.c.system_id == str(system_id).strip())
            .limit(1)
        )
        if for_update:
            statement = self._db.for_update(statement)
        rows = self._fetch_rows_logged(statement, purpose="upstream system detail", method="_get_system_row")
        if not rows:
            raise UpstreamSystemNotFoundError(system_id)
        return rows[0]

    def get_systems(self, keyword=None, status=None, db_type=None, page=None, page_size=None, profile=None):
        with database_transaction():
            filters = self._build_system_where(keyword=keyword, status=status, db_type=db_type, profile=profile)
            rows = self._system_rows(filters, keyword=keyword, profile=profile, page=page, page_size=page_size)
            return self._system_items(rows, profile)

    def get_system_page(self, keyword=None, status=None, db_type=None, page=None, page_size=None,
                        profile=None, sort_key=None, sort_direction=None):
        """Explicit list contract; the unpaged API remains a full collection."""
        page, page_size = self._resolve_paging(page, page_size)
        with database_transaction():
            aliases, db_filters = self._page_aliases()
            filters = self._build_system_where(
                keyword=keyword, status=status, db_type=db_type, profile=profile, literal_keyword=True,
                db_aliases=db_filters,
            )
            rows = self._system_rows(
                filters, keyword=keyword, profile=profile, page=page, page_size=page_size,
                sort_key=sort_key, sort_direction=sort_direction, with_total=True,
            )
            items = self._system_items(rows, profile, aliases)
            buckets, system_count, total = system_counts(
                self._db.profile(), upstream_system, (upstream_system.c.status_code, upstream_system.c.db_type),
                filters=filters, keyword=keyword, page=page, rows=rows,
                fetch=lambda stmt, purpose: self._fetch_rows_logged(
                    stmt, purpose=f"upstream {purpose}", method="get_system_page",
                ),
            )
            facets = {"status": {}, "dbType": {}, "dept": {}}
            for row in buckets:
                count = int(row["total"])
                values = {
                    "status": row.get("status_code") or "",
                    "dbType": self._normalize_option_value(row.get("db_type"), aliases["dbType"]),
                    "dept": self._normalize_option_value(row.get("dept_name"), aliases["dept"]),
                }
                for key, value in values.items():
                    if value:
                        facets[key][value] = facets[key].get(value, 0) + count
            return {
                "items": items, "total": total, "page": page, "pageSize": page_size,
                "facets": facets,
                "options": {"dbTypes": sorted(facets["dbType"]), "depts": sorted(facets["dept"])},
                "stats": {"systemCount": system_count},
            }

    def _detail_from_row(self, row, *, include_connection, include_person, purpose, method):
        scheduled = self._scheduled_rows([row], purpose=purpose, method=method)
        if not scheduled:
            raise UpstreamSystemNotFoundError(row["system_id"])
        system, times = scheduled[0]
        return deepcopy(self._row_to_system(
            system, times, include_connection=include_connection, include_person=include_person,
        ))

    def _load_system_detail(self, system_id, *, include_connection=False, include_person=True,
                            purpose="upstream detail unload times", method="get_system_detail"):
        """Load one system using the current shared transaction (if any)."""
        row = self._get_system_row(system_id, include_connection=include_connection)
        return self._detail_from_row(
            row, include_connection=include_connection, include_person=include_person, purpose=purpose, method=method,
        )

    def get_system_detail(self, system_id, profile=None):
        with database_transaction():
            return self._load_system_detail(
                system_id,
                include_connection=public_field_class_visible(FIELD_CLASS_CONNECTION, profile),
                include_person=public_field_class_visible(FIELD_CLASS_PERSON, profile),
                purpose="upstream detail unload times",
                method="get_system_detail",
            )

    def get_system_admin_detail(self, system_id):
        with database_transaction():
            return self._load_system_detail(
                system_id,
                include_connection=True,
                purpose="upstream admin detail unload times",
                method="get_system_admin_detail",
            )

    @actor_aware
    def create_system(self, payload):
        with operation_log_service.audit(
            module_name="上游系统",
            operation_type=OPERATION_TYPE_CREATE,
            operation_object=str((payload or {}).get("id") or "") if isinstance(payload, dict) else "",
            operation_desc="新增上游系统",
        ) as audit:
            item = self._create_system(payload)
            audit.operation_object = item["id"]
            audit.after = item
            return item

    def _create_system(self, payload):
        item = self._normalize_payload(payload)
        if self._fetch_rows_logged(
            select(upstream_system.c.system_pk).where(
                upstream_system.c.system_id == item["id"], upstream_system.c.is_deleted == "N"
            ).limit(1),
            purpose="upstream uniqueness check",
            method="_create_system",
        ):
            raise UpstreamSystemAlreadyExistsError(item["id"])

        system_pk = self._next_id(upstream_system, upstream_system.c.system_pk)
        data_source_id = self._next_id(data_source, data_source.c.source_id)
        change_id = self._next_id(upstream_change_log, upstream_change_log.c.change_id)
        statements = [
            insert(data_source).values(
                source_id=data_source_id, source_code=item["id"], source_name=item["name"],
                source_type=item["dbType"], description_text=item["desc"], status_code=item["status"],
                is_deleted="N", created_by=self._default_operator, updated_by=self._default_operator,
            ),
            insert(upstream_system).values(
                system_pk=system_pk, data_source_id=data_source_id, system_id=item["id"],
                system_abbr=item["abbr"], system_name=item["name"], db_type=item["dbType"],
                host_name=item["host"], db_name=item["db"], schema_name=item["schema"],
                status_code=item["status"], owner_name=item["owner"], dept_name=item["dept"],
                system_desc=item["desc"], **_schedule_columns(item), is_deleted="N",
                created_by=self._default_operator, updated_by=self._default_operator,
            ),
        ]
        statements.extend(self._fixed_time_inserts(system_pk, item["unloadTimes"]))
        statements.append(insert(upstream_change_log).values(
            change_id=change_id, system_pk=system_pk, system_id=item["id"],
            change_type="CREATE_SYSTEM", change_summary="create upstream system",
            after_json=json.dumps(item, ensure_ascii=False), operator_name=self._default_operator,
        ))
        self._execute(statements)
        return item

    def _fixed_time_inserts(self, system_pk, times):
        if not times:
            return []
        time_pk = self._next_id(upstream_unload_time, upstream_unload_time.c.time_pk)
        return [
            insert(upstream_unload_time).values(
                time_pk=time_pk + index - 1, system_pk=system_pk, unload_time=value,
                display_order=index, is_deleted="N", created_by=self._default_operator,
                updated_by=self._default_operator,
            ) for index, value in enumerate(times, start=1)
        ]

    @actor_aware
    def update_system(self, system_id, payload):
        with operation_log_service.audit(
            module_name="上游系统",
            operation_type=OPERATION_TYPE_UPDATE,
            operation_object=system_id,
            operation_desc="编辑上游系统",
        ) as audit:
            current, item = self._update_system(system_id, payload)
            audit.operation_object = item["id"]
            audit.before = current
            audit.after = item
            return item

    def _update_system(self, system_id, payload):
        row = self._get_system_row(system_id, include_connection=True, for_update=True)
        current = self._detail_from_row(
            row, include_connection=True, include_person=True,
            purpose="upstream admin detail unload times", method="_update_system",
        )
        item = self._normalize_payload(payload, current=current)
        if item["id"] != system_id and self._fetch_rows_logged(
            select(upstream_system.c.system_pk).where(
                upstream_system.c.system_id == item["id"], upstream_system.c.is_deleted == "N"
            ).limit(1), purpose="upstream uniqueness check", method="_update_system"):
            raise UpstreamSystemAlreadyExistsError(item["id"])
        system_pk = self._coerce_db_integer(row["system_pk"], "system_pk")
        change_id = self._next_id(upstream_change_log, upstream_change_log.c.change_id)
        statements = []
        if row["data_source_id"] is not None:
            source_id = self._coerce_db_integer(row["data_source_id"], "data_source_id")
            linked = data_source.c.source_id == source_id
            metadata = dict(
                source_name=item["name"], source_type=item["dbType"], description_text=item["desc"],
                status_code=item["status"], updated_by=self._default_operator, updated_at=func.current_timestamp(),
            )
            if item["id"] != current["id"]:
                # Compare exactly, independent of the provider's collation.
                # Imported systems can have an unrelated source code.
                sources = self._fetch_rows(self._db.for_update(select(data_source.c.source_code).where(linked)))
                if sources and sources[0]["source_code"] == current["id"]:
                    metadata["source_code"] = item["id"]
            statements.append(update(data_source).where(linked).values(**metadata))
        statements.extend([
            update(upstream_system).where(upstream_system.c.system_pk == system_pk).values(
                system_id=item["id"], system_abbr=item["abbr"], system_name=item["name"],
                db_type=item["dbType"], host_name=item["host"], db_name=item["db"],
                schema_name=item["schema"], status_code=item["status"], owner_name=item["owner"],
                dept_name=item["dept"], system_desc=item["desc"], **_schedule_columns(item),
                updated_by=self._default_operator, updated_at=func.current_timestamp()),
            delete(upstream_unload_time).where(upstream_unload_time.c.system_pk == system_pk),
        ])
        statements.extend(self._fixed_time_inserts(system_pk, item["unloadTimes"]))
        statements.append(insert(upstream_change_log).values(
            change_id=change_id, system_pk=system_pk, system_id=item["id"], change_type="UPDATE_SYSTEM",
            change_summary="update upstream system", before_json=json.dumps(current, ensure_ascii=False),
            after_json=json.dumps(item, ensure_ascii=False), operator_name=self._default_operator))
        self._execute(statements)
        return current, item

    @actor_aware
    def patch_status(self, system_id, status):
        normalized = str(status or "").strip()
        if normalized not in self._get_allowed_status_values():
            raise UpstreamValidationError([{"field": "status", "message": f"status is not allowed: {normalized}"}])
        operation_type = OPERATION_TYPE_DISABLE if normalized == "disabled" else OPERATION_TYPE_ENABLE
        with operation_log_service.audit(
            module_name="上游系统",
            operation_type=operation_type,
            operation_object=system_id,
            operation_desc=f"{operation_type}上游系统",
        ) as audit:
            include_connection = public_field_class_visible(FIELD_CLASS_CONNECTION)
            row = self._get_system_row(system_id, include_connection=include_connection, for_update=True)
            current = self._detail_from_row(
                row, include_connection=include_connection, include_person=public_field_class_visible(FIELD_CLASS_PERSON),
                purpose="upstream detail unload times", method="patch_status",
            )
            system_pk = self._coerce_db_integer(row["system_pk"], "system_pk")
            item = {**current, "status": normalized}
            change_id = self._next_id(upstream_change_log, upstream_change_log.c.change_id)
            changes = dict(status_code=normalized, updated_by=self._default_operator, updated_at=func.current_timestamp())
            statements = [update(upstream_system).where(upstream_system.c.system_pk == system_pk).values(**changes)]
            if row["data_source_id"] is not None:
                source_id = self._coerce_db_integer(row["data_source_id"], "data_source_id")
                statements.append(update(data_source).where(data_source.c.source_id == source_id).values(**changes))
            statements.append(insert(upstream_change_log).values(
                change_id=change_id, system_pk=system_pk, system_id=str(system_id),
                change_type="UPDATE_STATUS", change_summary="update upstream status",
                before_json=json.dumps(current, ensure_ascii=False),
                after_json=json.dumps(item, ensure_ascii=False), operator_name=self._default_operator,
            ))
            self._execute(statements)
            audit.operation_object = item["id"]
            audit.before = current
            audit.after = item
            return item

    @actor_aware
    def delete_system(self, system_id):
        with operation_log_service.audit(
            module_name="上游系统",
            operation_type=OPERATION_TYPE_DELETE,
            operation_object=system_id,
            operation_desc="删除上游系统",
        ) as audit:
            audit.before = self._delete_system(system_id)

    def _delete_system(self, system_id):
        # Import takes this same lock before resolving or creating a mapping.
        # Reserve the owner before even the first consistent read on MySQL.
        owner = select(upstream_system.c.system_pk).where(
            upstream_system.c.system_id == str(system_id), upstream_system.c.is_deleted == "N"
        )
        rows = self._fetch_rows(self._db.for_update(owner))
        if not rows:
            raise UpstreamSystemNotFoundError(system_id)
        # The audit context owns the transaction. Check every mapping row (including
        # soft-deleted rows) before hard deletion; this mirrors the physical
        # RESTRICT relationship on SQLite/PostgreSQL/MySQL and is required on DWS.
        system_pk = self._coerce_db_integer(rows[0]["system_pk"], "system_pk")
        references = self._fetch_rows(
            select(mapping_table.c.table_pk)
            .where(mapping_table.c.upstream_system_id == system_pk)
            .limit(1)
        )
        if references:
            raise UpstreamSystemReferencedError(system_id)
        # Must not open a nested database_transaction: callers run under audit().
        current = self._load_system_detail(
            system_id,
            include_connection=False,
            purpose="upstream detail unload times",
            method="_delete_system",
        )
        change_id = self._next_id(upstream_change_log, upstream_change_log.c.change_id)
        statements = [
            delete(upstream_unload_time).where(upstream_unload_time.c.system_pk == system_pk),
            delete(upstream_system).where(upstream_system.c.system_pk == system_pk),
            insert(upstream_change_log).values(
                change_id=change_id, system_pk=system_pk, system_id=str(system_id),
                change_type="DELETE_SYSTEM", change_summary="delete upstream system",
                before_json=json.dumps(current, ensure_ascii=False), operator_name=self._default_operator),
        ]
        self._execute(statements)
        return current


upstream_service = UpstreamService()
