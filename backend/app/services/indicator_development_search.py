"""Bounded indicator-only directory search shared by local and remote Ask AI deployments."""

from __future__ import annotations

import re
from collections import Counter
from dataclasses import dataclass
from difflib import SequenceMatcher

from ..contracts.indicator_development import Coverage, Registration
from ..fastapi.public_catalog import project_public_catalog_value
from .indicator_answer import indicator_probe_terms
from .indicator_development import RoleLookup, RoleProposal, requests_registration
from .indicator_development_formula import bind_formula_reference, is_derived_registration
from .indicator_service import IndicatorDataSourceError

_DIRECTORY_LIMIT = 100
_ROLE_LIMIT = 8
_PUBLIC_MATCH_FIELDS = ("id", "name", "meaning", "caliber", "caliberFormula")
_SEARCH_ERRORS = (
    IndicatorDataSourceError,
    ConnectionError,
    TimeoutError,
    PermissionError,
    ValueError,
    KeyError,
)


def recall_tokens(text):
    """Preserve identifier-like words; use adjacent pairs for unsegmented CJK text."""
    tokens = set()
    for word in re.findall(r"[a-z0-9_]+|[\u3400-\u9fff]+", text.casefold()):
        if word.isascii():
            if len(word) > 1:
                tokens.add(word)
        else:
            tokens.update(word[i : i + 2] for i in range(len(word) - 1))
    return tokens


@dataclass(frozen=True)
class Page:
    items: dict[str, dict]
    total: int
    failed: bool = False

    @property
    def complete(self):
        return not self.failed and self.total == len(self.items)


def read_page(catalog, profile, limit, keyword=None, *, public_only=False):
    try:
        page = catalog.get_indicator_page(
            keyword=keyword, page=1, page_size=limit, profile=profile, exact_first=True
        )
        page = project_public_catalog_value(page, profile=profile)
        items = {row["id"]: row for row in page["items"] if isinstance(row.get("id"), str) and row["id"]}
        if len(items) != len(page["items"]) or type(page["total"]) is not int or page["total"] < len(items):
            raise ValueError("invalid directory page")
        if public_only:
            items = {code: {key: row.get(key) for key in _PUBLIC_MATCH_FIELDS} for code, row in items.items()}
        return Page(items, page["total"])
    except _SEARCH_ERRORS:
        return Page({}, 0, failed=True)


def read_public_exact_matches(catalog, profile, term) -> Page:
    """Use the database to locate exact IDs/names, then match their projected values."""
    try:
        rows = catalog.get_exact_indicator_matches(term, limit=_ROLE_LIMIT + 1)
        projected = project_public_catalog_value(rows, profile=profile)
        matches = {
            row["id"]: row for row in projected
            if term.casefold() in (row["id"].casefold(), row["name"].casefold())
        }
        return Page(matches, len(matches))
    except _SEARCH_ERRORS:
        return Page({}, 0, failed=True)


def read_public_indicator_mentions(catalog, profile, question) -> Page:
    # SQLite LOWER only folds ASCII. A bounded projected directory can
    # establish Unicode namesakes without relying on the server's collation.
    if any(not char.isascii() and char.lower() != char.upper() for char in question):
        page = read_page(catalog, profile, _DIRECTORY_LIMIT, public_only=True)
        return page if page.complete else Page({}, 0, failed=True)
    try:
        rows = project_public_catalog_value(
            catalog.get_indicator_mentions(indicator_probe_terms(question), limit=_ROLE_LIMIT + 1), profile=profile,
        )
        if len(rows) > _ROLE_LIMIT:
            return Page({}, 0, failed=True)
        return Page({row["id"]: row for row in rows}, len(rows))
    except _SEARCH_ERRORS:
        return Page({}, 0, failed=True)


@dataclass
class Pool:
    ids: tuple[str, ...]
    terms: tuple[str, ...]
    label: str
    truncated: bool
    failed: bool

    def resolve(
        self,
        rows: dict[str, Registration],
        proposal: RoleProposal,
        *,
        operand,
        single_target=False,
        source=None,
    ):
        candidates, parents = [], []
        # Inferred terminology alone cannot establish absence for an unnamed user operand.
        uncertain = source is not None and not any(t.casefold() in source.casefold() for t in self.terms)
        for code in self.ids:
            row = rows.get(code)
            if row is None:
                continue
            exact = self.label.casefold() in {row.name.casefold(), code.casefold()}
            if (
                operand
                and is_derived_registration(row)
                and not requests_registration(row, self.label, source or "")
            ):
                parents.append(code)
                # A near composite with no proven operand binding may itself be an alternative.
                if not any(
                    ref.parent_id == code
                    and bind_formula_reference(
                        row, operand=self.label, part=ref.part, fragment=ref.fragment, quote=ref.quote
                    )
                    for ref in proposal.formula_reference
                ):
                    uncertain = True
                continue
            advice = proposal.advice.get(code)
            grounded = advice and advice.evidence.quote in getattr(row, advice.evidence.field)
            if (exact and (operand or single_target)) or grounded:
                candidates.append(code)
            else:
                # A near name or a keyword hit with no verified comparison is unresolved.
                uncertain = True
        details_complete = all(code in rows for code in self.ids)
        coverage: Coverage = "complete"
        if self.failed:
            coverage = "retrieval_failed"
        elif self.truncated:
            coverage = "candidates_truncated"
        elif not details_complete:
            coverage = "verification_incomplete"
        elif uncertain:
            coverage = "insufficient_evidence"
        return RoleLookup(
            coverage, tuple(candidates), tuple(parents), self.truncated, self.failed, details_complete
        )


class IndicatorSearch:
    def __init__(self, catalog, profile, check_cancelled, *, public_only):
        self.catalog = catalog
        self.profile = profile
        self.check = check_cancelled
        self.public_only = public_only
        self.directory = read_page(catalog, profile, _DIRECTORY_LIMIT, public_only=public_only)
        self.pages = {}
        self.tokens = {
            code: recall_tokens(" ".join(row.get(k) or "" for k in ("name", "meaning", "caliber")))
            for code, row in self.directory.items.items()
        }
        self.frequencies = Counter(token for tokens in self.tokens.values() for token in tokens)

    def coverage_at_publication(self):
        if not self.directory.complete:
            return "retrieval_failed" if self.directory.failed else "catalog_incomplete"
        self.check()
        current = read_page(self.catalog, self.profile, _DIRECTORY_LIMIT, public_only=self.public_only)
        if current.failed:
            return "retrieval_failed"
        return "complete" if current == self.directory else "catalog_incomplete"

    def role(self, label, synonyms):
        terms = tuple(dict.fromkeys([label, *synonyms]))
        hits = {}
        truncated = False
        failed = self.public_only and self.directory.failed
        if self.public_only:
            # A database keyword query can match before redaction. Derive hits
            # and their ranking from the bounded projected directory for guests.
            folded_terms = tuple(term.casefold() for term in terms)
            hits = {
                code: row for code, row in self.directory.items.items()
                if any(term in (row[key] or "").casefold() for term in folded_terms for key in _PUBLIC_MATCH_FIELDS)
            }
        if not self.public_only or not self.directory.complete:
            for term in terms:
                self.check()
                if term not in self.pages:
                    self.pages[term] = (
                        read_public_exact_matches(self.catalog, self.profile, term) if self.public_only
                        else read_page(self.catalog, self.profile, _ROLE_LIMIT, term)
                    )
                page = self.pages[term]
                hits.update(page.items)
                failed |= page.failed
                truncated |= page.total > len(page.items)
        # A bounded directory scan recovers close names even if none of the
        # keyword rewrites matches a whole string. Exact names precede near hits.
        query_tokens = set().union(*(recall_tokens(term) for term in terms))
        ranked = []
        for code, row in (self.directory.items | hits).items():
            name = row["name"].casefold()
            rank = 0
            for term in terms:
                term = term.casefold()
                if term in {name, code.casefold()}:
                    rank = max(rank, 4)
                elif len(term) >= 2 and (term in name or name in term):
                    rank = max(rank, 3)
                elif code in hits:
                    rank = max(rank, 2)
                elif len(term) >= 2:
                    similarity = SequenceMatcher(None, term, name, autojunk=False)
                    if similarity.ratio() >= 0.52 or similarity.find_longest_match().size >= 3:
                        rank = max(rank, 1)
            # A short name may be unrelated lexically while its registered caliber
            # contains the requested measure. Prefer distinctive overlapping terms.
            overlap = query_tokens & self.tokens.get(code, set())
            lexical = sum(1 / self.frequencies[token] for token in sorted(overlap))
            if len(overlap) >= 2 or any(token.isascii() or token in name for token in overlap):
                rank = max(rank, 1)
            if rank:
                ranked.append((-rank, -lexical, code))
        ranked.sort()
        return Pool(
            tuple(code for _, _, code in ranked[:_ROLE_LIMIT]),
            terms,
            label,
            truncated or len(ranked) > _ROLE_LIMIT,
            failed,
        )
