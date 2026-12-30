"""Read a page of job summaries or one job with its fields, in one snapshot."""

from sqlalchemy import desc, func, literal, null, or_, select, true

from ..db.catalog_labels import public_catalog_label
from ..db.field_labels import FieldSearchText
from ..db.tables import push_job, push_job_field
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


def _with_details(header, details, *ordering):
    """One statement, one header, then only the requested rows.

    Keep large parent descriptions off each child. A numeric key can be reused
    after deletion, so never fetch fields or an overflow count in another read.
    """
    rows = details.subquery("detail_rows")
    first = header.add_columns(literal(0).label("part"), *(null().label(c.key) for c in rows.c))
    rest = select(*(null() for _ in header.selected_columns), literal(1), *rows.c)
    return first.union_all(rest).order_by("part", *ordering)


def job_with_fields(parent, job_code, *, admin):
    job = push_job.c
    selected = (
        select(*(column for column in job_columns(admin=admin) if column is not job.system_id))
        .where(job.system_id == select(parent.c.system_id).scalar_subquery(),
               job.job_code == job_code, job.is_deleted == "N")
        .limit(1).cte("selected_job")
    )
    header = select(*parent.c, *selected.c).select_from(parent.outerjoin(selected, true()))
    field = push_job_field.c
    fields = select(
        field.field_name, field.field_cn_name, field.field_order,
        field.source_code, field.data_type, field.field_meaning,
    ).where(field.is_deleted == "N", field.job_id == select(selected.c.job_id).scalar_subquery())
    return _with_details(header, fields, "field_order", "field_name")


def job_page(parent, page, page_size, keyword, profile):
    system_id = select(parent.c.system_id).scalar_subquery()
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
        .limit(page_size).offset((page - 1) * page_size).cte("job_page")
    )
    # Use the page's exact total when available. Only an empty deep page
    # needs the fallback. Both branches see the same statement snapshot.
    total = select(keys.c.filtered_total).limit(1).scalar_subquery()
    fallback = select(func.count()).select_from(push_job).where(*filters).scalar_subquery() if page > 1 else 0
    header = select(*parent.c, func.coalesce(total, fallback).label("filtered_total"))
    jobs = select(
        keys.c.created_at, keys.c.job_code, labels[0].label("job_name"),
        labels[1].label("source_file_name"), labels[2].label("target_file_name"),
        job.freq_desc, job.freq_type, job.enabled_flag,
    ).select_from(keys.join(push_job, keys.c.job_id == job.job_id))
    return _with_details(header, jobs, desc("created_at"), "job_code")
