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

from sqlalchemy import exists, func, insert, or_, select, update  # pyright: ignore[reportMissingImports]

from ..application import AuditActorMixin, actor_aware
from ..db.catalog_labels import catalog_label_probe, fold_catalog_label, projected_catalog_label
from ..db.facade import database_transaction, get_db_profile, resolve_db_profile_name
from ..db.service import CoreAccess
from ..db.tables import asset_change_log, asset_domain, asset_field, asset_layer, asset_table
from ..settings import get_page_size_limits
from ..utils.data_types import DEFAULT_DATA_TYPE, normalize_data_type
from ..utils.ddl_generator import generate_table_ddl, get_ddl_dialect_label, normalize_db_dialect
from ..utils.service_perf import log_slow_service_call
from .asset_health import asset_risks
from .asset_field_catalog import field_count, field_page
from .reference_options import field_options, table_options
from .readiness import incomplete
from .asset_field_match import (
    ASSET_FIELD_ACTIVE_VALUE,
    ASSET_FIELD_MATCH_COLUMNS,
)
from .field_merge import (
    ActiveField,
    FieldIdentityConflict,
    IncomingField,
    plan_field_collection,
)
from .operation_log_service import (
    OPERATION_TYPE_CREATE,
    OPERATION_TYPE_DELETE,
    OPERATION_TYPE_UPDATE,
    operation_log_service,
)


NAME_PATTERN = re.compile(r"^[A-Za-z][A-Za-z0-9_]*$")

DEFAULT_LAYER_OPTIONS = [
    {"code": "ODS", "cn": "贴源层", "active": False},
    {"code": "DWD", "cn": "明细层", "active": False},
    {"code": "DWA", "cn": "应用明细层", "active": True},
    {"code": "DWM", "cn": "中间层", "active": True},
    {"code": "DWS", "cn": "汇总层", "active": False},
    {"code": "DM", "cn": "数据集市层", "active": True},
    {"code": "ADS", "cn": "应用层", "active": False},
]
LOGGER = logging.getLogger(__name__)

ASSET_SORT_COLUMNS = {
    "name": asset_table.c.table_name,
    "table_name": asset_table.c.table_name,
    "cn": asset_table.c.table_cn_name,
    "table_cn_name": asset_table.c.table_cn_name,
    "schema": asset_table.c.schema_name,
    "schema_name": asset_table.c.schema_name,
    "layer": asset_table.c.layer_code,
    "layer_code": asset_table.c.layer_code,
    "domain": asset_domain.c.domain_name,
    "domain_code": asset_table.c.domain_code,
    "owner": asset_table.c.owner_name,
    "owner_name": asset_table.c.owner_name,
    "updated_at": asset_table.c.updated_at,
    "created_at": asset_table.c.created_at,
}


class AssetNotFoundError(Exception):
    def __init__(self, table_name):
        self.table_name = table_name
        super().__init__(f"未找到数据表: {table_name}")

    def to_dict(self):
        return {
            "code": "ASSET_NOT_FOUND",
            "message": f"未找到数据表: {self.table_name}",
        }


class AssetAlreadyExistsError(Exception):
    def __init__(self, table_name):
        self.table_name = table_name
        super().__init__(f"数据表已存在: {table_name}")

    def to_dict(self):
        return {
            "code": "ASSET_ALREADY_EXISTS",
            "message": f"数据表已存在: {self.table_name}",
        }


class AssetAmbiguousError(Exception):
    """Raised when a legacy table_name lookup matches more than one asset.

    Table name is a compatibility lookup, not a canonical identity: different
    sources may legitimately own the same table name. Callers must resolve the
    ambiguity with ``asset_id`` instead of silently picking the first row.
    """

    def __init__(self, table_name, matches):
        self.table_name = table_name
        self.matches = list(matches or [])
        super().__init__(f"数据表名存在多个资产: {table_name}")

    def to_dict(self):
        return {
            "code": "ASSET_AMBIGUOUS",
            "message": (
                f"数据表名 {self.table_name} 匹配到 {len(self.matches)} 个资产，"
                "请使用 asset_id 精确访问"
            ),
            "details": self.matches,
        }


class AssetValidationError(Exception):
    def __init__(self, details):
        self.details = details
        super().__init__("请求参数校验失败")

    def to_dict(self):
        return {
            "code": "ASSET_VALIDATION_FAILED",
            "message": "请求参数校验失败",
            "details": self.details,
        }


class AssetSourceOwnedError(AssetValidationError):
    """Deterministic 422 when a manual edit touches source-owned values.

    ``source_key IS NOT NULL`` assets have a source system of record. Manual
    editing may only touch portal-owned columns; field add / remove / rename /
    technical mutation and asset-level ``name`` / ``schema`` / ``desc`` changes
    are rejected instead of silently ignored.
    """

    def __init__(self, details):
        super().__init__(details)
        self.message = "source-bound 资产不允许人工修改 source-owned 属性"

    def to_dict(self):
        return {
            "code": "SOURCE_OWNED_ATTRIBUTE",
            "message": self.message,
            "details": self.details,
        }


class AssetDataSourceError(Exception):
    def __init__(self, message):
        self.message = message
        super().__init__(message)

    def to_dict(self):
        return {
            "code": "ASSET_DATA_SOURCE_ERROR",
            "message": self.message,
        }


class AssetFilterCatalogChangedError(ValueError):
    """A resolved catalog filter no longer matches the live facet catalog."""


class AssetsService(AuditActorMixin):
    def search_granted_tables(self, read, tables, keyword, domain, limit):
        from .open_catalog_queries import search
        return search(read, tables, keyword, domain, limit)

    def get_granted_schema_page(self, read, tables, asset_id, after, limit):
        from .open_catalog_queries import schema_page
        return schema_page(read, tables, asset_id, after, limit)

    def __init__(self):
        self._db_profile = os.getenv("ASSET_DB_PROFILE", "").strip()
        self._default_schema_prefix = os.getenv("ASSET_SCHEMA_PREFIX", "").strip()
        self._db = CoreAccess(
            profile_getter=lambda: self._db_profile,
            error_factory=AssetDataSourceError,
        )

    def _fetch_rows(self, statement):
        return self._db.fetch_rows(statement)

    def _fetch_rows_logged(self, statement, *, purpose, method, page=None, page_size=None, keyword=None):
        started_at = perf_counter()
        try:
            return self._fetch_rows(statement)
        finally:
            log_slow_service_call(
                LOGGER,
                service="AssetsService",
                method=method,
                purpose=purpose,
                started_at=started_at,
                page=page,
                page_size=page_size,
                keyword=keyword,
            )

    def _execute_statements(self, statements):
        return self._db.execute_statements(statements)

    def _flag(self, value):
        return "Y" if value else "N"

    def _normalize_layer_schema(self, layer):
        layer_code = str(layer or "").strip().upper()
        if not self._default_schema_prefix or not layer_code:
            return ""
        return f"{self._default_schema_prefix}{layer_code}"

    @staticmethod
    def _active_field_count_expression():
        """Count active field rows, the source used by asset details."""
        return (
            select(func.count()).select_from(asset_field)
            .where(
                asset_field.c.asset_id == asset_table.c.asset_id,
                asset_field.c.is_deleted == ASSET_FIELD_ACTIVE_VALUE,
            )
            .correlate(asset_table)
            .scalar_subquery()
            .label("active_field_count")
        )

    def _normalize_field_type(self, raw_type):
        return normalize_data_type(raw_type)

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

    def _normalize_asset_order(self, order_by=None):
        text = str(order_by or "").strip()
        if not text:
            return (
                asset_table.c.layer_code.asc(),
                asset_table.c.table_name.asc(),
                asset_table.c.asset_id.asc(),
            )
        parts = text.split()
        column = ASSET_SORT_COLUMNS.get(parts[0].lower())
        if column is None:
            return (
                asset_table.c.layer_code.asc(),
                asset_table.c.table_name.asc(),
                asset_table.c.asset_id.asc(),
            )
        direction = column.desc() if len(parts) > 1 and parts[1].lower() == "desc" else column.asc()
        # asset_id tiebreaker keeps same-name assets in a deterministic order.
        return (direction, asset_table.c.table_name.asc(), asset_table.c.asset_id.asc())

    def _resolve_active_profile_name(self):
        return self._db_profile or resolve_db_profile_name()

    def _resolve_ddl_dialect(self):
        try:
            profile_name = self._resolve_active_profile_name()
            config = get_db_profile(profile_name)
            return normalize_db_dialect(config, profile_name=profile_name)
        except FileNotFoundError as error:
            raise AssetDataSourceError("数据库配置文件不存在") from error
        except KeyError as error:
            raise AssetDataSourceError("数据库服务暂不可用，请稍后重试") from error
        except RuntimeError as error:
            raise AssetDataSourceError("数据库服务暂不可用，请稍后重试") from error
        except ValueError as error:
            raise AssetDataSourceError("数据库服务暂不可用，请稍后重试") from error

    def _ensure_safe_name(self, value, field_name="name"):
        if not isinstance(value, str) or not NAME_PATTERN.fullmatch(value):
            raise AssetValidationError(
                [{"field": field_name, "message": "只允许字母、数字和下划线，且必须以字母开头"}]
            )
        return value

    def _get_next_id(self, table, column):
        return self._db.next_pk(table, column)

    def _like(self, column, value):
        return func.lower(func.coalesce(column, "")).like(f"%{str(value or '').strip().lower()}%")

    def _load_domain_rows(self, layer=None):
        counted = select(asset_table.c.domain_code, func.count().label("table_count"))
        if str(layer or "").strip():
            counted = counted.where(func.upper(asset_table.c.layer_code) == str(layer).strip().upper())
        counted = counted.where(asset_table.c.is_deleted == "N")
        counted = counted.group_by(asset_table.c.domain_code).subquery()
        return self._fetch_rows(
            select(
                asset_domain.c.domain_code,
                asset_domain.c.domain_name,
                asset_domain.c.display_order,
                asset_domain.c.is_active,
                func.coalesce(counted.c.table_count, 0).label("table_count"),
            )
            .select_from(asset_domain.outerjoin(counted, asset_domain.c.domain_code == counted.c.domain_code))
            .order_by(asset_domain.c.display_order, asset_domain.c.domain_code)
        )

    def _load_layer_rows(self, domain=None):
        counted = select(asset_table.c.layer_code, func.count().label("table_count")).select_from(asset_table)
        if str(domain or "").strip():
            counted = counted.join(asset_domain, asset_domain.c.domain_code == asset_table.c.domain_code).where(
                func.lower(asset_domain.c.domain_name) == str(domain).strip().lower()
            )
        counted = counted.where(asset_table.c.is_deleted == "N")
        counted = counted.group_by(asset_table.c.layer_code).subquery()
        return self._fetch_rows(
            select(
                asset_layer.c.layer_code,
                asset_layer.c.layer_name,
                asset_layer.c.display_order,
                asset_layer.c.is_active,
                func.coalesce(counted.c.table_count, 0).label("table_count"),
            )
            .select_from(asset_layer.outerjoin(counted, asset_layer.c.layer_code == counted.c.layer_code))
            .order_by(asset_layer.c.display_order, asset_layer.c.layer_code)
        )

    def _load_domain_mappings(self):
        code_to_name = {}
        name_to_code = {}
        # Name resolution needs the small dictionary, not a second catalog
        # aggregation of the number of tables in every domain.
        for row in self._fetch_rows(
            select(asset_domain.c.domain_code, asset_domain.c.domain_name)
            .order_by(asset_domain.c.display_order, asset_domain.c.domain_code)
        ):
            code = (row.get("domain_code") or "").strip()
            name = (row.get("domain_name") or "").strip()
            if not code or not name:
                continue
            code_to_name[code] = name
            name_to_code[name] = code
        return code_to_name, name_to_code

    def _asset_count_filter_catalog(self):
        """Return the same live domain/layer facets consumed by the asset page."""
        domains = self._load_domain_rows()
        layers = self._load_layer_rows()
        return {
            "domains": [
                {"code": str(row.get("domain_code") or "").strip(),
                 "name": str(row.get("domain_name") or "").strip()}
                for row in domains
                if str(row.get("domain_code") or "").strip()
                and str(row.get("domain_name") or "").strip()
            ],
            "layers": [
                {"code": str(row.get("layer_code") or "").strip(),
                 "name": str(row.get("layer_name") or row.get("layer_code") or "").strip()}
                for row in layers
                if str(row.get("layer_code") or "").strip()
            ],
        }

    def get_asset_count_filter_catalog(self):
        """Read the current asset-page filter values for natural-language parsing."""
        with database_transaction():
            return self._asset_count_filter_catalog()

    def _asset_field_keyword_condition(self, keyword):
        """Shared asset-field keyword predicate (see ``services.asset_field_match``)."""
        like = f"%{str(keyword or '').strip().lower()}%"
        return or_(
            *(
                func.lower(func.coalesce(asset_field.c[column], "")).like(like)
                for column, _label in ASSET_FIELD_MATCH_COLUMNS
            )
        )

    def _build_asset_filters(self, *, keyword=None, schema_name=None, layer=None, domain=None, owner=None, readiness=None):
        code_to_name, name_to_code = self._load_domain_mappings()
        clauses = [asset_table.c.is_deleted == "N"]
        if readiness == "incomplete":
            clauses.append(incomplete("data-warehouse"))
        normalized_keyword = str(keyword or "").strip().lower()
        if normalized_keyword:
            field_match = exists(
                select(1).where(
                    asset_field.c.asset_id == asset_table.c.asset_id,
                    asset_field.c.is_deleted == ASSET_FIELD_ACTIVE_VALUE,
                    self._asset_field_keyword_condition(normalized_keyword),
                )
            )
            clauses.append(
                or_(
                    self._like(asset_table.c.table_name, keyword),
                    self._like(asset_table.c.table_cn_name, keyword),
                    self._like(asset_table.c.owner_name, keyword),
                    self._like(asset_table.c.schema_name, keyword),
                    self._like(asset_table.c.layer_code, keyword),
                    self._like(asset_table.c.domain_code, keyword),
                    self._like(asset_table.c.grain_desc, keyword),
                    self._like(asset_table.c.cycle_desc, keyword),
                    self._like(asset_table.c.table_desc, keyword),
                    self._like(asset_domain.c.domain_name, keyword),
                    field_match,
                )
            )
        if schema_name:
            clauses.append(asset_table.c.schema_name == schema_name)
        if layer:
            clauses.append(asset_table.c.layer_code == layer)
        if domain:
            clauses.append(asset_table.c.domain_code == name_to_code.get(domain, domain))
        if owner:
            clauses.append(asset_table.c.owner_name == owner)
        return clauses, code_to_name

    def _select_asset_rows(
        self,
        *,
        keyword=None,
        schema_name=None,
        layer=None,
        domain=None,
        owner=None,
        page=None,
        page_size=None,
        order_by=None,
        readiness=None,
        summary=False,
    ):
        paginate = page is not None or page_size is not None
        page, page_size = self._resolve_paging(page=page, page_size=page_size)
        offset = (page - 1) * page_size
        clauses, code_to_name = self._build_asset_filters(
            keyword=keyword,
            schema_name=schema_name,
            layer=layer,
            domain=domain,
            owner=owner,
            readiness=readiness,
        )
        normalized_keyword = str(keyword or "").strip().lower()
        field_match_sql = None
        if normalized_keyword:
            field_match_sql = (
                select(
                    asset_field.c.field_name.concat(" ").concat(
                        func.coalesce(asset_field.c.field_cn_name, asset_field.c.field_desc, "")
                    )
                )
                .where(
                    asset_field.c.asset_id == asset_table.c.asset_id,
                    asset_field.c.is_deleted == ASSET_FIELD_ACTIVE_VALUE,
                    self._asset_field_keyword_condition(normalized_keyword),
                )
                .order_by(asset_field.c.field_order, asset_field.c.field_name)
                .limit(1)
                .scalar_subquery()
                .label("field_match")
            )
        columns = [
            asset_table.c.asset_id,
            asset_table.c.table_name,
            asset_table.c.table_cn_name,
            asset_table.c.schema_name,
            asset_table.c.layer_code,
            asset_table.c.domain_code,
            asset_table.c.owner_name,
            asset_table.c.grain_desc,
            asset_table.c.cycle_desc,
            asset_table.c.table_desc,
        ]
        if field_match_sql is not None:
            columns.append(field_match_sql)
        order = self._normalize_asset_order(order_by)
        ordered_by_domain = order[0].element is asset_domain.c.domain_name
        with_domain = asset_table.outerjoin(
            asset_domain, asset_domain.c.domain_code == asset_table.c.domain_code
        )
        source = with_domain if normalized_keyword or ordered_by_domain else asset_table
        if paginate:
            # Count the entire filtered set, but sort and skip narrow keys.
            # Project field counts and match previews only for the final page.
            keys = [asset_table.c.asset_id]
            if summary:
                keys.append(func.count().over().label("total_count"))
            page_keys = (
                select(*keys).select_from(source).where(*clauses)
                .order_by(*order).limit(page_size).offset(offset).subquery("asset_page")
            )
            if summary:
                columns.extend((page_keys.c.total_count, self._active_field_count_expression()))
            parents = with_domain if ordered_by_domain else asset_table
            statement = select(*columns).select_from(
                parents.join(page_keys, page_keys.c.asset_id == asset_table.c.asset_id)
            )
        else:
            statement = select(*columns).select_from(source).where(*clauses)
        statement = statement.order_by(*order)
        rows = self._fetch_rows_logged(
            statement,
            purpose="asset table list",
            method="_select_asset_rows",
            page=page,
            page_size=page_size,
            keyword=keyword,
        )
        for row in rows:
            row["domain_name"] = code_to_name.get(row.get("domain_code"), row.get("domain_code") or "")
        total = int(rows[0]["total_count"]) if rows and summary else 0
        if summary and not rows and page > 1:
            # A window has no row on which to return the total for an overflow
            # page. Reuse the predicates and avoid resolving the domain again.
            counts = self._fetch_rows_logged(
                select(func.count().label("total_count")).select_from(source).where(*clauses),
                purpose="asset table count",
                method="_select_asset_rows",
                keyword=keyword,
            )
            total = int(counts[0]["total_count"])
        return rows, page, page_size, total

    def _count_asset_rows(self, *, keyword=None, schema_name=None, layer=None, domain=None, owner=None, readiness=None):
        clauses, _ = self._build_asset_filters(
            keyword=keyword,
            schema_name=schema_name,
            layer=layer,
            domain=domain,
            owner=owner,
            readiness=readiness,
        )
        statement = select(func.count().label("total_count")).select_from(
            asset_table.outerjoin(asset_domain, asset_domain.c.domain_code == asset_table.c.domain_code)
        )
        for clause in clauses:
            statement = statement.where(clause)
        rows = self._fetch_rows_logged(
            statement,
            purpose="asset table count",
            method="_count_asset_rows",
            keyword=keyword,
        )
        return int(rows[0].get("total_count") or 0)

    def count_asset_tables(
        self,
        *,
        domain_code=None,
        domain_name=None,
        layer_code=None,
        layer_name=None,
    ):
        """Count full asset-list rows using its existing filter and identity rules.

        The catalog-value recheck and COUNT share one transaction. COUNT(*) is
        correct here because ``p_asset_table.asset_id`` is its stable primary
        key and the joined domain code is a primary key (one-to-zero/one join);
        repeated table names from different sources remain distinct rows.
        """
        started_at = perf_counter()
        database_call_count = 0
        outcome = "failed"
        try:
            with database_transaction():
                catalog = self._asset_count_filter_catalog()
                database_call_count = 2  # current domain and layer filter catalogs
                domains = catalog["domains"]
                layers = catalog["layers"]

                resolved_domain = None
                if domain_code is not None or domain_name is not None:
                    matches = [
                        item for item in domains
                        if (domain_code is None or item["code"] == str(domain_code).strip())
                        and (domain_name is None or item["name"] == str(domain_name).strip())
                    ]
                    if len(matches) != 1:
                        raise AssetFilterCatalogChangedError("主题域筛选项已变化或无法唯一确定")
                    resolved_domain = matches[0]
                    if sum(item["name"] == resolved_domain["name"] for item in domains) != 1:
                        raise AssetFilterCatalogChangedError("主题域名称无法唯一对应资产列表筛选")

                resolved_layer = None
                if layer_code is not None or layer_name is not None:
                    matches = [
                        item for item in layers
                        if (layer_code is None or item["code"] == str(layer_code).strip())
                        and (layer_name is None or item["name"] == str(layer_name).strip())
                    ]
                    if len(matches) != 1:
                        raise AssetFilterCatalogChangedError("数据分层筛选项已变化或无法唯一确定")
                    resolved_layer = matches[0]

                database_call_count += 1
                result = self._count_asset_rows(
                    domain=resolved_domain["name"] if resolved_domain else None,
                    layer=resolved_layer["code"] if resolved_layer else None,
                )
            outcome = "complete"
            return result
        finally:
            elapsed_ms = (perf_counter() - started_at) * 1000
            logger = LOGGER.warning if outcome != "complete" or elapsed_ms >= 3000 else LOGGER.info
            logger(
                "AI metadata count stage %s database_call_count=%s elapsed_ms=%.2f",
                outcome,
                database_call_count,
                elapsed_ms,
            )

    def _load_table_rows(self, layer=None, domain=None):
        clauses, code_to_name = self._build_asset_filters(layer=layer, domain=domain)
        statement = select(
            asset_table.c.asset_id,
            asset_table.c.table_name,
            asset_table.c.table_cn_name,
            asset_table.c.schema_name,
            asset_table.c.layer_code,
            asset_table.c.domain_code,
            asset_table.c.owner_name,
            asset_table.c.grain_desc,
            asset_table.c.cycle_desc,
            asset_table.c.table_desc,
            self._active_field_count_expression(),
            asset_table.c.created_at,
            asset_table.c.updated_at,
        ).select_from(
            asset_table.outerjoin(asset_domain, asset_domain.c.domain_code == asset_table.c.domain_code)
        )
        for clause in clauses:
            statement = statement.where(clause)
        rows = self._fetch_rows_logged(
            statement.order_by(asset_table.c.layer_code, asset_table.c.table_name),
            purpose="legacy asset full load",
            method="_load_table_rows",
        )
        for row in rows:
            row["domain_name"] = code_to_name.get(row.get("domain_code"), row.get("domain_code") or "")
        return rows

    def _load_field_rows(
        self,
        asset_ids,
        *,
        field_ids=None,
        purpose="asset field list",
        method="_load_field_rows",
    ):
        rows = self._fetch_field_rows(asset_ids, field_ids=field_ids, purpose=purpose, method=method)
        return self._group_field_rows(rows)

    def _fetch_field_rows(self, asset_ids, *, field_ids=None, purpose, method):
        if not asset_ids or (field_ids is not None and not field_ids):
            return []
        clauses = [
            asset_field.c.asset_id.in_([int(asset_id) for asset_id in asset_ids]),
            asset_field.c.is_deleted == "N",
        ]
        if field_ids is not None:
            clauses.append(asset_field.c.field_id.in_([int(field_id) for field_id in field_ids]))
        return self._fetch_rows_logged(
            select(
                asset_field.c.field_id,
                asset_field.c.asset_id,
                asset_field.c.field_name,
                asset_field.c.field_cn_name,
                asset_field.c.data_type,
                asset_field.c.field_order,
                asset_field.c.nullable_flag,
                asset_field.c.pk_flag,
                asset_field.c.partition_flag,
                asset_field.c.enum_desc,
                asset_field.c.field_desc,
            )
            .where(*clauses)
            .order_by(asset_field.c.asset_id, asset_field.c.field_order, asset_field.c.field_name),
            purpose=purpose,
            method=method,
        )

    def _group_field_rows(self, rows):
        grouped = {}
        for row in rows:
            grouped.setdefault(int(row["asset_id"]), []).append(
                {
                    "fieldId": int(row["field_id"]),
                    "assetId": int(row["asset_id"]),
                    "name": row["field_name"],
                    "cn": row["field_cn_name"] or row["field_desc"] or row["field_name"],
                    **({"description": row["field_desc"]} if "field_desc" in row else {}),
                    "type": self._normalize_field_type(row.get("data_type")),
                    "nullable": str(row["nullable_flag"]).upper() == "Y",
                    "pk": str(row["pk_flag"]).upper() == "Y",
                    "part": str(row["partition_flag"]).upper() == "Y",
                    "enum": row["enum_desc"],
                }
            )
        return grouped

    def missing_catalog_identities(self, identities, *, timeout_seconds):
        from ..db.catalog_capture import catalog_read_transaction, missing_catalog_identities

        with catalog_read_transaction(self._db.profile(), timeout_seconds=timeout_seconds):
            return missing_catalog_identities(self._fetch_rows, identities)

    def capture_catalog_rows(self, *, max_documents, max_text_length, max_bytes, timeout_seconds):
        """Read the authoritative active catalog once, under a proved read view.

        Unlike legacy summary/detail formatting this preserves SQL NULL and
        selects no connection, person, audit or administrative information.
        Length sentinels allow the exporter to reject, never truncate, text.
        """
        from ..db.catalog_capture import (
            CatalogCaptureInvalidText, CatalogCaptureLimit, catalog_byte_length,
            catalog_nul_marker, catalog_read_transaction,
        )

        profile = self._db.profile()
        config = get_db_profile(profile)

        def bounded(column, label=None):
            return func.substr(column, 1, max_text_length + 1).label(label or column.name)

        def nul_marker(column, label):
            return catalog_nul_marker(config, column).label(f"_snapshot_nul_{label}")

        table_text = (
            ("table_name", asset_table.c.table_name),
            ("table_cn_name", asset_table.c.table_cn_name),
            ("table_desc", asset_table.c.table_desc),
            ("domain_name", func.coalesce(asset_domain.c.domain_name, asset_table.c.domain_code)),
            ("layer_code", asset_table.c.layer_code),
            ("layer_name", asset_layer.c.layer_name),
            ("grain_desc", asset_table.c.grain_desc),
            ("cycle_desc", asset_table.c.cycle_desc),
        )
        field_text = tuple((key, asset_field.c[key]) for key in (
            "field_name", "field_cn_name", "field_desc", "data_type",
            "enum_desc", "nullable_flag", "pk_flag", "partition_flag",
        ))
        marker_names = {
            f"_snapshot_nul_{label}" for label, _ in (*table_text, *field_text)
        }
        with catalog_read_transaction(profile, timeout_seconds=timeout_seconds, config=config):
            table_query = (
                select(
                    asset_table.c.asset_id,
                    *(bounded(column, label) for label, column in table_text),
                    *(nul_marker(column, label) for label, column in table_text),
                )
                .select_from(
                    asset_table.outerjoin(asset_domain, asset_domain.c.domain_code == asset_table.c.domain_code)
                    .outerjoin(asset_layer, asset_layer.c.layer_code == asset_table.c.layer_code)
                )
                .where(asset_table.c.is_deleted == "N")
                .order_by(asset_table.c.asset_id)
                .limit(max_documents + 1)
            )
            field_query = (
                select(
                    asset_field.c.asset_id,
                    asset_field.c.field_id,
                    *(bounded(column, label) for label, column in field_text),
                    *(nul_marker(column, label) for label, column in field_text),
                )
                .select_from(asset_field.join(asset_table, asset_table.c.asset_id == asset_field.c.asset_id))
                .where(asset_table.c.is_deleted == "N", asset_field.c.is_deleted == "N")
                .order_by(asset_field.c.asset_id, asset_field.c.field_id)
                .limit(max_documents + 1)
            )
            # Preflight inside the SAME read view, before transferring payloads.
            # SQL subqueries are row/text bounded; no unbounded Python fetchall
            # can exhaust memory before the exporter applies its byte budget.
            count = byte_count = 0
            for query in (table_query, field_query):
                bounded_rows = query.subquery()
                payload_columns = [column for column in bounded_rows.c if column.name not in marker_names]
                row_bytes = sum(func.coalesce(catalog_byte_length(config, column), 0) for column in payload_columns)
                nul_count = sum(
                    func.coalesce(func.sum(bounded_rows.c[name]), 0)
                    for name in marker_names if name in bounded_rows.c
                )
                budget = self._db.fetch_rows(select(
                    func.count().label("documents"),
                    func.coalesce(func.sum(row_bytes), 0).label("bytes"),
                    nul_count.label("embedded_nuls"),
                ).select_from(bounded_rows))[0]
                if int(budget["embedded_nuls"]):
                    raise CatalogCaptureInvalidText("CATALOG_CAPTURE_INVALID_TEXT")
                count += int(budget["documents"])
                byte_count += int(budget["bytes"])
                if count > max_documents or byte_count > max_bytes:
                    raise CatalogCaptureLimit("CATALOG_CAPTURE_LIMIT")
            tables = self._fetch_rows(table_query)
            fields = self._fetch_rows(field_query)
            for row in (*tables, *fields):
                for name in marker_names:
                    row.pop(name, None)
        return tables, fields

    def _load_active_field_rows(self, asset_id):
        """Load raw active field rows (with order) for identity matching."""
        rows = self._fetch_rows_logged(
            select(
                asset_field.c.field_id,
                asset_field.c.field_name,
                asset_field.c.field_cn_name,
                asset_field.c.data_type,
                asset_field.c.field_order,
                asset_field.c.nullable_flag,
                asset_field.c.pk_flag,
                asset_field.c.partition_flag,
                asset_field.c.enum_desc,
                asset_field.c.field_desc,
            )
            .where(
                asset_field.c.asset_id == int(asset_id),
                asset_field.c.is_deleted == "N",
            )
            .order_by(asset_field.c.field_order, asset_field.c.field_id),
            purpose="asset field merge rows",
            method="_load_active_field_rows",
        )
        return [ActiveField.from_row(row) for row in rows]

    def _field_display_cn(self, row):
        """Read-model display fallback; never used for source compare/merge."""
        return row.field_cn_name or row.field_desc or row.field_name

    def _reconcile_manual_fields(self, *, asset_id, source_bound, active, incoming):
        """Reconcile a manual field payload against active rows.

        Unchanged fields keep their ``field_id``; new fields receive fresh
        IDs; fields missing from the payload are soft deleted. source-bound
        assets only accept portal-owned ``field_cn_name`` / ``enum_desc``
        edits and reject field add / remove / rename / technical mutation
        deterministically.
        """
        try:
            plan = plan_field_collection(active, incoming)
        except FieldIdentityConflict as error:
            raise AssetValidationError([{"field": "fields", "message": str(error)}]) from error

        index_by_key = {field.key: index for index, field in enumerate(incoming)}
        if source_bound:
            problems = []
            for current, field in plan.matched:
                index = index_by_key[field.key]
                technical = (
                    ("dataType", current.data_type, field.data_type),
                    ("nullable", current.nullable, bool(field.nullable)),
                    ("primaryKey", current.pk, bool(field.pk)),
                    ("partitionKey", current.part, bool(field.part)),
                )
                for label, stored, requested in technical:
                    if stored != requested:
                        problems.append(
                            {
                                "field": f"fields[{index}].{label}",
                                "message": f"source-bound 资产的 {label} 由 source 维护，不允许人工修改",
                            }
                        )
            for field in plan.inserted:
                index = index_by_key[field.key]
                problems.append(
                    {
                        "field": f"fields[{index}].name",
                        "message": f"source-bound 资产不允许人工新增字段: {field.name}",
                    }
                )
            for row in plan.deleted:
                problems.append(
                    {
                        "field": "fields",
                        "message": f"source-bound 资产不允许人工删除字段: {row.field_name}",
                    }
                )
            if problems:
                raise AssetSourceOwnedError(problems)

        statements = []
        if plan.deleted:
            statements.append(
                update(asset_field)
                .where(asset_field.c.field_id.in_(tuple(row.field_id for row in plan.deleted)))
                .values(
                    is_deleted="Y",
                    updated_by=self._default_operator,
                    updated_at=func.current_timestamp(),
                )
            )
        for current, field in plan.matched:
            display_cn = self._field_display_cn(current)
            portal_changed = display_cn != field.cn or current.enum_desc != field.enum
            if source_bound:
                if not portal_changed:
                    continue
                statements.append(
                    update(asset_field)
                    .where(asset_field.c.field_id == current.field_id)
                    .values(
                        field_cn_name=field.cn,
                        enum_desc=field.enum,
                        updated_by=self._default_operator,
                        updated_at=func.current_timestamp(),
                    )
                )
                continue
            if (
                not portal_changed
                and current.field_name == field.name
                and current.data_type == field.data_type
                and current.nullable == bool(field.nullable)
                and current.pk == bool(field.pk)
                and current.part == bool(field.part)
            ):
                continue
            statements.append(
                update(asset_field)
                .where(asset_field.c.field_id == current.field_id)
                .values(
                    field_name=field.name,
                    field_cn_name=field.cn,
                    data_type=field.data_type,
                    nullable_flag=self._flag(field.nullable),
                    pk_flag=self._flag(field.pk),
                    partition_flag=self._flag(field.part),
                    enum_desc=field.enum,
                    field_desc=field.cn,
                    updated_by=self._default_operator,
                    updated_at=func.current_timestamp(),
                )
            )
        next_field_id = None
        base_order = max([row.field_order for row in active] + [0])
        for field in plan.inserted:
            if next_field_id is None:
                next_field_id = self._get_next_id(asset_field, asset_field.c.field_id)
            base_order += 1
            statements.append(
                insert(asset_field).values(
                    field_id=next_field_id,
                    asset_id=int(asset_id),
                    field_name=field.name,
                    field_cn_name=field.cn,
                    data_type=field.data_type,
                    field_order=base_order,
                    nullable_flag=self._flag(field.nullable),
                    pk_flag=self._flag(field.pk),
                    partition_flag=self._flag(field.part),
                    enum_desc=field.enum,
                    field_desc=field.cn,
                    created_by=self._default_operator,
                    updated_by=self._default_operator,
                )
            )
            next_field_id += 1
        return statements, len(active) - len(plan.deleted) + len(plan.inserted)

    def _to_asset_table(self, row, fields):
        active_field_count = row.get("active_field_count")
        schema_name = row.get("schema_name")
        schema_name = (
            str(schema_name).strip()
            if isinstance(schema_name, str) and schema_name.strip()
            else self._normalize_layer_schema(row.get("layer_code"))
        )
        return {
            "assetId": int(row["asset_id"]),
            "name": row["table_name"],
            "cn": row["table_cn_name"] or row["table_name"],
            "domain": row.get("domain_name") or "",
            # Portal-owned governance classification may be empty right after
            # metadata ingestion; the public read contract stays string-typed.
            "layer": row.get("layer_code") or "",
            "owner": row.get("owner_name") or "",
            "grain": row.get("grain_desc") or "",
            "cycle": row.get("cycle_desc") or "",
            "desc": row.get("table_desc") or "",
            "schema": schema_name,
            "fieldCount": int(active_field_count) if active_field_count is not None else None,
            "_fieldMatch": row.get("field_match") or None,
            # Each read builds fresh field dictionaries for this asset. Transfer
            # that projection directly instead of holding a second full copy.
            "fields": fields,
        }

    def _with_asset_risks(self, table, *, row=None, viewer=None, field_rows=()):
        risks = asset_risks(row, self._db, viewer, field_rows) if row is not None else []
        return {**table, "assetRisks": risks}

    def _build_metadata_ddl(self, table):
        dialect = self._resolve_ddl_dialect()
        ddl = generate_table_ddl(table, table["fields"], dialect)
        return {
            "ddl": ddl,
            "ddlDialect": dialect,
            "ddlDialectLabel": get_ddl_dialect_label(dialect),
        }

    def _asset_row_columns(self, *, count_fields):
        """A metadata projection needs a count only when the fields are omitted."""
        count = (self._active_field_count_expression(),) if count_fields else ()
        return (
            asset_table.c.asset_id,
            asset_table.c.table_name,
            asset_table.c.table_cn_name,
            asset_table.c.schema_name,
            asset_table.c.source_key,
            asset_table.c.asset_type,
            asset_table.c.external_id,
            asset_table.c.qualified_name,
            asset_table.c.layer_code,
            asset_table.c.domain_code,
            asset_table.c.owner_name,
            asset_table.c.grain_desc,
            asset_table.c.cycle_desc,
            asset_table.c.table_desc,
            *count,
            asset_table.c.created_at,
            asset_table.c.updated_at,
        )

    def _decorate_asset_row(self, row):
        code_to_name, _ = self._load_domain_mappings()
        row["domain_name"] = code_to_name.get(row.get("domain_code"), row.get("domain_code") or "")
        return row

    def _asset_identity_ref(self, row):
        """Identity summary used by ambiguity errors and cross-module consumers."""
        return {
            "assetId": int(row["asset_id"]),
            "tableName": row.get("table_name") or "",
            "schema": row.get("schema_name") or "",
            "sourceKey": row.get("source_key"),
            "externalId": row.get("external_id"),
        }

    def _coerce_asset_id(self, value):
        try:
            asset_id = int(value)
        except (TypeError, ValueError) as error:
            raise AssetNotFoundError(value) from error
        if asset_id <= 0:
            raise AssetNotFoundError(value)
        return asset_id

    def _resolve_single_asset_row(self, rows, *, table_name=None):
        """Return the only matching row; legacy table-name ambiguity never first-matches."""
        if not rows:
            raise AssetNotFoundError(table_name if table_name is not None else "?")
        if len(rows) > 1:
            raise AssetAmbiguousError(
                table_name or "",
                [self._asset_identity_ref(row) for row in rows],
            )
        return self._decorate_asset_row(rows[0])

    def _load_asset_row_by_id(self, asset_id, *, count_fields=False):
        """Canonical identity lookup: ``asset_id`` is the primary key."""
        rows = self._fetch_rows_logged(
            select(*self._asset_row_columns(count_fields=count_fields)).where(
                asset_table.c.asset_id == self._coerce_asset_id(asset_id),
                asset_table.c.is_deleted == "N",
            ),
            purpose="asset table detail",
            method="_load_asset_row_by_id",
        )
        if not rows:
            raise AssetNotFoundError(asset_id)
        return self._decorate_asset_row(rows[0])

    def _load_asset_rows_by_table_name(self, table_name, schema_name=None, *, count_fields=False):
        """Compatibility lookup: table_name may match zero, one, or many assets."""
        statement = select(*self._asset_row_columns(count_fields=count_fields)).where(
            asset_table.c.table_name == self._ensure_safe_name(table_name, "table_name"),
            asset_table.c.is_deleted == "N",
        )
        if schema_name:
            statement = statement.where(asset_table.c.schema_name == schema_name)
        return self._fetch_rows_logged(
            statement.order_by(asset_table.c.asset_id),
            purpose="asset table compatibility lookup",
            method="_load_asset_rows_by_table_name",
        )

    def get_table_by_id(self, table_id):
        return self._load_asset_row_by_id(table_id, count_fields=True)

    def get_table_by_name(self, schema_name, table_name):
        rows = self._load_asset_rows_by_table_name(table_name, schema_name, count_fields=True)
        return self._resolve_single_asset_row(rows, table_name=table_name)

    def get_table_fields(self, table_id):
        groups = self._load_field_rows([table_id], purpose="asset detail fields", method="get_table_fields")
        return groups.get(int(table_id), [])

    def get_table_detail(self, table_id):
        return self._asset_detail_from_row(self._load_asset_row_by_id(table_id), method="get_table_fields")

    def get_table_ddl_metadata(self, table_id):
        return self._build_metadata_ddl(self.get_table_detail(table_id))

    def _table_from_field_rows(self, row, field_rows):
        fields = self._group_field_rows(field_rows).get(int(row["asset_id"]), [])
        return self._to_asset_table({**row, "active_field_count": len(fields)}, fields)

    def _asset_detail_from_row(self, row, *, method="_get_db_asset_detail"):
        rows = self._fetch_field_rows([row["asset_id"]], purpose="asset detail fields", method=method)
        return self._table_from_field_rows(row, rows)

    def _read_asset_detail(self, load_row, identity, viewer):
        with database_transaction():
            row = load_row(identity)
            rows = self._fetch_field_rows(
                [row["asset_id"]], purpose="asset detail fields", method="_get_db_asset_detail",
            )
        # Optional diagnostics remain isolated from the required detail read.
        table = self._table_from_field_rows(row, rows)
        return self._with_asset_risks(table, row=row, viewer=viewer, field_rows=rows)

    def _get_db_asset_detail_row(self, table_name):
        rows = self._load_asset_rows_by_table_name(
            self._ensure_safe_name(table_name, "table_name")
        )
        return self._resolve_single_asset_row(rows, table_name=table_name)

    def _get_db_asset_detail_row_by_id(self, asset_id):
        return self._load_asset_row_by_id(asset_id)

    def _get_db_asset_detail(self, table_name):
        return self._asset_detail_from_row(self._get_db_asset_detail_row(table_name))

    def _get_db_asset_detail_by_id(self, asset_id):
        return self._asset_detail_from_row(self._get_db_asset_detail_row_by_id(asset_id))

    def _validate_fields(self, fields, details):
        names = set()
        for index, field in enumerate(fields):
            prefix = f"fields[{index}]"
            if not isinstance(field, dict):
                details.append({"field": prefix, "message": "字段项必须为对象"})
                continue
            name = field.get("name")
            cn = field.get("cn")
            field_type = field.get("type")
            nullable = field.get("nullable")
            pk = field.get("pk")
            part = field.get("part")
            if not isinstance(name, str) or not name.strip():
                details.append({"field": f"{prefix}.name", "message": "字段英文名不能为空"})
            elif not NAME_PATTERN.fullmatch(name.strip()):
                details.append({"field": f"{prefix}.name", "message": "字段英文名格式不正确"})
            elif name.strip().casefold() in names:
                details.append({"field": f"{prefix}.name", "message": "同一张表内字段名必须唯一（不区分大小写）"})
            else:
                names.add(name.strip().casefold())
            if not isinstance(cn, str) or not cn.strip():
                details.append({"field": f"{prefix}.cn", "message": "字段中文注释不能为空"})
            if not isinstance(field_type, str) or not field_type.strip():
                details.append({"field": f"{prefix}.type", "message": "字段类型不能为空"})
            if not isinstance(nullable, bool):
                details.append({"field": f"{prefix}.nullable", "message": "nullable 必须为布尔值"})
            if not isinstance(pk, bool):
                details.append({"field": f"{prefix}.pk", "message": "pk 必须为布尔值"})
            elif pk and nullable is not False:
                details.append({"field": f"{prefix}.nullable", "message": "主键字段 nullable 必须为 false"})
            if not isinstance(part, bool):
                details.append({"field": f"{prefix}.part", "message": "part 必须为布尔值"})

    def _validate_table_payload(self, payload, current_name=None):
        details = []
        if not isinstance(payload, dict):
            raise AssetValidationError([{"field": "body", "message": "请求体必须为 JSON 对象"}])
        name = payload.get("name")
        cn = payload.get("cn")
        domain = payload.get("domain")
        layer = payload.get("layer")
        fields = payload.get("fields")
        name_text = name.strip() if isinstance(name, str) else ""
        cn_text = cn.strip() if isinstance(cn, str) else ""
        domain_text = domain.strip() if isinstance(domain, str) else ""
        layer_text = layer.strip() if isinstance(layer, str) else ""
        field_items = fields if isinstance(fields, list) else []
        if not name_text:
            details.append({"field": "name", "message": "表英文名不能为空"})
        elif not NAME_PATTERN.fullmatch(name_text):
            details.append({"field": "name", "message": "表英文名格式不正确"})
        if not cn_text:
            details.append({"field": "cn", "message": "表中文名不能为空"})
        if not domain_text:
            details.append({"field": "domain", "message": "主题域不能为空"})
        if not layer_text:
            details.append({"field": "layer", "message": "分层不能为空"})
        if not field_items:
            details.append({"field": "fields", "message": "字段列表至少 1 项"})
        else:
            self._validate_fields(field_items, details)
        _, name_to_code = self._load_domain_mappings()
        if domain_text and domain_text not in name_to_code:
            details.append({"field": "domain", "message": f"主题域不存在: {domain_text}"})
        valid_layer_codes = {item["code"] for item in self.get_layers()}
        if layer_text and layer_text not in valid_layer_codes:
            details.append({"field": "layer", "message": f"分层不存在: {layer_text}"})
        if details:
            raise AssetValidationError(details)
        return {
            "name": name_text,
            "cn": cn_text,
            "domain": domain_text,
            "layer": layer_text,
            "schema": (payload.get("schema") or "").strip() or self._normalize_layer_schema(layer_text),
            "owner": (payload.get("owner") or "").strip(),
            "grain": (payload.get("grain") or "").strip(),
            "cycle": (payload.get("cycle") or "").strip(),
            "desc": (payload.get("desc") or "").strip(),
            "fields": [
                {
                    "name": field["name"].strip(),
                    "cn": field["cn"].strip(),
                    "type": self._normalize_field_type(field.get("type")),
                    "nullable": bool(field["nullable"]),
                    "pk": bool(field["pk"]),
                    "part": bool(field["part"]),
                    "enum": field.get("enum"),
                }
                for field in field_items
            ],
            "current_name": current_name,
        }

    def _source_bound_asset_violations(self, payload, current_row, table):
        """Deterministic source-owned violations for a manual asset edit.

        Only ``source_key IS NOT NULL`` assets are constrained, and only keys
        explicitly present in the request participate. Values are compared
        after normalization (strip; NULL and "" are equivalent for the
        optional description) so a client echoing the current read model is
        not rejected, while a real mutation returns ``422
        SOURCE_OWNED_ATTRIBUTE`` before anything is written.
        """
        if not current_row.get("source_key"):
            return []
        problems = []
        stored_name = str(current_row.get("table_name") or "").strip()
        if table["name"] != stored_name:
            problems.append(
                {
                    "field": "name",
                    "message": "source-bound 资产的表英文名由 source 维护，不允许人工修改",
                }
            )
        if "schema" in payload:
            stored_schema = str(current_row.get("schema_name") or "").strip()
            if str(table.get("schema") or "").strip() != stored_schema:
                problems.append(
                    {
                        "field": "schema",
                        "message": "source-bound 资产的 schema 由 source 维护，不允许人工修改",
                    }
                )
        if "desc" in payload:
            stored_desc = str(current_row.get("table_desc") or "").strip()
            if str(table.get("desc") or "").strip() != stored_desc:
                problems.append(
                    {
                        "field": "desc",
                        "message": "source-bound 资产的表说明由 source 维护，不允许人工修改",
                    }
                )
        return problems

    def _ensure_db_table_absent(self, table_name, exclude_asset_id=None):
        """Manual create / rename guard; existence check, not an identity lookup."""
        safe_name = self._ensure_safe_name(table_name)
        statement = select(asset_table.c.asset_id).where(
            asset_table.c.table_name == safe_name,
            asset_table.c.is_deleted == "N",
        )
        if exclude_asset_id is not None:
            statement = statement.where(asset_table.c.asset_id != int(exclude_asset_id))
        rows = self._fetch_rows_logged(
            statement,
            purpose="asset uniqueness check",
            method="_ensure_db_table_absent",
        )
        if rows:
            raise AssetAlreadyExistsError(table_name)

    def _insert_db_fields(self, asset_id, fields):
        field_id = self._get_next_id(asset_field, asset_field.c.field_id)
        statements = []
        for index, field in enumerate(fields, start=1):
            statements.append(
                insert(asset_field).values(
                    field_id=field_id,
                    asset_id=int(asset_id),
                    field_name=field["name"],
                    field_cn_name=field["cn"],
                    data_type=field["type"],
                    field_order=index,
                    nullable_flag=self._flag(field["nullable"]),
                    pk_flag=self._flag(field["pk"]),
                    partition_flag=self._flag(field["part"]),
                    enum_desc=field.get("enum"),
                    field_desc=field["cn"],
                    created_by=self._default_operator,
                    updated_by=self._default_operator,
                )
            )
            field_id += 1
        return statements

    def _insert_change_log(self, asset_id, table_name, change_type, before_data, after_data):
        change_id = self._get_next_id(asset_change_log, asset_change_log.c.change_id)
        summary = {
            "CREATE_TABLE": "创建资产表",
            "UPDATE_TABLE": "更新资产表",
            "UPDATE_FIELDS": "更新字段列表",
            "DELETE_TABLE": "删除资产表",
        }.get(change_type, change_type)
        return insert(asset_change_log).values(
            change_id=change_id,
            asset_id=asset_id,
            table_name=table_name,
            change_type=change_type,
            change_summary=summary,
            before_json=json.dumps(before_data, ensure_ascii=False) if before_data is not None else None,
            after_json=json.dumps(after_data, ensure_ascii=False) if after_data is not None else None,
            operator_name=self._default_operator,
        )

    def get_rag_exact_parent_rows(
        self, rules: tuple[tuple[str, str, int], ...], *, limit: int, profile: str,
    ) -> list[dict] | None:
        """Read possible exact parent matches, preferring the strongest identity."""
        if not rules:
            return []
        name = asset_table.c.table_name
        # Match _to_asset_table's fallback before normalizing the label.
        title = func.coalesce(func.nullif(asset_table.c.table_cn_name, ""), name)
        statement = select(asset_table.c.asset_id, name, title.label("table_cn_name")).where(
            asset_table.c.is_deleted == "N",
        )
        statement, ranked = catalog_label_probe(self._db.profile(), statement, name, title, rules, profile=profile)
        # Engines without the exact projection use a bounded portable label read.
        read_limit = limit if ranked else 4096
        rows = self._fetch_rows_logged(
            statement.order_by(asset_table.c.asset_id).limit(read_limit + 1),
            purpose="Local Ask exact parent identities",
            method="get_rag_exact_parent_rows",
        )
        if ranked and rows:
            best = rows[0]["label_score"]
            rows = [row for row in rows if row["label_score"] == best]
        if len(rows) > read_limit:
            return None
        return [{"asset_id": row["asset_id"],
                 "table_name": projected_catalog_label(row["table_name"], profile),
                 "table_cn_name": projected_catalog_label(row["table_cn_name"], profile)} for row in rows]

    def get_rag_parent_field_ids(
        self, parent_id: int, *, limit: int, exact: str = "", profile: str | None = None,
    ) -> list[int]:
        """Bounded stable field IDs for a parent already matched by Local Ask."""
        statement = select(asset_field.c.field_id).where(
            asset_field.c.asset_id == parent_id, asset_field.c.is_deleted == ASSET_FIELD_ACTIVE_VALUE,
        )
        if exact and profile is not None:
            name = asset_field.c.field_name
            title = func.coalesce(func.nullif(asset_field.c.field_cn_name, ""),
                                  func.nullif(asset_field.c.field_desc, ""), name)
            rules = ((exact, "", 1), ("", exact, 1))
            statement, ranked = catalog_label_probe(self._db.profile(), statement, name, title, rules, profile=profile)
            if not ranked:
                read_limit = 4096
                labels = self._fetch_rows_logged(
                    statement.add_columns(name, title.label("field_title"))
                    .order_by(asset_field.c.field_id).limit(read_limit + 1),
                    purpose="Local Ask scoped field labels",
                    method="get_rag_parent_field_ids",
                )
                if len(labels) > read_limit:
                    return [int(row["field_id"]) for row in labels[:limit]]
                target = fold_catalog_label(exact)
                return [int(row["field_id"]) for row in labels if target in {
                    fold_catalog_label(projected_catalog_label(row[key] or "", profile))
                    for key in ("field_name", "field_title")
                }][:limit]
        elif exact:
            statement = statement.where(or_(
                func.lower(asset_field.c.field_name) == exact.lower(),
                func.lower(asset_field.c.field_cn_name) == exact.lower(),
            ))
        rows = self._fetch_rows_logged(
            statement.order_by(asset_field.c.field_id).limit(limit),
            purpose="Local Ask scoped field IDs",
            method="get_rag_parent_field_ids",
        )
        return [int(row["field_id"]) for row in rows]

    def get_rag_candidate_catalog(self, asset_ids, field_ids_by_asset=None):
        """Batch-read current active DAP metadata for a bounded RAG candidate set.

        Only the candidate tables and explicitly referenced active field IDs are
        loaded. The returned rows use the ordinary asset projection shape so the
        caller can apply the same public visibility policy as catalog endpoints.
        """
        normalized_asset_id_set: set[int] = set()
        for asset_id in asset_ids or []:
            if isinstance(asset_id, bool):
                continue
            try:
                normalized_asset_id = int(asset_id)
            except (TypeError, ValueError):
                continue
            if 0 < normalized_asset_id <= 2_147_483_647:
                normalized_asset_id_set.add(normalized_asset_id)
        normalized_asset_ids = sorted(normalized_asset_id_set)
        if len(normalized_asset_ids) > 20:
            raise ValueError("RAG candidate table set exceeds the bounded limit")
        normalized_fields: dict[int, set[int]] = {}
        for asset_id, field_ids in (field_ids_by_asset or {}).items():
            if isinstance(asset_id, bool):
                continue
            try:
                normalized_asset_id = int(asset_id)
            except (TypeError, ValueError):
                continue
            if normalized_asset_id not in normalized_asset_ids:
                continue
            try:
                requested_field_ids = iter(field_ids or ())
            except TypeError:
                continue
            for field_id in requested_field_ids:
                try:
                    normalized_field_id = int(field_id)
                except (TypeError, ValueError):
                    continue
                if not isinstance(field_id, bool) and 0 < normalized_field_id <= 2_147_483_647:
                    normalized_fields.setdefault(normalized_asset_id, set()).add(normalized_field_id)
        field_ids = sorted({field_id for values in normalized_fields.values() for field_id in values})
        if len(field_ids) > 20:
            raise ValueError("RAG candidate field set exceeds the bounded limit")

        started_at = perf_counter()
        if not normalized_asset_ids:
            LOGGER.info(
                "RAG candidate metadata lookup complete db_call_count=0 candidate_assets=0 candidate_fields=0"
            )
            return []

        table_rows: list[dict] = []
        fields_by_asset: dict[int, list[dict]] = {}
        db_call_count = 0
        try:
            with database_transaction():
                db_call_count += 1
                table_rows = self._fetch_rows_logged(
                    select(
                        asset_table.c.asset_id,
                        asset_table.c.table_name,
                        asset_table.c.table_cn_name,
                        asset_table.c.schema_name,
                        asset_table.c.layer_code,
                        asset_table.c.domain_code,
                        asset_table.c.owner_name,
                        asset_table.c.grain_desc,
                        asset_table.c.cycle_desc,
                        asset_table.c.table_desc,
                        self._active_field_count_expression(),
                        asset_domain.c.domain_name.label("domain_name"),
                    )
                    .select_from(
                        asset_table.outerjoin(
                            asset_domain,
                            asset_domain.c.domain_code == asset_table.c.domain_code,
                        )
                    )
                    .where(
                        asset_table.c.asset_id.in_(normalized_asset_ids),
                        asset_table.c.is_deleted == "N",
                    )
                    .order_by(asset_table.c.asset_id),
                    purpose="RAG candidate table validation",
                    method="get_rag_candidate_catalog",
                )
                if field_ids:
                    db_call_count += 1
                    fields_by_asset = self._load_field_rows(
                        normalized_asset_ids,
                        field_ids=field_ids,
                        purpose="RAG candidate field validation",
                        method="get_rag_candidate_catalog",
                    )
            result = [
                self._to_asset_table(
                    row,
                    [
                        field
                        for field in fields_by_asset.get(int(row["asset_id"]), [])
                        if field["fieldId"] in normalized_fields.get(int(row["asset_id"]), set())
                    ],
                )
                for row in table_rows
            ]
            elapsed_ms = (perf_counter() - started_at) * 1000
            logger = LOGGER.warning if elapsed_ms >= 3000 else LOGGER.info
            logger(
                "RAG candidate metadata lookup complete db_call_count=%s candidate_assets=%s candidate_fields=%s verified_assets=%s elapsed_ms=%.2f",
                db_call_count,
                len(normalized_asset_ids),
                len(field_ids),
                len(result),
                elapsed_ms,
            )
            return result
        except Exception:
            LOGGER.warning(
                "RAG candidate metadata lookup failed db_call_count=%s candidate_assets=%s candidate_fields=%s elapsed_ms=%.2f",
                db_call_count,
                len(normalized_asset_ids),
                len(field_ids),
                (perf_counter() - started_at) * 1000,
            )
            raise

    def get_field_catalog(self, *, profile, asset_id=None, table_name=None, view="summary", **query):
        t = asset_table.c
        identity = (t.asset_id == self._coerce_asset_id(asset_id) if asset_id is not None
                    else t.table_name == self._ensure_safe_name(table_name, "table_name"))
        with database_transaction():
            # Two rows are enough to reject a legacy name as ambiguous. Never
            # choose a first match or disclose other schemas in this lookup.
            rows = self._fetch_rows(
                select(t.asset_id, t.table_name, t.schema_name, t.layer_code)
                .where(identity, t.is_deleted == "N").limit(2)
            )
            if not rows:
                raise AssetNotFoundError(table_name or asset_id)
            if len(rows) != 1:
                raise AssetAmbiguousError(table_name, rows)
            row = rows[0]
            key = int(row["asset_id"])
            schema = (row["schema_name"] or "").strip() or self._normalize_layer_schema(row["layer_code"])
            parent = {"assetId": key, "name": row["table_name"], "schema": schema}
            if view == "summary":
                return {**parent, "fieldCount": field_count(self._fetch_rows, key)}
            return {**parent, **field_page(self._fetch_rows, key, view=view, profile=profile, **query)}

    def get_table_references(self, *, profile, **query):
        return table_options(self._fetch_rows, profile=profile, schema_prefix=self._default_schema_prefix, **query)

    def get_field_references(self, **query):
        return field_options(self._fetch_rows, **query)

    def get_asset_tables(
        self,
        layer=None,
        domain=None,
        keyword=None,
        schema=None,
        owner=None,
        page=None,
        page_size=None,
        order_by=None,
        readiness=None,
    ):
        with database_transaction():
            table_rows, _, _, _ = self._select_asset_rows(
                keyword=keyword,
                schema_name=schema,
                layer=layer,
                domain=domain,
                owner=owner,
                page=page,
                page_size=page_size,
                order_by=order_by,
                readiness=readiness,
            )
            fields_by_asset = self._load_field_rows(
                [row["asset_id"] for row in table_rows],
                purpose="asset list fields",
                method="get_asset_tables",
            )
            # This compatibility route already reads every active field.
            # Derive the count from that exact set, including zero-field tables.
            result = []
            for row in table_rows:
                fields = fields_by_asset.get(int(row["asset_id"]), [])
                result.append(self._to_asset_table({**row, "active_field_count": len(fields)}, fields))
            return result

    def get_asset_table_page(
        self,
        *,
        layer=None,
        domain=None,
        keyword=None,
        schema=None,
        owner=None,
        page=None,
        page_size=None,
        order_by=None,
        readiness=None,
    ):
        with database_transaction():
            rows, normalized_page, normalized_page_size, total = self._select_asset_rows(
                keyword=keyword,
                schema_name=schema,
                layer=layer,
                domain=domain,
                owner=owner,
                page=page or 1,
                page_size=page_size,
                summary=True,
                order_by=order_by,
                readiness=readiness,
            )
            return {
                "items": [self._to_asset_table(row, []) for row in rows],
                "page": normalized_page,
                "pageSize": normalized_page_size,
                "total": total,
            }

    def get_asset_detail(self, table_name, *, viewer=None):
        """Compatibility read by table_name; ambiguous matches raise AssetAmbiguousError."""
        return self._read_asset_detail(self._get_db_asset_detail_row, table_name, viewer)

    def get_asset_detail_by_id(self, asset_id, *, viewer=None):
        """Canonical read by asset_id."""
        return self._read_asset_detail(self._get_db_asset_detail_row_by_id, asset_id, viewer)

    def get_asset_fields(self, table_name):
        with database_transaction():
            return self._get_db_asset_detail(table_name)["fields"]

    def get_asset_fields_by_id(self, asset_id):
        with database_transaction():
            return self._get_db_asset_detail_by_id(asset_id)["fields"]

    def get_asset_ddl(self, table_name):
        with database_transaction():
            return self._build_metadata_ddl(self._get_db_asset_detail(table_name))

    def get_asset_ddl_by_id(self, asset_id):
        with database_transaction():
            return self._build_metadata_ddl(self._get_db_asset_detail_by_id(asset_id))

    def get_domains(self, layer=None):
        return [
            {"name": row["domain_name"], "count": int(row["table_count"] or 0)}
            for row in self._load_domain_rows(layer=layer)
            if row.get("domain_name")
        ]

    def get_layers(self, domain=None):
        return [
            {
                "code": row["layer_code"],
                "cn": row["layer_name"] or row["layer_code"],
                "active": str(row["is_active"]).upper() == "Y",
                "count": int(row["table_count"] or 0),
            }
            for row in self._load_layer_rows(domain=domain)
        ]

    @actor_aware
    def create_asset_table(self, payload):
        with operation_log_service.audit(
            module_name="数据仓库",
            operation_type=OPERATION_TYPE_CREATE,
            operation_object=str((payload or {}).get("name") or "") if isinstance(payload, dict) else "",
            operation_desc="新增数据表",
        ) as audit:
            result, table, after_data = self._create_asset_table(payload)
            audit.operation_object = table["name"]
            audit.after = after_data
            return result

    def _create_asset_table(self, payload):
        table = self._validate_table_payload(payload)
        self._ensure_db_table_absent(table["name"])
        _, name_to_code = self._load_domain_mappings()
        asset_id = self._get_next_id(asset_table, asset_table.c.asset_id)
        domain_code = name_to_code[table["domain"]]
        after_data = {key: deepcopy(value) for key, value in table.items() if key != "current_name"}
        statements = [
            insert(asset_table).values(
                asset_id=asset_id,
                table_name=table["name"],
                table_cn_name=table["cn"],
                schema_name=table["schema"],
                layer_code=table["layer"],
                domain_code=domain_code,
                owner_name=table["owner"],
                grain_desc=table["grain"],
                cycle_desc=table["cycle"],
                table_desc=table["desc"],
                field_count=len(table["fields"]),
                created_by=self._default_operator,
                updated_by=self._default_operator,
            ),
            *self._insert_db_fields(asset_id, table["fields"]),
            self._insert_change_log(asset_id, table["name"], "CREATE_TABLE", None, after_data),
        ]
        self._execute_statements(statements)
        return self._with_asset_risks(self._get_db_asset_detail_by_id(asset_id)), table, after_data

    @actor_aware
    def update_asset_table(self, table_name, payload):
        with operation_log_service.audit(
            module_name="数据仓库",
            operation_type=OPERATION_TYPE_UPDATE,
            operation_object=table_name,
            operation_desc="编辑数据表",
        ) as audit:
            result, current, after_data, new_name = self._update_asset_table(table_name, payload)
            audit.operation_object = new_name
            audit.before = current
            audit.after = after_data
            return result

    @actor_aware
    def update_asset_table_by_id(self, asset_id, payload):
        current_row = self._get_db_asset_detail_row_by_id(asset_id)
        with operation_log_service.audit(
            module_name="数据仓库",
            operation_type=OPERATION_TYPE_UPDATE,
            operation_object=current_row["table_name"],
            operation_desc="编辑数据表",
        ) as audit:
            result, current, after_data, new_name = self._update_asset_record(current_row, payload)
            audit.operation_object = new_name
            audit.before = current
            audit.after = after_data
            return result

    def _update_asset_table(self, table_name, payload):
        current = self._get_db_asset_detail(table_name)
        current_row = self._get_db_asset_detail_row(table_name)
        return self._update_asset_record(current_row, payload, current=current)

    def _update_asset_record(self, current_row, payload, *, current=None):
        if current is None:
            current = self._asset_detail_from_row(current_row)
        current_name = current_row.get("table_name") or ""
        table = self._validate_table_payload(payload, current_name=current_name)
        source_bound = bool(current_row.get("source_key"))
        violations = self._source_bound_asset_violations(payload, current_row, table)
        if violations:
            raise AssetSourceOwnedError(violations)
        try:
            asset_id = int(current_row["asset_id"])
        except (KeyError, TypeError, ValueError) as error:
            raise AssetDataSourceError("数据库查询失败") from error
        if table["name"] != current_name:
            self._ensure_db_table_absent(table["name"], exclude_asset_id=asset_id)
        _, name_to_code = self._load_domain_mappings()
        after_data = {key: deepcopy(value) for key, value in table.items() if key != "current_name"}
        if source_bound:
            # Source-owned columns are not written by the manual path, so the
            # audit view reports the preserved stored values instead of a
            # derived/requested value that was never persisted.
            after_data["name"] = current_row.get("table_name") or after_data["name"]
            after_data["schema"] = current_row.get("schema_name") or after_data["schema"]
            after_data["desc"] = current_row.get("table_desc") or ""
        active = self._load_active_field_rows(asset_id)
        incoming = [
            IncomingField(
                name=field["name"],
                data_type=field["type"],
                nullable=bool(field["nullable"]),
                pk=bool(field["pk"]),
                part=bool(field["part"]),
                cn=field["cn"],
                enum=field.get("enum"),
            )
            for field in table["fields"]
        ]
        field_statements, active_after = self._reconcile_manual_fields(
            asset_id=asset_id,
            source_bound=source_bound,
            active=active,
            incoming=incoming,
        )
        asset_values = {
            "table_cn_name": table["cn"],
            "layer_code": table["layer"],
            "domain_code": name_to_code[table["domain"]],
            "owner_name": table["owner"],
            "grain_desc": table["grain"],
            "cycle_desc": table["cycle"],
            "field_count": active_after,
            "updated_by": self._default_operator,
            "updated_at": func.current_timestamp(),
        }
        if not source_bound:
            # portal-only assets have no source of record: every non-system
            # column stays manually editable.
            asset_values.update(
                table_name=table["name"],
                schema_name=table["schema"],
                table_desc=table["desc"],
            )
        statements = [
            update(asset_table)
            .where(asset_table.c.asset_id == asset_id)
            .values(**asset_values),
            *field_statements,
            self._insert_change_log(asset_id, table["name"], "UPDATE_TABLE", current, after_data),
        ]
        self._execute_statements(statements)
        return (
            self._with_asset_risks(self._get_db_asset_detail_by_id(asset_id)),
            current,
            after_data,
            table["name"],
        )

    @actor_aware
    def update_asset_fields(self, table_name, payload):
        with operation_log_service.audit(
            module_name="数据仓库",
            operation_type=OPERATION_TYPE_UPDATE,
            operation_object=table_name,
            operation_desc="编辑数据表字段",
        ) as audit:
            result, current, after_data = self._update_asset_fields(table_name, payload)
            audit.before = current
            audit.after = after_data
            return result

    @actor_aware
    def update_asset_fields_by_id(self, asset_id, payload):
        current_row = self._get_db_asset_detail_row_by_id(asset_id)
        with operation_log_service.audit(
            module_name="数据仓库",
            operation_type=OPERATION_TYPE_UPDATE,
            operation_object=current_row["table_name"],
            operation_desc="编辑数据表字段",
        ) as audit:
            result, current, after_data = self._update_asset_fields_record(current_row, payload)
            audit.before = current
            audit.after = after_data
            return result

    def _update_asset_fields(self, table_name, payload):
        current = self._get_db_asset_detail(table_name)
        current_row = self._get_db_asset_detail_row(table_name)
        return self._update_asset_fields_record(current_row, payload, current=current)

    def _update_asset_fields_record(self, current_row, payload, *, current=None):
        if not isinstance(payload, dict):
            raise AssetValidationError([{"field": "body", "message": "请求体必须为 JSON 对象"}])
        fields = payload.get("fields")
        field_items = fields if isinstance(fields, list) else []
        details = []
        if not field_items:
            details.append({"field": "fields", "message": "字段列表至少 1 项"})
        else:
            self._validate_fields(field_items, details)
        if details:
            raise AssetValidationError(details)
        if current is None:
            current = self._asset_detail_from_row(current_row)
        current_name = current_row.get("table_name") or ""
        normalized_fields = [
            {
                "name": field["name"].strip(),
                "cn": field["cn"].strip(),
                "type": self._normalize_field_type(field.get("type") or DEFAULT_DATA_TYPE),
                "nullable": bool(field["nullable"]),
                "pk": bool(field["pk"]),
                "part": bool(field["part"]),
                "enum": field.get("enum"),
            }
            for field in field_items
        ]
        after_data = {**deepcopy(current), "fields": deepcopy(normalized_fields)}
        try:
            asset_id = int(current_row["asset_id"])
        except (KeyError, TypeError, ValueError) as error:
            raise AssetDataSourceError("数据库查询失败") from error
        active = self._load_active_field_rows(asset_id)
        incoming = [
            IncomingField(
                name=field["name"],
                data_type=field["type"],
                nullable=bool(field["nullable"]),
                pk=bool(field["pk"]),
                part=bool(field["part"]),
                cn=field["cn"],
                enum=field.get("enum"),
            )
            for field in normalized_fields
        ]
        field_statements, active_after = self._reconcile_manual_fields(
            asset_id=asset_id,
            source_bound=bool(current_row.get("source_key")),
            active=active,
            incoming=incoming,
        )
        statements = [
            *field_statements,
            update(asset_table)
            .where(asset_table.c.asset_id == asset_id)
            .values(
                field_count=active_after,
                updated_by=self._default_operator,
                updated_at=func.current_timestamp(),
            ),
            self._insert_change_log(asset_id, current_name, "UPDATE_FIELDS", current, after_data),
        ]
        self._execute_statements(statements)
        return {"tableName": current_name, "fields": deepcopy(normalized_fields)}, current, after_data

    @actor_aware
    def delete_asset_table(self, table_name):
        current_row = self._get_db_asset_detail_row(table_name)
        current = self._asset_detail_from_row(current_row)
        with operation_log_service.audit(
            module_name="数据仓库",
            operation_type=OPERATION_TYPE_DELETE,
            operation_object=current_row["table_name"],
            operation_desc="删除数据表",
        ) as audit:
            audit.before = self._delete_asset_record(current_row, current=current)

    @actor_aware
    def delete_asset_table_by_id(self, asset_id):
        current_row = self._get_db_asset_detail_row_by_id(asset_id)
        current = self._asset_detail_from_row(current_row)
        with operation_log_service.audit(
            module_name="数据仓库",
            operation_type=OPERATION_TYPE_DELETE,
            operation_object=current_row["table_name"],
            operation_desc="删除数据表",
        ) as audit:
            audit.before = self._delete_asset_record(current_row, current=current)

    def _delete_asset_table(self, table_name):
        current_row = self._get_db_asset_detail_row(table_name)
        current = self._asset_detail_from_row(current_row)
        return self._delete_asset_record(current_row, current=current)

    def _delete_asset_record(self, current_row, *, current=None):
        if current is None:
            current = self._asset_detail_from_row(current_row)
        current_name = current_row.get("table_name") or ""
        try:
            asset_id = int(current_row["asset_id"])
        except (KeyError, TypeError, ValueError) as error:
            raise AssetDataSourceError("数据库查询失败") from error
        self._execute_statements([
            self._insert_change_log(asset_id, current_name, "DELETE_TABLE", current, None),
            update(asset_field)
            .where(asset_field.c.asset_id == asset_id, asset_field.c.is_deleted == "N")
            .values(
                is_deleted="Y",
                updated_by=self._default_operator,
                updated_at=func.current_timestamp(),
            ),
            update(asset_table)
            .where(asset_table.c.asset_id == asset_id)
            .values(
                field_count=0,
                is_deleted="Y",
                updated_by=self._default_operator,
                updated_at=func.current_timestamp(),
            ),
        ])
        return current


assets_service = AssetsService()
