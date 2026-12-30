"""Portable identity comparisons and lock selection for mapping imports."""

import sys
from functools import cache

from sqlalchemy import String, func, or_
from sqlalchemy.ext.compiler import compiles
from sqlalchemy.sql.functions import FunctionElement

from .catalog_labels import TrimCatalogLabel
from .code_ownership import ExactCode


@cache
def _case_variants():
    # Constant for this Python Unicode version. Never retain user-supplied names.
    return tuple(
        (char, char.casefold())
        for char in map(chr, range(sys.maxunicode + 1))
        if char.casefold() != char
    )


class FoldMappingName(FunctionElement):
    """Fold just the characters that could produce part of the requested key."""

    type = String()
    inherit_cache = True

    def __init__(self, column, folded: str):
        # Full case folding is a concatenation of single-character expansions.
        # For equality, each expansion must be a substring of the folded input.
        # Keep expansions in binds so equal SQL shapes can reuse a compiled query.
        pairs = (
            text
            for source, target in _case_variants()
            if target in folded
            for text in (source, target)
        )
        super().__init__(column, *pairs)


@compiles(FoldMappingName)
def _fold_mapping_name(element, compiler, **kw):
    terms = iter(element.clauses)
    sql = compiler.process(TrimCatalogLabel(next(terms)), **kw)
    # Iterative compilation avoids a deep expression tree for a 128-character
    # identifier. A folded character never needs a second replacement.
    for source in terms:
        src = compiler.process(source, **kw)
        dest = compiler.process(next(terms), **kw)
        sql = f"replace({sql}, {src}, {dest})"
    return sql


@compiles(FoldMappingName, "sqlite")
def _sqlite_fold_mapping_name(element, compiler, **kw):
    column = next(iter(element.clauses))
    return compiler.process(func.dap_mapping_fold(column), **kw)


def mapping_name_matches(column, folded: str | None, *, default: str | None = None):
    """NULL and whitespace-only values are equivalent, including DWS empty strings."""
    blank = func.coalesce(func.length(TrimCatalogLabel(column)), 0) == 0
    if folded is None:
        return blank
    match = ExactCode(FoldMappingName(column, folded)) == folded
    return or_(match, blank) if folded == default else match


def import_system_lock_probe(provider: str, eligible):
    """Resolve the InnoDB lock key without locking a secondary index first."""
    if provider != "mysql":
        return None
    # A hard delete holds the primary row before changing the alias index.
    # The probe must run before the write transaction. Even a subquery in a
    # locking SELECT could pin a stale repeatable-read snapshot. This key is
    # only a lock hint. The caller must check the full eligible set again.
    return eligible.with_only_columns(eligible.selected_columns.system_pk).limit(1)
