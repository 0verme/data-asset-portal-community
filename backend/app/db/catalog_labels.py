"""Bound database reads for catalog label comparisons."""

from sqlalchemy import func, or_

from .facade import get_db_profile


def fold_catalog_label(value: str) -> str:
    return " ".join(value.split()).casefold()


def catalog_label_probe(profile, statement, columns, keys, limit):
    if get_db_profile(profile)["type"] == "sqlite":
        # Use the same folding as the authority check, including Unicode expansions.
        return statement.where(or_(*(func.dap_fold_label(column).in_(sorted(keys)) for column in columns))), limit
    # Collations on other engines may disagree with Python. The caller rejects
    # an incomplete label-only projection before treating an identity as unique.
    return statement, 256
