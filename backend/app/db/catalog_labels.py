"""Bound reads that establish the identity of a catalog parent."""

import re
from functools import cache

from sqlalchemy import String, Text, and_, any_, case, cast, false, func, literal, literal_column, or_
from sqlalchemy.dialects.postgresql import array
from sqlalchemy.ext.compiler import compiles
from sqlalchemy.sql.functions import FunctionElement

from ..security.public_field_policy import (
    FIELD_CLASS_CONNECTION, catalog_uri_patterns, mysql_catalog_masks, mysql_catalog_uri_patterns,
    public_field_class_visible, reference_text_masks,
)
from ..utils.indicator_dimension import DIMENSION_CODE_RE
from .catalog_text import fold_catalog_label, projected_catalog_label as projected_catalog_label
from .facade import get_db_profile


class ExactCatalogLabel(FunctionElement):
    """Keep distinct display values separate under MySQL's accent/case-insensitive default."""

    type = String()
    inherit_cache = True


@compiles(ExactCatalogLabel)
def _exact_label(element, compiler, **kw):
    (value,) = element.clauses
    return compiler.process(value, **kw)


@compiles(ExactCatalogLabel, "mysql")
def _mysql_exact_label(element, compiler, **kw):
    (value,) = element.clauses
    return compiler.process(value.collate("utf8mb4_bin"), **kw)


# The Python read contract uses str.strip(), including e.g. tabs and ideographic space.
_LABEL_SPACES = ("\t\n\v\f\r\x1c\x1d\x1e\x1f \x85\xa0\u1680\u2000\u2001\u2002\u2003\u2004\u2005"
                 "\u2006\u2007\u2008\u2009\u200a\u2028\u2029\u202f\u205f\u3000")


class TrimCatalogLabel(FunctionElement):
    type = String()
    inherit_cache = True
    spaces = _LABEL_SPACES


class TrimBrowserLabel(TrimCatalogLabel):
    """ECMAScript String.trim differs from Python strip for these six characters."""

    inherit_cache = True
    spaces = _LABEL_SPACES.replace("\x1c\x1d\x1e\x1f", "").replace("\x85", "") + "\ufeff"


@compiles(TrimBrowserLabel)
@compiles(TrimCatalogLabel)
def _trim_label(element, compiler, **kw):
    (value,) = element.clauses
    if compiler.dialect.name == "mysql":
        ends = f"^[{element.spaces}]+|[{element.spaces}]+$"
        result = func.regexp_replace(value, ends, "")
    elif compiler.dialect.name == "sqlite":
        result = func.trim(value, element.spaces)
    else:
        result = func.btrim(value, element.spaces)
    return compiler.process(result, **kw)


class IndicatorDimensionCode(FunctionElement):
    """Match the same valid, normalized codes as the indicator directory."""

    type = String()
    inherit_cache = True


@compiles(IndicatorDimensionCode)
def _dimension_code(element, compiler, **kw):
    (column,) = element.clauses
    if compiler.dialect.name == "sqlite":
        return compiler.process(func.dap_indicator_dimension(column), **kw)
    value = TrimCatalogLabel(column)
    if compiler.dialect.name == "mysql":
        test = func.regexp_like(value, DIMENSION_CODE_RE.pattern, "c")
    else:
        test = value.regexp_match(DIMENSION_CODE_RE.pattern)
    return compiler.process(case((test, func.lower(value)), else_=""), **kw)


def _sql_reference_mask(pattern: str) -> str:
    # These policy expressions use ASCII keywords, \s and negated character
    # classes. SQL regexes (notably PG in a C locale) may interpret whitespace
    # and ignore-case differently from Python re. Spell out the extra characters
    # in the bind values without altering any of the displayed input text.
    pattern = pattern.replace(r"[^\s", "[^" + _LABEL_SPACES).replace(r"[\s", "[" + _LABEL_SPACES)
    pattern = pattern.replace(r"\s", "[" + _LABEL_SPACES + "]")
    pattern = pattern.replace("A-Za-z", "A-Za-zİıſK")
    return pattern.translate(str.maketrans({"i": "[iİı]", "s": "[sſ]", "k": "[kK]"}))


@cache
def _mask_bind(pattern):
    # Only the fixed, server-defined policy patterns reach this function.
    # Reuse one Core bind per rule across all searched columns so named
    # drivers do not send the same long regex dozens of times.
    return literal(pattern)


class ReferenceLabel(FunctionElement):
    """Project the searchable label *before* filtering, deduplication and pagination."""

    type = String()
    inherit_cache = True

    def __init__(self, column, profile):
        replacement, masks = reference_text_masks(profile)
        super().__init__(column, profile, replacement, *(_mask_bind(_sql_reference_mask(p)) for p in masks))


def _policy_pattern(pattern, options):
    # A keyword page may apply the same mask hundreds of times. The
    # provider can bind these constants once per scope in a single row.
    shared = options.get("catalog_patterns")
    if shared is None:
        return _mask_bind(pattern)
    slot = shared.setdefault(pattern, len(shared))
    return literal_column(f"catalog_masks.rx{slot}")


def _needs_mask(value):
    # Bind complete patterns so a qmark driver and a format driver consume
    # the same fragment. SQLite LIKE stops at NUL, so use instr there.
    return or_(value.like("%:%"), value.like("%=%"))


@compiles(ReferenceLabel, "sqlite")
def _sqlite_reference_label(element, compiler, **kw):
    value, profile, *_ = element.clauses
    return compiler.process(func.dap_reference_label(value, profile), **kw)


@compiles(ReferenceLabel)
def _reference_label(element, compiler, **kw):
    value, _, replacement, *patterns = element.clauses
    masked = value
    for pattern in patterns:
        if kw.get("catalog_patterns") is not None:
            pattern = _policy_pattern(pattern.value, kw)
        masked = func.regexp_replace(masked, pattern, replacement, "gi")
    # Most labels cannot contain a URI, credential, path or locator. Avoid
    # running regexes for them, including when scanning for an exact total.
    return compiler.process(case((_needs_mask(value), masked), else_=value), **kw)


def public_catalog_label(column, profile):
    if not public_field_class_visible(FIELD_CLASS_CONNECTION, profile):
        return ReferenceLabel(column, profile)
    return _InternalLabel(column)


class _InternalLabel(FunctionElement):
    """Catalog users can see a connection endpoint, never its credentials."""

    type = String()
    inherit_cache = True


@compiles(_InternalLabel, "sqlite")
def _sqlite_internal_label(element, compiler, **kw):
    (value,) = element.clauses
    return compiler.process(func.dap_internal_label(value), **kw)


@compiles(_InternalLabel)
def _internal_label(element, compiler, **kw):
    (value,) = element.clauses

    def replace(source, pattern, replacement):
        return func.regexp_replace(source, _policy_pattern(_sql_reference_mask(pattern), kw), replacement, "gi")

    uri, authority, empty_fragment, followed, last = catalog_uri_patterns()
    sanitized = replace(value, authority, r"\1")
    sanitized = replace(sanitized, empty_fragment, "")
    sanitized = replace(sanitized, followed, r"\1")
    sanitized = replace(sanitized, last, "")
    uri_pattern = _policy_pattern(_sql_reference_mask(uri), kw)
    masked = case((value.regexp_match(uri_pattern, flags="i"), sanitized), else_=value)
    replacement, (_, *patterns) = reference_text_masks("internal")
    for pattern in patterns:
        masked = replace(masked, pattern, replacement)
    return compiler.process(case((_needs_mask(value), masked), else_=value), **kw)


@compiles(ReferenceLabel, "mysql")
@compiles(_InternalLabel, "mysql")
def _mysql_label(element, compiler, **kw):
    value, *options = element.clauses
    uri, credentials, paths, locators = mysql_catalog_masks()

    def bind(pattern):
        return _policy_pattern(_sql_reference_mask(pattern), kw)

    def replace(source, pattern, replacement):
        return func.regexp_replace(source, bind(pattern), replacement, 1, 0, "i")

    masked = value
    if isinstance(element, _InternalLabel):
        for pattern, keep in zip(mysql_catalog_uri_patterns(), ("$1", "$1$2", "$1$2", "$1$2", "$1$2"), strict=True):
            masked = replace(masked, pattern, keep)
        masked = case((func.regexp_like(value, bind(uri), "i"), masked), else_=value)
        replacement, _ = reference_text_masks("internal")
        patterns = (credentials, paths)
    else:
        _, replacement, *rules = options
        patterns = (uri, credentials, paths, locators)[:len(rules)]
    for pattern in patterns:
        masked = replace(masked, pattern, replacement)
    # Even plain SQL often includes ':' or '='. Check the suffixes of
    # all policy keys next to those separators, plus URI and JDBC markers,
    # before invoking ICU on long descriptions. Never truncate the input.
    possible = func.regexp_like(func.reverse(value), bind(r"//:|:cbdj|[:=]\s*(?:[bdehlnrty]|am|ir)"), "i")
    return compiler.process(case((and_(_needs_mask(value), possible), masked), else_=value), **kw)


def catalog_like(column, profile, patterns, dialect):
    # As in portal search, MySQL CAST AS CHAR follows the connection
    # collation, which may differ from the source column.
    def folded(expression):
        return func.lower(cast(expression, String))

    def matches(expression):
        value = folded(expression)
        return or_(*(value.like(pattern, escape=escape) for pattern, escape in patterns))

    # Regex rules bound via a derived table have the connection collation.
    # Convert before REGEXP_REPLACE too, or MySQL can reject a source column
    # whose collation differs from the connection (error 1267).
    # Providers extending a built-in entity may also register numeric
    # columns. SQL regexes must see text even on the first mask check.
    source = cast(column, String if dialect == "mysql" else Text)
    projected = public_catalog_label(source, profile)
    if dialect == "postgres" and len(patterns) > 1 and all(escape is None for _, escape in patterns):
        # LIKE ANY evaluates its left operand once. Patterns requiring an
        # explicit escape character must use separate LIKE clauses.
        return folded(projected).like(any_(array([pattern for pattern, _ in patterns])))
    if dialect == "sqlite" or (dialect == "mysql" and len(patterns) > 1):
        # Check the policy delimiters once for the whole union. In the
        # usual case no per-term projection is needed.
        return case(
            (column.is_(None), false()),
            (or_(func.instr(column, ":"), func.instr(column, "=")), matches(projected)),
            else_=matches(column),
        )
    return matches(projected)


def catalog_label_probe(db_profile, statement, name, title, rules, *, profile):
    if get_db_profile(db_profile)["type"] == "sqlite":
        name_key = func.dap_fold_projected_label(name, profile)
        title_key = func.dap_fold_projected_label(title, profile)
        ranked = []
        for code, label, rank in sorted(rules, key=lambda slot: -slot[2]):
            conditions = []
            if code:
                conditions.append(name_key == fold_catalog_label(code))
            if label:
                conditions.append(title_key == fold_catalog_label(label))
            ranked.append((and_(*conditions), rank))
        score = case(*ranked, else_=0).label("label_score")
        return statement.add_columns(score).where(or_(*(clause for clause, _ in ranked))).order_by(score.desc()), True

    # Han characters survive case folding and projection unless they are part
    # of the redaction marker itself. They can bound a portable prefilter.
    anchors = []
    for code, label, _ in rules:
        for column, text in ((name, code), (title, label)):
            fragments = re.findall(r"[\u3400-\u9fff]+", text.replace("[已隐藏]", " "))
            if fragments:
                anchors.append(column.contains(max(fragments, key=len), autoescape=True))
                break
        else:
            return statement, False
    return statement.where(or_(*anchors)), False
