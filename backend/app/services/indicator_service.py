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
from datetime import date

from sqlalchemy import and_, case, exists, false, func, insert, or_, select, update

from ..application import AuditActorMixin, actor_aware
from .readiness import incomplete
from ..db.service import CoreAccess
from ..db.tables import (
    asset_field,
    asset_table,
    indicator_change_log,
    indicator_item,
    indicator_path_config,
    indicator_source,
)
from ..db.facade import database_transaction
from ..security.public_field_policy import FIELD_CLASS_PERSON, public_field_class_visible
from ..utils.like_utils import LIKE_ESCAPE_CHAR, escape_like_keyword
from ..utils.pagination import resolve_paging
from .common_code_service import (
    CommonCodeCategoryNotFoundError,
    CommonCodeDataSourceError,
    common_code_service,
)
from .operation_log_service import (
    OPERATION_TYPE_CREATE,
    OPERATION_TYPE_DELETE,
    OPERATION_TYPE_DISABLE,
    OPERATION_TYPE_ENABLE,
    OPERATION_TYPE_UPDATE,
    operation_log_service,
)
from .reference_options import indicator_options
from .semantic_validator import (
    DEFAULT_SEMANTIC_STATE,
    normalize_reference_id,
    validate_indicator_semantics,
)

# pyright: reportMissingImports=false

INDICATOR_ID_RE = re.compile(r"^[A-Za-z][A-Za-z0-9_]*$")
DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
# p_indicator_item.dimension_code is String(16): a dimension is any short
# alphanumeric code the data happens to use. This module ships no built-in list
# of "valid" business dimensions — industry wording never becomes a constraint.
DIMENSION_CODE_RE = re.compile(r"^[A-Za-z][A-Za-z0-9_]{0,15}$")
# Optional parameter-dictionary category used to name dimension codes without a
# code change. It is read through the existing common-code service.
DIMENSION_CODE_CATEGORY = "INDICATOR_DIMENSION"
DEFAULT_STATUS = {"enabled", "disabled"}


def _payload_value(payload, defaults, *keys, default=None):
    for key in keys:
        if key in payload:
            return payload[key]
    for key in keys:
        if defaults and key in defaults:
            return defaults[key]
    return default


def _optional_int(value):
    try:
        return int(value) if value is not None else None
    except (TypeError, ValueError):
        return None


class IndicatorNotFoundError(Exception):
    def __init__(self, indicator_id):
        self.indicator_id = indicator_id
        super().__init__(f"Indicator not found: {indicator_id}")

    def to_dict(self):
        return {"code": "INDICATOR_NOT_FOUND", "message": f"Indicator not found: {self.indicator_id}"}


class IndicatorAlreadyExistsError(Exception):
    def __init__(self, indicator_id):
        self.indicator_id = indicator_id
        super().__init__(f"Indicator already exists: {indicator_id}")

    def to_dict(self):
        return {"code": "INDICATOR_ALREADY_EXISTS", "message": f"Indicator already exists: {self.indicator_id}"}


class IndicatorValidationError(Exception):
    def __init__(self, details):
        self.details = details
        super().__init__("Indicator validation failed")

    def to_dict(self):
        return {"code": "INDICATOR_VALIDATION_FAILED", "message": "Indicator validation failed", "details": self.details}


class IndicatorDataSourceError(Exception):
    def __init__(self, message):
        self.message = message
        super().__init__(message)

    def to_dict(self):
        return {"code": "INDICATOR_DATA_SOURCE_ERROR", "message": self.message}


class IndicatorService(AuditActorMixin):
    def __init__(self):
        self._db_profile = os.getenv("ASSET_DB_PROFILE", "").strip()
        self._db = CoreAccess(
            profile_getter=lambda: self._db_profile,
            error_factory=IndicatorDataSourceError,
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
            raise IndicatorDataSourceError("数据库查询失败") from error

    def _allowed_status_values(self):
        try:
            return {value for value in common_code_service.get_item_values("SYSTEM_STATUS") if value}
        except (CommonCodeCategoryNotFoundError, CommonCodeDataSourceError):
            return set(DEFAULT_STATUS)

    def _normalize_dimension(self, value):
        """Normalize a dimension code: trim, validate the generic format, lower.

        A dimension is user data, not a program enum. Any well-formed code is
        kept verbatim (lowercased); only empty or malformed values collapse to
        an empty string. Whether a dimension already "exists" is answered by
        the data itself, never by a built-in list.
        """
        raw = str(value or "").strip()
        if not DIMENSION_CODE_RE.fullmatch(raw):
            return ""
        return raw.lower()

    def _dimension_code_items(self):
        """Optional label overrides from the parameter dictionary (code table).

        Label overrides are best-effort: a missing category, an unreachable
        database or an unconfigured profile only costs the override, never the
        directory itself.
        """
        try:
            return common_code_service.get_items(DIMENSION_CODE_CATEGORY)
        except (
            CommonCodeCategoryNotFoundError,
            CommonCodeDataSourceError,
            RuntimeError,
        ):
            return []

    def _dimension_labels(self):
        """Resolve dimension labels from configuration instead of code.

        Priority: parameter dictionary > indicator path configuration roots.
        A code with no configured name is displayed as its own code, so the
        portal never assumes an industry-specific wording for user data.
        """
        labels = {}
        try:
            rows = self._fetch_rows(
                select(
                    indicator_path_config.c.dimension_code,
                    indicator_path_config.c.path_name,
                )
                .where(indicator_path_config.c.path_level == 1)
                .order_by(indicator_path_config.c.sort_order, indicator_path_config.c.id)
            )
        except IndicatorDataSourceError:
            rows = []
        for row in rows:
            code = self._normalize_dimension(row.get("dimension_code"))
            name = str(row.get("path_name") or "").strip()
            if code and name:
                labels[code] = name
        for item in self._dimension_code_items():
            code = self._normalize_dimension(item.get("code") or item.get("value"))
            name = str(item.get("name") or "").strip()
            if code and name:
                labels[code] = name
        return labels

    def get_dimension_catalog(self):
        """Return the dimension directory discovered from the indicator data.

        The aggregation reuses ``_build_indicator_filters()`` so the catalogue
        shares the same soft-delete, status and keyword footing as the list API;
        the sum of ``count`` therefore always equals the unfiltered list total.
        """
        statement = (
            select(
                func.lower(indicator_item.c.dimension_code).label("dimension_code"),
                func.count().label("indicator_count"),
            )
            .where(*self._build_indicator_filters())
            .group_by(func.lower(indicator_item.c.dimension_code))
        )
        # Count first so a data-source failure keeps the standard error envelope
        # instead of being masked by best-effort label enrichment.
        rows = self._fetch_rows(statement)
        labels = self._dimension_labels()
        items = []
        for row in rows:
            code = self._normalize_dimension(row.get("dimension_code"))
            items.append(
                {
                    "code": code,
                    "label": labels.get(code) or code.upper(),
                    "count": int(row.get("indicator_count") or 0),
                }
            )
        items.sort(key=lambda item: (-item["count"], item["code"]))
        return items

    def _derive_dimension_from_path(self, path):
        raw = str(path or "").strip()
        if not raw:
            return ""
        root = raw.split(" > ", 1)[0].strip()
        return self._normalize_dimension(root)

    def _normalize_payload(self, payload, *, defaults=None):
        if not isinstance(payload, dict):
            raise IndicatorValidationError([{"field": "body", "message": "Request body must be a JSON object"}])

        details = []
        indicator_id = str(payload.get("id") or "").strip()
        name = str(payload.get("name") or "").strip()
        meaning = str(payload.get("meaning") or "").strip()
        result_table_name = str(payload.get("resultTableName") or payload.get("result_table_name") or "").strip()
        result_field_name = str(payload.get("resultFieldName") or payload.get("result_field_name") or "").strip()
        path = str(payload.get("path") or "").strip()
        raw_dimension = str(payload.get("dimension") or "").strip()
        dimension = self._normalize_dimension(raw_dimension) or self._derive_dimension_from_path(path)
        caliber = str(payload.get("caliber") or "").strip()
        status = str(payload.get("status") or "").strip()
        registrar = str(payload.get("registrar") or "").strip()
        registered_at = str(payload.get("registeredAt") or "").strip()
        source_asset_id = _payload_value(payload, defaults, "sourceAssetId", "source_asset_id")
        result_field_id = _payload_value(payload, defaults, "resultFieldId", "result_field_id")
        if "sources" in payload:
            raw_sources = payload["sources"]
        elif any(
            key in payload
            for key in ("sourceAssetId", "source_asset_id", "resultFieldId", "result_field_id")
        ):
            # A legacy stable-ID update is authoritative. Do not let the
            # current multi-source detail array mask those explicit fields.
            raw_sources = None
        else:
            raw_sources = _payload_value(payload, defaults, "sources", default=None)
        aggregation = _payload_value(payload, defaults, "aggregation", "aggregationCode", "aggregation_code")
        semantic_state = _payload_value(payload, defaults, "semanticState", "semantic_state", "certificationStatus")
        allowed_status = self._allowed_status_values()

        if not indicator_id:
            details.append({"field": "id", "message": "id is required"})
        elif not INDICATOR_ID_RE.fullmatch(indicator_id):
            details.append({"field": "id", "message": "id format is invalid"})
        if not name:
            details.append({"field": "name", "message": "name is required"})
        # Dimensions are user data: the write boundary only checks that the
        # value is a well-formed code (or derivable from the path root). No
        # built-in list of "valid" business dimensions is consulted.
        if raw_dimension and not self._normalize_dimension(raw_dimension):
            details.append(
                {
                    "field": "dimension",
                    "message": (
                        "dimension must be a code matching "
                        f"{DIMENSION_CODE_RE.pattern} "
                        "(starts with a letter, max 16 characters)"
                    ),
                }
            )
        elif not dimension:
            details.append({"field": "dimension", "message": "dimension is required"})
        if status not in allowed_status:
            details.append({"field": "status", "message": f"status is not allowed: {status}"})
        if not registrar:
            details.append({"field": "registrar", "message": "registrar is required"})
        if not registered_at:
            registered_at = date.today().isoformat()
        elif not DATE_RE.fullmatch(registered_at):
            details.append({"field": "registeredAt", "message": "registeredAt must use yyyy-mm-dd"})

        if details:
            raise IndicatorValidationError(details)

        legacy_single_source = raw_sources is None
        sources = self._normalize_sources(
            raw_sources,
            source_asset_id=source_asset_id,
            result_field_id=result_field_id,
            defaults=defaults,
            legacy_single_source=legacy_single_source,
        )
        if sources:
            source_asset_id = sources[0]["assetId"]
            result_field_id = sources[0]["fieldId"]
        elif raw_sources is not None:
            source_asset_id = None
            result_field_id = None

        caliber_formula = str(_payload_value(payload, defaults, "caliberFormula", "caliber_formula", default="") or "").strip()
        caliber_sql = str(_payload_value(payload, defaults, "caliberSql", "caliber_sql", default="") or "").strip()
        if len(caliber_formula) > 4000:
            details.append({"field": "caliberFormula", "message": "caliberFormula must not exceed 4000 characters"})
        if len(caliber_sql) > 20000:
            details.append({"field": "caliberSql", "message": "caliberSql must not exceed 20000 characters"})
        if details:
            raise IndicatorValidationError(details)

        item = {
            "id": indicator_id.upper(),
            "name": name,
            "meaning": meaning,
            "resultTableName": result_table_name,
            "resultFieldName": result_field_name,
            "sourceAssetId": source_asset_id,
            "resultFieldId": result_field_id,
            "sources": sources,
            "aggregation": aggregation,
            "semanticState": semantic_state,
            "dimension": dimension,
            "caliber": caliber,
            "caliberFormula": caliber_formula,
            "caliberSql": caliber_sql,
            "path": path,
            "status": status,
            "registrar": registrar,
            "registeredAt": registered_at,
        }
        validation_source = next((source for source in sources if source.get("availability") == "available"), None)
        if validation_source:
            item["sourceAssetId"] = validation_source.get("assetId")
            item["resultFieldId"] = validation_source.get("fieldId")
        elif sources:
            item["sourceAssetId"] = None
            item["resultFieldId"] = None
        if validation_source:
            validated = self._validate_semantic_contract(
                item,
                allowed_status,
                resolved_asset=validation_source.get("_validationAsset"),
                resolved_field=validation_source.get("_validationField"),
            )
        else:
            validated = self._validate_semantic_contract(item, allowed_status)
        for source in sources:
            source.pop("_validationAsset", None)
            source.pop("_validationField", None)
        if sources:
            first = sources[0]
            validated["sourceAssetId"] = first.get("assetId")
            validated["resultFieldId"] = first.get("fieldId")
            validated["sourceAssetName"] = first.get("tableName") or None
            validated["sourceAssetQualifiedName"] = first.get("qualifiedName") or None
            validated["resultTableName"] = first.get("tableName") or ""
            validated["resultFieldName"] = first.get("fieldName") or ""
        return validated

    def _normalize_sources(self, raw_sources, *, source_asset_id, result_field_id, defaults, legacy_single_source=False):
        defaults = defaults if isinstance(defaults, dict) else {}
        if raw_sources is None:
            raw_sources = []
            if source_asset_id is not None or result_field_id is not None:
                raw_sources.append({"assetId": source_asset_id, "fieldId": result_field_id})
        if not isinstance(raw_sources, list):
            raise IndicatorValidationError([{"field": "sources", "message": "sources must be an array"}])
        normalized = []
        seen = set()
        errors = []
        for index, raw in enumerate(raw_sources):
            value = raw if isinstance(raw, dict) else {}
            asset_value = value.get("assetId", value.get("sourceAssetId"))
            field_value = value.get("fieldId", value.get("sourceFieldId", value.get("resultFieldId")))
            asset_id, asset_error = normalize_reference_id(asset_value, f"sources[{index}].assetId")
            field_id, field_error = normalize_reference_id(field_value, f"sources[{index}].fieldId")
            if asset_error:
                errors.append(asset_error)
            if field_error:
                errors.append(field_error)
            if errors and (asset_error or field_error):
                continue
            field_row = self._resolve_semantic_field(field_id) if field_id is not None else None
            if asset_id is None and field_row:
                asset_id = _optional_int(field_row.get("asset_id"))
            key = (str(asset_id or ""), str(field_id or ""))
            if key in seen:
                continue
            seen.add(key)
            asset_row = self._resolve_semantic_asset(asset_id) if asset_id is not None else None
            active_asset = asset_row and str(asset_row.get("is_deleted") or "N").upper() == "N"
            active_field = field_row and str(field_row.get("is_deleted") or "N").upper() == "N"
            valid_field_owner = field_row and _optional_int(field_row.get("asset_id")) == asset_id
            if not active_asset or (field_id is not None and (not active_field or not valid_field_owner)):
                if legacy_single_source:
                    if not active_asset:
                        message = (
                            f"asset is deleted: {asset_id}"
                            if asset_row is not None
                            else f"asset does not exist: {asset_id}"
                        )
                        errors.append({"field": "sourceAssetId", "message": message})
                    if field_id is not None and not active_field:
                        message = (
                            f"result field is deleted: {field_id}"
                            if field_row is not None
                            else f"result field does not exist: {field_id}"
                        )
                        errors.append({"field": "resultFieldId", "message": message})
                    elif field_id is not None and not valid_field_owner:
                        errors.append({
                            "field": "resultFieldId",
                            "message": "result field does not exist or does not belong to source asset: "
                            f"{field_id}",
                        })
                else:
                    errors.append({"field": f"sources[{index}]", "message": "source table or field does not exist or does not belong to the selected table"})
                continue
            normalized.append({
                "assetId": asset_id,
                "fieldId": field_id,
                "availability": "available",
                "tableName": asset_row.get("table_name") or "",
                "qualifiedName": asset_row.get("qualified_name") or "",
                "schemaName": asset_row.get("schema_name") or "",
                "fieldName": field_row.get("field_name") if field_row else "",
                "fieldCn": field_row.get("field_cn_name") if field_row else "",
                "_validationAsset": asset_row,
                "_validationField": field_row,
            })
        if errors:
            raise IndicatorValidationError(errors)
        return normalized

    def _resolve_semantic_asset(self, asset_id):
        rows = self._fetch_rows(
            select(
                asset_table.c.asset_id,
                asset_table.c.table_name,
                asset_table.c.qualified_name,
                asset_table.c.schema_name,
                asset_table.c.is_deleted,
            ).where(asset_table.c.asset_id == asset_id)
        )
        return rows[0] if rows else None

    def _resolve_semantic_field(self, field_id):
        rows = self._fetch_rows(
            select(
                asset_field.c.field_id,
                asset_field.c.asset_id,
                asset_field.c.field_name,
                asset_field.c.field_cn_name,
                asset_field.c.is_deleted,
            ).where(asset_field.c.field_id == field_id)
        )
        return rows[0] if rows else None

    def _validate_semantic_contract(self, item, allowed_status, *, resolved_asset=None, resolved_field=None):
        source_asset_id, source_error = normalize_reference_id(
            item.get("sourceAssetId"), "sourceAssetId"
        )
        result_field_id, field_error = normalize_reference_id(
            item.get("resultFieldId"), "resultFieldId"
        )
        details = [error for error in (source_error, field_error) if error]
        field_row = (
            resolved_field if resolved_field is not None
            else self._resolve_semantic_field(result_field_id) if result_field_id is not None
            else None
        )
        if source_asset_id is None and field_row is not None:
            source_asset_id = _optional_int(field_row.get("asset_id"))
        asset_row = (
            resolved_asset if resolved_asset is not None
            else self._resolve_semantic_asset(source_asset_id) if source_asset_id is not None
            else None
        )
        validation = validate_indicator_semantics(
            source_asset_id=source_asset_id,
            result_field_id=result_field_id,
            aggregation=item.get("aggregation"),
            semantic_state=item.get("semanticState"),
            status=item.get("status"),
            asset=asset_row,
            field=field_row,
            allowed_statuses=allowed_status,
        )
        details.extend(validation.errors)
        if details:
            raise IndicatorValidationError(details)

        item["sourceAssetId"] = validation.source_asset_id
        item["resultFieldId"] = validation.result_field_id
        item["aggregation"] = validation.aggregation
        item["semanticState"] = validation.semantic_state
        item["sourceAssetName"] = asset_row.get("table_name") if asset_row else None
        item["sourceAssetQualifiedName"] = asset_row.get("qualified_name") if asset_row else None
        if asset_row and asset_row.get("table_name"):
            item["resultTableName"] = str(asset_row["table_name"]).strip()
        if field_row and field_row.get("field_name"):
            item["resultFieldName"] = str(field_row["field_name"]).strip()
        return item

    def _build_indicator_filters(
        self, keyword=None, dimension=None, status=None, *, dimension_unassigned=False,
        paged=False, profile=None,
        readiness=None,
    ):
        clauses = [indicator_item.c.is_deleted == "N"]
        if readiness == "incomplete":
            clauses.append(incomplete("indicator"))
        if dimension_unassigned:
            # Empty/NULL dimension codes form a real sidebar bucket; model it
            # explicitly instead of overloading the omitted empty `dimension`.
            clauses.append(func.trim(func.coalesce(indicator_item.c.dimension_code, "")) == "")
        elif dimension:
            code = self._normalize_dimension(dimension)
            # A malformed filter must match nothing instead of silently
            # collapsing onto the "unassigned" bucket.
            clauses.append(
                func.lower(indicator_item.c.dimension_code) == code
                if code
                else false()
            )
        if status:
            clauses.append(indicator_item.c.status_code == status)
        if keyword:
            query = str(keyword).strip().lower()
            escaped_query = escape_like_keyword(query)
            pattern = f"%{escaped_query}%"
            searchable = [
                indicator_item.c.indicator_id,
                indicator_item.c.indicator_name,
                indicator_item.c.meaning_desc,
                indicator_item.c.caliber_desc,
                indicator_item.c.caliber_formula,
                indicator_item.c.caliber_sql,
                indicator_item.c.path_desc,
            ]
            if not paged:
                # Keep the legacy collection endpoint's snapshot search
                # contract while the paged editor searches current relations.
                searchable.extend((
                    indicator_item.c.result_table_name,
                    indicator_item.c.result_field_name,
                ))
            if not paged or public_field_class_visible(FIELD_CLASS_PERSON, profile):
                searchable.append(indicator_item.c.registrar_name)
            source_match = exists(
                select(1)
                .select_from(
                    indicator_source.join(
                        asset_table,
                        and_(
                            indicator_source.c.source_asset_id == asset_table.c.asset_id,
                            asset_table.c.is_deleted == "N",
                        ),
                    ).outerjoin(
                        asset_field,
                        and_(
                            indicator_source.c.source_field_id == asset_field.c.field_id,
                            asset_field.c.asset_id == indicator_source.c.source_asset_id,
                            asset_field.c.is_deleted == "N",
                        ),
                    )
                )
                .where(
                    indicator_source.c.indicator_pk == indicator_item.c.indicator_pk,
                    indicator_source.c.is_deleted == "N",
                    or_(
                        func.lower(func.coalesce(asset_table.c.table_name, "")).like(pattern, escape=LIKE_ESCAPE_CHAR),
                        func.lower(func.coalesce(asset_field.c.field_name, "")).like(pattern, escape=LIKE_ESCAPE_CHAR),
                        func.lower(func.coalesce(asset_field.c.field_cn_name, "")).like(pattern, escape=LIKE_ESCAPE_CHAR),
                    ),
                )
            )
            clauses.append(or_(*(
                func.lower(func.coalesce(column, "")).like(
                    pattern, escape=LIKE_ESCAPE_CHAR
                )
                for column in searchable
            ), source_match))
        return clauses

    def _row_to_item(self, row):
        source_asset_id = _optional_int(row.get("source_asset_id"))
        result_field_id = _optional_int(row.get("result_field_id"))
        result_table_name = row.get("result_table_name") or ""
        result_field_name = row.get("result_field_name") or ""
        source_asset_name = row.get("source_asset_name") or None
        source_asset_qualified_name = row.get("source_asset_qualified_name") or None
        resolved_field_name = row.get("resolved_result_field_name") or None
        resolved_field_asset_id = _optional_int(row.get("resolved_result_field_asset_id"))
        if source_asset_id is not None and source_asset_name:
            result_table_name = source_asset_name
        if result_field_id is not None and resolved_field_name and (
            resolved_field_asset_id is None or resolved_field_asset_id == source_asset_id
        ):
            result_field_name = resolved_field_name
        return {
            "_indicatorPk": _optional_int(row.get("indicator_pk")),
            "id": row["indicator_id"],
            "name": row["indicator_name"],
            "meaning": row.get("meaning_desc") or "",
            "resultTableName": result_table_name,
            "resultFieldName": result_field_name,
            "sourceAssetId": source_asset_id,
            "sourceAssetName": source_asset_name,
            "sourceAssetQualifiedName": source_asset_qualified_name,
            "resultFieldId": result_field_id,
            "aggregation": row.get("aggregation_code") or None,
            "semanticState": row.get("semantic_state") or DEFAULT_SEMANTIC_STATE,
            "dimension": self._normalize_dimension(row["dimension_code"]),
            "caliber": row.get("caliber_desc") or "",
            "caliberFormula": row.get("caliber_formula") or "",
            "caliberSql": row.get("caliber_sql") or "",
            "sources": [],
            "sourceRelationsStatus": "unknown" if source_asset_id is not None or result_field_id is not None else "unconfigured",
            "sourceCount": 0,
            "sourceUnknownCount": 1 if source_asset_id is not None or result_field_id is not None else 0,
            "path": row.get("path_desc") or "",
            "status": row["status_code"],
            "registrar": row["registrar_name"],
            "registeredAt": row["registered_date"],
        }

    def _item_statement(self):
        return select(
            indicator_item.c.indicator_pk,
            indicator_item.c.indicator_id,
            indicator_item.c.indicator_name,
            indicator_item.c.meaning_desc,
            indicator_item.c.result_table_name,
            indicator_item.c.result_field_name,
            indicator_item.c.source_asset_id,
            indicator_item.c.result_field_id,
            indicator_item.c.aggregation_code,
            indicator_item.c.semantic_state,
            indicator_item.c.dimension_code,
            indicator_item.c.caliber_desc,
            indicator_item.c.caliber_formula,
            indicator_item.c.caliber_sql,
            indicator_item.c.path_desc,
            indicator_item.c.status_code,
            indicator_item.c.registrar_name,
            indicator_item.c.registered_date,
            asset_table.c.asset_id.label("resolved_source_asset_id"),
            asset_table.c.table_name.label("source_asset_name"),
            asset_table.c.qualified_name.label("source_asset_qualified_name"),
            asset_field.c.field_name.label("resolved_result_field_name"),
            asset_field.c.asset_id.label("resolved_result_field_asset_id"),
        ).select_from(
            indicator_item.outerjoin(
                asset_table,
                and_(
                    indicator_item.c.source_asset_id == asset_table.c.asset_id,
                    asset_table.c.is_deleted == "N",
                ),
            ).outerjoin(
                asset_field,
                and_(
                    indicator_item.c.result_field_id == asset_field.c.field_id,
                    asset_field.c.asset_id == indicator_item.c.source_asset_id,
                    asset_field.c.is_deleted == "N",
                ),
            )
        )

    def _resolve_item_sources(self, items):
        if not items:
            return items
        by_pk = {item["_indicatorPk"]: item for item in items if item.get("_indicatorPk") is not None}
        if by_pk:
            source_rows = self._fetch_rows(
                select(
                    indicator_source.c.indicator_pk,
                    indicator_source.c.source_pk,
                    indicator_source.c.source_asset_id,
                    indicator_source.c.source_field_id,
                    indicator_source.c.source_order,
                    asset_table.c.table_name.label("source_table_name"),
                    asset_table.c.qualified_name.label("source_qualified_name"),
                    asset_table.c.schema_name.label("source_schema_name"),
                    asset_field.c.field_name.label("source_field_name"),
                    asset_field.c.field_cn_name.label("source_field_cn"),
                )
                .select_from(
                    indicator_source.outerjoin(
                        asset_table,
                        and_(
                            indicator_source.c.source_asset_id == asset_table.c.asset_id,
                            asset_table.c.is_deleted == "N",
                        ),
                    ).outerjoin(
                        asset_field,
                        and_(
                            indicator_source.c.source_field_id == asset_field.c.field_id,
                            asset_field.c.asset_id == indicator_source.c.source_asset_id,
                            asset_field.c.is_deleted == "N",
                        ),
                    )
                )
                .where(
                    indicator_source.c.indicator_pk.in_(sorted(by_pk)),
                    indicator_source.c.is_deleted == "N",
                )
                .order_by(
                    indicator_source.c.indicator_pk,
                    indicator_source.c.source_order,
                    indicator_source.c.source_pk,
                )
            )
        else:
            source_rows = []
        grouped = {}
        for row in source_rows:
            grouped.setdefault(_optional_int(row.get("indicator_pk")), []).append(row)
        for indicator_pk, item in by_pk.items():
            sources = []
            unknown_count = 0
            for row in grouped.get(indicator_pk, []):
                asset_id = _optional_int(row.get("source_asset_id"))
                field_id = _optional_int(row.get("source_field_id"))
                table_name = row.get("source_table_name") or ""
                field_name = row.get("source_field_name") or ""
                available = bool(table_name) and (field_id is None or bool(field_name))
                if not available:
                    unknown_count += 1
                    if asset_id == item.get("sourceAssetId"):
                        table_name = table_name or item.get("resultTableName") or ""
                    if field_id == item.get("resultFieldId"):
                        field_name = field_name or item.get("resultFieldName") or ""
                sources.append({
                    "relationId": _optional_int(row.get("source_pk")),
                    "assetId": asset_id,
                    "fieldId": field_id,
                    "tableName": table_name,
                    "qualifiedName": row.get("source_qualified_name") or "",
                    "schemaName": row.get("source_schema_name") or "",
                    "fieldName": field_name,
                    "fieldCn": row.get("source_field_cn") or "",
                    "availability": "available" if available else "unknown",
                })
            if not sources and (item.get("sourceAssetId") is not None or item.get("resultFieldId") is not None):
                active = bool(item.get("sourceAssetName")) and (
                    item.get("resultFieldId") is None or bool(item.get("resultFieldName"))
                )
                sources.append({
                    "assetId": item.get("sourceAssetId"),
                    "fieldId": item.get("resultFieldId"),
                    "tableName": item.get("resultTableName") or "",
                    "qualifiedName": item.get("sourceAssetQualifiedName") or "",
                    "fieldName": item.get("resultFieldName") or "",
                    "availability": "available" if active else "unknown",
                })
                if not active:
                    unknown_count += 1
            active_count = sum(1 for source in sources if source["availability"] == "available")
            item["sources"] = sources
            item["sourceCount"] = active_count
            item["sourceUnknownCount"] = unknown_count
            item["sourceRelationsStatus"] = (
                "unconfigured" if not sources else
                "partial" if active_count and unknown_count else
                "configured" if active_count else "unknown"
            )
            if sources:
                first = sources[0]
                item["sourceAssetId"] = first.get("assetId")
                item["resultFieldId"] = first.get("fieldId")
                item["sourceAssetName"] = first.get("tableName") or None
                item["sourceAssetQualifiedName"] = first.get("qualifiedName") or None
                item["resultTableName"] = first.get("tableName") or ""
                item["resultFieldName"] = first.get("fieldName") or ""
            item.pop("_indicatorPk", None)
        return items

    def _db_items(self, keyword=None, dimension=None, status=None, dimension_unassigned=False, readiness=None):
        statement = self._item_statement().where(
            *self._build_indicator_filters(
                keyword, dimension, status, dimension_unassigned=dimension_unassigned,
                readiness=readiness,
            )
        ).order_by(indicator_item.c.indicator_id)
        return self._resolve_item_sources([self._row_to_item(row) for row in self._fetch_rows(statement)])

    def get_exact_indicator_matches(self, keyword: str, *, limit: int) -> list[dict]:
        """Find candidate IDs and names for a bounded indicator development lookup."""
        term = keyword.strip()
        folded = term.lower()
        code = indicator_item.c.indicator_id
        name = indicator_item.c.indicator_name
        base = select(code.label("id"), name.label("name")).where(*self._build_indicator_filters())
        literal = or_(code == term, name == term)
        folded_code_matches = func.lower(code) == folded
        folded_name_matches = func.lower(name) == folded

        def bounded_matches(predicate, code_matches):
            return select(
                base.where(predicate).order_by(case((code_matches, 0), else_=1), code).limit(limit).subquery()
            )

        # SQLite LOWER folds ASCII only. Keep the exact Unicode spelling and
        # give folded matches their own limit for the later projection check.
        literal_matches = bounded_matches(literal, code == term)
        folded_matches = bounded_matches(
            or_(folded_code_matches, folded_name_matches) & ~literal, folded_code_matches,
        )
        return self._fetch_rows(literal_matches.union_all(folded_matches))

    def get_indicator_mentions(self, terms: tuple[str, ...], *, limit: int) -> list[dict]:
        """Bounded lookups by literal projected name/code keys from Ask."""
        if not terms:
            return []
        code = indicator_item.c.indicator_id
        name = indicator_item.c.indicator_name
        codes = tuple(term for term in terms if INDICATOR_ID_RE.fullmatch(term))
        folded = tuple(dict.fromkeys(term.casefold() for term in terms if any(c.lower() != c.upper() for c in term)))
        # SQLite LOWER folds ASCII only. Fold the non-ASCII case variants
        # present in the bounded exact keys before comparing names.
        variants = {
            variant: char.casefold()
            for term in terms for char in term if not char.isascii() and char.lower() != char.upper()
            for variant in (char, char.lower(), char.upper(), char.title())
            if variant != char.casefold()
        }
        for alternate in "ςµ":
            if any(alternate.casefold() in term for term in folded):
                variants[alternate] = alternate.casefold()
        # Unicode folds which can land entirely in ASCII must also be
        # considered when the user supplies the ASCII spelling.
        for char in "ßẞſKﬀﬁﬂﬃﬄﬅﬆ":
            canonical = char.casefold()
            if any(canonical in term for term in folded):
                variants[char] = canonical
        if len(variants) > 20:
            raise ValueError("indicator name lookup exceeds the case-folding bound")
        folded_name = func.lower(name)
        for variant, canonical in sorted(variants.items()):
            folded_name = func.replace(folded_name, variant, canonical)
        matches = [name.in_(terms)]
        if codes:
            matches.append(code.in_(codes))
        if folded:
            matches.extend((func.lower(code).in_(folded), folded_name.in_(folded)))
        code_first = func.lower(code).in_(tuple(term.casefold() for term in codes)) if codes else false()
        return self._fetch_rows(
            select(code.label("id"), name.label("name"))
            .where(*self._build_indicator_filters(), or_(*matches))
            .order_by(case((code_first, 0), else_=1), func.length(name).desc(), code)
            .limit(limit)
        )

    def get_indicator_references(self, **query):
        return indicator_options(self._fetch_rows, self._normalize_dimension, **query)

    def get_indicator_page(self, keyword=None, dimension=None, status=None, page=None, page_size=None,
                           sort_key=None, sort_direction=None, profile=None,
                           dimension_unassigned=False, *, exact_first=False, readiness=None):
        page, page_size = resolve_paging(page, page_size)
        filters = self._build_indicator_filters(
            keyword, dimension, status, dimension_unassigned=dimension_unassigned,
            paged=True, profile=profile,
            readiness=readiness,
        )
        columns = {
            "id": indicator_item.c.indicator_id, "name": indicator_item.c.indicator_name,
            "dimension": indicator_item.c.dimension_code, "status": indicator_item.c.status_code,
            "registeredAt": indicator_item.c.registered_date,
        }
        column = columns.get(sort_key, indicator_item.c.indicator_id)
        order = column.desc() if str(sort_direction).lower() == "desc" else column.asc()
        ordering = [order, indicator_item.c.indicator_id.asc()]
        if exact_first and keyword:
            term = str(keyword).strip().lower()
            ordering.insert(0, case(
                (func.lower(indicator_item.c.indicator_id) == term, 0),
                (func.lower(indicator_item.c.indicator_name) == term, 1),
                else_=2,
            ))
        # Both joins target unique primary keys, never the asset's one-to-many fields.
        # COUNT uses the exact same FROM/WHERE as the page (including resolved-name search).
        base = self._item_statement().where(*filters)
        with database_transaction():
            count = self._fetch_rows(select(func.count().label("total")).select_from(base.subquery()))
            rows = self._fetch_rows(base.order_by(*ordering)
                                    .limit(page_size).offset((page - 1) * page_size))
            buckets = self._fetch_rows(select(
                indicator_item.c.dimension_code, indicator_item.c.status_code, func.count().label("total")
            ).where(indicator_item.c.is_deleted == "N").group_by(
                indicator_item.c.dimension_code, indicator_item.c.status_code))
            facets = {"dimension": {}, "status": {}}
            total = 0
            for row in buckets:
                size = int(row["total"])
                total += size
                dimension = self._normalize_dimension(row["dimension_code"])
                status = row["status_code"]
                # Keep the unassigned dimension as an explicit global bucket.
                facets["dimension"][dimension] = facets["dimension"].get(dimension, 0) + size
                if status:
                    facets["status"][status] = facets["status"].get(status, 0) + size
            items = self._resolve_item_sources([self._row_to_item(row) for row in rows])
            return {"items": items, "total": int(count[0]["total"]),
                    "page": page, "pageSize": page_size, "facets": facets, "stats": {"indicatorCount": total}}

    def get_indicators(self, keyword=None, dimension=None, status=None, dimension_unassigned=False, readiness=None):
        return self._db_items(
            keyword=keyword, dimension=dimension, status=status,
            dimension_unassigned=dimension_unassigned,
            readiness=readiness,
        )

    def get_indicator_detail(self, indicator_id):
        rows = self._fetch_rows(self._item_statement().where(
            indicator_item.c.indicator_id == indicator_id, indicator_item.c.is_deleted == "N"
        ).limit(1))
        if not rows:
            raise IndicatorNotFoundError(indicator_id)
        return deepcopy(self._resolve_item_sources([self._row_to_item(rows[0])])[0])

    def _insert_item(self, item, indicator_pk):
        return insert(indicator_item).values(
            indicator_pk=indicator_pk,
            indicator_id=item["id"],
            indicator_name=item["name"],
            meaning_desc=item["meaning"],
            result_table_name=item["resultTableName"],
            result_field_name=item["resultFieldName"],
            source_asset_id=item["sourceAssetId"],
            result_field_id=item["resultFieldId"],
            aggregation_code=item["aggregation"],
            semantic_state=item["semanticState"],
            dimension_code=item["dimension"],
            caliber_desc=item["caliber"],
            caliber_formula=item["caliberFormula"],
            caliber_sql=item["caliberSql"],
            path_desc=item["path"],
            status_code=item["status"],
            registrar_name=item["registrar"],
            registered_date=item["registeredAt"],
            is_deleted="N",
            created_by=self._default_operator,
            updated_by=self._default_operator,
        )

    def _insert_source_rows(self, item, indicator_pk, first_source_pk):
        statements = []
        for index, source in enumerate(item.get("sources") or []):
            statements.append(insert(indicator_source).values(
                source_pk=first_source_pk + index,
                indicator_pk=indicator_pk,
                source_asset_id=source.get("assetId"),
                source_field_id=source.get("fieldId"),
                source_order=index,
                is_deleted="N",
                created_by=self._default_operator,
                updated_by=self._default_operator,
            ))
        return statements

    def _insert_change_log(self, *, change_id, indicator_pk, indicator_id, change_type, before=None, after=None):
        return insert(indicator_change_log).values(
            change_id=change_id,
            indicator_pk=indicator_pk,
            indicator_id=indicator_id,
            change_type=change_type,
            change_summary={
                "CREATE_INDICATOR": "create indicator",
                "UPDATE_INDICATOR": "update indicator",
                "UPDATE_STATUS": "update indicator status",
                "DELETE_INDICATOR": "delete indicator",
            }[change_type],
            before_json=json.dumps(before, ensure_ascii=False) if before is not None else None,
            after_json=json.dumps(after, ensure_ascii=False) if after is not None else None,
            operator_name=self._default_operator,
        )

    @actor_aware
    def create_indicator(self, payload):
        with operation_log_service.audit(
            module_name="指标维护",
            operation_type=OPERATION_TYPE_CREATE,
            operation_object=str((payload or {}).get("id") or "") if isinstance(payload, dict) else "",
            operation_desc="新增指标",
        ) as audit:
            item = self._create_indicator(payload)
            audit.operation_object = item["id"]
            audit.after = item
            return item

    def _create_indicator(self, payload):
        item = self._normalize_payload(payload)
        if any(current["id"] == item["id"] for current in self.get_indicators()):
            raise IndicatorAlreadyExistsError(item["id"])

        indicator_pk = self._next_id(indicator_item, indicator_item.c.indicator_pk)
        change_id = self._next_id(indicator_change_log, indicator_change_log.c.change_id)
        statements = [
            self._insert_item(item, indicator_pk),
            self._insert_change_log(
                change_id=change_id,
                indicator_pk=indicator_pk,
                indicator_id=item["id"],
                change_type="CREATE_INDICATOR",
                after=item,
            ),
        ]
        if item.get("sources"):
            source_pk = self._next_id(indicator_source, indicator_source.c.source_pk)
            statements[1:1] = self._insert_source_rows(item, indicator_pk, source_pk)
        self._execute(statements)
        return item

    @actor_aware
    def update_indicator(self, indicator_id, payload):
        with operation_log_service.audit(
            module_name="指标维护",
            operation_type=OPERATION_TYPE_UPDATE,
            operation_object=indicator_id,
            operation_desc="编辑指标",
        ) as audit:
            current, item = self._update_indicator(indicator_id, payload)
            audit.operation_object = item["id"]
            audit.before = current
            audit.after = item
            return item

    def _update_indicator(self, indicator_id, payload):
        rows = self._fetch_rows(
            select(indicator_item.c.indicator_pk).where(
                and_(indicator_item.c.indicator_id == indicator_id, indicator_item.c.is_deleted == "N")
            )
        )
        if not rows:
            raise IndicatorNotFoundError(indicator_id)

        current = self.get_indicator_detail(indicator_id)
        item = self._normalize_payload(payload, defaults=current)
        if item["id"] != indicator_id and any(current["id"] == item["id"] for current in self.get_indicators()):
            raise IndicatorAlreadyExistsError(item["id"])

        indicator_pk = self._row_int(rows, "indicator_pk")
        change_id = self._next_id(indicator_change_log, indicator_change_log.c.change_id)
        statements = [
            update(indicator_item).where(indicator_item.c.indicator_pk == indicator_pk).values(
                indicator_id=item["id"],
                indicator_name=item["name"],
                meaning_desc=item["meaning"],
                result_table_name=item["resultTableName"],
                result_field_name=item["resultFieldName"],
                source_asset_id=item["sourceAssetId"],
                result_field_id=item["resultFieldId"],
                aggregation_code=item["aggregation"],
                semantic_state=item["semanticState"],
                dimension_code=item["dimension"],
                caliber_desc=item["caliber"],
                caliber_formula=item["caliberFormula"],
                caliber_sql=item["caliberSql"],
                path_desc=item["path"],
                status_code=item["status"],
                registrar_name=item["registrar"],
                registered_date=item["registeredAt"],
                updated_by=self._default_operator,
                updated_at=func.current_timestamp(),
            ),
            self._insert_change_log(
                change_id=change_id,
                indicator_pk=indicator_pk,
                indicator_id=item["id"],
                change_type="UPDATE_INDICATOR",
                before=current,
                after=item,
            ),
        ]
        if current.get("sources") or item.get("sources"):
            statements.insert(1, update(indicator_source).where(
                and_(indicator_source.c.indicator_pk == indicator_pk, indicator_source.c.is_deleted == "N")
            ).values(
                is_deleted="Y",
                updated_by=self._default_operator,
                updated_at=func.current_timestamp(),
            ))
            if item.get("sources"):
                source_pk = self._next_id(indicator_source, indicator_source.c.source_pk)
                statements[2:2] = self._insert_source_rows(item, indicator_pk, source_pk)
        self._execute(statements)
        return current, item

    @actor_aware
    def patch_status(self, indicator_id, status):
        normalized = str(status or "").strip()
        if normalized not in self._allowed_status_values():
            raise IndicatorValidationError([{"field": "status", "message": f"status is not allowed: {normalized}"}])
        current = self.get_indicator_detail(indicator_id)
        operation_type = OPERATION_TYPE_DISABLE if normalized == "disabled" else OPERATION_TYPE_ENABLE
        with operation_log_service.audit(
            module_name="指标维护",
            operation_type=operation_type,
            operation_object=indicator_id,
            operation_desc=f"{operation_type}指标",
        ) as audit:
            rows = self._fetch_rows(
                select(indicator_item.c.indicator_pk).where(
                    and_(indicator_item.c.indicator_id == indicator_id, indicator_item.c.is_deleted == "N")
                )
            )
            if not rows:
                raise IndicatorNotFoundError(indicator_id)
            indicator_pk = self._row_int(rows, "indicator_pk")
            item = {**current, "status": normalized}
            change_id = self._next_id(indicator_change_log, indicator_change_log.c.change_id)
            self._execute([
                update(indicator_item).where(indicator_item.c.indicator_pk == indicator_pk).values(
                    status_code=normalized,
                    updated_by=self._default_operator,
                    updated_at=func.current_timestamp(),
                ),
                self._insert_change_log(
                    change_id=change_id,
                    indicator_pk=indicator_pk,
                    indicator_id=indicator_id,
                    change_type="UPDATE_STATUS",
                    before=current,
                    after=item,
                ),
            ])
            audit.operation_object = item["id"]
            audit.before = current
            audit.after = item
            return item

    @actor_aware
    def delete_indicator(self, indicator_id):
        with operation_log_service.audit(
            module_name="指标维护",
            operation_type=OPERATION_TYPE_DELETE,
            operation_object=indicator_id,
            operation_desc="删除指标",
        ) as audit:
            audit.before = self._delete_indicator(indicator_id)

    def _delete_indicator(self, indicator_id):
        rows = self._fetch_rows(
            select(indicator_item.c.indicator_pk).where(
                and_(indicator_item.c.indicator_id == indicator_id, indicator_item.c.is_deleted == "N")
            )
        )
        if not rows:
            raise IndicatorNotFoundError(indicator_id)
        current = self.get_indicator_detail(indicator_id)
        indicator_pk = self._row_int(rows, "indicator_pk")
        change_id = self._next_id(indicator_change_log, indicator_change_log.c.change_id)
        self._execute([
            update(indicator_item).where(indicator_item.c.indicator_pk == indicator_pk).values(
                is_deleted="Y",
                updated_by=self._default_operator,
                updated_at=func.current_timestamp(),
            ),
            self._insert_change_log(
                change_id=change_id,
                indicator_pk=indicator_pk,
                indicator_id=indicator_id,
                change_type="DELETE_INDICATOR",
                before=current,
            ),
        ])
        return current


indicator_service = IndicatorService()
