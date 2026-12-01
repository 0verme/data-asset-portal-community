"""Compile a bounded literal-keyword plan from the existing natural-language plan."""

from __future__ import annotations

import re

from .search_synonyms import GENERIC_SEARCH_VOCABULARY

_IDENTIFIER = re.compile(r"[A-Za-z_][A-Za-z0-9_$]*(?:[.-][A-Za-z0-9_$]+)*")
# Shared with the existing fast path for a whole literal identifier.
IDENTIFIER_ONLY = re.compile(r"[`\"']?[A-Za-z_][A-Za-z0-9_$]*(?:\.[A-Za-z_][A-Za-z0-9_$]*)*[`\"']?\Z")
_TERM = re.compile(r"[\u3400-\u9fff]+|[A-Za-z_][A-Za-z0-9_$]*")
_VOCABULARY = frozenset(term for group in GENERIC_SEARCH_VOCABULARY for term in group.terms)
# Asset types and question words provide little evidence of entity identity.
_GENERIC = frozenset("""
表 数据表 汇总表 来源表 父表 字段 结果字段 指标 报表 接口 资产 数据 目录 统计
查询 汇总 定义 口径 统计口径 计算口径 周期 日期 统计日期 统计周期 日期口径
区别 说明 来源 血缘 如何 哪个 哪些 什么 定位 对应 哪一列 api
the and what which how from for is are table field report indicator column source lineage
""".split())


def preferred_scope(question: str) -> str:
    """Use a single explicit asset type as a preference for multi-query searches."""
    markers = {
        "asset": r"字段|一列|数据表|汇总表|明细表|父表|来源表|张表|\b(?:tables?|columns?|fields?)\b",
        "indicator": r"指标|\b(?:metrics?|indicators?)\b",
        "report": r"报表|[日周月季年]报|\breports?\b",
        "api": r"接口|\bapis?\b",
    }
    scopes = [scope for scope, pattern in markers.items() if re.search(pattern, question, re.I)]
    return scopes[0] if len(scopes) == 1 else "all"


def local_keywords(question: str, concepts: list[str], queries: list[str], limit: int) -> list[str]:
    """Prefer explicit identifiers, then short business terms grounded in the question.

    Agreement between independent planner rewrites is a useful tiebreaker. A
    known term inside a Chinese compound can use the provider's existing alias
    fallback; never split opaque identifiers into component words.
    """
    original = question.strip()
    identifiers = list(dict.fromkeys(
        token for token in _IDENTIFIER.findall(original)
        if token.casefold() not in _GENERIC
        and (any(c in token for c in "_.$-") or any(c.isdigit() for c in token)
             or token.isupper())
    ))
    if _IDENTIFIER.fullmatch(original.strip("`'\"")):
        return [original.strip("`'\"")]
    ascii_tokens = {token.casefold() for token in _IDENTIFIER.findall(original)}
    terms = set()
    rewrites = list(dict.fromkeys(q for q in queries if q != original))
    for phrase in [*concepts, *rewrites]:
        if phrase == original:
            continue
        for term in dict.fromkeys(_TERM.findall(phrase)):
            if term.isascii() and term.casefold() not in ascii_tokens:
                continue
            if (2 <= len(term) <= 32 and term.casefold() not in _GENERIC
                    and term in original and term not in identifiers):
                terms.add(term)
    # A literal recognized by the existing vocabulary already has an exact-first
    # search path. Prefer it when the planner also proposed it as a keyword.
    def priority(term):
        support = sum(term in rewrite for rewrite in rewrites) + int(any(term in c for c in concepts))
        known = term.casefold() in _VOCABULARY
        return -(support + int(known)), not known, -len(term), original.index(term), term

    ranked = sorted(terms, key=priority)
    # Spend the first slots on distinct entities; keep overlapping variants in reserve.
    distinct = []
    variants = []
    for term in ranked:
        if any(term in other or other in term for other in distinct):
            variants.append(term)
        else:
            distinct.append(term)
    return (identifiers + distinct + variants)[:limit] or [original]
