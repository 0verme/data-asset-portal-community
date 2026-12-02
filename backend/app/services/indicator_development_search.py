"""Bounded indicator-only directory search shared by local and remote Ask AI deployments."""

from __future__ import annotations

from dataclasses import dataclass
from difflib import SequenceMatcher

from ..contracts.indicator_development import Coverage, Registration
from .indicator_development import RoleLookup, RoleProposal
from .indicator_development_formula import bind_formula_reference, is_derived_registration
from .indicator_service import IndicatorDataSourceError

_DIRECTORY_LIMIT = 100
_ROLE_LIMIT = 8
_SEARCH_ERRORS = (
    IndicatorDataSourceError,
    ConnectionError,
    TimeoutError,
    PermissionError,
    ValueError,
    KeyError,
)


@dataclass(frozen=True)
class Page:
    items: dict[str, dict]
    total: int
    failed: bool = False

    @property
    def complete(self):
        return not self.failed and self.total == len(self.items)


def read_page(catalog, profile, limit, keyword=None):
    try:
        page = catalog.get_indicator_page(keyword=keyword, page=1, page_size=limit, profile=profile)
        items = {row["id"]: row for row in page["items"] if isinstance(row.get("id"), str) and row["id"]}
        if len(items) != len(page["items"]) or type(page["total"]) is not int or page["total"] < len(items):
            raise ValueError("invalid directory page")
        return Page(items, page["total"])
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
            if operand and is_derived_registration(row) and not exact:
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
    def __init__(self, catalog, profile, check_cancelled):
        self.catalog = catalog
        self.profile = profile
        self.check = check_cancelled
        self.directory = read_page(catalog, profile, _DIRECTORY_LIMIT)
        self.pages = {}

    def coverage_at_publication(self):
        if not self.directory.complete:
            return "retrieval_failed" if self.directory.failed else "catalog_incomplete"
        self.check()
        current = read_page(self.catalog, self.profile, _DIRECTORY_LIMIT)
        if current.failed:
            return "retrieval_failed"
        return "complete" if current == self.directory else "catalog_incomplete"

    def role(self, label, synonyms):
        terms = tuple(dict.fromkeys([label, *synonyms]))
        hits = {}
        truncated = failed = False
        for term in terms:
            self.check()
            if term not in self.pages:
                self.pages[term] = read_page(self.catalog, self.profile, _ROLE_LIMIT, term)
            page = self.pages[term]
            hits.update(page.items)
            failed |= page.failed
            truncated |= page.total > len(page.items)
        # A bounded directory scan recovers close names even if none of the
        # keyword rewrites matches a whole string. Exact names precede near hits.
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
            if rank:
                ranked.append((-rank, code))
        ranked.sort()
        return Pool(
            tuple(code for _, code in ranked[:_ROLE_LIMIT]),
            terms,
            label,
            truncated or len(ranked) > _ROLE_LIMIT,
            failed,
        )
