"""SQL forms of the field labels searched in the compact catalog."""

import sys
from functools import cache
from itertools import groupby
from unicodedata import decimal

from sqlalchemy import String, case, func, or_
from sqlalchemy.ext.compiler import compiles
from sqlalchemy.sql.functions import FunctionElement

from ..utils.data_types import DATA_TYPE_ALIASES
from .catalog_labels import ExactCatalogLabel, TrimCatalogLabel, public_catalog_label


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


# Uppercase and titlecase letters for which lower().upper() is not the
# original character. Dotted I is handled separately as a two-codepoint result.
# The test suite checks the complete runtime Unicode range for omissions.
_EXTRA_UPPER = "ǅǈǋǲϴẞᾈᾉᾊᾋᾌᾍᾎᾏᾘᾙᾚᾛᾜᾝᾞᾟᾨᾩᾪᾫᾬᾭᾮᾯᾼῌῼΩKÅ"


def _lower_pairs(keyword):
    pairs = {"A": "a"}  # Non-empty strings even for ASCII keywords on DWS.
    for ch in dict.fromkeys(keyword):
        upper = ch.upper()
        if len(upper) == 1 and upper != ch and upper.lower() == ch:
            pairs[upper] = ch
    for upper in _EXTRA_UPPER:
        if upper.lower() in keyword:
            pairs[upper] = upper.lower()
    return pairs


# Blocks containing Cased or Case_Ignorable characters. Only searches for
# sigma need this pattern. Keep the first such request independent of the
# large unassigned and ideographic ranges. Checked against Python in CI.
_SIGMA_BLOCKS = (
    (0, 0x3100), (0xA000, 0xAC00), (0xFB00, 0x12000), (0x13400, 0x13500),
    (0x16000, 0x17000), (0x1AF00, 0x1BD00), (0x1CF00, 0x1F400), (0xE0000, 0xE0200),
)


def _character_class(points):
    ranges = []
    for _, group in groupby(enumerate(points), key=lambda item: item[1] - item[0]):
        values = [chr(point) for _, point in group]
        ranges.append(values[0] + "-" + values[-1] if len(values) > 2 else "".join(values))
    return "[" + "".join(ranges) + "]"


@cache
def _final_sigma_pattern():
    # Unicode Final_Sigma looks past Case_Ignorable characters in both
    # directions. Derive the two disjoint sets from the runtime lower() rules
    # even on servers where POSIX character classes recognize only ASCII.
    cased, ignored = [], []
    for code in (n for start, end in _SIGMA_BLOCKS for n in range(start, end)):
        char = chr(code)
        if ("AΣ" + char).lower()[1] == "σ":
            cased.append(code)
        elif ("AΣ" + char + "A").lower()[1] == "σ":
            ignored.append(code)
    letter = _character_class(cased)
    skip = _character_class(ignored) + "*"
    return f"({letter}{skip})Σ(?!{skip}{letter})"


class _FinalSigma(FunctionElement):
    type = String()
    inherit_cache = True


@compiles(_FinalSigma, "sqlite")
def _sqlite_sigma(element, compiler, **kw):
    # dap_field_lower already uses Python's contextual casing.
    return compiler.process(next(iter(element.clauses)), **kw)


@compiles(_FinalSigma)
def _final_sigma(element, compiler, **kw):
    (column,) = element.clauses
    pattern = _final_sigma_pattern()
    if compiler.dialect.name == "mysql":
        converted = func.regexp_replace(ExactCatalogLabel(column), pattern, "$1ς", 1, 0, "c")
    else:
        converted = func.regexp_replace(column, pattern, r"\1ς", "g")
    return compiler.process(converted, **kw)


class FieldSearchText(FunctionElement):
    type = String()
    inherit_cache = True

    def __init__(self, value, keyword):
        # In the PostgreSQL C locale lower() leaves non-ASCII uppercase
        # unchanged. Supply only pairs that can affect this literal.
        if "i" in keyword or "\u0307" in keyword:
            value = func.replace(value, "İ", "i\u0307")
        if "σ" in keyword or "ς" in keyword:
            value = _FinalSigma(value)
        pairs = _lower_pairs(keyword)
        super().__init__(value, "".join(pairs), "".join(pairs.values()))


class _SearchLabel(FunctionElement):
    type = String()
    inherit_cache = True


@compiles(_SearchLabel)
def _search_label(element, compiler, **kw):
    _, projected = element.clauses
    return compiler.process(projected, **kw)


@compiles(_SearchLabel, "sqlite")
def _sqlite_search_label(element, compiler, **kw):
    # Avoid calling a Python function for every ordinary value. Match the
    # projection policy's delimiters with instr, which scans past NUL.
    raw, projected = element.clauses
    delimiters = or_(func.instr(raw, ":"), func.instr(raw, "="))
    return compiler.process(case((delimiters, projected), else_=raw), **kw)


class CatalogSearchText(FieldSearchText):
    """Keep the catalog's native MySQL collation for substring searches."""

    inherit_cache = True

    @classmethod
    def folded(cls, column, profile, term):
        text = func.coalesce(_SearchLabel(column, public_catalog_label(column, profile)), "")
        if not term.isascii():
            return cls(text, term)
        # These are the only non-ASCII letters whose lowercase contains
        # ASCII. For other literals no Unicode translation pass is needed.
        if "i" in term:
            text = func.replace(text, "İ", "i\u0307")
        if "k" in term:
            text = func.replace(text, "K", "k")
        return func.lower(text)


@compiles(FieldSearchText, "sqlite")
def _sqlite_lower(element, compiler, **kw):
    value, _, _ = element.clauses
    return compiler.process(func.dap_field_lower(value), **kw)


@compiles(FieldSearchText, "mysql")
def _mysql_lower(element, compiler, **kw):
    value, _, _ = element.clauses
    folded = func.lower(value)
    if not isinstance(element, CatalogSearchText):
        folded = ExactCatalogLabel(folded)
    return compiler.process(folded, **kw)


@compiles(FieldSearchText)
def _lower(element, compiler, **kw):
    value, upper, lower = element.clauses
    return compiler.process(func.lower(func.translate(value, upper, lower)), **kw)
