"""Bounded indicator-only directory search shared by local and remote Ask AI deployments."""

from __future__ import annotations

import re
from dataclasses import dataclass

from ..contracts.indicator_development import Coverage, Registration
from ..fastapi.public_catalog import project_public_catalog_value
from .indicator_answer import indicator_probe_terms
from .indicator_development import (
    RoleLookup, RoleProposal, bind_proposed_reference, quotes_registration_pair, registration_pair,
    requests_registration,
)
from .indicator_development_formula import is_derived_registration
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
    try:
        rows = project_public_catalog_value(
            catalog.get_indicator_mentions(indicator_probe_terms(question), limit=_ROLE_LIMIT + 1), profile=profile,
        )
        return Page({row["id"]: row for row in rows}, len(rows), failed=len(rows) > _ROLE_LIMIT)
    except _SEARCH_ERRORS:
        return Page({}, 0, failed=True)


@dataclass
class Pool:
    ids: tuple[str, ...]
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
        # A literal or Top-K miss cannot disprove a registration under another name.
        uncertain = source is not None and self.label.casefold() not in source.casefold()
        for code in self.ids:
            row = rows.get(code)
            if row is None:
                continue
            exact = self.label.casefold() in {row.name.casefold(), code.casefold()} or (
                operand and quotes_registration_pair(row, self.label, source)
            )
            if (
                operand
                and is_derived_registration(row)
                and not requests_registration(row, self.label, source or "")
            ):
                parents.append(code)
                # A near composite with no proven operand binding may itself be an alternative.
                if not any(
                    ref.parent_id == code
                    and bind_proposed_reference(row, ref, label=self.label, source=source)
                    for ref in proposal.formula_reference
                ):
                    uncertain = True
                continue
            advice = proposal.advice.get(code)
            grounded = advice and advice.supported_by(row)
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
        elif uncertain or not candidates:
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
        self.pages: dict[str, Page] = {}

    def coverage_at_publication(self):
        self.check()
        if self.directory.failed:
            return "retrieval_failed"
        return "complete" if self.directory.complete else "catalog_incomplete"

    def _public_page(self, term):
        # SQL keyword matches can depend on redacted fields. Search only the
        # bounded projection and allow exact projected identities beyond it.
        key = term.casefold()
        exact, other = {}, {}
        for code, row in self.directory.items.items():
            if key in (code.casefold(), (row["name"] or "").casefold()):
                exact[code] = row
            elif any(key in (row[k] or "").casefold() for k in _PUBLIC_MATCH_FIELDS):
                other[code] = row
        failed = self.directory.failed
        if not self.directory.complete:
            page = read_public_exact_matches(self.catalog, self.profile, term)
            exact.update(page.items)
            failed |= page.failed
        items = exact | other
        return Page(items, len(items), failed=failed)

    def role(self, label, synonyms):
        # The plan may still contain legacy terms. Query just the literal
        # role, using its explicit code for an existing name/code pair.
        self.check()
        pair = registration_pair(label)
        term = pair[1] if pair else label
        if term not in self.pages:
            self.pages[term] = (
                self._public_page(term) if self.public_only
                else read_page(self.catalog, self.profile, _ROLE_LIMIT, term)
            )
        page = self.pages[term]
        ids = tuple(page.items)[:_ROLE_LIMIT]
        return Pool(ids, label, page.total > len(ids), page.failed)
