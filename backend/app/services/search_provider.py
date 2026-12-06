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

"""Unified portal search provider.

Entity SQL and row mapping live in `services.providers` (pluggable registry).
This module only normalizes scope/limit, applies instance menu visibility to
registered provider configs, and runs queries. Provider module codes are static
repository identities, not capability or readiness gates.
"""

from __future__ import annotations

import logging
import os
import re
import time
from abc import ABC, abstractmethod
from contextlib import contextmanager

from ..db.facade import (
    _prepare_execute_args,
    _rollback_if_needed,
    connect_with_profile,
    fetch_all,
    resolve_db_profile_name,
)
from ..security.public_field_policy import (
    project_public_value,
    public_field_class_visible,
)
from ..settings import get_public_catalog_profile
from .asset_field_match import asset_field_match_value
from .providers import entity_module_codes, list_search_entities, module_scope_aliases
from .search_synonyms import expand_search_query
from .system_management_service import system_management_service


LOGGER = logging.getLogger(__name__)

SEARCH_DEFAULT_LIMIT = 5
SEARCH_MODULE_LIMIT = 10
SEARCH_MAX_LIMIT = 50

SCOPE_ALL = "all"
SCOPE_ALIASES = {
    "metric": "indicator",
    "apiAsset": "api",
}


class SearchDataSourceError(Exception):
    def __init__(self, message):
        self.message = message
        super().__init__(message)

    def to_dict(self):
        return {"code": "SEARCH_DATA_SOURCE_ERROR", "message": self.message}


class _SearchConnectionState:
    """Mutable owner for the connection used across isolated search groups."""

    def __init__(self, connection):
        self.connection = connection


class SearchProvider(ABC):
    @abstractmethod
    def search(
        self,
        query: str,
        scope: str = SCOPE_ALL,
        limit: int = 5,
        *,
        profile: str | None = None,
        include_field_ids: bool = False,
    ) -> dict:
        raise NotImplementedError


class KeywordSearchProvider(SearchProvider):
    LIKE_ESCAPE = "!"

    def __init__(self):
        self._db_profile = os.getenv("ASSET_DB_PROFILE", "").strip()

    @property
    def ENTITY_CONFIGS(self):
        """Registered search entities (compatibility for tests / introspection)."""
        return list_search_entities()

    @property
    def MODULE_SCOPE_ALIASES(self):
        return module_scope_aliases()

    @property
    def ENTITY_MODULE_CODES(self):
        return entity_module_codes()

    def _profile(self):
        return self._db_profile or resolve_db_profile_name()

    def _fetch_rows(self, sql, params=None):
        try:
            columns, rows = fetch_all(self._profile(), sql, params=params)
        except FileNotFoundError as error:
            raise SearchDataSourceError("数据库配置文件不存在") from error
        except KeyError as error:
            raise SearchDataSourceError("数据库服务暂不可用，请稍后重试") from error
        except RuntimeError as error:
            raise SearchDataSourceError("数据库服务暂不可用，请稍后重试") from error
        except Exception as error:
            raise SearchDataSourceError("数据库查询失败") from error
        return [dict(zip(columns, row)) for row in rows]

    def _open_connection(self):
        try:
            return connect_with_profile(self._profile())
        except FileNotFoundError as error:
            raise SearchDataSourceError("数据库配置文件不存在") from error
        except KeyError as error:
            raise SearchDataSourceError("数据库服务暂不可用，请稍后重试") from error
        except RuntimeError as error:
            raise SearchDataSourceError("数据库服务暂不可用，请稍后重试") from error
        except Exception as error:
            raise SearchDataSourceError("数据库查询失败") from error

    @staticmethod
    def _close_connection(conn):
        try:
            if conn is not None:
                conn.close()
        except Exception:
            pass

    @contextmanager
    def _connection(self):
        state = _SearchConnectionState(self._open_connection())
        try:
            yield state
        finally:
            self._close_connection(state.connection)

    def _recover_connection_after_group(self, state, *, has_more_groups):
        """End each read-only module transaction and replace unsafe sessions.

        Search groups are independent. Reuse a connection only when rollback
        succeeds; an aborted or otherwise unrecoverable JDBC session is closed
        before another group is allowed to run.
        """
        conn = state.connection
        if conn is None:
            return
        try:
            _rollback_if_needed(conn)
            return
        except Exception:
            LOGGER.warning("search transaction rollback failed; discarding connection")

        state.connection = None
        self._close_connection(conn)
        if not has_more_groups:
            return
        try:
            state.connection = self._open_connection()
        except SearchDataSourceError as error:
            LOGGER.warning("search connection replacement unavailable: %s", error.message)

    def _fetch_rows_with_conn(self, conn, sql, params=None):
        curs = None
        try:
            curs = conn.cursor()
            normalized_sql, normalized_params = _prepare_execute_args(self._profile(), sql, params=params)
            if normalized_params is None:
                curs.execute(normalized_sql)
            else:
                curs.execute(normalized_sql, normalized_params)
            columns = [desc[0] for desc in curs.description] if curs.description else []
            rows = curs.fetchall()
            return [dict(zip(columns, row)) for row in rows]
        except SearchDataSourceError:
            raise
        except Exception as error:
            raise SearchDataSourceError("数据库查询失败") from error
        finally:
            try:
                if curs is not None:
                    curs.close()
            except Exception:
                pass

    def _like_pattern(self, raw):
        lowered = str(raw).strip().lower()
        escaped = (
            lowered
            .replace(self.LIKE_ESCAPE, self.LIKE_ESCAPE * 2)
            .replace("%", f"{self.LIKE_ESCAPE}%")
            .replace("_", f"{self.LIKE_ESCAPE}_")
        )
        return f"%{escaped}%"

    def _text_expr(self, expr):
        return f"COALESCE(CAST({expr} AS TEXT), '')"

    @staticmethod
    def _matcher_column(expr):
        """Map a matcher expression to the row column it reads, if plain."""
        text = str(expr or "").strip()
        if not text:
            return ""
        token = text.split(".")[-1].strip().strip('"').strip("'").strip("`")
        return token if re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", token) else ""

    def _matchers_for(self, config, profile):
        """Return matchers visible under the active public catalog profile.

        Filtering here (before SQL is built) keeps searchable fields a subset
        of publicly visible fields, so a hidden field cannot be used as a
        search side channel or leak through matchedFields.
        """
        return [
            matcher
            for matcher in config["matchers"]
            if public_field_class_visible(matcher.get("class"), profile)
        ]

    def _hidden_columns_for(self, config, profile):
        """Row columns backing matchers that the profile hides."""
        hidden = set()
        for matcher in config["matchers"]:
            if public_field_class_visible(matcher.get("class"), profile):
                continue
            column = self._matcher_column(matcher.get("expr"))
            if column:
                hidden.add(column)
        return hidden

    def _matcher_condition(self, matcher):
        return f"LOWER({self._text_expr(matcher['expr'])}) LIKE ? ESCAPE ?"

    def _field_match_spec(self, config):
        """Optional child-table matcher (e.g. asset fields) declared by the entity."""
        spec = config.get("field_match")
        return spec if isinstance(spec, dict) else None

    def _field_match_condition(self, spec):
        """Correlated EXISTS clause: the parent row must not be duplicated."""
        conditions = [self._matcher_condition(matcher) for matcher in spec["matchers"]]
        inner = "(" + " OR ".join(conditions) + ")"
        return (
            f"EXISTS (SELECT 1 FROM {spec['table']} "
            f"WHERE {spec['asset_ref']} AND {spec['active_where']} AND {inner})"
        )

    def _build_where(self, config, profile):
        conditions = [
            self._matcher_condition(matcher)
            for matcher in self._matchers_for(config, profile)
        ]
        field_match = self._field_match_spec(config)
        if field_match:
            conditions.append(self._field_match_condition(field_match))
        clause = "(" + " OR ".join(conditions) + ")"
        if config.get("base_where"):
            clause = f"{config['base_where']} AND {clause}"
        return clause

    def _build_match_select(self, config, profile):
        label_cases = []
        value_cases = []
        for matcher in self._matchers_for(config, profile):
            condition = self._matcher_condition(matcher)
            label = matcher["label"].replace("'", "''")
            label_cases.append(f"WHEN {condition} THEN '{label}'")
            value_cases.append(f"WHEN {condition} THEN {self._text_expr(matcher['expr'])}")

        return (
            "CASE "
            + " ".join(label_cases)
            + " ELSE '' END AS matched_field_label, "
            + "CASE "
            + " ".join(value_cases)
            + " ELSE '' END AS matched_field_value"
        )

    def _build_match_params(self, config, pattern, profile):
        params = []
        for _matcher in self._matchers_for(config, profile):
            params.extend([pattern, self.LIKE_ESCAPE])
        return params

    def _build_where_params(self, config, pattern, profile):
        """Parameters for ``_build_where`` in clause order (entity, then fields)."""
        params = self._build_match_params(config, pattern, profile)
        field_match = self._field_match_spec(config)
        if field_match:
            for _matcher in field_match["matchers"]:
                params.extend([pattern, self.LIKE_ESCAPE])
        return params

    def _normalize_limit(self, limit):
        try:
            value = int(limit)
        except (TypeError, ValueError):
            value = SEARCH_DEFAULT_LIMIT
        if value <= 0:
            value = SEARCH_DEFAULT_LIMIT
        return min(value, SEARCH_MAX_LIMIT)

    def _normalize_scope(self, scope):
        raw = str(scope or SCOPE_ALL).strip()
        if not raw:
            return SCOPE_ALL
        lowered = raw.lower()
        normalized = SCOPE_ALIASES.get(raw) or SCOPE_ALIASES.get(lowered) or lowered
        aliases = self.MODULE_SCOPE_ALIASES
        normalized = (
            aliases.get(raw)
            or aliases.get(normalized)
            or aliases.get(lowered)
            or normalized
        )
        if normalized == SCOPE_ALL:
            return SCOPE_ALL
        if any(config["type"] == normalized for config in self.ENTITY_CONFIGS):
            return normalized
        return SCOPE_ALL

    def _enabled_menu_codes(self):
        try:
            return system_management_service.get_enabled_menu_codes()
        except Exception as error:
            raise SearchDataSourceError("搜索服务暂不可用，请稍后重试") from error

    def _registered_configs(self):
        """All registered repository entities; menu state controls visibility."""
        return list(self.ENTITY_CONFIGS)

    def _visible_configs(self, scope):
        # Repository entities are open by default; apply only menu UX filtering.
        registered_configs = self._registered_configs()
        enabled_menu_codes = self._enabled_menu_codes()
        configs = (
            registered_configs
            if scope == SCOPE_ALL
            else [config for config in registered_configs if config["type"] == scope]
        )
        return [
            config for config in configs
            if str(config.get("module") or "").strip() in enabled_menu_codes
        ]

    def is_visible(self, scope: str) -> bool:
        return bool(self._visible_configs(scope))

    def _matched_fields(self, row):
        label = (row.get("matched_field_label") or "").strip()
        value = (row.get("matched_field_value") or "").strip()
        if not label or not value:
            return []
        return [{"label": label, "value": value}]

    def _map_item(self, config, row, extra_matched_fields=None, profile=None):
        matched_fields = self._matched_fields(row)
        if extra_matched_fields:
            matched_fields = [*matched_fields, *extra_matched_fields]
        # Hidden columns are removed before item building so composite display
        # strings (meta / subtitle) cannot leak a hidden person or locator value.
        hidden_columns = self._hidden_columns_for(config, profile)
        visible_row = (
            {key: value for key, value in row.items() if key not in hidden_columns}
            if hidden_columns
            else row
        )
        build_item = config["build_item"]
        payload = build_item(visible_row, matched_fields) or {}
        entity_type = config["type"]
        module = config["module"]
        item = {
            "id": payload.get("id"),
            "title": payload.get("title") or "",
            "subtitle": payload.get("subtitle") or "",
            "meta": payload.get("meta") or "",
            "module": module,
            "ref": payload.get("ref"),
            "type": entity_type,
            "category": config.get("label") or entity_type,
            "matchedFields": payload.get("matchedFields") if payload.get("matchedFields") is not None else matched_fields,
        }
        # Additive identity field: only emitted when the entity actually owns
        # a canonical asset identity, so existing item shapes stay unchanged.
        if payload.get("assetId") is not None:
            item["assetId"] = payload["assetId"]
        # Defense in depth: the same policy that filtered matchers also
        # projects the assembled item and sanitizes matchedFields strings.
        return project_public_value(item, profile=profile)

    def _empty_group(self, config):
        return {
            "type": config["type"],
            "label": config["label"],
            "module": config["module"],
            "count": 0,
            "hasMore": False,
            "items": [],
        }

    def _search_one_safe(
        self, conn, config, query, limit, profile=None, *, include_field_ids=False
    ):
        try:
            if include_field_ids:
                return self._search_one(
                    conn, config, query, limit, profile, include_field_ids=True
                )
            return self._search_one(conn, config, query, limit, profile)
        except SearchDataSourceError as error:
            LOGGER.warning("search degraded for type=%s: %s", config["type"], error.message)
            raise SearchDataSourceError("部分搜索模块暂时不可用，请重试。") from error
        except Exception:  # pragma: no cover
            LOGGER.exception("search unexpected failure for type=%s", config["type"])
            raise SearchDataSourceError("部分搜索模块暂时不可用，请重试。")

    def _count_matches(self, conn, config, query, profile):
        """Exact matched total for one entity (single COUNT, never per-row)."""
        pattern = self._like_pattern(query)
        count_sql = (
            f"SELECT COUNT(*) AS matched_total FROM {config['from']} "
            f"WHERE {self._build_where(config, profile)}"
        )
        rows = self._fetch_rows_with_conn(
            conn,
            count_sql,
            params=self._build_where_params(config, pattern, profile),
        )
        if not rows:
            return 0
        return int(rows[0].get("matched_total") or 0)

    def _load_field_matches(
        self, conn, config, rows, pattern, profile=None, *, include_field_ids=False
    ):
        """Batch matched child fields for the current page (one query, no N+1)."""
        field_match = self._field_match_spec(config)
        if not field_match or not rows:
            return {}
        row_key = field_match["row_key"]
        keys = []
        for row in rows:
            value = row.get(row_key)
            if value is None or value in keys:
                continue
            keys.append(value)
        if not keys:
            return {}

        conditions = [self._matcher_condition(matcher) for matcher in field_match["matchers"]]
        inner = "(" + " OR ".join(conditions) + ")"
        placeholders = ", ".join("?" for _ in keys)
        select_columns = ", ".join(field_match["display"])
        field_id_select = (
            f", {field_match['field_id']} AS matched_field_id"
            if include_field_ids and field_match.get("field_id")
            else ""
        )
        sql = (
            f"SELECT {field_match['field_key']}{field_id_select}, {select_columns} "
            f"FROM {field_match['table']} "
            f"WHERE {field_match['active_where']} "
            f"AND {field_match['field_key']} IN ({placeholders}) "
            f"AND {inner} "
            f"ORDER BY {field_match['order']}"
        )
        params = list(keys) + self._build_match_params(field_match, pattern, profile)
        matches = {}
        max_fields = int(field_match.get("max_fields") or 1)
        for row in self._fetch_rows_with_conn(conn, sql, params=params):
            key = row.get(row_key)
            bucket = matches.setdefault(key, [])
            if len(bucket) >= max_fields:
                continue
            value = asset_field_match_value(row)
            if not value:
                continue
            matched_field = {"label": field_match["label"], "value": value}
            if include_field_ids and field_match.get("field_id"):
                matched_field["fieldId"] = row.get("matched_field_id")
            bucket.append(matched_field)
        return matches

    def _search_one(self, conn, config, query, limit, profile=None, *, include_field_ids=False):
        started_at = time.perf_counter()
        pattern = self._like_pattern(query)
        where = self._build_where(config, profile)
        where_params = self._build_where_params(config, pattern, profile)
        match_select = self._build_match_select(config, profile)
        match_params = self._build_match_params(config, pattern, profile)
        list_sql = (
            "SELECT * FROM ("
            f"SELECT {config['select']}, {match_select} "
            f"FROM {config['from']} "
            f"WHERE {where} "
            f"ORDER BY {config['order']}"
            ") matched "
            "LIMIT ?"
        )
        page_limit = min(SEARCH_MAX_LIMIT, max(1, int(limit or SEARCH_MODULE_LIMIT)))
        list_params = match_params + match_params + where_params + [page_limit]
        rows = self._fetch_rows_with_conn(conn, list_sql, params=list_params)
        total_matches = self._count_matches(conn, config, query, profile)
        field_match = self._field_match_spec(config)
        field_matches = self._load_field_matches(
            conn, config, rows, pattern, profile,
            include_field_ids=include_field_ids,
        )
        row_key = field_match["row_key"] if field_match else None
        items = [
            self._map_item(
                config,
                row,
                field_matches.get(row.get(row_key)) if row_key else None,
                profile=profile,
            )
            for row in rows
        ]
        # ``count`` is the matched total, so ``hasMore`` only reports whether the
        # current page is truncated instead of re-probing with an extra row.
        has_more = total_matches > len(items)
        elapsed_ms = round((time.perf_counter() - started_at) * 1000, 2)
        LOGGER.info(
            "search module timing type=%s elapsed_ms=%s limit=%s returned=%s matched_total=%s has_more=%s",
            config["type"],
            elapsed_ms,
            page_limit,
            len(items),
            total_matches,
            has_more,
        )

        return {
            "type": config["type"],
            "label": config["label"],
            "module": config["module"],
            "count": total_matches,
            "hasMore": has_more,
            "items": items,
        }

    def _run_keyword_search(
        self,
        connection_state,
        configs,
        keyword,
        normalized_limit,
        selected_profile,
        *,
        include_field_ids=False,
    ):
        groups, failed_groups = [], []
        for index, config in enumerate(configs):
            conn = connection_state.connection
            if conn is None:
                failed_groups.append(config["type"])
                continue
            try:
                search_options = {"include_field_ids": True} if include_field_ids else {}
                group = self._search_one_safe(
                    conn,
                    config,
                    keyword,
                    normalized_limit,
                    selected_profile,
                    **search_options,
                )
            except SearchDataSourceError:
                failed_groups.append(config["type"])
            else:
                groups.append(group)
            # Search groups are read-only and independently useful. Close
            # their transaction boundary before reusing the session; if a
            # JDBC rollback fails, replace the connection rather than let
            # one aborted group poison the rest of the request.
            self._recover_connection_after_group(
                connection_state, has_more_groups=index + 1 < len(configs)
            )
        return groups, failed_groups

    def _run_expanded_search(
        self,
        connection_state,
        configs,
        expansion,
        normalized_limit,
        selected_profile,
        *,
        include_field_ids=False,
    ):
        merged_by_type = {
            config["type"]: {
                "type": config["type"],
                "label": config["label"],
                "module": config["module"],
                "items": [],
                "seen_ids": set(),
                "count": 0,
                "hasMore": False,
            }
            for config in configs
        }
        used_terms: list[str] = []

        for term in expansion.terms:
            term_groups, _failed = self._run_keyword_search(
                connection_state,
                configs,
                term,
                normalized_limit,
                selected_profile,
                include_field_ids=include_field_ids,
            )
            term_hit = False
            for group in term_groups:
                if group["count"] <= 0:
                    continue
                term_hit = True
                bucket = merged_by_type[group["type"]]
                added_here = 0
                for item in group["items"]:
                    item_key = (item.get("type"), item.get("id"))
                    if item_key in bucket["seen_ids"]:
                        continue
                    bucket["seen_ids"].add(item_key)
                    added_here += 1
                    existing_matches = list(item.get("matchedFields") or [])
                    expansion_badge = {
                        "label": expansion.label,
                        "value": f"{expansion.original} → {term}",
                    }
                    annotated = {
                        **item,
                        "matchedFields": [expansion_badge, *existing_matches],
                    }
                    if len(bucket["items"]) < normalized_limit:
                        bucket["items"].append(annotated)
                    else:
                        bucket["hasMore"] = True
                if group.get("hasMore"):
                    bucket["hasMore"] = True
                bucket["count"] = max(
                    len(bucket["seen_ids"]),
                    bucket["count"] + max(0, group["count"] - len(group["items"])),
                )
            if term_hit and term not in used_terms:
                used_terms.append(term)

        groups = []
        for config in configs:
            bucket = merged_by_type[config["type"]]
            groups.append(
                {
                    "type": bucket["type"],
                    "label": bucket["label"],
                    "module": bucket["module"],
                    "count": bucket["count"],
                    "hasMore": bucket["hasMore"] or bucket["count"] > len(bucket["items"]),
                    "items": bucket["items"],
                }
            )
        return groups, used_terms

    def search(
        self,
        query: str,
        scope: str = SCOPE_ALL,
        limit: int = 5,
        *,
        profile: str | None = None,
        include_field_ids: bool = False,
    ) -> dict:
        selected_profile = profile or get_public_catalog_profile()
        normalized_scope = self._normalize_scope(scope)
        normalized_limit = self._normalize_limit(limit)
        keyword = (query or "").strip()

        if not keyword:
            return {"query": "", "scope": normalized_scope, "groups": [], "total": 0}

        configs = self._visible_configs(normalized_scope)
        if not configs:
            return {"query": keyword, "scope": normalized_scope, "groups": [], "total": 0}

        expanded_from: str | None = None
        expanded_terms: list[str] = []
        with self._connection() as connection_state:
            groups, failed_groups = self._run_keyword_search(
                connection_state,
                configs,
                keyword,
                normalized_limit,
                selected_profile,
                include_field_ids=include_field_ids,
            )
            if not groups and failed_groups:
                raise SearchDataSourceError("搜索模块暂时不可用，请稍后重试。")

            exact_total = sum(group["count"] for group in groups)
            if exact_total == 0 and not failed_groups:
                expansion = expand_search_query(keyword)
                if expansion is not None:
                    expanded_groups, used_terms = self._run_expanded_search(
                        connection_state,
                        configs,
                        expansion,
                        normalized_limit,
                        selected_profile,
                        include_field_ids=include_field_ids,
                    )
                    if sum(group["count"] for group in expanded_groups) > 0:
                        groups = expanded_groups
                        expanded_from = expansion.original
                        expanded_terms = used_terms

        if normalized_scope == SCOPE_ALL:
            groups = [group for group in groups if group["count"] > 0]
        matched_total = sum(group["count"] for group in groups)
        has_more = any(group.get("hasMore") for group in groups)

        return {
            "query": keyword,
            "scope": normalized_scope,
            "groups": groups,
            # ``total`` sums the per-group matched totals; ``estimatedTotal`` is
            # the retained compatibility alias for the same value.
            "total": matched_total,
            "estimatedTotal": matched_total,
            # Internal capability for following an already matched indicator's
            # source IDs. Empty search groups alone cannot prove visibility.
            **({"canReadSourceAssets": any(c["type"] == "asset" for c in configs)
                and "asset" not in failed_groups,
                "canReadIndicators": any(c["type"] == "indicator" for c in configs)
                and "indicator" not in failed_groups} if include_field_ids else {}),
            "hasMore": has_more,
            **(
                {"expandedFrom": expanded_from, "expandedTerms": expanded_terms}
                if expanded_from and expanded_terms
                else {}
            ),
            **({"partial": True, "failedGroups": failed_groups} if failed_groups else {}),
        }


keyword_search_provider = KeywordSearchProvider()
search_provider: SearchProvider = keyword_search_provider

# Module-level maps derived from the pluggable registry (import-time snapshot).
MODULE_SCOPE_ALIASES = module_scope_aliases()
ENTITY_MODULE_CODES = entity_module_codes()
