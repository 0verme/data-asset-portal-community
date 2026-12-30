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
    get_db_profile,
    resolve_db_profile_name,
)
from ..security.public_field_policy import (
    project_public_value,
    public_field_class_visible,
)
from ..settings import get_public_catalog_profile
from .asset_field_match import asset_field_match_value
from .providers import list_search_entities, module_scope_aliases
from .providers.keyword_sql import KeywordSQL
from .search_synonyms import SearchExpansion, expand_search_query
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
        expand_terms: bool = True,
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

    @staticmethod
    def _matcher_column(expr):
        """Map a matcher expression to the row column it reads, if plain."""
        text = str(expr or "").strip()
        if not text:
            return ""
        token = text.split(".")[-1].strip().strip('"').strip("'").strip("`")
        return token if re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", token) else ""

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

    def _load_field_matches(
        self, conn, config, rows, pattern, profile=None, *, include_field_ids=False
    ):
        """Fetch evidence only for this page and each parent's winning term."""
        spec = config.get("field_match")
        if not spec or not rows:
            return {}
        query = KeywordSQL(config, profile, self.LIKE_ESCAPE)
        if not query.fields:
            return {}
        keys_by_pattern = {}
        for row in rows:
            key = row.get(spec["row_key"])
            if key is not None:
                selected = row.get("evidence_pattern", pattern)
                keys_by_pattern.setdefault(selected, []).append(key)
        if not keys_by_pattern:
            return {}

        dialect = get_db_profile(self._profile())["type"] if spec.get("require_display") else None
        sql, params = query.evidence(
            keys_by_pattern, include_field_ids=include_field_ids, dialect=dialect
        )
        matches = {}
        for row in self._fetch_rows_with_conn(conn, sql, params=params):
            value = asset_field_match_value(row)
            if not value:
                continue
            field = {"label": spec["label"], "value": value}
            if include_field_ids and spec.get("field_id"):
                field["fieldId"] = row.get("matched_field_id")
            matches.setdefault(row[spec["row_key"]], []).append(field)
        return matches

    def _search_one(self, conn, config, query, limit, profile=None, *, include_field_ids=False):
        started_at = time.perf_counter()
        page_limit = min(SEARCH_MAX_LIMIT, max(1, int(limit or SEARCH_MODULE_LIMIT)))
        expansion = query if isinstance(query, SearchExpansion) else None
        terms = expansion.terms if expansion else (query,)
        patterns = [self._like_pattern(term) for term in terms]
        builder = KeywordSQL(config, profile, self.LIKE_ESCAPE)
        if expansion:
            sql, params = builder.expanded_page(patterns, page_limit)
        else:
            group_key = config.get("postgres_page_group")
            if group_key and get_db_profile(self._profile())["type"] != "postgres":
                group_key = None
            sql, params = builder.page(patterns[0], page_limit, group_key=group_key)
        rows = self._fetch_rows_with_conn(conn, sql, params=params)
        # The search endpoint always requests the first page with a positive
        # limit. An empty page therefore proves an exact zero.
        total = int(rows[0]["matched_total"]) if rows else 0
        for row in rows:
            index = next(i for i in range(len(terms)) if row[f"hit_{i}"]) if expansion else 0
            row["evidence_pattern"] = patterns[index]
            hit = int(row[f"hit_{index}"])
            row["matched_field_label"] = builder.columns[hit - 1]["label"] if hit > 0 else ""
            if hit <= 0:
                # A later term may match a parent value after a field-only hit.
                row["matched_field_value"] = ""
            if expansion:
                row["expansion_term"] = terms[index]

        field_matches = self._load_field_matches(
            conn, config, rows, patterns[0], profile, include_field_ids=include_field_ids,
        )
        row_key = builder.child["row_key"] if builder.child else None
        items = []
        for row in rows:
            evidence = field_matches.get(row[row_key]) if row_key else None
            item = self._map_item(config, row, evidence, profile=profile)
            if expansion:
                item["matchedFields"].insert(0, {
                    "label": expansion.label,
                    "value": f"{expansion.original} → {row['expansion_term']}",
                })
            items.append(item)

        has_more = total > len(items)
        LOGGER.info(
            "search module timing type=%s elapsed_ms=%s limit=%s returned=%s matched_total=%s has_more=%s",
            config["type"], round((time.perf_counter() - started_at) * 1000, 2),
            page_limit, len(items), total, has_more,
        )
        result = {**self._empty_group(config), "count": total, "hasMore": has_more, "items": items}
        if expansion:
            result["used_terms"] = [
                term for i, term in enumerate(terms) if rows and rows[0][f"used_{i}"]
            ]
        return result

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

    def search(
        self,
        query: str,
        scope: str = SCOPE_ALL,
        limit: int = 5,
        *,
        profile: str | None = None,
        include_field_ids: bool = False,
        expand_terms: bool = True,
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
            if expand_terms and exact_total == 0 and not failed_groups:
                expansion = expand_search_query(keyword)
                if expansion is not None:
                    if connection_state.connection is None:
                        # Rollback after the last exact group discarded the
                        # connection. Open another only if expansion is needed.
                        connection_state.connection = self._open_connection()
                    groups, failed_groups = self._run_keyword_search(
                        connection_state,
                        configs,
                        expansion,
                        normalized_limit,
                        selected_profile,
                        include_field_ids=include_field_ids,
                    )
                    if not groups and failed_groups:
                        raise SearchDataSourceError("搜索模块暂时不可用，请稍后重试。")
                    used = {term for group in groups for term in group.pop("used_terms")}
                    if used:
                        expanded_from = expansion.original
                        expanded_terms = [term for term in expansion.terms if term in used]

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
