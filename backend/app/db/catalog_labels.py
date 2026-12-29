"""Bound reads that establish the identity of a catalog parent."""

import re

from sqlalchemy import String, and_, case, func, or_
from sqlalchemy.ext.compiler import compiles
from sqlalchemy.sql.functions import FunctionElement

from ..security.public_field_policy import redact_public_text, reference_text_masks
from ..utils.indicator_dimension import DIMENSION_CODE_RE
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


@compiles(TrimCatalogLabel)
def _trim_label(element, compiler, **kw):
    (value,) = element.clauses
    if compiler.dialect.name == "mysql":
        ends = f"^[{_LABEL_SPACES}]+|[{_LABEL_SPACES}]+$"
        result = func.regexp_replace(value, ends, "")
    elif compiler.dialect.name == "sqlite":
        result = func.trim(value, _LABEL_SPACES)
    else:
        result = func.btrim(value, _LABEL_SPACES)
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


class ReferenceLabel(FunctionElement):
    """Project the searchable label *before* filtering, deduplication and pagination."""

    type = String()
    inherit_cache = True

    def __init__(self, column, profile):
        replacement, masks = reference_text_masks(profile)
        super().__init__(column, profile, replacement, *masks)


@compiles(ReferenceLabel, "sqlite")
def _sqlite_reference_label(element, compiler, **kw):
    value, profile, *_ = element.clauses
    return compiler.process(func.dap_reference_label(value, profile), **kw)


@compiles(ReferenceLabel)
def _reference_label(element, compiler, **kw):
    value, _, replacement, *patterns = element.clauses
    masked = value
    for pattern in patterns:
        if compiler.dialect.name == "mysql":
            masked = func.regexp_replace(masked, pattern, replacement, 1, 0, "i")
        else:
            masked = func.regexp_replace(masked, pattern, replacement, "gi")
    # Most labels cannot contain a URI, credential, path or locator. Avoid
    # running regexes for them, including when scanning for an exact total.
    may_need_mask = or_(value.contains(":"), value.contains("="))
    return compiler.process(case((may_need_mask, masked), else_=value), **kw)


def projected_catalog_label(value: str, profile: str) -> str:
    # The text policy's locator, credential, URI and path rules use these delimiters.
    if ":" in value or "=" in value:
        value = redact_public_text(value, profile=profile)
    return value


def fold_catalog_label(value: str) -> str:
    return " ".join(value.split()).casefold()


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
