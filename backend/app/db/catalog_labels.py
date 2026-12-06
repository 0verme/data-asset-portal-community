"""Bound database reads for catalog label comparisons."""

from sqlalchemy import func, or_

from ..security.public_field_policy import redact_public_text
from .facade import get_db_profile


def fold_catalog_label(value: str) -> str:
    return " ".join(value.split()).casefold()


def projected_catalog_label(value: str, profile: str) -> str:
    return " ".join(redact_public_text(value, profile=profile).split())


def catalog_label_probe(db_profile, statement, columns, keys, limit, *, profile):
    if get_db_profile(db_profile)["type"] == "sqlite":
        matches = [func.dap_fold_projected_label(column, profile).in_(sorted(keys)) for column in columns]
        return statement.where(or_(*matches)), limit
    # Collations on other engines may disagree with Python. The caller rejects
    # an incomplete label-only projection before treating an identity as unique.
    return statement, 256
