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
from ..db.catalog_labels import IndicatorDimensionCode
from ..db.facade import database_read_snapshot, database_transaction
from ..security.public_field_policy import FIELD_CLASS_CONNECTION, FIELD_CLASS_PERSON, public_field_class_visible
from ..utils.indicator_dimension import DIMENSION_CODE_RE, normalize_dimension_code
from .catalog_page import catalog_page, visible_keyword, visible_value
from ..utils.catalog_id import stored_catalog_id, stored_source_ids
from ..utils.pagination import resolve_paging
from .catalog_keys import rows_by_key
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
from .write_conflicts import key_write, resolve_write_conflicts
from .semantic_validator import (
    DEFAULT_SEMANTIC_STATE,
    normalize_reference_id,
    validate_indicator_semantics,
)

# pyright: reportMissingImports=false

INDICATOR_ID_RE = re.compile(r"^[A-Za-z][A-Za-z0-9_]*$")
DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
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


def _source_values(payload, defaults):
    """Honor a legacy single-source replacement without mixing two owners."""
    asset_keys = ("sourceAssetId", "source_asset_id")
    field_keys = ("resultFieldId", "result_field_id")
    has_asset = any(key in payload for key in asset_keys)
    has_field = any(key in payload for key in field_keys)
    asset = _payload_value(payload, defaults, *asset_keys)
    field = _payload_value(payload, defaults, *field_keys)
    if not has_asset and not has_field:
        return _payload_value(payload, defaults, "sources"), asset, field
    if has_field and not has_asset and field is not None:
        asset = None  # Infer the submitted field's actual owner, even on PUT.
    elif has_asset and not has_field and asset is not None and defaults:
        # An unchanged ID preserves its field. A new table alone is a
        # table-level reference. Explicit pairs always undergo validation.
        if normalize_reference_id(asset, "sourceAssetId")[0] != defaults.get("sourceAssetId"):
            field = None
    return payload.get("sources"), asset, field


def _with_source(relation, owner, field_key):
    """Resolve a field-only reference without overriding an explicit owner."""
    a, f = asset_table.c, asset_field.c
    return relation.outerjoin(asset_field, and_(
        field_key == f.field_id, f.is_deleted == "N",
        or_(owner == f.asset_id, and_(owner.is_(None), field_key > 0, f.asset_id > 0)),
    )).outerjoin(asset_table, and_(
        a.asset_id == func.coalesce(owner, f.asset_id), a.is_deleted == "N",
    ))


def _source_ids(asset, field, resolved):
    asset_id, field_id = stored_source_ids(asset, field)
    if asset is None and field_id is not None and field_id > 0:
        asset_id = stored_catalog_id(resolved)
    return asset_id, field_id


def _source_available(asset_id, field_id, table_name, field_name):
    """Only the live, owner-checked join can resolve a reference, never a saved label."""
    return bool(asset_id and asset_id > 0 and table_name and (
        field_id is None or (field_id > 0 and field_name)
    ))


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
            code = normalize_dimension_code(row.get("dimension_code"))
            name = str(row.get("path_name") or "").strip()
            if code and name:
                labels[code] = name
        for item in self._dimension_code_items():
            code = normalize_dimension_code(item.get("code") or item.get("value"))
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
        codes = select(
            IndicatorDimensionCode(indicator_item.c.dimension_code).label("dimension_code")
        ).where(*self._build_indicator_filters()).subquery()
        statement = select(
            codes.c.dimension_code, func.count().label("indicator_count")
        ).group_by(codes.c.dimension_code)
        # Count first so a data-source failure keeps the standard error envelope
        # instead of being masked by best-effort label enrichment.
        rows = self._fetch_rows(statement)
        return self._dimension_entries(
            (normalize_dimension_code(row.get("dimension_code")), int(row.get("indicator_count") or 0))
            for row in rows
        )

    def _dimension_entries(self, counts):
        labels = self._dimension_labels()
        items = [
            {"code": code, "label": labels.get(code) or code.upper(), "count": count}
            for code, count in counts
        ]
        items.sort(key=lambda item: (-item["count"], item["code"]))
        return items

    def _derive_dimension_from_path(self, path):
        raw = str(path or "").strip()
        if not raw:
            return ""
        root = raw.split(" > ", 1)[0].strip()
        return normalize_dimension_code(root)

    def _normalize_payload(self, payload, *, defaults=None):
        if not isinstance(payload, dict):
            raise IndicatorValidationError([{"field": "body", "message": "Request body must be a JSON object"}])

        details = []
        submitted_id = str(payload.get("id") or "")
        indicator_id = submitted_id.strip()
        name = str(payload.get("name") or "").strip()
        meaning = str(payload.get("meaning") or "").strip()
        result_table_name = str(payload.get("resultTableName") or payload.get("result_table_name") or "").strip()
        result_field_name = str(payload.get("resultFieldName") or payload.get("result_field_name") or "").strip()
        path = str(payload.get("path") or "").strip()
        raw_dimension = str(payload.get("dimension") or "").strip()
        dimension = normalize_dimension_code(raw_dimension) or self._derive_dimension_from_path(path)
        caliber = str(payload.get("caliber") or "").strip()
        status = str(payload.get("status") or "").strip()
        registrar = str(payload.get("registrar") or "").strip()
        registered_at = str(payload.get("registeredAt") or "").strip()
        raw_sources, source_asset_id, result_field_id = _source_values(payload, defaults)
        aggregation = _payload_value(payload, defaults, "aggregation", "aggregationCode", "aggregation_code")
        semantic_state = _payload_value(payload, defaults, "semanticState", "semantic_state", "certificationStatus")
        allowed_status = self._allowed_status_values()

        if not indicator_id:
            details.append({"field": "id", "message": "id is required"})
        elif len(indicator_id) > 64 or not INDICATOR_ID_RE.fullmatch(indicator_id):
            details.append({"field": "id", "message": "id format is invalid"})
        if not name:
            details.append({"field": "name", "message": "name is required"})
        # Dimensions are user data: the write boundary only checks that the
        # value is a well-formed code (or derivable from the path root). No
        # built-in list of "valid" business dimensions is consulted.
        if raw_dimension and not normalize_dimension_code(raw_dimension):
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

        sources, first_asset, first_field = self._normalize_sources(
            raw_sources, source_asset_id=source_asset_id, result_field_id=result_field_id,
        )
        first = sources[0] if sources else {}
        source_asset_id = first.get("assetId")
        result_field_id = first.get("fieldId")

        caliber_formula = str(_payload_value(payload, defaults, "caliberFormula", "caliber_formula", default="") or "").strip()
        caliber_sql = str(_payload_value(payload, defaults, "caliberSql", "caliber_sql", default="") or "").strip()
        if len(caliber_formula) > 4000:
            details.append({"field": "caliberFormula", "message": "caliberFormula must not exceed 4000 characters"})
        if len(caliber_sql) > 20000:
            details.append({"field": "caliberSql", "message": "caliberSql must not exceed 20000 characters"})
        if details:
            raise IndicatorValidationError(details)

        item = {
            "id": submitted_id if defaults and submitted_id == defaults.get("id") else indicator_id.upper(),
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
        validation = validate_indicator_semantics(
            source_asset_id=source_asset_id,
            result_field_id=result_field_id,
            aggregation=aggregation,
            semantic_state=semantic_state,
            status=status,
            asset=first_asset,
            field=first_field,
            allowed_statuses=allowed_status,
        )
        if validation.errors:
            raise IndicatorValidationError(list(validation.errors))
        item["aggregation"] = validation.aggregation
        item["semanticState"] = validation.semantic_state
        item["sourceAssetName"] = first.get("tableName") or None
        item["sourceAssetQualifiedName"] = first.get("qualifiedName") or None
        if first:
            item["resultTableName"] = first["tableName"]
            item["resultFieldName"] = first["fieldName"] or ""
        return item

    def _normalize_sources(self, raw_sources, *, source_asset_id, result_field_id):
        legacy_single_source = raw_sources is None
        if raw_sources is None:
            raw_sources = []
            if source_asset_id is not None or result_field_id is not None:
                raw_sources.append({"assetId": source_asset_id, "fieldId": result_field_id})
        if not isinstance(raw_sources, list):
            raise IndicatorValidationError([{"field": "sources", "message": "sources must be an array"}])
        # Parse once. Resolve fields first so field-only references can share
        # the asset query. Replay in input order for errors and stable deduplication.
        parsed = []
        field_ids = set()
        for index, value in enumerate(raw_sources):
            raw = value if isinstance(value, dict) else {}
            asset_value = raw.get("assetId", raw.get("sourceAssetId"))
            field_value = raw.get("fieldId", raw.get("sourceFieldId", raw.get("resultFieldId")))
            asset_id, asset_error = normalize_reference_id(asset_value, f"sources[{index}].assetId")
            field_id, field_error = normalize_reference_id(field_value, f"sources[{index}].fieldId")
            invalid = [error for error in (asset_error, field_error) if error]
            parsed.append((asset_id, field_id, invalid))
            if not invalid and field_id is not None:
                field_ids.add(field_id)

        fields = self._semantic_fields(field_ids) if field_ids else {}
        owners = {key: stored_catalog_id(row.get("asset_id")) for key, row in fields.items()}
        asset_ids = set()
        for index, (asset_id, field_id, invalid) in enumerate(parsed):
            if invalid:
                continue
            if field_id in owners:
                owner = owners[field_id]
                if owner is None or owner <= 0:
                    invalid.append({
                        "field": "resultFieldId" if legacy_single_source else f"sources[{index}].assetId",
                        "message": "result field has no valid asset reference",
                    })
                    continue
                if asset_id is None:
                    asset_id = owner
                    parsed[index] = (asset_id, field_id, invalid)
            if asset_id is not None:
                asset_ids.add(asset_id)
        assets = self._semantic_assets(asset_ids) if asset_ids else {}

        normalized = []
        seen = set()
        errors = []
        for index, (asset_id, field_id, invalid) in enumerate(parsed):
            if invalid:
                errors.extend(invalid)
                continue
            key = (asset_id, field_id)
            if key in seen:
                continue
            seen.add(key)
            field_row = fields.get(field_id)
            asset_row = assets.get(asset_id)
            active_asset = asset_row and str(asset_row.get("is_deleted") or "N").upper() == "N"
            active_field = field_row and str(field_row.get("is_deleted") or "N").upper() == "N"
            valid_field_owner = field_row and owners[field_id] == asset_id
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
            })
        if errors:
            raise IndicatorValidationError(errors)
        first = normalized[0] if normalized else {}
        return normalized, assets.get(first.get("assetId")), fields.get(first.get("fieldId"))

    def _semantic_assets(self, asset_ids):
        t = asset_table.c
        statement = select(t.asset_id, t.table_name, t.qualified_name, t.schema_name, t.is_deleted)
        rows = rows_by_key(self._fetch_rows, statement, t.asset_id, asset_ids)
        return {int(row["asset_id"]): row for row in rows}

    def _semantic_fields(self, field_ids):
        f = asset_field.c
        statement = select(f.field_id, f.asset_id, f.field_name, f.field_cn_name, f.is_deleted)
        rows = rows_by_key(self._fetch_rows, statement, f.field_id, field_ids)
        return {int(row["field_id"]): row for row in rows}

    def _build_indicator_filters(
        self, keyword=None, dimension=None, status=None, *, dimension_unassigned=False,
        paged=False, profile="internal",
        readiness=None,
    ):
        clauses = [indicator_item.c.is_deleted == "N"]
        if readiness == "incomplete":
            clauses.append(incomplete("indicator"))
        normalized = IndicatorDimensionCode(indicator_item.c.dimension_code)
        if dimension_unassigned:
            # Treat NULL and empty results alike when selecting the unassigned bucket.
            clauses.append(func.coalesce(func.length(normalized), 0) == 0)
        elif dimension:
            code = normalize_dimension_code(dimension)
            clauses.append(normalized == code if code else false())
        if status:
            clauses.append(visible_value(indicator_item.c.status_code, status, profile))
        if keyword:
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
            if public_field_class_visible(FIELD_CLASS_PERSON, profile):
                searchable.append(indicator_item.c.registrar_name)
            s, a, f = indicator_source.c, asset_table.c, asset_field.c
            active = (s.indicator_pk == indicator_item.c.indicator_pk, s.is_deleted == "N")
            # Only the current relation set is authoritative. Legacy rows
            # without any active relation display the header's resolved names.
            linked = _with_source(indicator_source, s.source_asset_id, s.source_field_id)
            labels = [a.table_name, f.field_name]
            if public_field_class_visible(FIELD_CLASS_CONNECTION, profile):
                labels.append(a.qualified_name)
            current = exists(
                select(1).select_from(linked).where(
                    *active, a.asset_id.is_not(None),
                    visible_keyword((*labels, f.field_cn_name), keyword, profile),
                ).correlate(indicator_item)
            )
            has_relation = exists(
                select(1).select_from(indicator_source).where(*active).correlate(indicator_item)
            )
            # Check for a superseding relation only when the header itself
            # would match. The first two branches need no header lookup.
            clauses.append(case(
                (visible_keyword(searchable, keyword, profile), True),
                (current, True),
                (and_(a.asset_id.is_not(None), visible_keyword(labels, keyword, profile)), ~has_relation),
                else_=False,
            ))
        return clauses

    @staticmethod
    def _page_fields(row):
        return {
            "id": row["indicator_id"],
            "name": row["indicator_name"],
            "meaning": row.get("meaning_desc") or "",
            "aggregation": row.get("aggregation_code") or None,
            "dimension": normalize_dimension_code(row["dimension_code"]),
            "caliber": row.get("caliber_desc") or "",
            "caliberFormula": row.get("caliber_formula") or "",
            "path": row.get("path_desc") or "",
            "status": row["status_code"],
            "registrar": row["registrar_name"],
            "registeredAt": row["registered_date"],
        }

    def _row_to_item(self, row):
        source_asset_id, result_field_id = _source_ids(
            row.get("source_asset_id"), row.get("result_field_id"), row.get("resolved_source_asset_id"),
        )
        result_table_name = row.get("result_table_name") or ""
        result_field_name = row.get("result_field_name") or ""
        source_asset_name = row.get("source_asset_name") or None
        source_asset_qualified_name = row.get("source_asset_qualified_name") or None
        resolved_field_name = row.get("resolved_result_field_name") or None
        resolved_field_asset_id = stored_catalog_id(row.get("resolved_result_field_asset_id"))
        has_source = row.get("source_asset_id") is not None or row.get("result_field_id") is not None
        available = _source_available(
            source_asset_id, result_field_id, source_asset_name,
            resolved_field_name if resolved_field_asset_id == source_asset_id else None,
        )
        # A corrupt field ID invalidates the pair, but the owner-checked
        # join may still have a live table label used by keyword search.
        if source_asset_name and (source_asset_id is not None or row.get("resolved_source_asset_id") is not None):
            result_table_name = source_asset_name
        if result_field_id is not None and resolved_field_name and (
            resolved_field_asset_id is None or resolved_field_asset_id == source_asset_id
        ):
            result_field_name = resolved_field_name
        return {
            **self._page_fields(row),
            "_indicatorPk": stored_catalog_id(row.get("indicator_pk")),
            "_legacySource": (row.get("source_asset_id"), row.get("result_field_id")),
            "resultTableName": result_table_name,
            "resultFieldName": result_field_name,
            "sourceAssetId": source_asset_id,
            "sourceAssetName": source_asset_name,
            "sourceAssetQualifiedName": source_asset_qualified_name,
            "resultFieldId": result_field_id,
            "semanticState": row.get("semantic_state") or DEFAULT_SEMANTIC_STATE,
            "caliberSql": row.get("caliber_sql") or "",
            "sources": [],
            "sourceRelationsStatus": "configured" if available else "unknown" if has_source else "unconfigured",
            "sourceCount": int(available),
            "sourceUnknownCount": int(has_source and not available),
        }

    @staticmethod
    def _summary_statement(base, keyword):
        i = indicator_item.c
        # Only the filtered keys need header source labels for search.
        if keyword and base is indicator_item:
            base = _with_source(base, i.source_asset_id, i.result_field_id)
        return select(
            i.indicator_id, i.indicator_name, i.meaning_desc, i.aggregation_code, i.dimension_code,
            i.caliber_desc, i.caliber_formula, i.path_desc, i.status_code, i.registrar_name, i.registered_date,
        ).select_from(base)

    def _item_statement(self, base=indicator_item):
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
            case((asset_table.c.asset_id.is_not(None), asset_field.c.field_name))
            .label("resolved_result_field_name"),
            asset_field.c.asset_id.label("resolved_result_field_asset_id"),
        ).select_from(
            _with_source(base, indicator_item.c.source_asset_id, indicator_item.c.result_field_id)
        )

    def _resolve_item_sources(self, items):
        if not items:
            return items
        by_pk = {item["_indicatorPk"]: item for item in items if item.get("_indicatorPk") is not None}
        if by_pk:
            statement = (
                select(
                    indicator_source.c.indicator_pk,
                    indicator_source.c.source_pk,
                    indicator_source.c.source_asset_id,
                    indicator_source.c.source_field_id,
                    indicator_source.c.source_order,
                    asset_table.c.asset_id.label("resolved_source_asset_id"),
                    asset_table.c.table_name.label("source_table_name"),
                    asset_table.c.qualified_name.label("source_qualified_name"),
                    asset_table.c.schema_name.label("source_schema_name"),
                    case((asset_table.c.asset_id.is_not(None), asset_field.c.field_name)).label("source_field_name"),
                    case((asset_table.c.asset_id.is_not(None), asset_field.c.field_cn_name)).label("source_field_cn"),
                )
                .select_from(_with_source(
                    indicator_source, indicator_source.c.source_asset_id, indicator_source.c.source_field_id,
                ))
                .where(indicator_source.c.is_deleted == "N")
                .order_by(
                    indicator_source.c.indicator_pk,
                    indicator_source.c.source_order,
                    indicator_source.c.source_pk,
                )
            )
            source_rows = rows_by_key(self._fetch_rows, statement, indicator_source.c.indicator_pk, by_pk)
        else:
            source_rows = []
        grouped = {}
        for row in source_rows:
            key = stored_catalog_id(row.get("indicator_pk"))
            if key is not None:
                grouped.setdefault(key, []).append(row)
        for item in items:
            indicator_pk = item.pop("_indicatorPk", None)
            legacy = item.pop("_legacySource", (item.get("sourceAssetId"), item.get("resultFieldId")))
            sources = []
            unknown_count = 0
            for row in grouped.get(indicator_pk, []):
                raw = (row.get("source_asset_id"), row.get("source_field_id"))
                asset_id, field_id = _source_ids(*raw, row.get("resolved_source_asset_id"))
                table_name = row.get("source_table_name") or ""
                field_name = row.get("source_field_name") or ""
                available = _source_available(asset_id, field_id, table_name, field_name)
                if not available:
                    unknown_count += 1
                    # Only the first matching pair owns the old single-source
                    # snapshot. Different damaged IDs can both parse as None.
                    if not sources and raw == legacy:
                        table_name = table_name or item.get("resultTableName") or ""
                        field_name = field_name or item.get("resultFieldName") or ""
                sources.append({
                    "relationId": stored_catalog_id(row.get("source_pk")),
                    "assetId": asset_id,
                    "fieldId": field_id,
                    "tableName": table_name,
                    "qualifiedName": row.get("source_qualified_name") or "",
                    "schemaName": row.get("source_schema_name") or "",
                    "fieldName": field_name,
                    "fieldCn": row.get("source_field_cn") or "",
                    "availability": "available" if available else "unknown",
                })
            if not sources and (item.get("sourceAssetId") is not None or item.get("resultFieldId") is not None
                                or item.get("sourceRelationsStatus") == "unknown"):
                active = item.get("sourceRelationsStatus") == "configured"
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
        return items

    def _db_items(self, keyword=None, dimension=None, status=None, dimension_unassigned=False, readiness=None, *, profile="internal"):
        statement = self._item_statement().where(
            *self._build_indicator_filters(
                keyword, dimension, status, dimension_unassigned=dimension_unassigned,
                readiness=readiness, profile=profile,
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
        return indicator_options(self._fetch_rows, **query)

    @database_read_snapshot()
    def get_indicator_page(self, keyword=None, dimension=None, status=None, page=None, page_size=None,
                           sort_key=None, sort_direction=None, profile=None,
                           dimension_unassigned=False, *, exact_first=False, readiness=None, summary=False,
                           include_dimensions=False):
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
        if exact_first and keyword and "\x00" not in str(keyword):
            term = str(keyword).strip().lower()
            ordering.insert(0, case(
                (func.lower(indicator_item.c.indicator_id) == term, 0),
                (func.lower(indicator_item.c.indicator_name) == term, 1),
                else_=2,
            ))
        i = indicator_item.c
        rows, matched, total, facets = catalog_page(
            self._fetch_rows, (lambda base: self._summary_statement(base, keyword)) if summary else self._item_statement,
            i.indicator_pk,
            {"dimension": i.dimension_code, "status": i.status_code}, filters, ordering,
            page, page_size, keyword=keyword, profile=profile,
        )
        if summary:
            items = [self._page_fields(row) for row in rows]
        else:
            items = self._resolve_item_sources([self._row_to_item(row) for row in rows])
        result = {"items": items, "total": matched, "page": page, "pageSize": page_size,
                  "facets": facets, "stats": {"indicatorCount": total}}
        if include_dimensions:
            # Labels follow the same global facets without another scan of indicators.
            result["dimensions"] = self._dimension_entries(facets["dimension"].items())
        return result

    @database_read_snapshot()
    def get_indicators(self, keyword=None, dimension=None, status=None, dimension_unassigned=False,
                       readiness=None, *, profile="internal"):
        return self._db_items(
            keyword=keyword, dimension=dimension, status=status,
            dimension_unassigned=dimension_unassigned, readiness=readiness, profile=profile,
        )

    @database_read_snapshot()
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

    def _ensure_available(self, indicator_id, *, exclude=None):
        # The unique key is not conditional on is_deleted. Let the database
        # apply the same collation as the constraint, including on a rename.
        c = indicator_item.c
        statement = select(c.indicator_pk).where(c.indicator_id == indicator_id)
        if exclude is not None:
            statement = statement.where(c.indicator_pk != exclude)
        if self._fetch_rows(statement):
            raise IndicatorAlreadyExistsError(indicator_id)

    def _lock_indicator(self, indicator_id):
        # Keep this the first read in the transaction. Lock the owning row
        # before reading either the outer joins or the ordered source list.
        c = indicator_item.c
        statement = select(c.indicator_pk).where(c.indicator_id == indicator_id, c.is_deleted == "N")
        rows = self._fetch_rows(self._db.for_update(statement))
        if not rows:
            raise IndicatorNotFoundError(indicator_id)
        return self._row_int(rows, "indicator_pk"), self.get_indicator_detail(indicator_id)

    def _write_indicator(self, statements, item, indicator_pk, *, recheck):
        sources = item["sources"]
        first_pk = self._next_id(indicator_source, indicator_source.c.source_pk) if sources else None
        with key_write(recheck):
            self._execute(statements)
            if first_pk is None:
                return
            for start in range(0, len(sources), 400):
                self._db.insert_rows(indicator_source, [
                    dict(
                        source_pk=first_pk + index,
                        indicator_pk=indicator_pk,
                        source_asset_id=source["assetId"],
                        source_field_id=source["fieldId"],
                        source_order=index,
                        is_deleted="N",
                        created_by=self._default_operator,
                        updated_by=self._default_operator,
                    )
                    for index, source in enumerate(sources[start:start + 400], start=start)
                ])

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
        with resolve_write_conflicts(), operation_log_service.audit(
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
        self._ensure_available(item["id"])
        indicator_pk = self._next_id(indicator_item, indicator_item.c.indicator_pk)
        change = self._insert_change_log(
            change_id=self._next_id(indicator_change_log, indicator_change_log.c.change_id),
            indicator_pk=indicator_pk,
            indicator_id=item["id"],
            change_type="CREATE_INDICATOR",
            after=item,
        )
        self._write_indicator(
            [self._insert_item(item, indicator_pk), change], item, indicator_pk,
            recheck=lambda: self._ensure_available(item["id"]),
        )
        return item

    @actor_aware
    def update_indicator(self, indicator_id, payload):
        with resolve_write_conflicts(), operation_log_service.audit(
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
        indicator_pk, current = self._lock_indicator(indicator_id)
        item = self._normalize_payload(payload, defaults=current)

        def check_code():
            if item["id"] != current["id"]:
                self._ensure_available(item["id"], exclude=indicator_pk)

        check_code()
        change = self._insert_change_log(
            change_id=self._next_id(indicator_change_log, indicator_change_log.c.change_id),
            indicator_pk=indicator_pk,
            indicator_id=item["id"],
            change_type="UPDATE_INDICATOR",
            before=current,
            after=item,
        )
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
            # Claim the change key before locking any source ranges. Two
            # writers can otherwise deadlock on a source gap and the same
            # MAX+1 primary key in InnoDB, even for different indicators.
            change,
        ]
        # The owner is locked. A legacy snapshot without a persisted relation
        # needs no UPDATE (and no gap lock) when its first source is added.
        if any(source.get("relationId") is not None for source in current.get("sources") or ()):
            statements.append(update(indicator_source).where(
                and_(indicator_source.c.indicator_pk == indicator_pk, indicator_source.c.is_deleted == "N")
            ).values(
                is_deleted="Y",
                updated_by=self._default_operator,
                updated_at=func.current_timestamp(),
            ))
        self._write_indicator(statements, item, indicator_pk, recheck=check_code)
        return current, item

    @actor_aware
    def patch_status(self, indicator_id, status):
        normalized = str(status or "").strip()
        if normalized not in self._allowed_status_values():
            raise IndicatorValidationError([{"field": "status", "message": f"status is not allowed: {normalized}"}])
        operation_type = OPERATION_TYPE_DISABLE if normalized == "disabled" else OPERATION_TYPE_ENABLE
        with resolve_write_conflicts(), operation_log_service.audit(
            module_name="指标维护",
            operation_type=operation_type,
            operation_object=indicator_id,
            operation_desc=f"{operation_type}指标",
        ) as audit:
            indicator_pk, current = self._lock_indicator(indicator_id)
            item = {**current, "status": normalized}
            change_id = self._next_id(indicator_change_log, indicator_change_log.c.change_id)
            with key_write():
                self._execute([
                    update(indicator_item).where(indicator_item.c.indicator_pk == indicator_pk).values(
                        status_code=normalized,
                        updated_by=self._default_operator,
                        updated_at=func.current_timestamp(),
                    ),
                    self._insert_change_log(
                        change_id=change_id,
                        indicator_pk=indicator_pk,
                        indicator_id=current["id"],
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
        with resolve_write_conflicts(), operation_log_service.audit(
            module_name="指标维护",
            operation_type=OPERATION_TYPE_DELETE,
            operation_object=indicator_id,
            operation_desc="删除指标",
        ) as audit:
            audit.before = self._delete_indicator(indicator_id)

    def _delete_indicator(self, indicator_id):
        indicator_pk, current = self._lock_indicator(indicator_id)
        change_id = self._next_id(indicator_change_log, indicator_change_log.c.change_id)
        with key_write():
            self._execute([
                update(indicator_item).where(indicator_item.c.indicator_pk == indicator_pk).values(
                    is_deleted="Y",
                    updated_by=self._default_operator,
                    updated_at=func.current_timestamp(),
                ),
                self._insert_change_log(
                    change_id=change_id,
                    indicator_pk=indicator_pk,
                    indicator_id=current["id"],
                    change_type="DELETE_INDICATOR",
                    before=current,
                ),
            ])
        return current


indicator_service = IndicatorService()
