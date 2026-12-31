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
import os
import re
from copy import deepcopy

from sqlalchemy import String, and_, case, func, insert, or_, select, type_coerce, update

from ..application import AuditActorMixin, actor_aware
from .catalog_keys import bigint_keys, key_batches, rows_by_key
from .catalog_page import catalog_page, visible_keyword, visible_value
from .readiness import incomplete
from .reference_options import report_values
from .write_conflicts import key_write, resolve_write_conflicts

# pyright: reportMissingImports=false

from ..db.catalog_labels import ExactCatalogLabel, TrimCatalogLabel
from ..db.service import CoreAccess
from ..db.tables import asset_domain, asset_field, asset_table, indicator_item, indicator_source, report_asset
from ..db.facade import database_read_snapshot, database_transaction
from ..security.public_field_policy import FIELD_CLASS_PERSON, is_visible_editor_option, public_field_class_visible
from ..utils.like_utils import LIKE_ESCAPE_CHAR, escape_like_keyword
from ..utils.catalog_id import stored_catalog_id, stored_source_ids
from ..utils.pagination import resolve_paging
from .common_code_service import (
    CommonCodeCategoryNotFoundError,
    CommonCodeDataSourceError,
    common_code_service,
)
from .operation_log_service import (
    OPERATION_TYPE_CREATE,
    OPERATION_TYPE_DELETE,
    OPERATION_TYPE_UPDATE,
    operation_log_service,
)


REPORT_CODE_RE = re.compile(r"^[A-Z][A-Z0-9_-]{2,63}$")
DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
DEFAULT_STATUS = {"enabled", "disabled"}
REPORT_TYPE_CATEGORY = "REPORT_TYPE"
REPORT_PERIOD_CATEGORY = "REPORT_STAT_PERIOD"
REPORT_DATE_CALIBER_CATEGORY = "REPORT_DATE_CALIBER"
REPORT_TIMELINESS_CATEGORY = "REPORT_DATA_TIMELINESS"
DEPARTMENT_CATEGORY = "UPSTREAM_DEPT"
DEFAULT_REPORT_TYPES = {"经营分析", "监管报送"}
DEFAULT_REPORT_PERIODS = {"实时", "5分钟", "15分钟", "30分钟", "小时", "日", "周", "月", "季", "年", "不定期"}
DEFAULT_REPORT_DATE_CALIBERS = {"当日", "T-1日", "自然周", "上一自然周", "自然月", "上一自然月", "自然季", "上一自然季", "自然年", "年初至今"}
DEFAULT_REPORT_TIMELINESS = {"实时", "T+0", "T+1", "T+2"}
LEGACY_PERIODS = {
    "日报": "日", "日": "日", "每日": "日", "每天": "日", "周报": "周", "周": "周",
    "每周": "周", "月报": "月", "月": "月", "每月": "月", "季报": "季", "季": "季",
    "每季": "季", "半年报": "半年", "年报": "年", "年": "年", "每年": "年", "实时": "实时",
    "不定期": "不定期",
}
LEGACY_CALIBERS = tuple(sorted(DEFAULT_REPORT_DATE_CALIBERS - {"其他"}, key=lambda value: (-len(value), value)))
LEGACY_DELAYS = ("T+3", "T+2", "T+1", "T+0")
LEGACY_COLUMNS = {
    "report_type": report_asset.c.report_type,
    "domain_name": report_asset.c.domain_name,
    "freq_code": report_asset.c.freq_code,
    "stat_period_code": func.coalesce(
        func.nullif(report_asset.c.stat_period_code, ""),
        case(LEGACY_PERIODS, value=TrimCatalogLabel(report_asset.c.freq_code)),
    ),
    "owner_dept_name": report_asset.c.owner_dept_name,
}


class ReportNotFoundError(Exception):
    def __init__(self, report_code):
        self.report_code = report_code
        super().__init__(f"Report not found: {report_code}")

    def to_dict(self):
        return {"code": "REPORT_NOT_FOUND", "message": f"Report not found: {self.report_code}"}


class ReportAlreadyExistsError(Exception):
    def __init__(self, report_code):
        self.report_code = report_code
        super().__init__(f"Report already exists: {report_code}")

    def to_dict(self):
        return {"code": "REPORT_ALREADY_EXISTS", "message": f"Report already exists: {self.report_code}"}


class ReportValidationError(Exception):
    def __init__(self, details):
        self.details = details
        super().__init__("Report validation failed")

    def to_dict(self):
        return {"code": "REPORT_VALIDATION_FAILED", "message": "Report validation failed", "details": self.details}


class ReportDataSourceError(Exception):
    def __init__(self, message):
        self.message = message
        super().__init__(message)

    def to_dict(self):
        return {"code": "REPORT_DATA_SOURCE_ERROR", "message": self.message}


class ReportService(AuditActorMixin):
    def __init__(self):
        self._db_profile = os.getenv("ASSET_DB_PROFILE", "").strip()
        self._db = CoreAccess(
            profile_getter=lambda: self._db_profile,
            error_factory=ReportDataSourceError,
        )

    def _fetch_rows(self, statement):
        return self._db.fetch_rows(statement)

    def _execute(self, statements):
        return self._db.execute_statements(statements)

    def _next_id(self, table, column):
        return self._db.next_pk(table, column)

    def _row_int(self, rows, key):
        try:
            return int(rows[0][key])
        except (IndexError, KeyError, TypeError, ValueError) as error:
            raise ReportDataSourceError("数据库查询失败") from error

    def _allowed_status_values(self):
        try:
            return {value for value in common_code_service.get_item_values("SYSTEM_STATUS") if value}
        except CommonCodeDataSourceError as error:
            raise ReportDataSourceError("业务码表数据源不可用，请稍后重试") from error
        except CommonCodeCategoryNotFoundError:
            return set(DEFAULT_STATUS)

    def _allowed_code_values(self, category, fallback):
        try:
            candidates = (str(value or "").strip() for value in common_code_service.get_item_values(category))
            values = {value for value in candidates if is_visible_editor_option(value)}
            return values or set(fallback)
        except CommonCodeDataSourceError as error:
            raise ReportDataSourceError("业务码表数据源不可用，请稍后重试") from error
        except CommonCodeCategoryNotFoundError:
            return set(fallback)

    def get_report_options(self):
        """Non-sensitive, full-domain options; never substitute demo values."""
        categories = {
            "reportTypes": REPORT_TYPE_CATEGORY,
            "periods": REPORT_PERIOD_CATEGORY,
            "statCalibers": REPORT_DATE_CALIBER_CATEGORY,
            "dataDelays": REPORT_TIMELINESS_CATEGORY,
            "departments": DEPARTMENT_CATEGORY,
        }
        options = {
            key: sorted(self._allowed_code_values(category, set()))
            for key, category in categories.items()
        }
        options["reportTypes"] = sorted(set(options["reportTypes"]) | self._legacy_values("report_type"))
        options["periods"] = sorted(
            set(options["periods"]) | self._legacy_values("freq_code") | self._legacy_values("stat_period_code")
        )
        options["departments"] = sorted(set(options["departments"]) | self._legacy_values("owner_dept_name"))
        return {key: [value for value in values if is_visible_editor_option(value)]
                for key, values in options.items()}

    def get_report_reference_values(self, kind, **query):
        """Keep free-form history and people pageable, independently of the code dictionaries."""
        r = report_asset.c
        if kind == "people":
            return report_values(self._fetch_rows, **query)

        # Match _row_to_item's precedence, including reports imported before typed time fields.
        def legacy(tokens):
            # SQLite LIKE and common MySQL collations fold ASCII case. A literal token in
            # the original Python read model is case-sensitive (e.g. T+1 versus t+1).
            def contains(column, token):
                return func.length(func.replace(column, token, "")) < func.length(column)

            return case(*(
                (or_(contains(r.freq_code, token), contains(r.time_caliber_desc, token)), token)
                for token in tokens
            ))

        if kind == "statCalibers":
            value = func.coalesce(
                func.nullif(r.date_caliber_other_desc, ""), func.nullif(r.date_caliber_code, ""),
                legacy(LEGACY_CALIBERS), r.time_caliber_desc,
            )
        elif kind == "dataDelays":
            value = func.coalesce(
                func.nullif(r.data_timeliness_custom_desc, ""), func.nullif(r.data_timeliness_code, ""),
                legacy(LEGACY_DELAYS),
            )
        else:
            raise ValueError("Unknown report option")
        return report_values(self._fetch_rows, history=value, **query)

    @staticmethod
    def _label_matches(column, value):
        # Trim only plausible matches. The final comparison is exact even on
        # MySQL. Very long inputs cannot safely be used as SQLite LIKE patterns.
        exact = ExactCatalogLabel(TrimCatalogLabel(column)) == value
        if len(value) > 256:
            return exact
        literal = "%" + escape_like_keyword(value) + "%"
        return and_(column.like(literal, escape=LIKE_ESCAPE_CHAR), exact)

    def _domain_exists(self, value):
        if "\0" in value:
            return False
        d = asset_domain.c
        return bool(self._fetch_rows(select(d.domain_code).where(
            d.is_active == "Y", d.is_deleted == "N", self._label_matches(d.domain_name, value),
        ).limit(1))) or self._legacy_exists("domain_name", value)

    def _legacy_exists(self, column, value):
        if "\0" in value:
            return False
        return bool(self._fetch_rows(select(report_asset.c.report_pk).where(
            report_asset.c.is_deleted == "N", self._label_matches(LEGACY_COLUMNS[column], value),
        ).limit(1)))

    def _legacy_values(self, column):
        mapped_column = LEGACY_COLUMNS[column]
        rows = self._fetch_rows(
            select(ExactCatalogLabel(mapped_column).label("value")).where(report_asset.c.is_deleted == "N").distinct()
        )
        return {str(row.get("value") or "").strip() for row in rows if row.get("value")}

    def _legacy_period_exists(self, value):
        if not value or "\0" in value:
            return False
        return bool(self._fetch_rows(
            select(report_asset.c.report_pk).where(
                report_asset.c.is_deleted == "N",
                or_(*(ExactCatalogLabel(TrimCatalogLabel(LEGACY_COLUMNS[key])) == value
                      for key in ("freq_code", "stat_period_code"))),
            ).limit(1)
        ))

    @staticmethod
    def _legacy_time_fields(freq, time_caliber):
        period = LEGACY_PERIODS.get(str(freq or "").strip(), "")
        text = f"{freq or ''} {time_caliber or ''}"
        date_caliber = next((value for value in LEGACY_CALIBERS if value in text), "")
        timeliness = next((value for value in LEGACY_DELAYS if value in text), "")
        return period, date_caliber, timeliness

    @staticmethod
    def _normalize_json_array(value):
        if isinstance(value, list):
            return value
        if value is None or value == "":
            return []
        if isinstance(value, str) and value.strip():
            try:
                payload = json.loads(value)
            except ValueError as error:  # Includes overlong integer literals in legacy JSON.
                raise ReportDataSourceError("报表关联数据格式无效，请联系管理员核查。") from error
            if isinstance(payload, list):
                return payload
        raise ReportDataSourceError("报表关联数据格式无效，请联系管理员核查。")

    @staticmethod
    def _asset_columns():
        t = asset_table.c
        return t.asset_id, t.table_cn_name, t.schema_name, t.qualified_name, t.layer_code, t.domain_code

    @staticmethod
    def _asset_entry(row):
        return {
            "assetId": int(row["asset_id"]),
            "tableName": row["table_name"],
            "tableCn": row.get("table_cn_name") or row["table_name"],
            "schemaName": row.get("schema_name") or "",
            "qualifiedName": row.get("qualified_name") or "",
            "layer": row.get("layer_code") or "",
            "domain": row.get("domain_code") or "",
        }

    def _asset_lookup(self, asset_ids, *, summary=False):
        t = asset_table.c
        columns = (t.asset_id,) if summary else self._asset_columns()
        statement = select(t.table_name, *columns).where(t.is_deleted == "N")
        rows = rows_by_key(self._fetch_rows, statement, t.asset_id, bigint_keys(asset_ids))
        return {
            int(row["asset_id"]): row if summary else self._asset_entry(row)
            for row in rows if row["table_name"]
        }

    def _legacy_asset_lookup(self, names):
        # A missing name may retain an old snapshot. A present, ambiguous
        # name must fail. Read the count and the unique row in one snapshot.
        t = asset_table.c
        name = ExactCatalogLabel(t.table_name)
        statement = select(
            name.label("table_name"), func.count().label("matches"),
            *(func.min(column).label(column.name) for column in self._asset_columns()),
        ).where(
            t.is_deleted == "N",
            # MySQL utf8mb4_bin pads with spaces. Request names are stripped.
            func.length(t.table_name) == func.length(func.rtrim(t.table_name)),
        ).group_by(name)
        keys = (value for value in names if value and "\0" not in value)
        rows = rows_by_key(self._fetch_rows, statement, name, keys)
        return {
            row["table_name"]: self._asset_entry(row) if int(row["matches"]) == 1 else None
            for row in rows
        }

    @staticmethod
    def _reference_indicator_id(ref):
        code = str(ref.get("indicatorId") or "") if isinstance(ref, dict) else ""
        return code if code.strip() else ""

    def _indicator_lookup(self, indicator_ids, *, summary=False):
        """Resolve the original spelling first, including any deleted owner."""
        i = indicator_item.c
        columns = () if summary else (i.indicator_name, i.dimension_code, i.path_desc)
        aliases = {key: key.strip().upper() for key in indicator_ids if key and "\0" not in key}
        protected = {key for key, canonical in aliases.items() if key != canonical}
        by_code = {}
        for batch in key_batches(set(aliases).union(aliases.values())):
            # Only a noncanonical original needs a deletion marker to block
            # fallback. Bind each key once, even when both spellings exist.
            originals = protected.intersection(batch)
            active = set(batch).difference(originals)
            filters = []
            if active:
                filters.append(and_(i.indicator_id.in_(sorted(active)), i.is_deleted == "N"))
            if originals:
                filters.append(i.indicator_id.in_(sorted(originals)))
            statement = select(i.indicator_id, i.is_deleted, *columns).where(or_(*filters))
            for row in self._fetch_rows(statement):
                # Reject matches due only to database collation or padding.
                code = row["indicator_id"]
                if code in active or code in originals:
                    by_code[code] = row
        resolved = {}
        for original, canonical in aliases.items():
            row = by_code.get(original, by_code.get(canonical))
            if row is None or row["is_deleted"] != "N":
                continue
            match = {"indicatorId": row["indicator_id"]}
            if not summary:
                match.update(
                    indicatorName=row.get("indicator_name") or row["indicator_id"],
                    dimension=row.get("dimension_code") or "",
                    path=row.get("path_desc") or "",
                )
            resolved[original] = match
        return resolved

    def _indicator_source_rows(self, indicator_ids):
        """Read active source relations and legacy stable IDs for linked metrics."""
        statement = (
            select(
                indicator_item.c.indicator_id,
                indicator_item.c.source_asset_id.label("legacy_asset_id"),
                indicator_item.c.result_field_id.label("legacy_field_id"),
                indicator_item.c.result_table_name.label("legacy_table_name"),
                indicator_item.c.result_field_name.label("legacy_field_name"),
                indicator_source.c.source_pk,
                indicator_source.c.source_asset_id,
                indicator_source.c.source_field_id,
                indicator_source.c.source_order,
            )
            .select_from(indicator_item.outerjoin(
                indicator_source,
                and_(
                    indicator_source.c.indicator_pk == indicator_item.c.indicator_pk,
                    indicator_source.c.is_deleted == "N",
                ),
            ))
            .where(indicator_item.c.is_deleted == "N")
            .order_by(
                indicator_item.c.indicator_id,
                indicator_source.c.source_order,
                indicator_source.c.source_pk,
            )
        )
        source_rows = rows_by_key(self._fetch_rows, statement, indicator_item.c.indicator_id, indicator_ids)
        grouped = {}
        for row in source_rows:
            indicator_id = row["indicator_id"]
            if indicator_id not in indicator_ids:
                continue
            has_relation = row.get("source_pk") is not None
            asset_id = row.get("source_asset_id") if has_relation else row.get("legacy_asset_id")
            field_id = row.get("source_field_id") if has_relation else row.get("legacy_field_id")
            if not has_relation and asset_id is None and field_id is None:
                continue
            sources = grouped.setdefault(indicator_id, [])
            # The header describes only the first source, never a later
            # whole-table, missing or damaged relation.
            snapshot = not sources and (asset_id, field_id) == (row.get("legacy_asset_id"), row.get("legacy_field_id"))
            sources.append({
                "relationId": row.get("source_pk"),
                "assetId": asset_id,
                "fieldId": field_id,
                "sourceOrder": row.get("source_order") or 0,
                "legacyTableName": (row.get("legacy_table_name") or "") if snapshot else "",
                "legacyFieldName": (row.get("legacy_field_name") or "") if snapshot else "",
            })
        return grouped

    def _field_lookup(self, field_ids):
        f = asset_field.c
        statement = select(f.field_id, f.asset_id, f.field_name, f.field_cn_name, f.is_deleted)
        rows = rows_by_key(self._fetch_rows, statement, f.field_id, bigint_keys(field_ids))
        return {int(row["field_id"]): row for row in rows}

    def _normalize_payload(self, payload, *, defaults=None):
        if not isinstance(payload, dict):
            raise ReportValidationError([{"field": "body", "message": "Request body must be a JSON object"}])

        details = []
        allowed_status = self._allowed_status_values()
        submitted_code = str(payload.get("code") or "")
        report_code = submitted_code.strip().upper()
        report_name = str(payload.get("name") or "").strip()
        report_type = str(payload.get("type") or "").strip()
        domain = str(payload.get("domain") or "").strip()
        stat_period = str(payload.get("statPeriod") or "").strip()
        date_caliber = str(payload.get("statCaliber") or payload.get("dateCaliberOther") or payload.get("dateCaliber") or payload.get("timeCaliber") or "").strip()
        data_timeliness = str(payload.get("dataDelay") or payload.get("dataTimelinessCustom") or payload.get("dataTimeliness") or "").strip()
        status = str(payload.get("status") or "").strip()
        owner_dept = str(payload.get("ownerDept") or "").strip()
        owner_name = str(payload.get("ownerName") or "").strip()
        maintainer_name = str(payload.get("maintainerName") or "").strip() or owner_name
        effective_date = str(payload.get("effectiveDate") or "").strip()
        expire_date = str(payload.get("expireDate") or "").strip()
        defaults = defaults if isinstance(defaults, dict) else {}
        related_tables = payload.get("relatedTables", defaults.get("relatedTables"))
        related_indicators = payload.get("relatedIndicators", defaults.get("relatedIndicators"))

        if not report_code:
            details.append({"field": "code", "message": "code is required"})
        elif not REPORT_CODE_RE.fullmatch(report_code):
            details.append({"field": "code", "message": "code format is invalid"})
        if not report_name:
            details.append({"field": "name", "message": "name is required"})
        if not report_type:
            details.append({"field": "type", "message": "type is required"})
        elif (report_type not in self._allowed_code_values(REPORT_TYPE_CATEGORY, set())
              and not self._legacy_exists("report_type", report_type)):
            details.append({"field": "type", "message": f"type is not allowed: {report_type}"})
        if domain and not self._domain_exists(domain):
            details.append({"field": "domain", "message": f"domain does not exist: {domain}"})
        if not is_visible_editor_option(stat_period) or (
            stat_period not in self._allowed_code_values(REPORT_PERIOD_CATEGORY, set())
            and not self._legacy_period_exists(stat_period)
        ):
            details.append({"field": "statPeriod", "message": f"statPeriod is not allowed: {stat_period}"})
        if not date_caliber:
            details.append({"field": "statCaliber", "message": "statCaliber is required"})
        elif len(date_caliber) > 32:
            details.append({"field": "statCaliber", "message": "statCaliber must not exceed 32 characters"})
        if len(data_timeliness) > 32:
            details.append({"field": "dataDelay", "message": "dataDelay must not exceed 32 characters"})
        if status not in allowed_status:
            details.append({"field": "status", "message": f"status is not allowed: {status}"})
        if not owner_dept:
            details.append({"field": "ownerDept", "message": "ownerDept is required"})
        elif (owner_dept not in self._allowed_code_values(DEPARTMENT_CATEGORY, set())
              and not self._legacy_exists("owner_dept_name", owner_dept)):
            details.append({"field": "ownerDept", "message": f"ownerDept is not allowed: {owner_dept}"})
        if not owner_name:
            details.append({"field": "ownerName", "message": "ownerName is required"})
        if effective_date and not DATE_RE.fullmatch(effective_date):
            details.append({"field": "effectiveDate", "message": "effectiveDate must use yyyy-mm-dd"})
        if expire_date and not DATE_RE.fullmatch(expire_date):
            details.append({"field": "expireDate", "message": "expireDate must use yyyy-mm-dd"})
        if effective_date and expire_date and expire_date < effective_date:
            details.append({"field": "expireDate", "message": "expireDate must be greater than or equal to effectiveDate"})
        if not isinstance(related_tables, list):
            details.append({"field": "relatedTables", "message": "relatedTables must be an array"})
        if not isinstance(related_indicators, list):
            details.append({"field": "relatedIndicators", "message": "relatedIndicators must be an array"})
        if details:
            raise ReportValidationError(details)

        normalized_tables, normalized_indicators = self._normalize_relations(
            related_tables, related_indicators, defaults,
        )
        return {
            # Imported mixed-case keys must not change on unrelated edits.
            "code": submitted_code if defaults and submitted_code == defaults.get("code") else report_code,
            "name": report_name,
            "alias": str(payload.get("alias") or "").strip(),
            "type": report_type,
            "domain": domain,
            "freq": stat_period,
            "statPeriod": stat_period,
            "statCaliber": date_caliber,
            "dataDelay": data_timeliness,
            "status": status,
            "effectiveDate": effective_date,
            "expireDate": expire_date,
            "purpose": str(payload.get("purpose") or "").strip(),
            "statObject": str(payload.get("statObject") or "").strip(),
            "businessScopeTags": str(payload.get("businessScopeTags") or payload.get("statScope") or "").strip(),
            "filterCondition": str(payload.get("filterCondition") or "").strip(),
            "specialRule": str(payload.get("specialRule") or "").strip(),
            "ownerDept": owner_dept,
            "ownerName": owner_name,
            "maintainerName": maintainer_name,
            "relatedTables": normalized_tables,
            "relatedIndicators": normalized_indicators,
            "remark": str(payload.get("remark") or "").strip(),
        }

    @staticmethod
    def _table_key(item):
        raw = item if isinstance(item, dict) else {}
        value = raw.get("assetId")
        if value is None or (isinstance(value, str) and not value.strip()):
            return None, str(raw.get("tableName") or "").strip()
        if isinstance(value, bool) or (isinstance(value, float) and not value.is_integer()):
            return None, None
        if isinstance(value, str) and not re.fullmatch(r"[+-]?\d+", value.strip()):
            return None, None
        try:
            return int(value), None
        except (TypeError, ValueError, OverflowError):
            # A malformed explicit ID must never fall back to a different table by name.
            return None, None

    def _normalize_relations(self, related_tables, related_indicators, defaults):
        details = []
        table_keys = [self._table_key(item) for item in related_tables]
        indicator_ids = [self._reference_indicator_id(item) for item in related_indicators]
        asset_by_id = self._asset_lookup(asset_id for asset_id, _ in table_keys)
        asset_by_name = self._legacy_asset_lookup(name for _, name in table_keys)
        indicator_lookup = self._indicator_lookup(indicator_ids)
        old_tables = {
            str(item.get("assetId")): item for item in defaults.get("relatedTables", [])
            if isinstance(item, dict) and item.get("assetId") is not None
        }
        old_legacy_tables = {
            str(item.get("tableName") or "").strip(): item
            for item in defaults.get("relatedTables", [])
            if isinstance(item, dict) and item.get("assetId") is None and item.get("tableName")
        }
        old_indicators = {
            self._reference_indicator_id(item): item
            for item in defaults.get("relatedIndicators", []) if isinstance(item, dict)
        }
        normalized_tables = []
        normalized_indicators = []
        seen_table_keys = set()
        seen_indicator_ids = set()

        for index, (asset_id, table_name) in enumerate(table_keys):
            if asset_id is not None:
                match = asset_by_id.get(asset_id)
                if match is None:
                    prior = old_tables.get(str(asset_id))
                    if prior is None:
                        details.append({"field": f"relatedTables[{index}].assetId",
                                        "message": f"related asset does not exist: {asset_id}"})
                        continue
                    match = {**prior, "assetId": asset_id, "availability": "unknown"}
                dedupe_key = f"asset:{asset_id}"
            elif table_name is None:
                details.append({"field": f"relatedTables[{index}].assetId",
                                "message": f"assetId is invalid: {related_tables[index]['assetId']}"})
                continue
            elif not table_name:
                details.append({"field": f"relatedTables[{index}].tableName", "message": "tableName is required"})
                continue
            elif table_name not in asset_by_name:
                prior = old_legacy_tables.get(table_name)
                if prior is None:
                    details.append({"field": f"relatedTables[{index}].tableName",
                                    "message": f"related table does not exist: {table_name}"})
                    continue
                match = {**prior, "availability": "unknown"}
                dedupe_key = f"legacy:{table_name}"
            else:
                match = asset_by_name[table_name]
                if match is None:
                    details.append({
                        "field": f"relatedTables[{index}].tableName",
                        "message": f"related table is ambiguous, use assetId: {table_name}",
                    })
                    continue
                dedupe_key = f"table:{table_name}"
            if dedupe_key not in seen_table_keys:
                seen_table_keys.add(dedupe_key)
                normalized_tables.append(match)

        for index, indicator_id in enumerate(indicator_ids):
            if not indicator_id:
                details.append({"field": f"relatedIndicators[{index}].indicatorId", "message": "indicatorId is required"})
                continue
            match = indicator_lookup.get(indicator_id)
            if not match:
                prior = old_indicators.get(indicator_id)
                if prior is None:
                    details.append({"field": f"relatedIndicators[{index}].indicatorId", "message": f"related indicator does not exist: {indicator_id}"})
                    continue
                match = {**prior, "indicatorId": indicator_id, "availability": "unknown"}
            if match["indicatorId"] not in seen_indicator_ids:
                seen_indicator_ids.add(match["indicatorId"])
                normalized_indicators.append(match)

        if details:
            raise ReportValidationError(details)
        return normalized_tables, normalized_indicators

    def _build_report_filters(self, keyword=None, report_type=None, domain=None, status=None, owner_dept=None,
                              *, profile="internal", readiness=None):
        clauses = [report_asset.c.is_deleted == "N"]
        if readiness == "incomplete":
            clauses.append(incomplete("report"))
        if report_type:
            clauses.append(visible_value(report_asset.c.report_type, report_type, profile))
        if domain:
            clauses.append(visible_value(report_asset.c.domain_name, domain, profile))
        if status:
            clauses.append(visible_value(report_asset.c.status_code, status, profile))
        if owner_dept:
            clauses.append(visible_value(report_asset.c.owner_dept_name, owner_dept, profile))
        if keyword:
            searchable = [
                report_asset.c.report_code,
                report_asset.c.report_name,
                report_asset.c.report_alias,
                report_asset.c.owner_dept_name,
                report_asset.c.domain_name,
                report_asset.c.purpose_desc,
            ]
            if public_field_class_visible(FIELD_CLASS_PERSON, profile):
                searchable.append(report_asset.c.owner_name)
            clauses.append(visible_keyword(searchable, keyword, profile))
        return clauses

    def _count_report_rows(self, filters):
        rows = self._fetch_rows(
            select(func.count().label("total")).select_from(report_asset).where(*filters)
        )
        return self._row_int(rows, "total")

    def count_reports(self):
        """Return the unfiltered active-report total used by the report-list page."""
        with database_transaction():
            return self._count_report_rows(self._build_report_filters())

    def _page_fields(self, row):
        return {
            "code": row["report_code"],
            "name": row["report_name"],
            "type": row.get("report_type") or "",
            "status": row.get("status_code") or "",
            "purpose": row.get("purpose_desc") or "",
            "ownerDept": row.get("owner_dept_name") or "",
            "relatedTables": self._normalize_json_array(row.get("related_tables_json")),
            "relatedIndicators": self._normalize_json_array(row.get("related_indicators_json")),
        }

    def _row_to_item(self, row):
        header = self._page_fields(row)
        related_tables = header["relatedTables"]
        related_indicators = header["relatedIndicators"]
        legacy_period, legacy_date_caliber, legacy_timeliness = self._legacy_time_fields(
            row.get("freq_code"), row.get("time_caliber_desc")
        )
        item = {
            **header,
            "alias": row.get("report_alias") or "",
            "domain": row.get("domain_name") or "",
            "freq": row.get("freq_code") or "",
            "statPeriod": row.get("stat_period_code") or legacy_period,
            "statCaliber": row.get("date_caliber_other_desc") or row.get("date_caliber_code") or legacy_date_caliber or row.get("time_caliber_desc") or "",
            "dataDelay": row.get("data_timeliness_custom_desc") or row.get("data_timeliness_code") or legacy_timeliness,
            "legacyFreq": row.get("freq_code") or "",
            "legacyTimeCaliber": row.get("time_caliber_desc") or "",
            "effectiveDate": row.get("effective_date") or "",
            "expireDate": row.get("expire_date") or "",
            "statObject": row.get("stat_object_desc") or "",
            "businessScopeTags": row.get("stat_scope_desc") or "",
            "filterCondition": row.get("filter_condition_desc") or "",
            "specialRule": row.get("special_rule_desc") or "",
            "ownerName": row.get("owner_name") or "",
            "maintainerName": row.get("maintainer_name") or "",
            "relatedTableCount": 0,
            "relatedIndicatorCount": 0,
            "relatedTablesStatus": "unknown" if related_tables else "unconfigured",
            "relatedIndicatorsStatus": "unknown" if related_indicators else "unconfigured",
            "relatedTableUnknownCount": len(related_tables),
            "relatedIndicatorUnknownCount": len(related_indicators),
            "remark": row.get("remark_desc") or "",
            "updatedBy": row.get("updated_by") or "",
            "updatedAt": str(row.get("updated_at") or ""),
        }
        # Temporary response aliases keep existing import/export clients and mock data compatible.
        item["dateCaliber"] = item["statCaliber"]
        item["dateCaliberOther"] = ""
        item["dataTimeliness"] = item["dataDelay"]
        item["dataTimelinessCustom"] = ""
        item["statScope"] = item["businessScopeTags"]
        item["timeCaliber"] = row.get("time_caliber_desc") or ""
        return item

    def _resolve_item_relations(self, items, *, summary=False):
        """Resolve snapshots in batches of distinct active keys, preserving reference order."""
        asset_ids = {
            asset_id for item in items for ref in item["relatedTables"]
            if (asset_id := self._table_key(ref)[0]) is not None
        }
        indicator_ids = {
            self._reference_indicator_id(ref) for item in items for ref in item["relatedIndicators"]
        }
        # Summary counts depend on the reference keys, never on the number
        # of sources carried by each linked indicator.
        indicators = self._indicator_lookup(indicator_ids, summary=summary)
        sources_by_indicator = {} if summary else self._indicator_source_rows(
            {metric["indicatorId"] for metric in indicators.values()}
        )
        source_rows = [source for rows in sources_by_indicator.values() for source in rows]
        field_ids = set()
        all_asset_ids = set(asset_ids)
        for source in source_rows:
            asset_id, field_id = stored_source_ids(source.get("assetId"), source.get("fieldId"))
            if asset_id is None and source.get("assetId") is not None:
                # A broken field invalidates the pair. We may still show the
                # active table's label without exposing a usable binding.
                label_id = stored_catalog_id(source["assetId"])
                if label_id is not None and label_id > 0:
                    all_asset_ids.add(label_id)
                    source["labelAssetId"] = label_id
            source["assetId"], source["fieldId"] = asset_id, field_id
            if field_id is not None and field_id > 0:
                field_ids.add(field_id)
        fields = self._field_lookup(field_ids) if field_ids else {}
        for source in source_rows:
            asset_id = source["assetId"]
            field = fields.get(source["fieldId"])
            if asset_id is None and field and str(field.get("is_deleted") or "N").upper() == "N":
                asset_id = stored_catalog_id(field.get("asset_id"))
                source["assetId"] = asset_id
            if asset_id is not None and asset_id > 0:
                all_asset_ids.add(asset_id)
        assets = self._asset_lookup(all_asset_ids, summary=summary)

        def status(active, unknown, configured):
            if not configured:
                return "unconfigured"
            if active and unknown:
                return "partial"
            return "configured" if active else "unknown"

        for item in items:
            tables = []
            seen_tables = set()
            active_tables = 0
            for raw in item["relatedTables"]:
                snapshot = raw if isinstance(raw, dict) else {}
                asset_id, _ = self._table_key(snapshot)
                key = f"asset:{asset_id}" if asset_id is not None else f"legacy:{snapshot.get('tableName', '')}"
                if key in seen_tables:
                    continue
                seen_tables.add(key)
                current = assets.get(asset_id) if asset_id is not None else None
                active_tables += int(current is not None)
                if summary:
                    continue
                if current:
                    tables.append({**snapshot, **current, "availability": "available"})
                else:
                    # A historical snapshot can carry just an ID. Keep the
                    # required display name a string without inferring identity.
                    name = snapshot.get("tableName")
                    tables.append({
                        **snapshot, "assetId": asset_id, "availability": "unknown",
                        "tableName": name if isinstance(name, str) else "",
                    })
            metrics = []
            seen_metrics = set()
            active_metrics = 0
            for raw in item["relatedIndicators"]:
                snapshot = raw if isinstance(raw, dict) else {}
                original = self._reference_indicator_id(snapshot)
                current = indicators.get(original)
                indicator_id = current["indicatorId"] if current else original
                key = indicator_id or ("legacy", str(snapshot.get("indicatorName", "")))
                if key in seen_metrics:
                    continue
                seen_metrics.add(key)
                active_metrics += int(current is not None)
                if summary:
                    continue
                if current:
                    metrics.append({**snapshot, **current, "availability": "available"})
                else:
                    missing = {**snapshot, "indicatorId": indicator_id, "availability": "unknown"}
                    # Preserve historical labels, but never advertise a live
                    # route from a removed indicator's embedded source list.
                    if any(key in snapshot for key in (
                        "sources", "sourceCount", "sourceUnknownCount", "sourceRelationsStatus"
                    )):
                        previous = snapshot.get("sources")
                        sources = [
                            {**source, "availability": "unknown"}
                            for source in previous if isinstance(source, dict)
                        ] if isinstance(previous, list) else []
                        missing.update(
                            sources=sources, sourceCount=0, sourceUnknownCount=len(sources),
                            sourceRelationsStatus="unknown" if sources else "unconfigured",
                        )
                    metrics.append(missing)
                source_items = []
                source_unknown = 0
                for source in sources_by_indicator.get(indicator_id, []) if current else []:
                    asset_id, field_id = source["assetId"], source["fieldId"]
                    table = assets.get(asset_id) if asset_id is not None and asset_id > 0 else None
                    display_table = table or assets.get(source.get("labelAssetId"))
                    field = fields.get(field_id)
                    field_matches_asset = (
                        field is not None and asset_id is not None and asset_id > 0
                        and stored_catalog_id(field.get("asset_id")) == asset_id
                    )
                    field_available = field_id is None or (
                        field is not None
                        and str(field.get("is_deleted") or "N").upper() == "N"
                        and field_matches_asset and bool(table)
                    )
                    available = bool(table) and field_available
                    if not available:
                        source_unknown += 1
                    source_items.append({
                        "relationId": source.get("relationId"),
                        "assetId": asset_id,
                        "fieldId": field_id,
                        "tableName": display_table.get("tableName") if display_table else source.get("legacyTableName", ""),
                        "schemaName": display_table.get("schemaName", "") if display_table else "",
                        "qualifiedName": display_table.get("qualifiedName", "") if display_table else "",
                        "fieldName": field.get("field_name") if field and field_available else source.get("legacyFieldName", ""),
                        "fieldCn": field.get("field_cn_name") if field and field_available else "",
                        "availability": "available" if available else "unknown",
                    })
                active_source_count = sum(1 for source in source_items if source["availability"] == "available")
                if current:
                    metrics[-1]["sources"] = source_items
                    metrics[-1]["sourceCount"] = active_source_count
                    metrics[-1]["sourceUnknownCount"] = source_unknown
                    metrics[-1]["sourceRelationsStatus"] = (
                        "unconfigured" if not source_items else
                        "partial" if active_source_count and source_unknown else
                        "configured" if active_source_count else "unknown"
                    )
            if summary:
                del item["relatedTables"], item["relatedIndicators"]
            else:
                item["relatedTables"] = tables
                item["relatedIndicators"] = metrics
            unknown_tables = len(seen_tables) - active_tables
            unknown_metrics = len(seen_metrics) - active_metrics
            item["relatedTableCount"] = active_tables
            item["relatedIndicatorCount"] = active_metrics
            item["relatedTableUnknownCount"] = unknown_tables
            item["relatedIndicatorUnknownCount"] = unknown_metrics
            item["relatedTablesStatus"] = status(active_tables, unknown_tables, bool(seen_tables))
            item["relatedIndicatorsStatus"] = status(active_metrics, unknown_metrics, bool(seen_metrics))
        return items

    def _report_statement(self, *, page=False, summary=False):
        if summary:
            r = report_asset.c
            return select(
                r.report_code, r.report_name, r.report_type, r.status_code, r.purpose_desc, r.owner_dept_name,
                r.related_tables_json, r.related_indicators_json,
            )
        # Pages historically returned the DBAPI timestamp verbatim. In
        # particular, SQLite permits old text with a T, trailing zeros or
        # an empty value. Skip its DateTime result parser, without CASTing
        # the stored column or changing timestamp ordering.
        stamp = report_asset.c.updated_at
        if page:
            stamp = type_coerce(stamp, String).label("updated_at")
        columns = (
            report_asset.c.report_code,
            report_asset.c.report_name,
            report_asset.c.report_alias,
            report_asset.c.report_type,
            report_asset.c.domain_name,
            report_asset.c.freq_code,
            report_asset.c.stat_period_code,
            report_asset.c.date_caliber_code,
            report_asset.c.date_caliber_other_desc,
            report_asset.c.data_timeliness_code,
            report_asset.c.data_timeliness_custom_desc,
            report_asset.c.status_code,
            report_asset.c.effective_date,
            report_asset.c.expire_date,
            report_asset.c.purpose_desc,
            report_asset.c.stat_object_desc,
            report_asset.c.stat_scope_desc,
            report_asset.c.time_caliber_desc,
            report_asset.c.filter_condition_desc,
            report_asset.c.special_rule_desc,
            report_asset.c.owner_dept_name,
            report_asset.c.owner_name,
            report_asset.c.maintainer_name,
            report_asset.c.related_tables_json,
            report_asset.c.related_indicators_json,
            report_asset.c.remark_desc,
            report_asset.c.updated_by,
            stamp,
        )
        return select(*columns)

    def _db_reports(self, keyword=None, report_type=None, domain=None, status=None, owner_dept=None, readiness=None, *, profile="internal"):
        statement = self._report_statement().where(
            *self._build_report_filters(keyword, report_type, domain, status, owner_dept, readiness=readiness, profile=profile)
        ).order_by(report_asset.c.report_code)
        return [self._row_to_item(row) for row in self._fetch_rows(statement)]

    @database_read_snapshot()
    def get_report_page(self, keyword=None, report_type=None, domain=None, status=None, owner_dept=None,
                        page=None, page_size=None, sort_key=None, sort_direction=None, profile=None, readiness=None,
                        *, summary=False):
        page, page_size = resolve_paging(page, page_size)
        filters = self._build_report_filters(keyword, report_type, domain, status, owner_dept,
                                             profile=profile, readiness=readiness)
        columns = {
            "code": report_asset.c.report_code, "name": report_asset.c.report_name,
            "type": report_asset.c.report_type, "status": report_asset.c.status_code,
            "ownerDept": report_asset.c.owner_dept_name, "updatedAt": report_asset.c.updated_at,
        }
        column = columns.get(sort_key, report_asset.c.report_code)
        order = column.desc() if str(sort_direction).lower() == "desc" else column.asc()
        r = report_asset.c
        rows, matched, total, facets = catalog_page(
            self._fetch_rows, lambda base: self._report_statement(page=True, summary=summary).select_from(base),
            r.report_pk,
            {"type": r.report_type, "status": r.status_code, "ownerDept": r.owner_dept_name},
            filters, [order, r.report_code.asc()], page, page_size, keyword=keyword, profile=profile,
        )
        decode = self._page_fields if summary else self._row_to_item
        items = self._resolve_item_relations([decode(row) for row in rows], summary=summary)
        return {"items": items, "total": matched, "page": page, "pageSize": page_size,
                "facets": facets, "stats": {"reportCount": total}}

    @database_read_snapshot()
    def get_reports(self, keyword=None, report_type=None, domain=None, status=None, owner_dept=None,
                    readiness=None, *, profile="internal"):
        return self._resolve_item_relations(self._db_reports(
            keyword, report_type, domain, status, owner_dept, readiness, profile=profile,
        ))

    def _report_by_code(self, report_code, *, lock=False, exact_code=False):
        r = report_asset.c
        original = str(report_code or "")
        canonical = original.strip().upper()
        match = r.report_code == original
        if not exact_code and original != canonical:
            # Imported keys may differ only by case. A tombstone also owns
            # its spelling, so a retried delete cannot hit the uppercase row.
            exact = report_asset.alias("original_report")
            occupied = select(1).select_from(exact).where(exact.c.report_code == original).exists()
            match = or_(match, and_(r.report_code == canonical, ~occupied))
        statement = self._report_statement().add_columns(r.report_pk).where(match, r.is_deleted == "N").limit(1)
        rows = self._fetch_rows(self._db.for_update(statement) if lock else statement)
        # Keep the indexed lookup, then reject collation-only matches for
        # editors that already know the stored spelling (including MySQL).
        if not rows or (exact_code and rows[0]["report_code"] != original):
            raise ReportNotFoundError(report_code)
        return rows[0]

    @database_read_snapshot()
    def get_report_detail(self, report_code):
        item = self._row_to_item(self._report_by_code(report_code))
        return deepcopy(self._resolve_item_relations([item])[0])

    def _ensure_available(self, code, *, exclude=None):
        # The unique constraint covers deleted reports as well. Use the
        # database's own equality rules, including its code collation.
        r = report_asset.c
        statement = select(r.report_pk).where(r.report_code == code)
        if exclude is not None:
            statement = statement.where(r.report_pk != exclude)
        if self._fetch_rows(statement):
            raise ReportAlreadyExistsError(code)

    def _check_snapshot_keys(self, tables, payload):
        # A broken explicit ID is displayed as unknown. Omission or echoing
        # that display value must not silently bind a different table by name.
        broken = {
            str(ref.get("tableName") or "").strip() for ref in tables
            if self._table_key(ref) == (None, None)
        }
        if not broken:
            return
        refs = payload.get("relatedTables")
        if "relatedTables" not in payload or (
            isinstance(refs, list) and any(self._table_key(ref)[1] in broken for ref in refs)
        ):
            raise ReportValidationError([{
                "field": "relatedTables",
                "message": "A stored assetId is invalid. Select the table by assetId or remove the reference.",
            }])

    def _lock_report(self, report_code, *, edits=None, exact_code=False):
        row = self._report_by_code(report_code, lock=True, exact_code=exact_code)
        item = self._row_to_item(row)
        if isinstance(edits, dict):
            self._check_snapshot_keys(item["relatedTables"], edits)
        current = self._resolve_item_relations([item])[0]
        return self._row_int([row], "report_pk"), current

    @actor_aware
    def create_report(self, payload):
        with resolve_write_conflicts(), operation_log_service.audit(
            module_name="报表资产",
            operation_type=OPERATION_TYPE_CREATE,
            operation_object=str((payload or {}).get("code") or "") if isinstance(payload, dict) else "",
            operation_desc="新增报表资产",
        ) as audit:
            item = self._create_report(payload)
            audit.operation_object = item["code"]
            audit.after = item
            return item

    def _report_values(self, item):
        return dict(
            report_code=item["code"],
            report_name=item["name"],
            report_alias=item["alias"],
            report_type=item["type"],
            domain_name=item["domain"],
            freq_code=item["freq"],
            stat_period_code=item["statPeriod"],
            date_caliber_code=item["statCaliber"],
            date_caliber_other_desc="",
            data_timeliness_code=item["dataDelay"],
            data_timeliness_custom_desc="",
            status_code=item["status"],
            effective_date=item["effectiveDate"],
            expire_date=item["expireDate"],
            purpose_desc=item["purpose"],
            stat_object_desc=item["statObject"],
            stat_scope_desc=item["businessScopeTags"],
            time_caliber_desc="",
            filter_condition_desc=item["filterCondition"],
            special_rule_desc=item["specialRule"],
            owner_dept_name=item["ownerDept"],
            owner_name=item["ownerName"],
            maintainer_name=item["maintainerName"],
            related_tables_json=json.dumps(item["relatedTables"], ensure_ascii=False),
            related_indicators_json=json.dumps(item["relatedIndicators"], ensure_ascii=False),
            remark_desc=item["remark"],
            updated_by=self._default_operator,
        )

    def _create_report(self, payload):
        item = self._normalize_payload(payload)
        self._ensure_available(item["code"])
        statement = insert(report_asset).values(
            **self._report_values(item),
            report_pk=self._next_id(report_asset, report_asset.c.report_pk),
            is_deleted="N", created_by=self._default_operator,
        )
        with key_write(lambda: self._ensure_available(item["code"])):
            self._execute([statement])
        return self.get_report_detail(item["code"])

    @actor_aware
    def update_report(self, report_code, payload, *, exact_code=False):
        with resolve_write_conflicts(), operation_log_service.audit(
            module_name="报表资产",
            operation_type=OPERATION_TYPE_UPDATE,
            operation_object=report_code,
            operation_desc="编辑报表资产",
        ) as audit:
            current, item = self._update_report(report_code, payload, exact_code=exact_code)
            audit.operation_object = item["code"]
            audit.before = current
            audit.after = item
            return item

    def _update_report(self, report_code, payload, *, exact_code=False):
        report_pk, current = self._lock_report(report_code, edits=payload, exact_code=exact_code)
        item = self._normalize_payload(payload, defaults=current)

        def check_code():
            if item["code"] != current["code"]:
                self._ensure_available(item["code"], exclude=report_pk)

        check_code()
        statement = update(report_asset).where(report_asset.c.report_pk == report_pk).values(
            **self._report_values(item), updated_at=func.current_timestamp(),
        )
        with key_write(check_code):
            self._execute([statement])
        return current, self.get_report_detail(item["code"])

    @actor_aware
    def delete_report(self, report_code, *, exact_code=False):
        with operation_log_service.audit(
            module_name="报表资产",
            operation_type=OPERATION_TYPE_DELETE,
            operation_object=report_code,
            operation_desc="删除报表资产",
        ) as audit:
            audit.before = self._delete_report(report_code, exact_code=exact_code)

    def _delete_report(self, report_code, *, exact_code=False):
        report_pk, current = self._lock_report(report_code, exact_code=exact_code)
        statement = update(report_asset).where(report_asset.c.report_pk == report_pk).values(
            is_deleted="Y", updated_by=self._default_operator, updated_at=func.current_timestamp(),
        )
        self._execute([statement])
        return current


report_service = ReportService()
