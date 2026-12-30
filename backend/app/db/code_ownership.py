"""Ownership of historical code groups shared by manual and portal dictionaries."""

from sqlalchemy import LargeBinary, String, case, cast, func
from sqlalchemy.ext.compiler import compiles
from sqlalchemy.sql.functions import FunctionElement

from .catalog_labels import TrimCatalogLabel


class ExactCode(FunctionElement):
    """Compare the raw spelling, including accents and trailing spaces."""

    type = String()
    inherit_cache = True


@compiles(ExactCode)
def _exact_code(element, compiler, **kw):
    (column,) = element.clauses
    if compiler.dialect.name == "mysql":
        # Even utf8mb4_bin can ignore trailing spaces (PAD SPACE).
        value = cast(column, LargeBinary)
    else:
        value = column.collate("BINARY" if compiler.dialect.name == "sqlite" else "C")
    return compiler.process(value, **kw)


class HeaderCode(FunctionElement):
    """Match the ASCII group read by Python strip().upper() for an old header."""

    type = String()
    inherit_cache = True


@compiles(HeaderCode)
def _header_code(element, compiler, **kw):
    (column,) = element.clauses
    # Avoid normalizing ordinary codes. Keep non-ASCII characters that uppercase
    # into ASCII consistent across SQLite, C locales and Unicode-aware databases.
    if compiler.dialect.name == "sqlite":
        legacy = column.op("GLOB")("*[^A-Z0-9_]*")
    elif compiler.dialect.name == "mysql":
        legacy = func.regexp_like(column, "[^A-Z0-9_]", "c")
    else:
        legacy = column.collate("C").regexp_match("[^A-Z0-9_]")
    value = TrimCatalogLabel(column)
    for letter in "iıſßﬀﬁﬂﬃﬄﬅﬆ":
        value = func.replace(value, letter, letter.upper())
    return compiler.process(case((legacy, func.upper(value)), else_=column), **kw)
