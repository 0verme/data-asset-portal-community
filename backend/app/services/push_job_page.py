"""Read one page of visible push jobs without expanding any field collection."""

from sqlalchemy import func, or_, select, true

from ..db.catalog_labels import public_catalog_label
from ..db.field_labels import FieldSearchText
from ..db.tables import push_job
from ..utils.like_utils import LIKE_ESCAPE_CHAR, escape_like_keyword


def job_columns(*, admin):
    job = push_job.c
    public = (
        job.job_id, job.system_id, job.job_code, job.job_name, job.source_file_name, job.target_file_name,
        job.freq_desc, job.freq_type, job.enabled_flag, job.job_desc,
    )
    if not admin:
        return public
    return (*public, job.source_path, job.target_path, job.delimiter_code, job.encoding_type, job.row_count_desc)


def job_page(fetch, system_id, page, page_size, keyword, profile):
    job = push_job.c
    active = (job.system_id == system_id, job.is_deleted == "N")
    filters = list(active)
    labels = [public_catalog_label(column, profile) for column in (job.job_name, job.source_file_name, job.target_file_name)]
    if keyword:
        # Either file name can fall back to the other. The union of matches
        # is the same. Project first so hidden text cannot influence totals.
        pattern = f"%{escape_like_keyword(keyword)}%"
        filters.append(or_(*(
            FieldSearchText(func.coalesce(column, ""), keyword).like(pattern, escape=LIKE_ESCAPE_CHAR) for column in labels
        )))

    # Sort narrow keys, then fetch display values only for this page. Repeat
    # the ordering outside the join, including the code tie-breaker.
    keys = (
        select(job.job_id, job.created_at, job.job_code, func.count().over().label("filtered_total"))
        .where(*filters).order_by(job.created_at.desc(), job.job_code)
        .limit(page_size).offset((page - 1) * page_size).subquery("job_page")
    )
    source = keys.join(push_job, keys.c.job_id == job.job_id)
    totals = [keys.c.filtered_total]
    if keyword:
        # A header read and a later filtered page can see different commits
        # at READ COMMITTED. Keep both counts and the page in one statement.
        # The left join retains the live count even for an empty first page.
        live = select(func.count().label("live_job_count")).select_from(push_job).where(*active).subquery()
        source = live.outerjoin(keys, true()).outerjoin(push_job, keys.c.job_id == job.job_id)
        filtered = keys.c.filtered_total
        if page > 1:
            fallback = select(func.count()).select_from(push_job).where(*filters).correlate(None)
            filtered = func.coalesce(filtered, fallback.scalar_subquery()).label("filtered_total")
        totals = [filtered, live.c.live_job_count]
    rows = fetch(
        select(
            *totals, keys.c.job_code, labels[0].label("job_name"),
            labels[1].label("source_file_name"), labels[2].label("target_file_name"),
            job.freq_desc, job.freq_type, job.enabled_flag,
        )
        .select_from(source).order_by(keys.c.created_at.desc(), keys.c.job_code),
        purpose="push job page", method="get_push_system_view", page=page, page_size=page_size,
    )
    if keyword:
        first = rows[0]
        return (rows if first["job_code"] is not None else []), int(first["filtered_total"] or 0), int(first["live_job_count"])
    total = int(rows[0]["filtered_total"]) if rows else 0
    if not rows and page > 1:
        counts = fetch(
            select(func.count().label("total")).select_from(push_job).where(*active),
            purpose="push jobs past last page", method="get_push_system_view",
        )
        total = int(counts[0]["total"])
    return rows, total, total
