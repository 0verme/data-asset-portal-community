"""Catalog-driven parsing for safe metadata-count questions.

This module recognizes narrow data-table and report-asset count intents.
Table filters are never invented: they must match the current asset-list facet
catalog supplied by the caller. Unsupported report filters fail closed. It
never generates or executes SQL.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any


_FIELD_COUNT_PATTERN = re.compile(
    r"(?:多少|几)\s*(?:个)?\s*(?:字段|列)|(?:字段|列)\s*(?:的\s*)?(?:数量|总数|个数|多少|几)",
    re.IGNORECASE,
)

_TABLE_QUANTITY = r"(?:多少|几)\s*(?:张|个)?\s*(?:数据\s*)?表"

_COUNT_PATTERNS = (
    re.compile(_TABLE_QUANTITY, re.IGNORECASE),
    re.compile(r"(?<!报)(?:数据\s*)?表\s*(?:的\s*)?(?:数量|总数|个数)", re.IGNORECASE),
    re.compile(r"(?<!报)(?:数据\s*)?表(?!示).{0,8}(?:多少|几|数量|总数|个数)", re.IGNORECASE),
    re.compile(r"\bhow\s+many\s+(?:data\s+)?tables?\b", re.IGNORECASE),
    re.compile(r"\b(?:data\s+)?table\s+(?:count|number)\b", re.IGNORECASE),
    re.compile(r"\bcount\s+of\s+(?:data\s+)?tables?\b", re.IGNORECASE),
    re.compile(r"\btotal\s+(?:number\s+of\s+)?(?:data\s+)?tables?\b", re.IGNORECASE),
)

_REPORT_COUNT_PATTERNS = (
    re.compile(r"(?:多少|几)\s*(?:张|个|份)?\s*(?:个\s*)?(?:报表资产|报表)", re.IGNORECASE),
    re.compile(
        r"(?:报表资产|报表)\s*(?:的\s*)?(?:(?:总数|数量|个数)(?:\s*(?:是|有))?(?:多少|几)?|(?:有|共有|一共|总共)\s*(?:多少|几)\s*(?:张|个|份)?)",
        re.IGNORECASE,
    ),
    re.compile(r"\bhow\s+many\s+reports?\b", re.IGNORECASE),
    re.compile(r"\b(?:reports?|report\s+assets?)\s+(?:count|number|total)\b", re.IGNORECASE),
    re.compile(r"\b(?:total\s+(?:number\s+of\s+)?reports?|number\s+of\s+reports?)\b", re.IGNORECASE),
)

_TABLE_ASSET_REFERENCE_PATTERN = re.compile(r"(?<!报)(?:数据\s*)?表(?!示)", re.IGNORECASE)
_REPORT_ASSET_REFERENCE_PATTERN = re.compile(r"报表资产目录|报表目录|报表资产|报表|\breports?\b|\breport\b", re.IGNORECASE)
_COUNT_CUE_PATTERN = re.compile(
    r"多少|几|数量|总数|个数|一共|总共|共有|\b(?:count|number|total|how\s+many)\b",
    re.IGNORECASE,
)

_WAREHOUSE = r"(?:请问\s*)?(?:当前\s*)?(?:数仓|数据仓库)"
_LOCATION_LINK = r"(?:\s*(?:[中里]\s*的?|的)\s*|\s+)"
_WAREHOUSE_LOCATION = re.compile(_WAREHOUSE + _LOCATION_LINK)
_WAREHOUSE_TOTAL = re.compile(
    rf"{_WAREHOUSE}(?:{_LOCATION_LINK})?"
    rf"(?:(?:一共|总共|共)?\s*有?\s*{_TABLE_QUANTITY}|"
    r"(?:数据\s*)?表\s*的?\s*(?:数量|总数|个数)(?:是多少)?)\s*[？?。]?"
)

# These are generic question words, not business-domain aliases. Dimension
# aliases always come from the live catalog, never from this list.
_GENERIC_REMAINDERS = (
    "当前数据资产目录", "当前dap目录", "数据资产目录", "资产目录", "当前目录", "dap目录",
    "当前系统", "目前系统", "现有系统", "本系统", "全系统", "整个系统", "本目录",
    "数据表", "报表资产", "报表", "数据", "表",
    "how many", "total number of", "number of", "count of", "table count", "tables count", "count", "number",
    "data tables", "data table", "tables", "table", "reports", "report", "catalog", "assets", "asset", "data",
    "一共", "总共", "总计", "共有", "所有", "全部", "多少张", "几张", "多少个", "多少份", "几份", "份",
    "是多少", "多少", "几", "数量", "总数", "个数", "有", "的", "中", "当前", "现在", "请问",
    "帮我", "能否", "可以", "是", "和", "在", "按", "what", "are", "the", "all", "how", "many", "total",
    "please", "in", "of", "has", "have", "do", "we", "you", "current", "currently", "system",
)


@dataclass(frozen=True)
class CountDimension:
    code: str
    display_name: str
    matched_as: str
    inferred: bool


@dataclass(frozen=True)
class MetadataCountIntent:
    domain: CountDimension | None = None
    layer: CountDimension | None = None


@dataclass(frozen=True)
class _Alias:
    dimension: str
    code: str
    display_name: str
    text: str
    inferred: bool


@dataclass(frozen=True)
class _Match:
    start: int
    end: int
    dimension: str
    code: str
    display_name: str
    alias: str
    inferred: bool


def has_field_count_cue(query: str) -> bool:
    """Narrow the existing count exclusion for evidence checks.

    Both “有几个字段” and “有哪几个字段” must bypass table/report counts.
    Only the former asks for a total.
    """
    return any(
        not query[:match.start()].rstrip().endswith("哪")
        for match in _FIELD_COUNT_PATTERN.finditer(query)
    )


def is_metadata_count_query(query: str) -> bool:
    """Return whether *query* explicitly asks for a data-table count."""
    normalized = " ".join(str(query or "").split()).casefold()
    if _FIELD_COUNT_PATTERN.search(normalized):
        return False
    return any(pattern.search(normalized) for pattern in _COUNT_PATTERNS)


def is_report_count_query(query: str) -> bool:
    """Return whether *query* explicitly asks for a report-asset count."""
    normalized = " ".join(str(query or "").split()).casefold()
    if _FIELD_COUNT_PATTERN.search(normalized):
        return False
    return any(pattern.search(normalized) for pattern in _REPORT_COUNT_PATTERNS)


def classify_count_query(query: str) -> str | None:
    """Classify supported count wording without confusing reports with tables.

    A compound question that mentions both asset types and a count cue is
    deliberately returned as ``ambiguous_count`` so neither count can be
    silently substituted for the other.
    """
    normalized = " ".join(str(query or "").split()).casefold()
    if _FIELD_COUNT_PATTERN.search(normalized):
        return None
    mentions_both = (
        _TABLE_ASSET_REFERENCE_PATTERN.search(normalized)
        and _REPORT_ASSET_REFERENCE_PATTERN.search(normalized)
        and _COUNT_CUE_PATTERN.search(normalized)
    )
    if mentions_both:
        return "ambiguous_count"
    table_count = is_metadata_count_query(normalized)
    report_count = is_report_count_query(normalized)
    if table_count and report_count:
        return "ambiguous_count"
    if table_count:
        return "metadata_count"
    if report_count:
        return "report_count"
    return None


def _layer_aliases(code: str, display_name: str) -> list[tuple[str, bool]]:
    aliases: dict[str, bool] = {}
    for value in (code, display_name):
        text = str(value or "").strip()
        if text:
            aliases[text] = False
    # Derive conservative, generic variants from the configured layer label.
    # E.g. a catalog label "数据集市层" may be spoken as "集市"; this maps to
    # whatever layer currently owns that label and does not assume a fixed code.
    labels = [str(display_name or "").strip()]
    for label in tuple(labels):
        if label.endswith("层") and len(label) > 1:
            labels.append(label[:-1])
    for label in tuple(labels):
        if label.startswith("数据") and len(label) > 2:
            labels.append(label[2:])
    for label in labels:
        if len(label) >= 2:
            aliases.setdefault(label, True)
    return list(aliases.items())


def _aliases(catalog: Any) -> list[_Alias]:
    if not isinstance(catalog, dict):
        raise ValueError("asset filter catalog is malformed")
    aliases: list[_Alias] = []
    for row in catalog.get("domains", []):
        if not isinstance(row, dict):
            raise ValueError("asset domain catalog is malformed")
        code = str(row.get("code") or "").strip()
        name = str(row.get("name") or "").strip()
        if not code or not name:
            continue
        aliases.append(_Alias("domain", code, name, name, False))
        aliases.append(_Alias("domain", code, name, code, False))
    for row in catalog.get("layers", []):
        if not isinstance(row, dict):
            raise ValueError("asset layer catalog is malformed")
        code = str(row.get("code") or "").strip()
        name = str(row.get("name") or "").strip()
        if not code:
            continue
        display_name = name or code
        aliases.extend(
            _Alias("layer", code, display_name, alias, inferred)
            for alias, inferred in _layer_aliases(code, display_name)
        )
    return aliases


def _find_matches(query: str, aliases: list[_Alias]) -> list[_Match]:
    matches: list[_Match] = []
    for item in aliases:
        alias = item.text.casefold()
        if not alias:
            continue
        if re.fullmatch(r"[a-z0-9_-]+", alias):
            pattern = re.compile(rf"(?<![a-z0-9_]){re.escape(alias)}(?![a-z0-9_])", re.IGNORECASE)
            occurrences = ((match.start(), match.end()) for match in pattern.finditer(query))
        else:
            occurrences = _substring_occurrences(query, alias)
        for start, end in occurrences:
            matches.append(
                _Match(start, end, item.dimension, item.code, item.display_name, item.text, item.inferred)
            )
    return matches


def _substring_occurrences(value: str, needle: str):
    start = 0
    while True:
        index = value.find(needle, start)
        if index < 0:
            return
        yield index, index + len(needle)
        start = index + 1


def _select_dimension(
    matches: list[_Match], dimension: str
) -> tuple[CountDimension | None, list[_Match], bool]:
    candidates = [item for item in matches if item.dimension == dimension]
    if not candidates:
        return None, [], False

    # Multiple catalog entries claiming the same exact phrase are ambiguous.
    by_span: dict[tuple[int, int], set[str]] = {}
    for item in candidates:
        by_span.setdefault((item.start, item.end), set()).add(item.code)
    if any(len(codes) > 1 for codes in by_span.values()):
        return None, candidates, True

    # Prefer the longest live catalog value when one value contains another
    # (for example, a short domain name embedded in a longer domain name).
    kept: list[_Match] = []
    for item in candidates:
        shadowed = any(
            other.code != item.code
            and other.start <= item.start
            and other.end >= item.end
            and (other.start, other.end) != (item.start, item.end)
            for other in candidates
        )
        if not shadowed:
            kept.append(item)
    distinct_codes = {item.code for item in kept}
    if len(distinct_codes) != 1:
        return None, kept, True

    code = next(iter(distinct_codes))
    selected = [item for item in kept if item.code == code]
    # Prefer a direct catalog value over a derived natural-language alias.
    selected.sort(key=lambda item: (item.inferred, -(item.end - item.start)))
    match = selected[0]
    return (
        CountDimension(
            code=match.code,
            display_name=match.display_name,
            matched_as="catalog_alias" if match.inferred else "catalog_value",
            inferred=match.inferred,
        ),
        selected,
        False,
    )


def _remove_matches(query: str, matches: list[_Match]) -> str:
    chars = list(query)
    for item in matches:
        # Bind optional labels to the actual facet. A second, unresolved
        # “主题域” or “层” must survive even if the first facet was recognized.
        label = "主题域" if item.dimension == "domain" else r"(?:数据)?分?层"
        modifier = re.search(rf"(?:某个\s*|{label}\s*[:：=]?\s*)$", query[:item.start])
        suffix = re.match(rf"\s*(?:的\s*)?{label}", query[item.end:])
        start = modifier.start() if modifier else item.start
        end = item.end + suffix.end() if suffix else item.end
        for index in range(start, end):
            chars[index] = " "
    return "".join(chars)


def _has_unknown_scope(remainder: str, *, allow_vague_modifier: bool = False) -> bool:
    normalized = remainder.casefold()
    generic_words = [
        word for word in _GENERIC_REMAINDERS
        if allow_vague_modifier or word != "数据"
    ]
    # Remove generic grammar longest-first. These words do not resolve a
    # dimension; any meaningful residue is an unrecognized scope and must fail
    # closed rather than silently becoming an unfiltered total.
    for word in sorted(generic_words, key=len, reverse=True):
        normalized = normalized.replace(word.casefold(), " ")
    normalized = re.sub(r"[\s\W_]+", "", normalized, flags=re.UNICODE)
    return bool(normalized)


def needs_field_total(without_labels: str) -> bool:
    """A count-named asset alone cannot discharge a request for a total."""
    if _COUNT_CUE_PATTERN.search(without_labels):
        return True
    # Only a location or definition request can disambiguate a masked name.
    # Unknown qualifiers and polite requests do not establish either intent.
    request = without_labels.rstrip(" ?？。").removesuffix("是什么").rstrip()
    location = "在哪" in request and request.endswith(("里", "表"))
    return not (location or request.endswith(("含义", "定义")))


def resolve_report_count_intent(query: str) -> bool:
    """Return whether a report count is explicitly unfiltered and supported.

    Report filters are not implemented by this intent. Any meaningful residue
    (for example a domain, type, status, or owner condition) fails closed rather
    than degrading to an all-reports count.
    """
    normalized = " ".join(str(query or "").split()).casefold()
    remainder = _REPORT_ASSET_REFERENCE_PATTERN.sub(" ", normalized)
    return not _has_unknown_scope(remainder)


def resolve_metadata_count_intent(
    query: str,
    catalog: Any,
) -> MetadataCountIntent | None:
    """Resolve filters from catalog values, or return ``None`` if ambiguous.

    Call this only after :func:`is_metadata_count_query` returned true. ``None``
    means the user supplied an unknown, conflicting, or overlapping scope; an
    empty ``MetadataCountIntent`` is an explicit request for the full catalog.
    """
    normalized = " ".join(str(query or "").split()).casefold()
    live_aliases = _aliases(catalog)
    matches = _find_matches(normalized, live_aliases)
    domain, domain_matches, domain_ambiguous = _select_dimension(matches, "domain")
    layer, layer_matches, layer_ambiguous = _select_dimension(matches, "layer")
    if domain_ambiguous or layer_ambiguous:
        return None

    for domain_match in domain_matches:
        for layer_match in layer_matches:
            if domain_match.start < layer_match.end and layer_match.start < domain_match.end:
                # The same phrase may name a domain and a layer. Do not guess.
                return None

    selected_matches = [*domain_matches, *layer_matches]
    remainder = _remove_matches(normalized, selected_matches)
    # A warehouse location may introduce a catalog facet or a complete global
    # table-count question. Never strip it from an unresolved business name.
    if selected_matches:
        first_facet = min(item.start for item in selected_matches)
        if _WAREHOUSE_LOCATION.fullmatch(normalized[:first_facet]):
            remainder = remainder[first_facet:]
    elif _WAREHOUSE_TOTAL.fullmatch(normalized):
        return MetadataCountIntent()
    if _has_unknown_scope(
        remainder,
        allow_vague_modifier=domain is not None or layer is not None,
    ):
        return None
    return MetadataCountIntent(domain=domain, layer=layer)


__all__ = [
    "CountDimension",
    "MetadataCountIntent",
    "classify_count_query",
    "has_field_count_cue",
    "is_metadata_count_query",
    "is_report_count_query",
    "needs_field_total",
    "resolve_metadata_count_intent",
    "resolve_report_count_intent",
]
