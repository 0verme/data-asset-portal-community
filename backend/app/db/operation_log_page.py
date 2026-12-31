"""Select the exact total and one ordered page of operation log rows."""

from __future__ import annotations

import sqlite3

from sqlalchemy import BigInteger, case, func, literal, select, true

from .tables import operation_log as log


def log_page_statement(provider, predicates, columns, *, keyword, offset, page_size):
    """Use a single statement snapshot, including when a page is empty."""
    if offset >= 2**63:
        # No signed BIGINT count can reach this offset. Never bind it to a driver.
        return select(func.count().label("total")).select_from(log).where(*predicates)

    source = log
    if keyword and provider in ("postgres", "sqlite"):
        # Evaluate the four substring matches once. Only narrow keys can
        # spill to temporary storage. Keep ordinary ordered index scans
        # independent of the count, especially for broad time ranges.
        source = select(log.c.id, log.c.created_at).where(*predicates).cte("log_matches")
        if provider == "sqlite" and sqlite3.sqlite_version_info >= (3, 35):
            source = source.prefix_with("MATERIALIZED", dialect="sqlite")
        predicates = ()

    tally = select(func.count().label("total")).select_from(source).where(*predicates).cte("log_count")
    skip = literal(offset, BigInteger())
    has_page = select(tally.c.total).scalar_subquery() > skip
    page = (
        select(source.c.id).where(*predicates)
        .order_by(source.c.created_at.desc(), source.c.id.desc()).offset(skip)
    )
    if provider == "sqlite":
        # LIMIT 0 avoids walking an ordered index for an out-of-range page.
        page = page.limit(case((has_page, page_size), else_=0))
    else:
        page = page.where(has_page).limit(page_size)

    keys = page.subquery("log_page")
    # The left joins preserve a single count-only row for empty pages.
    return (
        select(*columns, tally.c.total)
        .select_from(tally.outerjoin(keys, true()).outerjoin(log, log.c.id == keys.c.id))
        .order_by(log.c.created_at.desc(), log.c.id.desc())
    )
