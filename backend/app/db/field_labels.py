"""SQL forms of the field labels searched in the compact catalog."""

import sys
from unicodedata import decimal

from sqlalchemy import String, case, func
from sqlalchemy.ext.compiler import compiles
from sqlalchemy.sql.functions import FunctionElement

from ..utils.data_types import DATA_TYPE_ALIASES
from .catalog_labels import ExactCatalogLabel, TrimCatalogLabel


def _decimal_ranges():
    # Match Python re's \d even in PG's C locale. Unicode decimal digits
    # occur in contiguous sets 0..9, so a stride of ten visits each set once.
    for code in range(0, sys.maxunicode + 1, 10):
        digit = decimal(chr(code), None)
        if digit is not None:
            zero = code - digit
            yield f"{chr(zero)}-{chr(zero + 9)}"


_TYPE_DIGITS = "[" + "".join(_decimal_ranges()) + "]"


class FieldTypeLabel(FunctionElement):
    type = String()
    inherit_cache = True


@compiles(FieldTypeLabel, "sqlite")
def _sqlite_type(element, compiler, **kw):
    (value,) = element.clauses
    return compiler.process(func.dap_field_type(value), **kw)


@compiles(FieldTypeLabel)
def _type(element, compiler, **kw):
    (value,) = element.clauses
    raw = func.lower(TrimCatalogLabel(func.coalesce(value, "")))
    # PostgreSQL/DWS and MySQL 8 use different capture group references.
    numeric, varchar = (("numeric($2,$3)", "varchar($2)") if compiler.dialect.name == "mysql"
                        else (r"numeric(\2,\3)", r"varchar(\2)"))
    space = f"[{TrimCatalogLabel.spaces}]*"
    digits = f"{space}({_TYPE_DIGITS}+){space}"
    converted = func.regexp_replace(
        raw, f"^(decimal|numeric){space}[(]{digits},{digits}[)]$", numeric,
    )
    converted = func.regexp_replace(
        converted, f"^(varchar|character varying){space}[(]{digits}[)]$", varchar,
    )
    normalized = case(DATA_TYPE_ALIASES, value=ExactCatalogLabel(raw), else_=func.upper(converted))
    return compiler.process(normalized, **kw)


class FieldSearchText(FunctionElement):
    type = String()
    inherit_cache = True

    def __init__(self, value, keyword):
        # In a C locale lower() leaves e.g. É unchanged. Supply the upper/lower
        # pairs that can affect this literal, without making accents equivalent.
        pairs = {"A": "a"}  # Non-empty strings even for ASCII keywords on DWS.
        for ch in keyword:
            upper = ch.upper()
            if not ch.isascii() and len(upper) == 1 and upper != ch and upper.lower() == ch:
                pairs[upper] = ch
        super().__init__(value, "".join(pairs), "".join(pairs.values()))


@compiles(FieldSearchText, "sqlite")
def _sqlite_lower(element, compiler, **kw):
    value, _, _ = element.clauses
    return compiler.process(func.dap_field_lower(value), **kw)


@compiles(FieldSearchText, "mysql")
def _mysql_lower(element, compiler, **kw):
    value, _, _ = element.clauses
    return compiler.process(ExactCatalogLabel(func.lower(value)), **kw)


@compiles(FieldSearchText)
def _lower(element, compiler, **kw):
    value, upper, lower = element.clauses
    return compiler.process(func.lower(func.translate(value, upper, lower)), **kw)
