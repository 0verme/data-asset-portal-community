"""Bound reads that establish the identity of a catalog parent."""

import re

from sqlalchemy import and_, case, func, or_

from ..security.public_field_policy import redact_public_text
from .facade import get_db_profile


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
