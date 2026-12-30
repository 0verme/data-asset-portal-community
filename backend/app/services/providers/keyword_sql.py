"""Bound keyword pages for the registered portal entities.

Only registered SQL expressions are interpolated. Patterns, keys and limits
are positional arguments, in the same order as the generated clauses.
"""

from __future__ import annotations

from ...db.catalog_labels import TrimCatalogLabel
from ...security.public_field_policy import public_field_class_visible


def _visible_matchers(spec, profile):
    return [
        column for column in spec["matchers"]
        if public_field_class_visible(column.get("class"), profile)
    ]


class KeywordSQL:
    def __init__(self, entity, profile, escape):
        self.entity = entity
        self.columns = _visible_matchers(entity, profile)
        self.child = entity.get("field_match")
        self.fields = _visible_matchers(self.child, profile) if self.child else []
        self.escape = escape
        self.params = []

    def _match(self, column, pattern):
        # The registry declares textual matchers. In particular, MySQL does
        # not support the previous CAST(... AS TEXT).
        self.params.extend((pattern, self.escape))
        return f"LOWER(COALESCE({column['expr']}, '')) LIKE ? ESCAPE ?"

    def _field_conditions(self, patterns):
        return " OR ".join(
            self._match(column, pattern) for column in self.fields for pattern in patterns
        )

    def _exists(self, patterns):
        spec = self.child
        return (
            f"EXISTS (SELECT 1 FROM {spec['table']} "
            f"WHERE {spec['asset_ref']} AND {spec['active_where']} "
            f"AND ({self._field_conditions(patterns)}))"
        )

    def _where(self, patterns):
        conditions = [
            self._match(column, pattern) for column in self.columns for pattern in patterns
        ]
        if self.fields:
            conditions.append(self._exists(patterns))
        scope = self.entity.get("base_where")
        matches = " OR ".join(conditions) or "1 = 0"
        return f"({scope}) AND ({matches})" if scope else f"({matches})"

    def _value(self, patterns):
        branches = [
            f"WHEN {self._match(column, pattern)} THEN {column['expr']}"
            for pattern in patterns for column in self.columns
        ]
        return "CASE " + " ".join(branches) + " ELSE '' END" if branches else "''"

    def _hit(self, pattern, *, check_fields):
        # Positive = first matching parent column. An expansion also needs
        # to distinguish a field-only match (-1) from a miss (0).
        branches = [
            f"WHEN {self._match(column, pattern)} THEN {index}"
            for index, column in enumerate(self.columns, 1)
        ]
        if check_fields and self.fields:
            branches.append(f"WHEN {self._exists([pattern])} THEN -1")
        return "CASE " + " ".join(branches) + " ELSE 0 END" if branches else "0"

    def page(self, pattern, limit, *, group_key=None):
        select = self.entity["select"]
        source = self.entity["from"]
        order = self.entity["order"]
        projection = (
            f"{select}, {self._hit(pattern, check_fields=False)} AS hit_0, "
            f"{self._value([pattern])} AS matched_field_value"
        )
        if group_key:
            # The first sort key is non-null. Each matching key contributes
            # at least one result, so the first N keys cover the first N rows,
            # including duplicate names. Keep the window off the wide rows.
            groups = (
                f"SELECT {group_key} AS sort_key, SUM(COUNT(*)) OVER () AS matched_total "
                f"FROM {source} WHERE {self._where([pattern])} "
                f"GROUP BY {group_key} ORDER BY {group_key} LIMIT ?"
            )
            self.params.append(limit)
            page = (
                f"SELECT {projection}, grouped.matched_total "
                f"FROM ({groups}) grouped JOIN {source} ON {group_key} = grouped.sort_key "
            )
        else:
            page = f"SELECT {projection}, COUNT(*) OVER () AS matched_total FROM {source} "
        sql = f"{page}WHERE {self._where([pattern])} ORDER BY {order} LIMIT ?"
        self.params.append(limit)
        return sql, self.params

    def expanded_page(self, patterns, limit):
        # Filter once per entity, including just one child EXISTS on misses.
        # Each matching parent occurs once, regardless of term overlap.
        hits = [
            f"{self._hit(pattern, check_fields=True)} AS hit_{i}"
            for i, pattern in enumerate(patterns)
        ]
        matched = (
            f"SELECT {self.entity['select']}, {', '.join(hits)}, "
            f"{self._value(patterns)} AS matched_field_value, "
            f"ROW_NUMBER() OVER (ORDER BY {self.entity['order']}) AS entity_rank "
            f"FROM {self.entity['from']} WHERE {self._where(patterns)}"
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

    def _displayable(self, dialect):
        # A source table may match without any displayable field. Discard
        # blank labels before ranking so they cannot consume an evidence slot.
        values = [f"COALESCE({expr}, '')" for expr in self.child["display"]]
        if dialect == "mysql":
            self.params.append(f"[^{TrimCatalogLabel.spaces}]")
            return f"REGEXP_LIKE(CONCAT({', '.join(values)}), ?)"
        self.params.append(TrimCatalogLabel.spaces)
        trim = "TRIM" if dialect == "sqlite" else "BTRIM"
        return f"LENGTH({trim}({' || '.join(values)}, ?)) > 0"

    def evidence(self, keys_by_pattern, *, include_field_ids, dialect):
        spec = self.child
        key = spec["field_key"]
        limit = int(spec.get("max_fields") or 1)
        select = [key, *spec["display"]]
        if include_field_ids and spec.get("field_id"):
            select.append(f"{spec['field_id']} AS matched_field_id")
        parts = []
        for pattern, keys in keys_by_pattern.items():
            placeholders = ", ".join("?" for _ in keys)
            self.params.extend(keys)
            parts.append(
                f"({key} IN ({placeholders}) AND ({self._field_conditions([pattern])}))"
            )
        source = (
            f"FROM {spec['table']} WHERE {spec['active_where']} AND ({' OR '.join(parts)})"
        )
        if spec.get("require_display"):
            source += f" AND {self._displayable(dialect)}"
        self.params.append(limit)
        projection = ", ".join(select)
        if sum(map(len, keys_by_pattern.values())) == 1:
            sql = f"SELECT {projection} {source} ORDER BY {spec['order']} LIMIT ?"
        else:
            sql = (
                f"SELECT * FROM (SELECT {projection}, "
                f"ROW_NUMBER() OVER (PARTITION BY {key} ORDER BY {spec['order']}) AS evidence_rank "
                f"{source}) ranked WHERE evidence_rank <= ? "
                f"ORDER BY {spec['row_key']}, evidence_rank"
            )
        return sql, self.params
