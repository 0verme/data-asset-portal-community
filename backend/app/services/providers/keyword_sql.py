"""Bound keyword pages for the registered portal entities.

Only registered SQL expressions are interpolated. Patterns, keys and limits
are positional arguments, in the same order as the generated clauses.
"""

from __future__ import annotations

import json

from sqlalchemy import bindparam, literal_column
from sqlalchemy.dialects import mysql, postgresql, sqlite

from ...db.catalog_labels import TrimCatalogLabel, catalog_like
from ...security.public_field_policy import public_field_class_visible


def _visible_matchers(spec, profile):
    return [
        column for column in spec["matchers"]
        if public_field_class_visible(column.get("class"), profile)
    ]


class KeywordSQL:
    def __init__(self, entity, profile, escape, dialect):
        self.dialect = dialect
        self.entity = entity
        self.profile = profile
        self.projections = {}
        self.columns = _visible_matchers(entity, profile)
        self.child = entity.get("field_match")
        self.fields = _visible_matchers(self.child, profile) if self.child else []
        self.parent_key = None
        if self.fields:
            key = self.child.get("parent_key")
            if key and self.child["asset_ref"] == f"{self.child['field_key']} = {key}":
                self.parent_key = key
        self.escape = escape
        self.params = []
        self.mask_patterns = {} if dialect != "sqlite" and entity.get("match_predicate") else None

    def _projected_match(self, column, patterns):
        # Only the built-in predicate has a column-independent shape.
        # Compile a template per pattern shape in this query. Substitute
        # only trusted registered expressions, never a term or a key.
        expr = column["expr"]
        template = self.entity["match_predicate"] is catalog_like
        column_sql = "__dap_registered_value__" if template else expr
        escapes = tuple(
            self.escape if term is None or self.escape in term or "\\" in term else None
            for term in patterns
        )
        key = column_sql, escapes, tuple(term is None for term in patterns)
        if key not in self.projections:
            provider = {"mysql": mysql, "sqlite": sqlite}.get(self.dialect, postgresql)
            terms = [
                (literal_column("chosen.term") if term is None else bindparam(f"word_{i}"), escapes[i])
                for i, term in enumerate(patterns)
            ]
            predicate = self.entity["match_predicate"](
                literal_column(column_sql), self.profile, terms, self.dialect,
            )
            compiled = predicate.compile(
                dialect=provider.dialect(paramstyle="qmark"),
                compile_kwargs={"catalog_patterns": self.mask_patterns},
            )
            self.projections[key] = (compiled.string, compiled.params, compiled.positiontup)
        sql, values, order = self.projections[key]
        args = {**values, **{f"word_{i}": term for i, term in enumerate(patterns)}}
        self.params.extend(args[k] for k in order)
        return sql.replace(column_sql, expr) if template else sql

    def _text(self, column):
        # A registered expression can be numeric. MySQL supports CHAR here,
        # while the other providers use TEXT.
        target = "CHAR" if self.dialect == "mysql" else "TEXT"
        return f"CAST({column['expr']} AS {target})"

    def _match(self, column, pattern):
        if self.entity.get("match_predicate"):
            return self._projected_match(column, [pattern])
        value = f"LOWER(COALESCE({self._text(column)}, ''))"
        if pattern is None:
            # The page's (key, pattern) pairs are bound in VALUES.
            self.params.append(self.escape)
            return f"{value} LIKE chosen.term ESCAPE ?"
        self.params.extend((pattern, self.escape))
        return f"{value} LIKE ? ESCAPE ?"

    def _any_match(self, column, patterns):
        if self.entity.get("match_predicate"):
            return self._projected_match(column, patterns)
        return " OR ".join(self._match(column, pattern) for pattern in patterns)

    def _field_conditions(self, patterns):
        return " OR ".join(
            self._any_match(column, patterns) for column in self.fields
        )

    def _exists(self, patterns):
        spec = self.child
        return (
            f"EXISTS (SELECT 1 FROM {spec['table']} "
            f"WHERE ({spec['asset_ref']}) AND {spec['active_where']} "
            f"AND ({self._field_conditions(patterns)}))"
        )

    def _where(self, patterns, *, expanded=False):
        conditions = [
            self._any_match(column, patterns) for column in self.columns
        ]
        if self.fields:
            if expanded and self.parent_key:
                conditions.append("evidence.parent_key IS NOT NULL")
            else:
                conditions.append(self._exists(patterns))
        scope = self.entity.get("base_where")
        matches = " OR ".join(conditions) or "1 = 0"
        return f"({scope}) AND ({matches})" if scope else f"({matches})"

    def _value(self, patterns):
        branches = [
            f"WHEN {self._match(column, pattern)} THEN {self._text(column)}"
            for pattern in patterns for column in self.columns
        ]
        return "CASE " + " ".join(branches) + " ELSE '' END" if branches else "''"

    def _hit(self, pattern, *, field_index=None):
        # Positive = first matching parent column. An expansion also needs
        # to distinguish a field-only match (-1) from a miss (0).
        branches = [
            f"WHEN {self._match(column, pattern)} THEN {index}"
            for index, column in enumerate(self.columns, 1)
        ]
        if field_index is not None and self.fields:
            # A custom correlation may depend on more than the parent
            # key. Only the simple key equality can use grouped flags.
            hit = f"evidence.f{field_index} = 1" if self.parent_key else self._exists([pattern])
            branches.append(f"WHEN {hit} THEN -1")
        return "CASE " + " ".join(branches) + " ELSE 0 END" if branches else "0"

    def _group_source(self, pattern, group_key):
        # Evaluate mapping table and system columns once per table before
        # joining its fields. Count rows (including duplicate table names)
        # after filtering, retaining the original predicate for the page.
        spec = self.entity.get("postgres_parent_hits")
        if (
            not spec or self.entity.get("match_predicate") is not catalog_like
            or self.entity["from"] != spec["from"] or self.entity.get("base_where") != spec["scope"]
            or self.fields or group_key != spec["group"]
            or not {c["expr"] for c in self.columns} <= spec["parent_columns"] | spec["field_columns"]
        ):
            start = len(self.params)
            where = self._where([pattern])
            return self._with_masks(self.entity["from"], start), where
        parents = [c for c in self.columns if c["expr"] in spec["parent_columns"]]
        children = [c for c in self.columns if c["expr"] in spec["field_columns"]]
        hit = " OR ".join(self._match(c, pattern) for c in parents) or "FALSE"
        keys = f"{spec['parent_key']}, {group_key}"
        tables = (
            f"SELECT {keys}, BOOL_OR({hit}) AS table_hit "
            f"FROM {self._with_masks(spec['parents'])} WHERE {spec['parent_scope']} GROUP BY {keys}"
        )
        source = self._with_masks(f"{spec['fields']} JOIN ({tables}) {spec['alias']} ON {spec['join']}")
        fields = " OR ".join(self._match(c, pattern) for c in children) or "FALSE"
        return source, f"{spec['field_scope']} AND ({spec['alias']}.table_hit OR {fields})"

    def page(self, pattern, limit):
        group_key = self.entity.get("postgres_page_group") if self.dialect == "postgres" else None
        select = self.entity["select"]
        source = self.entity["from"]
        order = self.entity["order"]
        projection = (
            f"{select}, {self._hit(pattern)} AS hit_0, "
            f"{self._value([pattern])} AS matched_field_value"
        )
        if group_key:
            # The first sort key is non-null. Each matching key contributes
            # at least one result, so the first N keys cover the first N rows,
            # including duplicate names. Keep the window off the wide rows.
            grouped_source, grouped_where = self._group_source(pattern, group_key)
            groups = (
                f"SELECT {group_key} AS sort_key, SUM(COUNT(*)) OVER () AS matched_total "
                f"FROM {grouped_source} WHERE {grouped_where} "
                f"GROUP BY {group_key} ORDER BY {group_key} LIMIT ?"
            )
            self.params.append(limit)
            source = f"({groups}) grouped JOIN {source} ON {group_key} = grouped.sort_key"
            total = "grouped.matched_total"
        else:
            total = "COUNT(*) OVER () AS matched_total"
        start = len(self.params)
        where = self._where([pattern])
        sql = (
            f"SELECT {projection}, {total} FROM {self._with_masks(source, start)} "
            f"WHERE {where} ORDER BY {order} LIMIT ?"
        )
        self.params.append(limit)
        return sql, self.params

    def _with_masks(self, source, start=None):
        if not self.mask_patterns:
            return source
        # One constant row per scope keeps bindings small without a
        # multiply-referenced CTE, which serializes the PG field scan.
        target = "CHAR" if self.dialect == "mysql" else "TEXT"
        masks = ", ".join(f"CAST(? AS {target}) AS rx{i}" for i in self.mask_patterns.values())
        if start is None:
            start = len(self.params)
        self.params[start:start] = self.mask_patterns
        return f"{source} CROSS JOIN (SELECT {masks}) catalog_masks"

    def _expanded_source(self, patterns):
        source = self._with_masks(self.entity["from"])
        if not self.parent_key:
            return source
        spec = self.child
        key = spec["field_key"]
        flags = ", ".join(
            f"MAX(CASE WHEN {self._field_conditions([pattern])} THEN 1 ELSE 0 END) AS f{i}"
            for i, pattern in enumerate(patterns)
        )
        return (
            f"{source} LEFT JOIN (SELECT {key} AS parent_key, {flags} "
            f"FROM {self._with_masks(spec['table'])} WHERE {spec['active_where']} "
            f"AND ({self._field_conditions(patterns)}) "
            f"GROUP BY {key}) evidence ON evidence.parent_key = {self.parent_key}"
        )

    def expanded_page(self, patterns, limit):
        # Aggregate all term flags in one pass over the active children.
        # Each matching parent occurs once, regardless of term overlap.
        hits = [
            f"{self._hit(pattern, field_index=i)} AS hit_{i}"
            for i, pattern in enumerate(patterns)
        ]
        matched = (
            f"SELECT {self.entity['select']}, {', '.join(hits)}, "
            f"{self._value(patterns)} AS matched_field_value, "
            f"ROW_NUMBER() OVER (ORDER BY {self.entity['order']}) AS entity_rank "
            f"FROM {self._expanded_source(patterns)} WHERE {self._where(patterns, expanded=True)}"
        )
        # Include terms whose only hits are off-page or already credited to
        # an earlier term. The label and evidence use the first hit only.
        used = ", ".join(
            f"MAX(ABS(hit_{i})) OVER () AS used_{i}" for i in range(len(patterns))
        )
        priority = " ".join(
            f"WHEN hit_{i} <> 0 THEN {i}" for i in range(len(patterns))
        )
        sql = (
            f"SELECT matched.*, COUNT(*) OVER () AS matched_total, {used} "
            f"FROM ({matched}) matched "
            f"ORDER BY CASE {priority} END, entity_rank LIMIT ?"
        )
        self.params.append(limit)
        return sql, self.params

    def _displayable(self, expressions=None):
        # A source table may match without any displayable field. Discard
        # blank labels before ranking so they cannot consume an evidence slot.
        values = [f"COALESCE({expr}, '')" for expr in (expressions or self.child["display"])]
        if self.dialect == "mysql":
            self.params.append(f"[^{TrimCatalogLabel.spaces}]")
            return f"REGEXP_LIKE(CONCAT({', '.join(values)}), ?)"
        self.params.append(TrimCatalogLabel.spaces)
        text = " || ".join(values)
        if self.dialect == "sqlite":
            # SQLite length(text) stops at NUL, unlike Python str.strip().
            return f"TRIM({text}, ?) <> ''"
        return f"LENGTH(BTRIM({text}, ?)) > 0"

    def _postgres_evidence(self, keys_by_pattern, select, limit):
        # A global window can force a complete hash join of the field
        # catalog for a page of indicators. Let the indexed source lookup
        # stop at the first displayable rows of each requested parent.
        spec = self.child
        page = spec["postgres_evidence"]
        pairs = []
        for pattern, keys in keys_by_pattern.items():
            for key in keys:
                self.params.extend((key, pattern))
                pairs.append("(CAST(? AS BIGINT), CAST(? AS TEXT))")
        start = len(self.params)
        conditions = self._field_conditions([None])
        sql = (
            f"SELECT page.* FROM (VALUES {', '.join(pairs)}) AS chosen(parent_key, term) "
            f"CROSS JOIN LATERAL (SELECT {', '.join(select)}, {page['select']} "
            f"FROM {self._with_masks(spec['table'], start)} WHERE {spec['active_where']} "
            f"AND {spec['field_key']} = chosen.parent_key AND ({conditions}) "
            f"AND {self._displayable()} ORDER BY {spec['order']} LIMIT ?) AS page "
            f"ORDER BY chosen.parent_key, {page['order']}"
        )
        self.params.append(limit)
        return sql, self.params

    def _custom_evidence(self, keys_by_pattern, source, limit, include_field_ids):
        # Keep the exact parent -> child nesting of the recall predicate.
        # Reversing it can bind a bare column to the parent. Joining again
        # on labels or an optional field ID can admit an excluded sibling.
        spec = self.child
        key = spec["row_key"]
        scope = self.entity.get("base_where") or "1 = 1"
        aggregate, array = {
            "sqlite": ("json_group_array", "json_array"),
            "mysql": ("JSON_ARRAYAGG", "JSON_ARRAY"),
        }.get(self.dialect, ("json_agg", "json_build_array"))
        columns = list(spec["display"])
        if include_field_ids and spec.get("field_id"):
            columns.append(spec["field_id"])
        aliases = [f"value_{i}" for i in range(len(columns))]
        names = ", ".join(aliases)
        displayable = self._displayable(aliases[:len(spec["display"])])
        # Only the authorized, ordered top N rows enter the aggregate.
        # Give the derived columns names even for aliased display expressions.
        packed = (
            f"WITH candidates({names}, pos) AS (SELECT {', '.join(columns)}, "
            f"ROW_NUMBER() OVER (ORDER BY {spec['order']}) "
            f"{source} AND ({spec['asset_ref']})), "
            f"page AS (SELECT * FROM candidates WHERE {displayable} ORDER BY pos LIMIT ?) "
            f"SELECT {aggregate}({array}(pos, {names})) FROM page"
        )
        if self.dialect not in ("sqlite", "mysql"):
            # JDBC need not expose vendor JSON objects as Python values.
            packed = f"CAST(({packed}) AS TEXT)"
        keys = [item for items in keys_by_pattern.values() for item in items]
        self.params.extend([limit, *keys])
        return (
            f"SELECT owners.{key}, owners.evidence_rows FROM (SELECT {self.entity['select']}, "
            f"({packed}) AS evidence_rows FROM {self.entity['from']} WHERE ({scope})) owners "
            f"WHERE owners.{key} IN ({', '.join('?' for _ in keys)})",
            self.params,
        )

    def evidence_rows(self, rows):
        if self.parent_key:
            yield from rows
            return
        spec = self.child
        # Display entries are simple column names, qualified names or aliases.
        names = [column.split()[-1].split(".")[-1].strip('`"') for column in spec["display"]]
        names.append("matched_field_id")
        for row in rows:
            values = row["evidence_rows"]
            if isinstance(values, (str, bytes)):
                values = json.loads(values)
            # Aggregates need not preserve input order. Restore only the
            # bounded page, using the database's original sort positions.
            for _, *cells in sorted(values or [], key=lambda item: item[0]):
                yield {spec["row_key"]: row[spec["row_key"]], **dict(zip(names, cells))}

    def evidence(self, keys_by_pattern, *, include_field_ids):
        spec = self.child
        key = spec["field_key"]
        limit = int(spec.get("max_fields") or 1)
        select = [key, *spec["display"]]
        if include_field_ids and spec.get("field_id"):
            select.append(f"{spec['field_id']} AS matched_field_id")
        key_count = sum(map(len, keys_by_pattern.values()))
        if (
            self.dialect == "postgres" and self.parent_key
            and key_count > 1 and spec.get("postgres_evidence")
        ):
            return self._postgres_evidence(keys_by_pattern, select, limit)
        parts = []
        for pattern, keys in keys_by_pattern.items():
            placeholders = ", ".join("?" for _ in keys)
            self.params.extend(keys)
            parts.append(
                f"({key} IN ({placeholders}) AND ({self._field_conditions([pattern])}))"
            )
        source = (
            f"FROM {self._with_masks(spec['table'], 0)} WHERE {spec['active_where']} AND ({' OR '.join(parts)})"
        )
        if not self.parent_key:
            return self._custom_evidence(keys_by_pattern, source, limit, include_field_ids)
        if spec.get("require_display"):
            source += f" AND {self._displayable()}"
        self.params.append(limit)
        projection = ", ".join(select)
        if key_count == 1:
            sql = f"SELECT {projection} {source} ORDER BY {spec['order']} LIMIT ?"
        else:
            sql = (
                f"SELECT * FROM (SELECT {projection}, "
                f"ROW_NUMBER() OVER (PARTITION BY {key} ORDER BY {spec['order']}) AS evidence_rank "
                f"{source}) ranked WHERE evidence_rank <= ? "
                f"ORDER BY {spec['row_key']}, evidence_rank"
            )
        return sql, self.params
