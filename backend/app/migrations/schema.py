"""Baseline initialization, schema reflection, drift comparison and stamping."""

from __future__ import annotations

import re
from collections.abc import Iterable
from dataclasses import dataclass, field
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import TYPE_CHECKING, Any

from ..db.providers import LOGICAL_SCHEMA, gaussdb_schema_sql_identifier
from ..db.registry import get_provider
from ..db.write_target import resolve_write_target

if TYPE_CHECKING:
    from .registered_schema import SQLiteRegistration

BASELINE_REVISION = "0001_baseline"
SUPPORTED_DIALECTS = ("sqlite", "postgresql", "mysql", "dws")
CANONICAL_BASELINE_SCHEMAS = ("dap", "dwp", LOGICAL_SCHEMA)
# This nonstandard GaussDB/DWS history table is outside the canonical baseline.
# Preserve it without treating its presence as application-schema drift.
DWS_PRESERVED_EXTERNAL_TABLES = frozenset({"p_recv_ops_mapping"})

# SQLite 0017 created this table with SQLAlchemy types when it was absent.
_SQLITE_0017_SOURCE_TABLE = "p_indicator_source"
_SQLITE_0017_SOURCE_TYPES = {
    "created_at": ("TIMESTAMP", "DATETIME"),
    "created_by": ("TEXT", "VARCHAR(64)"),
    "is_deleted": ("TEXT", "VARCHAR(1)"),
    "updated_at": ("TIMESTAMP", "DATETIME"),
    "updated_by": ("TEXT", "VARCHAR(64)"),
}
# The reflected model omits details such as rowid and index collation. Require
# the historical table and index definitions before accepting the type drift.
_SQLITE_0017_SOURCE_DDL = (
    "CREATE TABLE p_indicator_source ( "
    "source_pk INTEGER NOT NULL, indicator_pk INTEGER NOT NULL, "
    "source_asset_id INTEGER, source_field_id INTEGER, "
    "source_order INTEGER DEFAULT 0 NOT NULL, is_deleted VARCHAR(1) DEFAULT 'N' NOT NULL, "
    "created_by VARCHAR(64) DEFAULT 'system' NOT NULL, "
    "created_at DATETIME DEFAULT CURRENT_TIMESTAMP NOT NULL, "
    "updated_by VARCHAR(64) DEFAULT 'system' NOT NULL, "
    "updated_at DATETIME DEFAULT CURRENT_TIMESTAMP NOT NULL, "
    "CONSTRAINT pk_p_indicator_source PRIMARY KEY (source_pk) )",
    "CREATE INDEX idx_p_indicator_source_lookup ON p_indicator_source "
    "(indicator_pk, is_deleted, source_order)",
)


class EmptyRevisionLedgerError(RuntimeError):
    """The ledger table exists but has no recorded revision."""


SCHEMA_ROOT = Path(__file__).resolve().parents[2] / "schema"
TABLE_RE = re.compile(
    r"CREATE\s+TABLE\s+IF\s+NOT\s+EXISTS\s+(?:(?:dap|dwp|__app__)\.)?([A-Za-z0-9_]+)",
    re.I,
)
CREATE_TABLE_RE = re.compile(
    r"CREATE\s+TABLE\s+IF\s+NOT\s+EXISTS\s+"
    r"(?:(?:[A-Za-z0-9_\"`]+)\.)?(?P<table>[A-Za-z0-9_\"`]+)\s*\(",
    re.I,
)


@dataclass(frozen=True)
class ForeignKeySpec:
    columns: tuple[str, ...]
    referenced_table: str
    referenced_columns: tuple[str, ...]
    on_delete: str | None = None


@dataclass
class ColumnSpec:
    name: str
    type_name: str
    nullable: bool
    default: str | None
    primary_key: bool = False
    generated_by_default: bool = False


@dataclass
class IndexSpec:
    name: str
    columns: tuple[str, ...]
    unique: bool = False
    # Dialect metadata is checked only for the lookup prefix. Trailing
    # covering columns can legitimately have different collations.
    lookup_keys: tuple[bool, ...] = field(default=(), compare=False)

    # SQLite rowid and InnoDB secondary keys can already order tied timestamps.
    # Keep columns verbatim for exact checks of a reserved index name.
    implicit_id: bool = field(default=False, compare=False)

    def supports_lookup(self, columns: tuple[str, ...]) -> bool:
        keys = self.columns + ("id",) if self.implicit_id else self.columns
        return keys[:len(columns)] == columns and all(self.lookup_keys[:len(columns)])


@dataclass
class TableSpec:
    name: str
    columns: dict[str, ColumnSpec] = field(default_factory=dict)
    primary_key: tuple[str, ...] = ()
    unique_constraints: set[tuple[str, ...]] = field(default_factory=set)
    foreign_keys: set[ForeignKeySpec] = field(default_factory=set)
    indexes: dict[str, IndexSpec] = field(default_factory=dict)
    # Catalog constraint names are needed by the forward-only DWS adapter to
    # drop a legacy UNIQUE without guessing an auto-generated name.
    unique_constraint_names: dict[tuple[str, ...], str] = field(default_factory=dict)


@dataclass
class SchemaModel:
    tables: dict[str, TableSpec] = field(default_factory=dict)
    # MySQL names indexes per table. Other providers reserve each name
    # throughout the schema, including on tables outside the DAP inventory.
    # None denotes a table, view or other relation sharing this namespace.
    index_owners: dict[str, str | None] = field(default_factory=dict, compare=False, repr=False)


@dataclass(frozen=True)
class ReflectionQuery:
    name: str
    sql: str
    params: tuple[Any, ...] = ()


@dataclass(frozen=True)
class SchemaMismatch:
    table: str
    object_type: str
    object_name: str
    expected: Any
    actual: Any
    reason: str

    def detail(self) -> str:
        return (
            f"table: {self.table}\n"
            f"object: {self.object_type}.{self.object_name}\n"
            f"expected: {self.expected!r}\n"
            f"actual: {self.actual!r}\n"
            f"reason: {self.reason}"
        )


def baseline_path(dialect: str, root: Path = SCHEMA_ROOT) -> Path:
    if dialect not in SUPPORTED_DIALECTS:
        raise ValueError(f"unsupported database dialect: {dialect}")
    path = root / f"{dialect}.sql"
    if not path.is_file():
        raise FileNotFoundError(f"database baseline not found: {path}")
    return path


def baseline_tables(dialect: str, root: Path = SCHEMA_ROOT) -> tuple[str, ...]:
    return tuple(TABLE_RE.findall(baseline_path(dialect, root).read_text(encoding="utf-8")))


def _split_sql_statements(sql: str) -> list[str]:
    """Split the baseline SQL subset without splitting quoted text or comments."""
    statements: list[str] = []
    current: list[str] = []
    quote: str | None = None
    line_comment = False
    block_depth = 0
    dollar_quote: str | None = None
    index = 0
    while index < len(sql):
        character = sql[index]
        pair = sql[index:index + 2]

        if line_comment:
            current.append(character)
            if character == "\n":
                line_comment = False
            index += 1
            continue
        if block_depth:
            if pair == "/*":
                current.extend(pair)
                block_depth += 1
                index += 2
            elif pair == "*/":
                current.extend(pair)
                block_depth -= 1
                index += 2
            else:
                current.append(character)
                index += 1
            continue
        if dollar_quote:
            if sql.startswith(dollar_quote, index):
                current.extend(dollar_quote)
                index += len(dollar_quote)
                dollar_quote = None
            else:
                current.append(character)
                index += 1
            continue
        if quote:
            current.append(character)
            if character == "\\" and quote in {"'", "`"} and index + 1 < len(sql):
                current.append(sql[index + 1])
                index += 2
                continue
            if character == quote:
                if index + 1 < len(sql) and sql[index + 1] == quote:
                    current.append(sql[index + 1])
                    index += 2
                    continue
                quote = None
            index += 1
            continue

        if pair == "--":
            current.extend(pair)
            line_comment = True
            index += 2
        elif pair == "/*":
            current.extend(pair)
            block_depth = 1
            index += 2
        elif character == "$":
            match = re.match(r"\$(?:[A-Za-z_][A-Za-z0-9_]*)?\$", sql[index:])
            if match:
                dollar_quote = match.group(0)
                current.extend(dollar_quote)
                index += len(dollar_quote)
            else:
                current.append(character)
                index += 1
        elif character in "'\"`":
            quote = character
            current.append(character)
            index += 1
        elif character == ";":
            statement = "".join(current).strip()
            if statement:
                statements.append(statement)
            current = []
            index += 1
        else:
            current.append(character)
            index += 1

    if quote or block_depth or dollar_quote:
        raise ValueError("unterminated quote or comment in SQL baseline")
    statement = "".join(current).strip()
    if statement:
        statements.append(statement)
    return statements


def _split_top_level(text: str) -> list[str]:
    parts: list[str] = []
    current: list[str] = []
    depth = 0
    quote: str | None = None
    index = 0
    while index < len(text):
        character = text[index]
        if quote:
            current.append(character)
            if character == quote:
                if index + 1 < len(text) and text[index + 1] == quote:
                    current.append(text[index + 1])
                    index += 1
                else:
                    quote = None
        elif character in "'\"`":
            quote = character
            current.append(character)
        elif character == "(":
            depth += 1
            current.append(character)
        elif character == ")":
            depth -= 1
            current.append(character)
        elif character == "," and depth == 0:
            parts.append("".join(current).strip())
            current = []
        else:
            current.append(character)
        index += 1
    if "".join(current).strip():
        parts.append("".join(current).strip())
    return parts


def _identifier(value: str) -> str:
    return value.strip().strip('"`').lower()


def _identifier_list(value: str) -> tuple[str, ...]:
    return tuple(_identifier(item) for item in _split_top_level(value.strip().strip("()")) if item.strip())


def _table_name(value: str) -> str:
    return _identifier(value.split(".")[-1])


def _find_matching_parenthesis(sql: str, opening: int) -> int:
    depth = 1
    quote: str | None = None
    index = opening + 1
    while index < len(sql):
        character = sql[index]
        if quote:
            if character == quote:
                if index + 1 < len(sql) and sql[index + 1] == quote:
                    index += 1
                else:
                    quote = None
        elif character in "'\"`":
            quote = character
        elif character == "(":
            depth += 1
        elif character == ")":
            depth -= 1
            if depth == 0:
                return index
        index += 1
    raise ValueError("unterminated CREATE TABLE definition in baseline")


def _type_name(declaration: str) -> str:
    declaration = " ".join(declaration.strip().upper().split())
    match = re.match(
        r"(DOUBLE\s+PRECISION|CHARACTER\s+VARYING|CHARACTER|TIMESTAMP(?:\s+WITH(?:OUT)?\s+TIME\s+ZONE)?|"
        r"VARCHAR|CHAR|TEXT|BIGSERIAL|BIGINT|SMALLINT|INTEGER|INT|DECIMAL|NUMERIC|DATETIME|DATE|JSON|BOOLEAN|"
        r"REAL|FLOAT|BLOB)(?:\s*\(([^)]*)\))?",
        declaration,
        re.I,
    )
    if not match:
        return declaration.split()[0] if declaration else "UNKNOWN"
    base = re.sub(r"\s+", " ", match.group(1).upper())
    params = (match.group(2) or "").replace(" ", "")
    aliases = {
        "CHARACTER VARYING": "VARCHAR",
        "CHARACTER": "CHAR",
        "BIGSERIAL": "BIGINT",
        "INT": "INTEGER",
        "NUMERIC": "DECIMAL",
        "DOUBLE PRECISION": "FLOAT",
    }
    base = aliases.get(base, base)
    if base == "TIMESTAMP WITH TIME ZONE" or base == "TIMESTAMP WITHOUT TIME ZONE":
        base = "TIMESTAMP"
    return f"{base}({params})" if params else base


def _default_token(rest: str) -> str | None:
    # GENERATED BY DEFAULT AS IDENTITY is not a column default.
    rest = re.sub(r"\bGENERATED\s+BY\s+DEFAULT\s+AS\s+IDENTITY\b", "", rest, flags=re.I)
    match = re.search(r"\bDEFAULT\s+", rest, re.I)
    if not match:
        return None
    index = match.end()
    while index < len(rest) and rest[index].isspace():
        index += 1
    if index >= len(rest):
        return None
    if rest[index] in "'\"":
        quote = rest[index]
        end = index + 1
        while end < len(rest):
            if rest[end] == quote:
                if end + 1 < len(rest) and rest[end + 1] == quote:
                    end += 2
                    continue
                return rest[index:end + 1]
            end += 1
        return rest[index:]
    if rest[index] == "(":
        end = _find_matching_parenthesis(rest, index)
        return rest[index:end + 1]
    end = index
    while end < len(rest) and not rest[end].isspace():
        end += 1
    return rest[index:end]


def normalize_default(
    value: Any,
    type_name: str | None = None,
    *,
    db_type: str | None = None,
) -> str | None:
    """Normalize only known-equivalent default forms for the target dialect."""
    if value is None:
        return None
    expression = str(value).strip()
    while expression.startswith("(") and expression.endswith(")"):
        try:
            if _find_matching_parenthesis(expression, 0) != len(expression) - 1:
                break
        except ValueError:
            break
        expression = expression[1:-1].strip()
    expression = re.sub(r"::[A-Za-z0-9_ .\[\]]+$", "", expression).strip()
    while expression.startswith("(") and expression.endswith(")"):
        try:
            if _find_matching_parenthesis(expression, 0) != len(expression) - 1:
                break
        except ValueError:
            break
        expression = expression[1:-1].strip()
    upper = expression.upper()
    if upper == "NULL":
        return None
    if upper in {"CURRENT_TIMESTAMP", "CURRENT_TIMESTAMP()", "NOW()", "CURRENT_DATE", "CURRENT_DATE()"}:
        return "CURRENT_TIMESTAMP" if upper.startswith(("CURRENT_TIMESTAMP", "NOW")) else "CURRENT_DATE"
    if (
        db_type == "gaussdb"
        and type_name is not None
        and type_name.upper().startswith("TIMESTAMP")
        and re.fullmatch(r"PG_SYSTIMESTAMP\s*\(\s*\)", upper)
    ):
        # GaussDB 8.1.3 exposes this equivalent timestamp default through its
        # catalog even when the canonical DDL uses CURRENT_TIMESTAMP. Keep the
        # exception dialect- and type-specific; other defaults still compare
        # strictly.
        return "CURRENT_TIMESTAMP"
    if len(expression) >= 2 and expression[0] == expression[-1] and expression[0] in "'\"":
        expression = expression[1:-1].replace(expression[0] * 2, expression[0])
    elif type_name and type_name.startswith(("CHAR", "VARCHAR", "TEXT")):
        # MySQL information_schema returns character defaults without quotes.
        expression = expression.strip("'")
    if type_name and type_name in {"INTEGER", "BIGINT", "SMALLINT", "DECIMAL", "FLOAT"}:
        try:
            number = Decimal(expression)
            return format(number.normalize(), "f")
        except (InvalidOperation, ValueError):
            pass
    return expression


def _is_sequence_default(value: Any) -> bool:
    if value is None:
        return False
    return bool(
        re.fullmatch(
            r"\s*nextval\s*\(\s*'(?:''|[^'])*'\s*(?:::\s*regclass)?\s*\)"
            r"\s*(?:::\s*(?:bigint|int8))?\s*",
            str(value),
            re.I,
        )
    )


def _normalize_reflected_column_default(
    value: Any,
    type_name: str,
    *,
    db_type: str,
    expected_column: ColumnSpec | None,
) -> str | None:
    if (
        db_type == "gaussdb"
        and expected_column is not None
        and expected_column.generated_by_default
        and _is_sequence_default(value)
    ):
        return None
    return normalize_default(value, type_name, db_type=db_type)


def _foreign_key_from_text(text: str) -> ForeignKeySpec | None:
    match = re.search(
        r"FOREIGN\s+KEY\s*\((?P<columns>[^)]*)\)\s+REFERENCES\s+"
        r"(?P<table>[A-Za-z0-9_\"`.]+)\s*\((?P<ref>[^)]*)\)(?P<actions>.*)",
        text,
        re.I | re.S,
    )
    if not match:
        return None
    delete_match = re.search(r"ON\s+DELETE\s+([A-Za-z ]+?)(?:\s+ON\s+UPDATE|$)", match.group("actions"), re.I)
    on_delete = " ".join(delete_match.group(1).upper().split()) if delete_match else None
    return ForeignKeySpec(
        _identifier_list(match.group("columns")),
        _table_name(match.group("table")),
        _identifier_list(match.group("ref")),
        on_delete,
    )


def _add_constraint(table: TableSpec, definition: str):
    normalized = " ".join(definition.split())
    upper = normalized.upper()
    if upper.startswith("CONSTRAINT "):
        normalized = normalized.split(None, 2)[-1] if len(normalized.split(None, 2)) == 3 else ""
        upper = normalized.upper()
    if upper.startswith("PRIMARY KEY"):
        table.primary_key = _identifier_list(normalized[normalized.find("("):])
        for column_name in table.primary_key:
            if column_name in table.columns:
                table.columns[column_name].primary_key = True
                table.columns[column_name].nullable = False
    elif upper.startswith("UNIQUE"):
        columns_start = normalized.find("(")
        if columns_start >= 0:
            table.unique_constraints.add(_identifier_list(normalized[columns_start:]))
    elif "FOREIGN KEY" in upper:
        foreign_key = _foreign_key_from_text(normalized)
        if foreign_key:
            table.foreign_keys.add(foreign_key)


def _parse_baseline_schema(dialect: str, root: Path) -> SchemaModel:
    sql = baseline_path(dialect, root).read_text(encoding="utf-8")
    model = SchemaModel()
    for match in CREATE_TABLE_RE.finditer(sql):
        table = TableSpec(_identifier(match.group("table")))
        closing = _find_matching_parenthesis(sql, match.end() - 1)
        for definition in _split_top_level(sql[match.end():closing]):
            if not definition:
                continue
            normalized = " ".join(definition.split())
            upper = normalized.upper()
            if re.match(r"(?:CONSTRAINT|PRIMARY KEY|UNIQUE|CHECK|FOREIGN KEY)\b", upper):
                _add_constraint(table, normalized)
                continue
            column_match = re.match(r"(?P<name>[A-Za-z0-9_\"`]+)\s+(?P<rest>.+)", normalized, re.S)
            if not column_match:
                continue
            name = _identifier(column_match.group("name"))
            rest = column_match.group("rest")
            type_name = _type_name(rest)
            primary = bool(re.search(r"\bPRIMARY\s+KEY\b", rest, re.I))
            column = ColumnSpec(
                name=name,
                type_name=type_name,
                nullable=not bool(re.search(r"\bNOT\s+NULL\b", rest, re.I)) and not primary,
                default=normalize_default(_default_token(rest), type_name),
                primary_key=primary,
                generated_by_default=(
                    bool(re.match(r"\s*BIGSERIAL\b", rest, re.I))
                    or bool(re.search(r"\bGENERATED\s+BY\s+DEFAULT\s+AS\s+IDENTITY\b", rest, re.I))
                ),
            )
            table.columns[name] = column
            if primary:
                table.primary_key = (name,)
            if re.search(r"\bUNIQUE\b", rest, re.I):
                table.unique_constraints.add((name,))
            foreign_key = _foreign_key_from_text(rest)
            if foreign_key:
                table.foreign_keys.add(foreign_key)
        model.tables[table.name] = table

    for statement in _split_sql_statements(sql):
        index_match = re.search(
            r"CREATE\s+(?P<unique>UNIQUE\s+)?INDEX\s+(?:IF\s+NOT\s+EXISTS\s+)?"
            r"(?P<name>[A-Za-z0-9_\"`.]+)\s+ON\s+(?P<table>[A-Za-z0-9_\"`.]+)\s*"
            r"\((?P<columns>[^)]*)\)", statement, re.I | re.S,
        )
        if index_match:
            table = model.tables.get(_table_name(index_match.group("table")))
            if table:
                name = _table_name(index_match.group("name"))
                table.indexes[name] = IndexSpec(
                    name=name,
                    columns=_identifier_list(index_match.group("columns")),
                    unique=bool(index_match.group("unique")),
                )
        alter_match = re.search(
            r"ALTER\s+TABLE\s+(?P<table>[A-Za-z0-9_\"`.]+)\s+ADD\s+"
            r"(?:CONSTRAINT\s+[A-Za-z0-9_\"`]+\s+)?(?P<constraint>.+)",
            statement,
            re.I | re.S,
        )
        if alter_match:
            table = model.tables.get(_table_name(alter_match.group("table")))
            if table:
                _add_constraint(table, alter_match.group("constraint"))
    return model


def baseline_schema(dialect: str, root: Path = SCHEMA_ROOT) -> SchemaModel:
    return _parse_baseline_schema(dialect, root)


def baseline_columns(dialect: str, root: Path = SCHEMA_ROOT) -> dict[str, set[str]]:
    return {name: set(table.columns) for name, table in baseline_schema(dialect, root).tables.items()}


def baseline_table_statements(
    dialect: str, tables: tuple[str, ...] | list[str] | set[str], root: Path = SCHEMA_ROOT,
    *, defer_lookups: bool = False,
) -> tuple[str, ...]:
    """Return canonical baseline DDL for *tables* and their explicit indexes.

    Only ``CREATE TABLE`` and ``CREATE INDEX`` statements are returned; schema
    creation, ``ALTER TABLE`` and unrelated objects are intentionally excluded.
    The DWS adapters use this to create missing module tables with the exact
    distribution/constraint contract of the canonical baseline instead of
    duplicating historical DDL.
    """
    wanted = {name.lower() for name in tables}
    statements: list[str] = []
    for statement in _split_sql_statements(baseline_path(dialect, root).read_text(encoding="utf-8")):
        table_match = CREATE_TABLE_RE.search(statement)
        if table_match:
            if _identifier(table_match.group("table")) in wanted:
                statements.append(statement)
            continue
        index_match = re.search(
            r"CREATE\s+(?:UNIQUE\s+)?INDEX\s+(?:IF\s+NOT\s+EXISTS\s+)?"
            r"(?P<index>[A-Za-z0-9_\"`.]+)\s+ON\s+(?P<table>[A-Za-z0-9_\"`.]+)",
            statement,
            re.I,
        )
        if index_match and _table_name(index_match.group("table")) in wanted:
            key = (_table_name(index_match.group("table")), _table_name(index_match.group("index")))
            if not (defer_lookups and key in LOOKUP_INDEXES):
                statements.append(statement)
    return tuple(statements)


def verify_baselines(root: Path = SCHEMA_ROOT) -> tuple[str, ...]:
    expected = None
    for dialect in SUPPORTED_DIALECTS:
        names = set(baseline_tables(dialect, root))
        if expected is None:
            expected = names
        elif names != expected:
            missing = sorted(expected - names)
            extra = sorted(names - expected)
            raise ValueError(f"baseline schema mismatch for {dialect}: missing={missing}, extra={extra}")
    return tuple(sorted(expected or ()))


def _dws_schema(config: dict) -> str:
    provider = get_provider(config["type"])
    if provider.name != "gaussdb":
        raise ValueError("DWS migration requires a GaussDB profile")
    return provider.physical_schema(config)


def _profile_schema(config: dict) -> str:
    """Resolve the schema used by migration DDL, ledger, and reflection."""
    provider = get_provider(config["type"])
    if provider.name == "postgres":
        normalized = dict(config)
        normalized["type"] = "postgres"
        return resolve_write_target(normalized).schema or ""
    return provider.physical_schema(config)


def _prefix(config: dict) -> str:
    provider = get_provider(config["type"])
    schema = _profile_schema(config)
    if provider.name == "gaussdb":
        schema = gaussdb_schema_sql_identifier(schema)
    return f"{schema}." if schema else ""


def _canonical_schema_sets(
    canonical_schema: str | Iterable[str],
) -> tuple[frozenset[str], frozenset[str]]:
    if isinstance(canonical_schema, str):
        values = (canonical_schema,)
    else:
        values = tuple(canonical_schema)
    if not values or any(not isinstance(item, str) or not item for item in values):
        raise ValueError("canonical_schema must contain at least one non-empty schema identifier")
    return frozenset(values), frozenset(item.lower() for item in values)


def _render_schema_qualified_identifiers(
    sql: str,
    canonical_schema: str | Iterable[str],
    target_schema: str,
    *,
    rewrite_schema_declaration: bool = False,
) -> str:
    """Map schema identifier tokens, leaving literals and comments intact."""
    rendered: list[str] = []
    exact_schemas, lower_schemas = _canonical_schema_sets(canonical_schema)
    target = gaussdb_schema_sql_identifier(target_schema)
    previous_words: list[str] = []
    index = 0
    while index < len(sql):
        pair = sql[index:index + 2]
        character = sql[index]

        if pair == "--":
            end = sql.find("\n", index)
            if end < 0:
                rendered.append(sql[index:])
                break
            rendered.append(sql[index:end + 1])
            index = end + 1
            continue
        if pair == "/*":
            depth = 1
            end = index + 2
            while end < len(sql) and depth:
                nested = sql[end:end + 2]
                if nested == "/*":
                    depth += 1
                    end += 2
                elif nested == "*/":
                    depth -= 1
                    end += 2
                else:
                    end += 1
            rendered.append(sql[index:end])
            index = end
            continue
        if character == "$":
            match = re.match(r"\$(?:[A-Za-z_][A-Za-z0-9_]*)?\$", sql[index:])
            if match:
                delimiter = match.group(0)
                close = sql.find(delimiter, index + len(delimiter))
                end = len(sql) if close < 0 else close + len(delimiter)
                rendered.append(sql[index:end])
                previous_words.clear()
                index = end
                continue
        if character == "'":
            end = index + 1
            while end < len(sql):
                if sql[end] == "\\" and end + 1 < len(sql):
                    end += 2
                elif sql[end] == "'":
                    if end + 1 < len(sql) and sql[end + 1] == "'":
                        end += 2
                    else:
                        end += 1
                        break
                else:
                    end += 1
            rendered.append(sql[index:end])
            previous_words.clear()
            index = end
            continue
        if character == '"':
            end = index + 1
            identifier: list[str] = []
            while end < len(sql):
                if sql[end] == '"':
                    if end + 1 < len(sql) and sql[end + 1] == '"':
                        identifier.append('"')
                        end += 2
                    else:
                        end += 1
                        break
                else:
                    identifier.append(sql[end])
                    end += 1
            after = end
            while after < len(sql) and sql[after].isspace():
                after += 1
            quoted_value = "".join(identifier)
            is_schema_declaration = rewrite_schema_declaration and (
                previous_words[-2:] == ["CREATE", "SCHEMA"]
                or previous_words[-5:] == ["CREATE", "SCHEMA", "IF", "NOT", "EXISTS"]
            )
            if is_schema_declaration and quoted_value in exact_schemas:
                rendered.append(target)
                previous_words.clear()
                index = end
            elif (
                quoted_value in exact_schemas
                and after < len(sql)
                and sql[after] == "."
            ):
                rendered.append(target + sql[end:after + 1])
                previous_words.clear()
                index = after + 1
            else:
                rendered.append(sql[index:end])
                previous_words.clear()
                index = end
            continue
        if character == "`":
            end = index + 1
            while end < len(sql):
                if sql[end] == "`":
                    if end + 1 < len(sql) and sql[end + 1] == "`":
                        end += 2
                    else:
                        end += 1
                        break
                else:
                    end += 1
            rendered.append(sql[index:end])
            previous_words.clear()
            index = end
            continue

        if character.isspace():
            rendered.append(character)
            index += 1
            continue

        match = re.match(r"[A-Za-z_][A-Za-z0-9_$]*", sql[index:])
        if match:
            token = match.group(0)
            end = index + len(token)
            after = end
            while after < len(sql) and sql[after].isspace():
                after += 1
            is_schema = token.lower() in lower_schemas
            is_schema_declaration = rewrite_schema_declaration and (
                previous_words[-2:] == ["CREATE", "SCHEMA"]
                or previous_words[-5:] == ["CREATE", "SCHEMA", "IF", "NOT", "EXISTS"]
            )
            if is_schema and after < len(sql) and sql[after] == ".":
                rendered.append(target + sql[end:after + 1])
                previous_words.clear()
                index = after + 1
            elif is_schema and is_schema_declaration:
                rendered.append(target)
                previous_words.clear()
                index = end
            else:
                rendered.append(token)
                previous_words.append(token.upper())
                if len(previous_words) > 5:
                    previous_words.pop(0)
                index = end
            continue

        rendered.append(character)
        previous_words.clear()
        index += 1
    return "".join(rendered)


def render_baseline_for_profile(
    config: dict, dialect: str, root: Path = SCHEMA_ROOT
) -> str:
    """Render a canonical baseline for a profile without rewriting SQL values."""
    sql = baseline_path(dialect, root).read_text(encoding="utf-8")
    if dialect == "dws":
        schema = _dws_schema(config)
        return _render_schema_qualified_identifiers(
            sql, CANONICAL_BASELINE_SCHEMAS, schema
        )
    if dialect == "postgresql":
        provider = get_provider(config["type"])
        if provider.name != "postgres":
            raise ValueError("PostgreSQL baseline requires a PostgreSQL profile")
        schema = _profile_schema(config)
        return _render_schema_qualified_identifiers(
            sql, CANONICAL_BASELINE_SCHEMAS, schema, rewrite_schema_declaration=True
        )
    return sql


def _execute(connection, sql: str, *, split: bool):
    cursor = connection.cursor()
    try:
        statements = _split_sql_statements(sql) if split else (sql,)
        for statement in statements:
            if statement.strip():
                cursor.execute(statement)
    finally:
        cursor.close()


def _ledger_exists(connection, config: dict) -> bool:
    provider = get_provider(config["type"])
    schema = (
        _profile_schema(config)
        if provider.name not in {"sqlite", "mysql"}
        else ""
    )
    cursor = connection.cursor()
    try:
        if provider.name == "sqlite":
            cursor.execute(
                "SELECT 1 FROM dwp.sqlite_master "
                "WHERE type = 'table' AND name = 'alembic_version'"
            )
        elif provider.name == "mysql":
            cursor.execute(
                "SELECT 1 FROM information_schema.tables "
                f"WHERE table_schema = DATABASE() AND table_name = {provider.placeholder}",
                ("alembic_version",),
            )
        else:
            if not schema:
                raise ValueError("database profile requires a physical schema for migration checks")
            cursor.execute(
                "SELECT 1 FROM information_schema.tables "
                f"WHERE table_schema = {provider.placeholder} "
                f"AND table_name = {provider.placeholder}",
                (schema, "alembic_version"),
            )
        return cursor.fetchone() is not None
    finally:
        cursor.close()


def current_revision(connection, config: dict) -> str | None:
    if not _ledger_exists(connection, config):
        return None

    cursor = connection.cursor()
    try:
        cursor.execute(f"SELECT version_num FROM {_prefix(config)}alembic_version")
        rows = cursor.fetchall()
        if not rows:
            raise EmptyRevisionLedgerError(
                "alembic_version must contain exactly one revision; found 0 rows"
            )
        if len(rows) != 1:
            raise RuntimeError(
                "alembic_version must contain exactly one revision; "
                f"found {len(rows)} rows"
            )
        revision = rows[0][0]
        if revision is None or not str(revision).strip():
            raise RuntimeError("alembic_version contains an empty revision")
        return str(revision)
    finally:
        cursor.close()


def _assert_dws_schema_exists(connection, config: dict):
    schema = _dws_schema(config)
    cursor = connection.cursor()
    try:
        cursor.execute(
            "SELECT 1 FROM information_schema.schemata WHERE schema_name = ?",
            (schema,),
        )
        exists = cursor.fetchone() is not None
    finally:
        cursor.close()
    if not exists:
        raise RuntimeError(
            f"target schema '{schema}' does not exist; create it before applying migrations"
        )


def _has_user_tables(connection, config: dict) -> bool:
    db_type = config["type"]
    provider = get_provider(db_type)
    schema = (
        _profile_schema(config)
        if provider.name not in {"sqlite", "mysql"}
        else ""
    )
    cursor = connection.cursor()
    try:
        if db_type == "sqlite":
            cursor.execute(
                "SELECT 1 FROM dwp.sqlite_master WHERE type='table' "
                "AND name <> 'alembic_version' LIMIT 1"
            )
        elif db_type == "mysql":
            cursor.execute(
                "SELECT 1 FROM information_schema.tables WHERE table_schema = DATABASE() "
                "AND table_name <> 'alembic_version' LIMIT 1"
            )
        else:
            if not schema:
                raise ValueError("database profile requires a physical schema for migration checks")
            placeholder = provider.placeholder
            cursor.execute(
                "SELECT 1 FROM information_schema.tables WHERE table_schema = " + placeholder
                + " AND table_name <> 'alembic_version' LIMIT 1",
                (schema,),
            )
        return cursor.fetchone() is not None
    finally:
        cursor.close()


def stamp_revision(connection, config: dict, revision: str) -> None:
    """Record *revision* as the last fully verified logical revision."""
    _stamp(connection, config, revision)


def _stamp(connection, config: dict, revision: str = BASELINE_REVISION):
    prefix = _prefix(config)
    provider = get_provider(config["type"])
    placeholder = provider.placeholder
    ledger = f"{prefix}alembic_version"
    _execute(
        connection,
        f"CREATE TABLE IF NOT EXISTS {ledger} "
        "(version_num VARCHAR(32) NOT NULL PRIMARY KEY)",
        split=False,
    )
    cursor = connection.cursor()
    try:
        cursor.execute(f"SELECT version_num FROM {ledger}")
        rows = cursor.fetchall()
        if len(rows) > 1:
            raise RuntimeError(
                "alembic_version must contain at most one revision before stamping; "
                f"found {len(rows)} rows"
            )
        if not rows:
            cursor.execute(
                f"INSERT INTO {ledger} (version_num) VALUES ({placeholder})",
                (revision,),
            )
        else:
            current = rows[0][0]
            if current is None or not str(current).strip():
                raise RuntimeError("alembic_version contains an empty revision")
            if str(current) != revision:
                # UPDATE preserves the last known-good value if the replacement
                # write fails. DELETE+INSERT could leave an empty ledger on DWS
                # implementations where DDL/DML rollback behavior differs.
                cursor.execute(
                    f"UPDATE {ledger} SET version_num = {placeholder} "
                    f"WHERE version_num = {placeholder}",
                    (revision, current),
                )
        cursor.execute(f"SELECT version_num FROM {ledger}")
        recorded = cursor.fetchall()
        if len(recorded) != 1 or str(recorded[0][0]) != revision:
            raise RuntimeError(
                "alembic_version stamp was not confirmed; "
                f"expected {revision!r}, observed {recorded!r}"
            )
    finally:
        cursor.close()


def initialize(
    connection,
    config: dict,
    dialect: str,
    root: Path = SCHEMA_ROOT,
    *,
    initial_revision: str = BASELINE_REVISION,
) -> bool:
    if dialect == "dws":
        _assert_dws_schema_exists(connection, config)
    try:
        existing_revision = current_revision(connection, config)
    except EmptyRevisionLedgerError:
        if dialect != "dws":
            raise
        existing_revision = None
    if existing_revision is not None:
        return False
    if _has_user_tables(connection, config):
        if dialect != "dws":
            raise RuntimeError("database already contains user tables; verify it and use baseline/stamp")
        # A DWS baseline DDL or its first ledger INSERT may have committed even
        # when the connection later failed. Recover only if the complete current
        # canonical schema is physically verified; partial/unknown schemas stay
        # fail-closed and require explicit repair.
        verify_schema(connection, config, dialect, root)
        try:
            _stamp(connection, config, initial_revision)
            connection.commit()
        except Exception:
            connection.rollback()
            raise
        return False
    sql = render_baseline_for_profile(config, dialect, root)
    try:
        _execute(connection, sql, split=dialect in {"sqlite", "mysql", "dws"})
        if dialect == "dws":
            # DWS's canonical baseline already represents repository head. The
            # physical schema must verify before any logical revision is recorded.
            verify_schema(connection, config, dialect, root)
        _stamp(connection, config, initial_revision)
        connection.commit()
        return True
    except Exception:
        connection.rollback()
        raise


def _sqlite_identifier(value: str) -> str:
    return '"' + value.replace('"', '""') + '"'


def _add_actual_constraint(table: TableSpec, constraint_type: str, name: str, columns: tuple[str, ...], ref_table=None, ref_columns=(), on_delete=None):
    if constraint_type == "PRIMARY KEY":
        table.primary_key = columns
    elif constraint_type == "UNIQUE":
        table.unique_constraints.add(columns)
    elif constraint_type == "FOREIGN KEY":
        table.foreign_keys.add(ForeignKeySpec(columns, ref_table or "", ref_columns, on_delete))


def _reflected_index(
    table: str,
    name: str,
    columns: tuple[str, ...],
    unique: bool,
    usable: tuple[bool, ...],
    options: tuple[int | None, ...],
    *,
    descending: int,
    implicit_id: int | None = None,
) -> IndexSpec:
    """Validate the sort keys only for ordered operation-log lookups."""
    index = IndexSpec(name, columns, unique, usable)
    if table != "p_operation_log":
        return index
    # user_id is an equality key. Only the order of the two following
    # columns matters, and both may be reversed by a backward scan.
    start = int(columns[:1] == ("user_id",))
    if columns[start:start + 1] != ("created_at",):
        return index
    keys = options[start:start + 2]
    if len(columns) == start + 1 and implicit_id is not None:
        index.implicit_id = True
        keys += (implicit_id,)
    if keys not in ((0, 0), (descending, descending)):
        index.lookup_keys = usable[:start] + (False,) + usable[start + 1:]
    return index


def _sqlite_column_collation(ddl: str, key: str) -> str:
    """Read only the column's own COLLATE. table_xinfo does not expose it."""
    if "collate" not in ddl.lower():
        return "BINARY"
    # Quoted identifiers, literals and comments can contain commas, parentheses
    # and keywords. A COLLATE inside a CHECK or DEFAULT is expression-local.
    tokens = re.finditer(
        r"""--[^\n]*|/\*.*?\*/|'(?:''|[^'])*'|"(?:""|[^"])*"|`(?:``|[^`])*`|\[[^]]*\]|[\w$]+|[(),]""",
        ddl, flags=re.DOTALL,
    )

    def name(token):
        return token[1:-1] if token[0] in "['\"`" else token

    depth = 0
    column = []
    for match in tokens:
        token = match.group()
        if token.startswith(("--", "/*")):
            continue
        if depth == 1 and token in (",", ")"):
            if column and name(column[0]).lower() == key:
                # SQLite uses the last column constraint if COLLATE is repeated.
                for i in range(len(column) - 2, 0, -1):
                    if column[i].lower() == "collate":
                        return name(column[i + 1]).upper()
                break
            column = []
        if token == "(":
            depth += 1
        elif token == ")":
            depth -= 1
        elif depth == 1 and token != ",":
            column.append(token)
    return "BINARY"


def _lineage_clock_type(db_type: str, row) -> str:
    """Retain precision, timezone and write restrictions lost in generic type aliases."""
    raw = " ".join(str(row[2]).upper().split())
    # Do not strip whitespace or delimiter characters from physical names.
    # A different identifier could hide the absence of the real column.
    if row[1].lower() != "generated_at_utc":
        raise ValueError(f"Conflicting definition for {row[1]!r}: distinct column name")
    if db_type == "sqlite":
        return f"{raw} GENERATED" if row[6] else raw
    precision = row[8] if len(row) >= 9 else None
    if db_type == "mysql":
        if row[0] != _identifier(row[0]):
            raise ValueError(f"Conflicting definition for {row[0]}.{row[1]}: distinct table name")
        extra = str(row[9] or "").upper() if len(row) >= 10 else "UNKNOWN"
        return f"{raw}({precision}) {extra}".rstrip()
    # Quoted mixed-case identifiers are distinct in the PostgreSQL family.
    if row[0] != _identifier(row[0]) or row[1] != _identifier(row[1]):
        raise ValueError(f"Conflicting definition for {row[0]}.{row[1]}: quoted name")
    if db_type == "postgres" and (len(row) < 11 or row[9] != "NEVER" or row[10] is not None):
        return f"{raw} GENERATED OR DOMAIN"
    if raw in {"TIMESTAMP WITHOUT TIME ZONE", "TIMESTAMP"} and str(precision) == "6":
        return "TIMESTAMP"
    return f"{raw}({precision})"


def _reflect_sqlite(connection, expected: SchemaModel) -> SchemaModel:
    model = SchemaModel()
    cursor = connection.cursor()
    try:
        cursor.execute("SELECT type, name, tbl_name FROM dwp.sqlite_master WHERE type IN ('table','view','index')")
        catalog = cursor.fetchall()
        actual_tables = {name.lower() for kind, name, _ in catalog if kind == "table"}
        model.index_owners = {
            name.lower(): owner.lower() if kind == "index" else None for kind, name, owner in catalog
        }
        app_tables = {
            name for name in actual_tables
            if name != "alembic_version" and (name in expected.tables or name.startswith("p_"))
        }
        for name in sorted(app_tables):
            table = TableSpec(name)
            # A generated column is hidden from table_info but occupies the
            # same name and cannot serve as an independently writable clock.
            lineage = name in {"p_lineage_snapshot", "p_lineage_edge"}
            collations = {}
            lookup_columns = {
                "p_lineage_snapshot": ("status_code",),
                "p_lineage_edge": ("snapshot_id", "source_node_id", "target_node_id"),
                "p_ref_source": ("scope_key",),
            }.get(name)
            if lookup_columns:
                cursor.execute("SELECT sql FROM dwp.sqlite_master WHERE type='table' AND name=? COLLATE NOCASE", (name,))
                ddl = cursor.fetchone()[0]
                collations = {key: _sqlite_column_collation(ddl, key) for key in lookup_columns}
            pragma = "table_xinfo" if lineage else "table_info"
            cursor.execute(f"PRAGMA dwp.{pragma}({_sqlite_identifier(name)})")
            primary_key_columns = []
            integer_id = False
            for row in cursor.fetchall():
                column_name = _identifier(row[1])
                if lineage and row[6] and column_name != "generated_at_utc":
                    continue
                if column_name == "id":
                    integer_id = str(row[2]).strip().upper() == "INTEGER"
                type_name = _type_name(str(row[2] or ""))
                if lineage and column_name == "generated_at_utc":
                    type_name = _lineage_clock_type("sqlite", row)
                table.columns[column_name] = ColumnSpec(
                    column_name,
                    type_name,
                    not bool(row[3]) and not bool(row[5]),
                    normalize_default(row[4], type_name),
                    bool(row[5]),
                )
                if row[5]:
                    primary_key_columns.append((int(row[5]), column_name))
            table.primary_key = tuple(column for _, column in sorted(primary_key_columns))
            cursor.execute(f"PRAGMA dwp.index_list({_sqlite_identifier(name)})")
            indexes = cursor.fetchall()
            rowid_is_id = (
                integer_id and table.primary_key == ("id",)
                and not any(len(item) < 4 or item[3] == "pk" for item in indexes)
            )
            for row in indexes:
                index_name = row[1].lower()
                unique = bool(row[2])
                origin = str(row[3] or "c") if len(row) > 3 else "c"
                if origin == "u":
                    cursor.execute(f"PRAGMA dwp.index_info({_sqlite_identifier(index_name)})")
                    columns = tuple(_identifier(item[2]) for item in cursor.fetchall() if item[2] is not None)
                    table.unique_constraints.add(columns)
                elif origin == "c":
                    cursor.execute(f"PRAGMA dwp.index_xinfo({_sqlite_identifier(index_name)})")
                    parts = cursor.fetchall()
                    keys = [item for item in parts if item[5]]
                    columns = tuple(item[2].lower() for item in keys if item[2] is not None)
                    ordinary = not row[4] and len(columns) == len(keys)
                    usable = tuple(
                        ordinary and str(item[4]).upper() == collations.get((item[2] or "").lower(), "BINARY")
                        for item in keys
                    )
                    rowid = rowid_is_id and any(not item[5] and item[1] == -1 for item in parts)
                    table.indexes[index_name] = _reflected_index(
                        name, index_name, columns, unique, usable, tuple(item[3] for item in keys),
                        descending=1, implicit_id=0 if rowid else None,
                    )
            cursor.execute(f"PRAGMA dwp.foreign_key_list({_sqlite_identifier(name)})")
            foreign_keys: dict[int, list[Any]] = {}
            for row in cursor.fetchall():
                # id, sequence, referenced table, from, to, on_update, on_delete, match
                foreign_keys.setdefault(int(row[0]), []).append(row)
            for rows in foreign_keys.values():
                ordered = sorted(rows, key=lambda item: int(item[1]))
                table.foreign_keys.add(
                    ForeignKeySpec(
                        tuple(_identifier(item[3]) for item in ordered),
                        _identifier(ordered[0][2]),
                        tuple(_identifier(item[4]) for item in ordered),
                        " ".join(str(ordered[0][6] or "").upper().split()) or None,
                    )
                )
            model.tables[name] = table
    finally:
        cursor.close()
    return model


def _schema_for_reflection(config: dict) -> str:
    return _profile_schema(config)


def _column_type(data_type: Any, length: Any, precision: Any, scale: Any) -> str:
    name = str(data_type or "").upper()
    if name in {"CHARACTER VARYING", "VARCHAR", "CHAR", "CHARACTER"} and length:
        name = f"{name}({length})"
    elif name in {"DECIMAL", "NUMERIC"} and precision:
        name = f"{name}({precision}{',' + str(scale) if scale is not None else ''})"
    return _type_name(name)


def _reflection_metadata_queries(config: dict) -> tuple[ReflectionQuery, ...]:
    """Build the exact catalog queries consumed by information-schema reflection.

    PostgreSQL and GaussDB(DWS) deliberately have separate catalog SQL. DWS
    returns raw ordered catalog vectors and expands them in Python, avoiding
    PostgreSQL 9.3+ LATERAL and correlated set-returning functions in FROM.
    """
    provider = get_provider(config["type"])
    db_type = provider.name
    placeholder = provider.placeholder
    schema = _profile_schema(config)

    if db_type == "mysql":
        columns = ReflectionQuery(
            "columns reflection",
            "SELECT CASE WHEN @@lower_case_table_names=0 THEN table_name ELSE LOWER(table_name) END, "
            "column_name, data_type, character_maximum_length, "
            "numeric_precision, numeric_scale, is_nullable, column_default, datetime_precision, extra "
            "FROM information_schema.columns WHERE table_schema = DATABASE() "
            "ORDER BY table_name, ordinal_position",
        )
    else:
        columns = ReflectionQuery(
            "columns reflection",
            "SELECT table_name, column_name, data_type, character_maximum_length, "
            "numeric_precision, numeric_scale, is_nullable, column_default, datetime_precision"
            + (", is_generated, domain_name" if db_type == "postgres" else "")
            + " FROM information_schema.columns WHERE table_schema = " + placeholder + " "
            "ORDER BY table_name, ordinal_position",
            (schema,),
        )

    if db_type == "mysql":
        constraints = ReflectionQuery(
            "constraints reflection",
            "SELECT tc.table_name, tc.constraint_type, tc.constraint_name, kcu.column_name, "
            "kcu.ordinal_position, kcu.referenced_table_name, kcu.referenced_column_name "
            "FROM information_schema.table_constraints tc "
            "JOIN information_schema.key_column_usage kcu ON tc.constraint_schema=kcu.constraint_schema "
            "AND tc.table_name=kcu.table_name AND tc.constraint_name=kcu.constraint_name "
            "WHERE tc.constraint_schema=DATABASE() "
            "ORDER BY tc.table_name,kcu.constraint_name,kcu.ordinal_position",
        )
    elif db_type == "postgres":
        # Keep PostgreSQL's existing catalog query and ordered array expansion
        # unchanged; the DWS branch below is intentionally separate.
        constraints = ReflectionQuery(
            "constraints reflection",
            "SELECT t.relname, CASE c.contype WHEN 'p' THEN 'PRIMARY KEY' "
            "WHEN 'u' THEN 'UNIQUE' WHEN 'f' THEN 'FOREIGN KEY' END, c.conname, "
            "a.attname, k.ord, rt.relname, ra.attname, "
            "CASE c.confdeltype WHEN 'a' THEN 'NO ACTION' WHEN 'r' THEN 'RESTRICT' "
            "WHEN 'c' THEN 'CASCADE' WHEN 'n' THEN 'SET NULL' WHEN 'd' THEN 'SET DEFAULT' END "
            "FROM pg_constraint c JOIN pg_class t ON t.oid=c.conrelid "
            "JOIN pg_namespace n ON n.oid=t.relnamespace "
            "JOIN LATERAL unnest(c.conkey) WITH ORDINALITY AS k(attnum,ord) ON TRUE "
            "JOIN pg_attribute a ON a.attrelid=t.oid AND a.attnum=k.attnum "
            "LEFT JOIN pg_class rt ON rt.oid=c.confrelid "
            "LEFT JOIN LATERAL unnest(c.confkey) WITH ORDINALITY AS rk(attnum,ord) ON rk.ord=k.ord "
            "LEFT JOIN pg_attribute ra ON ra.attrelid=c.confrelid AND ra.attnum=rk.attnum "
            "WHERE n.nspname=" + placeholder + " AND c.contype IN ('p','u','f') "
            "ORDER BY t.relname,c.conname,k.ord",
            (schema,),
        )
    elif db_type == "gaussdb":
        constraints = ReflectionQuery(
            "constraints reflection",
            "SELECT t.relname, CASE c.contype WHEN 'p' THEN 'PRIMARY KEY' "
            "WHEN 'u' THEN 'UNIQUE' WHEN 'f' THEN 'FOREIGN KEY' END, c.conname, "
            "c.conkey, c.conrelid, rt.relname, c.confrelid, c.confkey, "
            "CASE c.confdeltype WHEN 'a' THEN 'NO ACTION' WHEN 'r' THEN 'RESTRICT' "
            "WHEN 'c' THEN 'CASCADE' WHEN 'n' THEN 'SET NULL' WHEN 'd' THEN 'SET DEFAULT' END "
            "FROM pg_constraint c JOIN pg_class t ON t.oid=c.conrelid "
            "JOIN pg_namespace n ON n.oid=t.relnamespace "
            "LEFT JOIN pg_class rt ON rt.oid=c.confrelid "
            "WHERE n.nspname=" + placeholder + " AND c.contype IN ('p','u','f') "
            "ORDER BY t.relname,c.conname",
            (schema,),
        )
        attributes = ReflectionQuery(
            "attributes reflection",
            "SELECT a.attrelid, a.attnum, a.attname FROM pg_attribute a "
            "WHERE a.attnum > 0 AND NOT a.attisdropped AND a.attrelid IN ("
            "SELECT t.oid FROM pg_class t JOIN pg_namespace n ON n.oid=t.relnamespace "
            "WHERE n.nspname=" + placeholder + " "
            "UNION "
            "SELECT c.confrelid FROM pg_constraint c "
            "JOIN pg_class t ON t.oid=c.conrelid "
            "JOIN pg_namespace n ON n.oid=t.relnamespace "
            "WHERE n.nspname=" + placeholder + " AND c.contype='f') "
            "ORDER BY a.attrelid,a.attnum",
            (schema, schema),
        )
    else:
        raise ValueError(f"schema reflection is not supported for provider: {db_type}")

    if db_type == "mysql":
        referential_constraints = ReflectionQuery(
            "referential constraints",
            "SELECT constraint_name, delete_rule FROM information_schema.referential_constraints "
            "WHERE constraint_schema=DATABASE()",
        )
        indexes = ReflectionQuery(
            "indexes reflection",
            "SELECT CASE WHEN @@lower_case_table_names=0 THEN s.table_name ELSE LOWER(s.table_name) END, "
            "s.index_name, s.non_unique, s.seq_in_index, s.column_name, "
            "CASE WHEN s.index_type='BTREE' AND s.is_visible='YES' AND s.sub_part IS NULL "
            "AND s.column_name IS NOT NULL THEN 1 ELSE 0 END, "
            "CASE s.collation WHEN 'A' THEN 0 WHEN 'D' THEN 1 END, "
            "CASE WHEN t.engine='InnoDB' THEN 1 ELSE 0 END "
            "FROM information_schema.statistics s LEFT JOIN information_schema.tables t "
            "ON t.table_schema=s.table_schema AND t.table_name=s.table_name "
            "AND CAST(t.table_name AS BINARY)=CAST(s.table_name AS BINARY) "
            "WHERE s.table_schema=DATABASE() ORDER BY s.table_name,s.index_name,s.seq_in_index",
        )
    else:
        referential_constraints = ReflectionQuery(
            "referential constraints",
            "SELECT constraint_name, delete_rule FROM information_schema.referential_constraints "
            "WHERE constraint_schema=" + placeholder,
            (schema,),
        )
        if db_type == "postgres":
            indexes = ReflectionQuery(
                "indexes reflection",
                "SELECT t.relname, i.relname, ix.indisunique, k.ord, a.attname, "
                "CASE WHEN ix.indisvalid AND ix.indisready AND ix.indpred IS NULL "
                "AND ix.indexprs IS NULL AND am.amname='btree' "
                "AND ix.indcollation[k.ord::int - 1] = a.attcollation THEN 1 ELSE 0 END, "
                "ix.indoption[k.ord::int - 1] "
                "FROM pg_class t JOIN pg_namespace n ON n.oid=t.relnamespace "
                "JOIN pg_index ix ON t.oid=ix.indrelid JOIN pg_class i ON i.oid=ix.indexrelid "
                "JOIN pg_am am ON am.oid=i.relam "
                "JOIN LATERAL unnest(ix.indkey) WITH ORDINALITY AS k(attnum,ord) ON TRUE "
                "LEFT JOIN pg_attribute a ON a.attrelid=t.oid AND a.attnum=k.attnum "
                "WHERE n.nspname=" + placeholder + " AND t.relkind IN ('r','p','m') AND k.ord <= ix.indnkeyatts "
                "ORDER BY t.relname,i.relname,k.ord",
                (schema,),
            )
        elif db_type == "gaussdb":
            indexes = ReflectionQuery(
                "indexes reflection",
                "SELECT t.relname, i.relname, ix.indisunique, ix.indkey, ix.indrelid, "
                "CASE WHEN ix.indisvalid AND ix.indisready AND ix.indpred IS NULL "
                "AND ix.indexprs IS NULL AND am.amname='btree' "
                # Check only the required prefix, not trailing covering columns.
                "AND (t.relname NOT IN ('p_operation_log','p_lineage_snapshot','p_ref_source','p_lineage_edge') "
                "OR ix.indcollation[0]=a.attcollation) "
                "AND CASE WHEN t.relname='p_lineage_edge' AND a.attname='snapshot_id' "
                "AND src.attname='source_node_id' AND dst.attname='target_node_id' "
                "THEN ix.indcollation[1]=src.attcollation AND ix.indcollation[2]=dst.attcollation ELSE TRUE END "
                "THEN 1 ELSE 0 END, ix.indoption "
                "FROM pg_class t JOIN pg_namespace n ON n.oid=t.relnamespace "
                "JOIN pg_index ix ON t.oid=ix.indrelid JOIN pg_class i ON i.oid=ix.indexrelid "
                "JOIN pg_am am ON am.oid=i.relam "
                "LEFT JOIN pg_attribute a ON a.attrelid=t.oid AND a.attnum=ix.indkey[0] "
                "LEFT JOIN pg_attribute src ON src.attrelid=t.oid AND src.attnum=ix.indkey[1] "
                "LEFT JOIN pg_attribute dst ON dst.attrelid=t.oid AND dst.attnum=ix.indkey[2] "
                "WHERE n.nspname=" + placeholder + " AND t.relkind='r' "
                "ORDER BY t.relname,i.relname",
                (schema,),
            )
        else:
            raise ValueError(f"schema reflection is not supported for provider: {db_type}")

    if db_type == "mysql":
        return (columns, constraints, referential_constraints, indexes)
    relations = ReflectionQuery(
        "relation names",
        "SELECT t.relname FROM pg_class t JOIN pg_namespace n ON n.oid=t.relnamespace "
        "WHERE n.nspname=" + placeholder + " AND t.relkind NOT IN ('i','I')",
        (schema,),
    )
    if db_type == "gaussdb":
        return (columns, attributes, constraints, referential_constraints, indexes, relations)
    return (columns, constraints, referential_constraints, indexes, relations)


def _normalize_gaussdb_catalog_vector(value: Any) -> tuple[int, ...]:
    """Normalize GaussDB catalog vectors through explicit public contracts.

    JDBC ``Array`` values are consumed through ``getArray()``; typed vector
    values are accepted only for the known ``int2vector`` contract and
    read through ``getValue()``. Python sequences, Java arrays and the existing
    PostgreSQL/vector text formats are also supported. Unknown objects and
    malformed values fail closed rather than being stringified or treated as
    empty vectors.
    """
    value_type = f"{type(value).__module__}.{type(value).__qualname__}"

    def unsupported() -> ValueError:
        return ValueError(
            "unsupported GaussDB catalog vector representation: " + value_type
        )

    def parse_text(text: str) -> tuple[int, ...]:
        text = text.strip()
        if text.startswith("{") or text.endswith("}"):
            if not (text.startswith("{") and text.endswith("}")):
                raise unsupported()
            contents = text[1:-1].strip()
            if not contents:
                return ()
            tokens = contents.split(",")
        elif "{" in text or "}" in text:
            raise unsupported()
        elif "," in text:
            tokens = text.split(",")
        else:
            tokens = text.split()
        if not tokens:
            raise unsupported()
        return parse_items(tokens)

    def parse_items(items) -> tuple[int, ...]:
        attnums: list[int] = []
        for item in items:
            if isinstance(item, bool):
                raise unsupported()
            if isinstance(item, int):
                attnums.append(item)
                continue
            if isinstance(item, str):
                token = item.strip()
                if not re.fullmatch(r"[+-]?\d+", token):
                    raise unsupported()
                attnums.append(int(token))
                continue

            # JPype may expose boxed Java numeric values. Accept their numeric
            # protocols, not arbitrary object's string representation.
            index_method = getattr(item, "__index__", None)
            if callable(index_method):
                try:
                    number = index_method()
                except Exception as exc:
                    raise unsupported() from exc
                if isinstance(number, bool) or not isinstance(number, int):
                    raise unsupported()
                attnums.append(number)
                continue
            int_value_method = getattr(item, "intValue", None)
            if callable(int_value_method):
                try:
                    number = int_value_method()
                except Exception as exc:
                    raise unsupported() from exc
                if isinstance(number, bool) or not isinstance(number, int):
                    raise unsupported()
                attnums.append(number)
                continue
            raise unsupported()
        return tuple(attnums)

    def array_items(array_value):
        if array_value is None or isinstance(
            array_value, (str, bytes, bytearray, memoryview, dict, set, frozenset)
        ):
            raise unsupported()
        if isinstance(array_value, (list, tuple)):
            return array_value
        try:
            length = len(array_value)
        except Exception:
            length = None
        if length is not None:
            try:
                return tuple(array_value[index] for index in range(length))
            except Exception:
                # Some JDBC implementations return ordered iterable wrappers
                # whose elements are not integer-indexable.
                pass
        try:
            return tuple(iter(array_value))
        except Exception as exc:
            raise unsupported() from exc

    if value is None or isinstance(value, (bool, bytes, bytearray, memoryview)):
        raise unsupported()
    if isinstance(value, str):
        return parse_text(value)
    if isinstance(value, (list, tuple)):
        return parse_items(value)

    get_array = getattr(value, "getArray", None)
    if callable(get_array):
        try:
            array_value = get_array()
        except Exception as exc:
            raise unsupported() from exc
        return parse_items(array_items(array_value))

    get_value = getattr(value, "getValue", None)
    get_type = getattr(value, "getType", None)
    if callable(get_value) or get_type is not None:
        if not callable(get_value) or not callable(get_type):
            raise unsupported()
        try:
            vector_type = get_type()
            text = get_value()
        except Exception as exc:
            raise unsupported() from exc
        if not isinstance(vector_type, str) or vector_type.strip().lower() != "int2vector":
            raise unsupported()
        if not isinstance(text, str):
            raise unsupported()
        return parse_text(text)

    # Java arrays and other ordered, integer-indexable array-like values.
    try:
        length = len(value)
        raw_values = tuple(value[index] for index in range(length))
    except Exception as exc:
        raise unsupported() from exc
    return parse_items(raw_values)


def _gaussdb_attribute_name(
    attribute_names: dict[tuple[int, int], str], relation_id: Any, attnum: int
) -> str:
    try:
        return attribute_names[(int(relation_id), attnum)]
    except (KeyError, TypeError, ValueError) as exc:
        raise RuntimeError(
            "GaussDB catalog reflection could not resolve attnum "
            f"{attnum} for relation {relation_id}"
        ) from exc


def _gaussdb_attribute_names(
    cursor, query: ReflectionQuery
) -> dict[tuple[int, int], str]:
    names: dict[tuple[int, int], str] = {}
    for relation_id, attnum, name in _execute_reflection_query(cursor, query):
        key = (int(relation_id), int(attnum))
        names[key] = str(name)
    return names


def _gaussdb_constraint_rows(
    cursor,
    query: ReflectionQuery,
    attribute_names: dict[tuple[int, int], str],
) -> list[tuple[Any, ...]]:
    """Expand raw DWS constraint vectors into the common ordered row contract."""
    result: list[tuple[Any, ...]] = []
    for row in _execute_reflection_query(cursor, query):
        table_name, kind, constraint_name = row[:3]
        try:
            child_attnums = _normalize_gaussdb_catalog_vector(row[3])
        except ValueError as exc:
            raise ValueError(
                f"GaussDB constraints reflection for {constraint_name}: {exc}"
            ) from exc
        child_relation_id = row[4]
        referenced_table = row[5]
        referenced_relation_id = row[6]
        delete_action = row[8]
        is_foreign_key = str(kind).upper() == "FOREIGN KEY"
        if not child_attnums:
            raise RuntimeError(
                f"GaussDB catalog constraint {constraint_name} has an empty conkey"
            )

        parent_attnums: tuple[int, ...] = ()
        if is_foreign_key:
            try:
                parent_attnums = _normalize_gaussdb_catalog_vector(row[7])
            except ValueError as exc:
                raise ValueError(
                    f"GaussDB constraints reflection for {constraint_name}: {exc}"
                ) from exc
            if len(child_attnums) != len(parent_attnums):
                raise RuntimeError(
                    f"GaussDB catalog foreign key {constraint_name} has mismatched "
                    "conkey/confkey lengths"
                )
            if referenced_table is None or referenced_relation_id is None:
                raise RuntimeError(
                    f"GaussDB catalog foreign key {constraint_name} is missing its parent relation"
                )

        for ordinal, child_attnum in enumerate(child_attnums, start=1):
            column_name = _gaussdb_attribute_name(
                attribute_names, child_relation_id, child_attnum
            )
            referenced_column = None
            if is_foreign_key:
                referenced_column = _gaussdb_attribute_name(
                    attribute_names, referenced_relation_id, parent_attnums[ordinal - 1]
                )
            result.append(
                (
                    table_name,
                    kind,
                    constraint_name,
                    column_name,
                    ordinal,
                    referenced_table,
                    referenced_column,
                    delete_action,
                )
            )
    return result


def _gaussdb_index_rows(
    cursor,
    query: ReflectionQuery,
    attribute_names: dict[tuple[int, int], str],
) -> list[tuple[Any, ...]]:
    """Expand raw DWS index vectors, preserving each attnum's ordinal position."""
    result: list[tuple[Any, ...]] = []
    for row in _execute_reflection_query(cursor, query):
        table_name, index_name, is_unique, vector, relation_id, usable = row[:6]
        try:
            attnums = _normalize_gaussdb_catalog_vector(vector)
        except ValueError as exc:
            raise ValueError(
                f"GaussDB indexes reflection for {index_name}: {exc}"
            ) from exc
        if not attnums:
            raise RuntimeError(f"GaussDB catalog index {index_name} has an empty indkey")
        # The driver can supply a native vector, text, or a JDBC object.
        # A missing order vector cannot prove a time index is usable.
        options = ()
        if table_name == "p_operation_log" and len(row) > 6 and row[6] is not None:
            options = _normalize_gaussdb_catalog_vector(row[6])
        for ordinal, attnum in enumerate(attnums, start=1):
            # Keep expression-only indexes visible for same-name conflicts.
            column_name = (
                _gaussdb_attribute_name(attribute_names, relation_id, attnum) if attnum else None
            )
            option = options[ordinal - 1] if len(options) == len(attnums) else None
            result.append((table_name, index_name, is_unique, ordinal, column_name, usable, option))
    return result


def _execute_reflection_query(cursor, query: ReflectionQuery) -> list[Any]:
    try:
        if query.params:
            cursor.execute(query.sql, query.params)
        else:
            cursor.execute(query.sql)
        return cursor.fetchall()
    except Exception as exc:
        raise RuntimeError(
            f"schema reflection query '{query.name}' failed: {exc}"
        ) from exc


def _reflect_information_schema(connection, config: dict, expected: SchemaModel) -> SchemaModel:
    db_type = get_provider(config["type"]).name
    queries = {
        query.name: query for query in _reflection_metadata_queries(config)
    }
    model = SchemaModel()
    cursor = connection.cursor()
    try:
        rows = _execute_reflection_query(cursor, queries["columns reflection"])
        for row in rows:
            name = _identifier(row[0])
            if name == "alembic_version" or (name not in expected.tables and not name.startswith("p_")):
                continue
            table = model.tables.setdefault(name, TableSpec(name))
            column_name = _identifier(row[1])
            type_name = _column_type(row[2], row[3], row[4], row[5])
            if name in {"p_lineage_snapshot", "p_lineage_edge"} and column_name == "generated_at_utc":
                type_name = _lineage_clock_type(db_type, row)
            expected_table = expected.tables.get(name)
            expected_column = (
                expected_table.columns.get(column_name)
                if expected_table is not None
                else None
            )
            table.columns[column_name] = ColumnSpec(
                column_name,
                type_name,
                str(row[6]).upper() == "YES",
                _normalize_reflected_column_default(
                    row[7],
                    type_name,
                    db_type=db_type,
                    expected_column=expected_column,
                ),
            )

        if db_type == "gaussdb":
            attribute_names = _gaussdb_attribute_names(
                cursor, queries["attributes reflection"]
            )
            constraint_rows = _gaussdb_constraint_rows(
                cursor, queries["constraints reflection"], attribute_names
            )
        else:
            attribute_names = {}
            constraint_rows = _execute_reflection_query(
                cursor, queries["constraints reflection"]
            )

        grouped: dict[tuple[str, str, str], list[Any]] = {}
        for row in constraint_rows:
            table_name = _identifier(row[0])
            if table_name in model.tables:
                grouped.setdefault((table_name, str(row[1]).upper(), _identifier(row[2])), []).append(row)
        delete_rules = {
            _identifier(row[0]): " ".join(str(row[1]).upper().split())
            for row in _execute_reflection_query(cursor, queries["referential constraints"])
        }
        for (table_name, kind, constraint_name), rows in grouped.items():
            table = model.tables[table_name]
            ordered = sorted(rows, key=lambda item: int(item[4]))
            columns = tuple(_identifier(item[3]) for item in ordered)
            if kind == "FOREIGN KEY":
                _add_actual_constraint(
                    table, kind, constraint_name, columns,
                    _identifier(ordered[0][5]),
                    tuple(_identifier(item[6]) for item in ordered),
                    delete_rules.get(constraint_name),
                )
            elif kind == "UNIQUE":
                # MySQL exposes CREATE UNIQUE INDEX as a UNIQUE table
                # constraint in information_schema.  The baseline parser
                # intentionally keeps explicit indexes separate, so preserve
                # that distinction during reflection.
                expected_table = expected.tables.get(table_name)
                expected_index = (
                    expected_table.indexes.get(constraint_name)
                    if expected_table is not None
                    else None
                )
                if expected_index is not None and expected_index.unique and expected_index.columns == columns:
                    continue
                _add_actual_constraint(table, kind, constraint_name, columns)
                table.unique_constraint_names.setdefault(columns, constraint_name)
            elif kind == "PRIMARY KEY":
                _add_actual_constraint(table, kind, constraint_name, columns)
        for table in model.tables.values():
            for column_name in table.primary_key:
                if column_name in table.columns:
                    table.columns[column_name].primary_key = True
                    table.columns[column_name].nullable = False

        if db_type == "gaussdb":
            index_rows = _gaussdb_index_rows(
                cursor, queries["indexes reflection"], attribute_names
            )
        else:
            index_rows = _execute_reflection_query(cursor, queries["indexes reflection"])

        if db_type != "mysql":
            relations = _execute_reflection_query(cursor, queries["relation names"])
            model.index_owners = {str(row[0]): None for row in relations}

        # These are physical names from the catalog, not unquoted SQL
        # tokens. In PostgreSQL a quoted upper-case table can coexist with
        # the target and must not supply its indexes or key columns.
        indexes: dict[tuple[str, str], list[Any]] = {}
        for row in index_rows:
            table_name, index_name = str(row[0]), str(row[1])
            if db_type == "mysql":
                index_name = index_name.lower()
            else:
                model.index_owners[index_name] = table_name
            if table_name in model.tables:
                indexes.setdefault((table_name, index_name), []).append(row)
        # InnoDB appends the clustered key in its actual direction. A hidden
        # internal row identifier or a composite primary key is not equivalent.
        log = model.tables.get("p_operation_log")
        primary = indexes.get(("p_operation_log", "primary"), [])
        log_id_order = None
        if (
            db_type == "mysql" and log and log.primary_key == ("id",) and len(primary) == 1
            and len(primary[0]) >= 8 and str(primary[0][4]).lower() == "id"
            and primary[0][5] == 1 and primary[0][7] == 1
        ):
            log_id_order = primary[0][6]
        for (table_name, index_name), rows in indexes.items():
            ordered = sorted(rows, key=lambda item: int(item[3]))
            columns = tuple(str(item[4]) for item in ordered if item[4] is not None)
            if db_type == "mysql":
                columns = tuple(column.lower() for column in columns)
            # Supporting indexes for PK/UNIQUE are intentionally not part of the
            # explicit index contract; unique constraints are compared above.
            # Retain a reserved lookup name even when a UNIQUE constraint
            # owns it. A different usable prefix cannot mask this conflict.
            if (
                (table_name, index_name) in LOOKUP_INDEXES
                or index_name in model.tables[table_name].indexes
                or columns not in model.tables[table_name].unique_constraints
            ):
                # PostgreSQL-family B-tree options include the NULLS FIRST bit.
                # Even for NOT NULL keys a non-default pairing may force a sort.
                model.tables[table_name].indexes[index_name] = _reflected_index(
                    table_name, index_name, columns,
                    bool(not rows[0][2]) if db_type == "mysql" else bool(rows[0][2]),
                    tuple(int(row[5]) == 1 and len(columns) == len(ordered) for row in ordered),
                    tuple(row[6] if len(row) > 6 else None for row in ordered),
                    descending=1 if db_type == "mysql" else 3,
                    implicit_id=log_id_order,
                )
    finally:
        cursor.close()
    return model


def reflect_schema(connection, config: dict, expected: SchemaModel | None = None) -> SchemaModel:
    """Reflect one connection using its database-native metadata APIs."""
    if expected is None:
        expected = SchemaModel()
    if config["type"] == "sqlite":
        return _reflect_sqlite(connection, expected)
    return _reflect_information_schema(connection, config, expected)


# Only additive lookup revisions opt in. Existing constraints and all other
# named indexes keep their strict physical definition checks.
LOOKUP_INDEXES = {
    ("p_asset_field", "idx_p_asset_field_active"),
    ("p_indicator_source", "idx_p_indicator_source_field"),
    ("p_operation_log", "idx_p_operation_log_time"),
    ("p_operation_log", "idx_p_operation_log_user_time"),
    ("p_operation_log", "idx_p_operation_log_object"),
    ("p_operation_log", "idx_p_operation_log_remark"),
    ("p_lineage_snapshot", "idx_p_lineage_status"),
    ("p_lineage_edge", "idx_p_lineage_edge_pair"),
    ("p_ref_source", "idx_ref_source_page"),
}


def resolve_index(
    model: SchemaModel, table: TableSpec, expected: IndexSpec
) -> tuple[IndexSpec | None, str | None]:
    """Return the physical index (None if absent) and any blocking conflict."""
    lookup = (table.name, expected.name) in LOOKUP_INDEXES
    if lookup and expected.name in model.index_owners:
        owner = model.index_owners[expected.name]
        if owner is None:
            return None, "index name occupied by a non-index relation"
        if owner != table.name:
            return None, f"index name belongs to {owner}"
    named = table.indexes.get(expected.name)
    if named is not None:
        if (
            named.columns != expected.columns or named.unique != expected.unique
            or (lookup and not named.supports_lookup(expected.columns))
        ):
            return named, "index definition drift"
        return named, None
    if lookup:
        for index in table.indexes.values():
            if not index.unique and index.supports_lookup(expected.columns):
                return index, None
    return None, None


def compare_schema(
    expected: SchemaModel,
    actual: SchemaModel,
    *,
    ignored_additional_tables: frozenset[str] = frozenset(),
) -> list[SchemaMismatch]:
    """Compare canonical objects, optionally preserving known external tables."""
    mismatches: list[SchemaMismatch] = []
    expected_names = set(expected.tables)
    actual_app_names = {
        name
        for name in actual.tables
        if name.startswith("p_") and name not in ignored_additional_tables
    }
    for table_name in sorted(expected_names - set(actual.tables)):
        mismatches.append(SchemaMismatch(table_name, "table", table_name, "present", "missing", "missing table"))
    for table_name in sorted(actual_app_names - expected_names):
        mismatches.append(SchemaMismatch(table_name, "table", table_name, "not present", "present", "unexpected application table"))
    for table_name in sorted(expected_names & set(actual.tables)):
        expected_table = expected.tables[table_name]
        actual_table = actual.tables[table_name]
        for column_name in sorted(set(expected_table.columns) - set(actual_table.columns)):
            mismatches.append(SchemaMismatch(table_name, "column", column_name, expected_table.columns[column_name], "missing", "missing column"))
        for column_name in sorted(set(actual_table.columns) - set(expected_table.columns)):
            mismatches.append(SchemaMismatch(table_name, "column", column_name, "not present", actual_table.columns[column_name], "unexpected application column"))
        for column_name in sorted(set(expected_table.columns) & set(actual_table.columns)):
            expected_column = expected_table.columns[column_name]
            actual_column = actual_table.columns[column_name]
            checks = (
                ("type", expected_column.type_name, actual_column.type_name),
                ("nullable", expected_column.nullable, actual_column.nullable),
                ("default", expected_column.default, actual_column.default),
                ("primary_key", expected_column.primary_key, actual_column.primary_key),
            )
            for object_type, expected_value, actual_value in checks:
                if expected_value != actual_value:
                    mismatches.append(SchemaMismatch(table_name, object_type, column_name, expected_value, actual_value, f"{object_type} drift"))
        if expected_table.primary_key != actual_table.primary_key:
            mismatches.append(SchemaMismatch(table_name, "constraint", "PRIMARY KEY", expected_table.primary_key, actual_table.primary_key, "primary key drift"))
        if expected_table.unique_constraints != actual_table.unique_constraints:
            mismatches.append(SchemaMismatch(table_name, "constraint", "UNIQUE", sorted(expected_table.unique_constraints), sorted(actual_table.unique_constraints), "unique constraint drift"))
        if expected_table.foreign_keys != actual_table.foreign_keys:
            mismatches.append(SchemaMismatch(table_name, "constraint", "FOREIGN KEY", sorted(expected_table.foreign_keys, key=repr), sorted(actual_table.foreign_keys, key=repr), "foreign key drift"))
        for index_name, expected_index in sorted(expected_table.indexes.items()):
            actual_index, conflict = resolve_index(actual, actual_table, expected_index)
            if actual_index is None or conflict:
                mismatches.append(SchemaMismatch(
                    table_name, "index", index_name, expected_index,
                    actual_index or "missing", conflict or "missing index",
                ))
    return mismatches


def _format_schema_mismatches(mismatches: list[SchemaMismatch]) -> str:
    summary: list[str] = []
    missing_tables = [item.table for item in mismatches if item.object_type == "table" and item.reason == "missing table"]
    missing_columns = sorted({item.table for item in mismatches if item.object_type == "column" and item.reason == "missing column"})
    if missing_tables:
        summary.append(f"missing tables: {', '.join(missing_tables)}")
    if missing_columns:
        summary.append(f"missing columns: {', '.join(missing_columns)}")
    details = "\n\n".join(item.detail() for item in mismatches)
    return "Schema verification failed:\n" + "\n".join(summary) + ("\n\n" if summary else "") + details


def _matches_sqlite_0017_source_ddl(connection, expected: SchemaModel, actual: SchemaModel) -> bool:
    # Exclude just the verified 0028 lookup (possibly a local prefix index).
    # The historical table, original index and absence of other objects stay exact.
    table = _SQLITE_0017_SOURCE_TABLE
    lookup = expected.tables[table].indexes["idx_p_indicator_source_field"]
    index, conflict = resolve_index(actual, actual.tables[table], lookup)
    if conflict or index is None:
        return False
    cursor = connection.cursor()
    try:
        cursor.execute(
            "SELECT type, name, sql FROM dwp.sqlite_master WHERE tbl_name = ? ORDER BY type DESC, name",
            (_SQLITE_0017_SOURCE_TABLE,),
        )
        objects = cursor.fetchall()
        return len(objects) == len(_SQLITE_0017_SOURCE_DDL) + 1 and tuple(
            " ".join((sql or "").split())
            for kind, name, sql in objects
            if not (kind == "index" and name.lower() == index.name)
        ) == _SQLITE_0017_SOURCE_DDL
    finally:
        cursor.close()


def verify_schema(
    connection,
    config: dict,
    dialect: str,
    root: Path = SCHEMA_ROOT,
    *,
    allow_sqlite_0017: bool = False,
    sqlite_registration: SQLiteRegistration | None = None,
) -> str | None:
    """Verify reflected schema and return the name of any accepted historical difference."""
    expected = baseline_schema(dialect, root)
    actual = reflect_schema(connection, config, expected)
    preserved = DWS_PRESERVED_EXTERNAL_TABLES if dialect == "dws" else frozenset()
    # Do not query a missing binding table or a view under its name. Normal
    # reflection reports that drift and no extra tables are accepted.
    if (
        sqlite_registration is not None
        and dialect == config["type"] == "sqlite"
        and "p_health_binding" in actual.tables
    ):
        preserved = sqlite_registration.verified_tables(connection)
    mismatches = compare_schema(expected, actual, ignored_additional_tables=preserved)
    if not mismatches:
        return None
    if allow_sqlite_0017 and dialect == config["type"] == "sqlite":
        table = _SQLITE_0017_SOURCE_TABLE
        if mismatches == [
            SchemaMismatch(table, "type", name, canonical, legacy, "type drift")
            for name, (canonical, legacy) in _SQLITE_0017_SOURCE_TYPES.items()
        ] and _matches_sqlite_0017_source_ddl(connection, expected, actual):
            return "sqlite_0017_indicator_source_types"
    raise RuntimeError(_format_schema_mismatches(mismatches))


def verify_database(connection, config: dict, dialect: str, root: Path = SCHEMA_ROOT):
    verify_schema(connection, config, dialect, root)
    return current_revision(connection, config)


def stamp_existing(connection, config: dict, dialect: str, root: Path = SCHEMA_ROOT):
    # Verification is deliberately outside the write transaction: any mismatch
    # raises before alembic_version is created or modified.
    verify_database(connection, config, dialect, root)
    try:
        _stamp(connection, config)
        connection.commit()
    except Exception:
        connection.rollback()
        raise
    return BASELINE_REVISION
