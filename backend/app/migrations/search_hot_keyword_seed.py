"""Small, neutral starter recommendations for the public search portal.

These are administrator-preconfigured suggestions, not keywords ranked from
search activity. Existing values are never overwritten by an upgrade.
"""

from __future__ import annotations

import json
from collections.abc import Iterable, Mapping
from pathlib import Path
from typing import Any

AI_EXAMPLE_CATEGORY = "ai_example"
DEVELOPMENT_CATEGORY = "indicator_development"
HOT_KEYWORD_TYPE = "hot_keyword"


def recommendation_type(category: str) -> str:
    if category in (AI_EXAMPLE_CATEGORY, DEVELOPMENT_CATEGORY):
        return category
    return HOT_KEYWORD_TYPE


_STARTER_CONTENT = json.loads(
    (Path(__file__).resolve().parents[3] / "config" / "portal-recommendation-defaults.json").read_text(encoding="utf-8")
)


def _defaults(item_type: str) -> tuple[dict[str, Any], ...]:
    return tuple(
        {"keyword": keyword, "category": "all" if item_type == HOT_KEYWORD_TYPE else item_type,
         "sort_order": position * 10, "enabled": "Y"}
        for position, keyword in enumerate(_STARTER_CONTENT[item_type], start=1)
    )


DEFAULT_SEARCH_HOT_KEYWORD_SEEDS = _defaults(HOT_KEYWORD_TYPE)
DEFAULT_SEARCH_AI_EXAMPLE_SEEDS = _defaults(AI_EXAMPLE_CATEGORY)
DEFAULT_DEVELOPMENT_SEEDS = _defaults(DEVELOPMENT_CATEGORY)


def _plan_seeds(
    existing_rows: Iterable[Mapping[str, Any]],
    seeds: tuple[dict[str, Any], ...],
) -> list[dict[str, Any]]:
    existing: set[tuple[str, str]] = set()
    maximum_id = 0
    for row in existing_rows:
        try:
            maximum_id = max(maximum_id, int(row.get("id") or 0))
        except (TypeError, ValueError):
            pass
        keyword = str(row.get("keyword") or "").strip()
        category = str(row.get("category") or "all").strip() or "all"
        if keyword:
            existing.add((keyword, category))

    missing: list[dict[str, Any]] = []
    for seed in seeds:
        key = (seed["keyword"], seed["category"])
        if key in existing:
            continue
        maximum_id += 1
        missing.append({"id": maximum_id, **seed})
        existing.add(key)
    return missing


def plan_search_hot_keyword_seed(
    existing_rows: Iterable[Mapping[str, Any]],
) -> list[dict[str, Any]]:
    """Return missing seed rows with collision-free, deterministic integer IDs."""
    return _plan_seeds(existing_rows, DEFAULT_SEARCH_HOT_KEYWORD_SEEDS)


DEFAULTS_BY_TYPE = {
    AI_EXAMPLE_CATEGORY: DEFAULT_SEARCH_AI_EXAMPLE_SEEDS,
    DEVELOPMENT_CATEGORY: DEFAULT_DEVELOPMENT_SEEDS,
    HOT_KEYWORD_TYPE: DEFAULT_SEARCH_HOT_KEYWORD_SEEDS,
}


def plan_recommendation_defaults(existing_rows, scope="all"):
    seeds = (tuple(row for group in DEFAULTS_BY_TYPE.values() for row in group)
             if scope == "all" else DEFAULTS_BY_TYPE[scope])
    return _plan_seeds(existing_rows, seeds)


def plan_example_upgrade(existing_rows):
    """Populate absent example groups once, at the schema revision boundary."""
    categories = {row["category"] for row in existing_rows}
    seeds = tuple(row for group in (DEFAULT_SEARCH_AI_EXAMPLE_SEEDS, DEFAULT_DEVELOPMENT_SEEDS)
                  for row in group if row["category"] not in categories)
    return _plan_seeds(existing_rows, seeds)
