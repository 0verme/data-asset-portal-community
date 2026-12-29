"""Exact counts for the two system lists, independently of the current page."""

from sqlalchemy import BINARY, and_, case, cast, func, literal, null, select, tuple_, union_all

from ..db.facade import get_db_profile


def system_page(statement, filters, *, keyword, page, page_size):
    # Expensive keyword predicates include a correlated EXISTS. Evaluate them
    # once, only adding a separate count when an offset yields no window row.
    if str(keyword or "").strip():
        statement = statement.add_columns(func.count().over().label("filtered_total"))
    return statement.where(*filters).limit(page_size).offset((page - 1) * page_size)


def _group_keys(provider, *columns):
    if provider == "mysql":
        # ai_ci merges distinct display strings such as Cafe and Café.
        # Keep raw columns for ONLY_FULL_GROUP_BY and add byte-exact keys
        # (also preserves trailing spaces). Leave filter collation intact.
        return (*columns, *(cast(column, BINARY) for column in columns))
    return columns


def navigation_counts(profile, table, dimensions, projections):
    # Direct detail routes use only the three low-cardinality sidebar facets.
    return (
        select(*projections, func.count().label("total"), literal(1).label("is_summary"))
        .where(table.c.is_deleted == "N")
        .group_by(*_group_keys(get_db_profile(profile)["type"], *dimensions))
    )


def _facet_query(profile, table, dimensions, projections, exact_filters):
    """Keep departments out of the product of all other facet cardinalities."""
    dept = table.c.dept_name
    active = table.c.is_deleted == "N"
    counts = [func.count().label("total")]
    if exact_filters:
        # Count at row granularity. Comparing the displayed bucket labels in
        # Python would change aliases, NULL handling and database collation.
        matched = case((and_(*exact_filters), 1), else_=0)
        counts.append(func.sum(matched).label("matched"))

    provider = get_db_profile(profile)["type"]
    if provider == "postgres":
        return (
            select(*projections, dept, func.grouping(dept).label("is_summary"), *counts)
            .where(active)
            .group_by(func.grouping_sets(tuple_(*dimensions), tuple_(dept)))
        )

    # SQLite, MySQL and the JDBC path use two simple raw-column groups in
    # one round trip. The discriminator also handles a real NULL department.
    return union_all(
        select(*projections, null().label("dept_name"), literal(1).label("is_summary"), *counts)
        .where(active).group_by(*_group_keys(provider, *dimensions)),
        select(*(null() for _ in projections), dept, literal(0), func.count(),
               *([null()] if exact_filters else []))
        .where(active).group_by(*_group_keys(provider, dept)),
    )


def system_counts(profile, table, dimensions, *, filters, keyword, page, rows, fetch, projections=None):
    """Return global buckets, live system count, and exact filtered total."""
    search = bool(str(keyword or "").strip())
    # A lone predicate on either list is the mandatory live-row test.
    exact_filters = filters if not search and len(filters) > 1 else ()
    buckets = fetch(_facet_query(profile, table, dimensions, projections or dimensions, exact_filters),
                    "global facets")
    summaries = [row for row in buckets if int(row["is_summary"])]
    global_total = sum(int(row["total"]) for row in summaries)
    if not search:
        total = sum(int(row["matched"]) for row in summaries) if exact_filters else global_total
    elif rows:
        total = int(rows[0]["filtered_total"])
    elif page == 1:
        total = 0
    else:
        count = select(func.count().label("total")).select_from(table).where(*filters)
        total = int(fetch(count, "out-of-range search count")[0]["total"])
    return buckets, global_total, total
