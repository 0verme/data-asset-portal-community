"""Page and search a single asset's visible columns, without loading DDL or risks."""

from sqlalchemy import and_, case, func, or_, select

from ..db.catalog_labels import ExactCatalogLabel, ReferenceLabel, TrimBrowserLabel
from ..db.field_labels import FieldSearchText, FieldTypeLabel
from ..db.tables import asset_field
from ..security.public_field_policy import redact_reference_text
from ..utils.data_types import normalize_data_type
from ..utils.like_utils import LIKE_ESCAPE_CHAR, escape_like_keyword
from ..utils.pagination import resolve_paging


def _scope(asset_id, lineage):
    f = asset_field.c
    terms = [f.asset_id == asset_id, f.is_deleted == "N"]
    if lineage:
        terms.append(func.length(TrimBrowserLabel(f.field_name)) > 0)
    return terms


def field_count(fetch, asset_id):
    query = select(func.count().label("n")).select_from(asset_field).where(*_scope(asset_id, True))
    return int(fetch(query)[0]["n"])


def _same(left, right):
    # MySQL's binary text collation may still treat trailing spaces as padding.
    return and_(ExactCatalogLabel(left) == ExactCatalogLabel(right), func.length(left) == func.length(right))


def _title(f):
    return case(
        (func.length(f.field_cn_name) > 0, f.field_cn_name),
        (func.length(f.field_desc) > 0, f.field_desc),
        else_=f.field_name,
    )


def _matching_keys(asset_id, view, keyword, profile):
    lineage = view == "lineage"
    f = asset_field.c
    keys = select(f.field_id, f.field_order, f.field_name).where(*_scope(asset_id, lineage))
    if not keyword:
        return keys

    # Filter the same projected labels as the browser, including its combined
    # comment. No raw description or connection information can affect a hit.
    labels = keys.add_columns(
        ReferenceLabel(f.field_name, profile).label("name"),
        ReferenceLabel(_title(f), profile).label("title"),
    )
    if view != "mapping":
        labels = labels.add_columns(ReferenceLabel(FieldTypeLabel(f.data_type), profile).label("kind"))
    if lineage:
        description = func.coalesce(f.field_desc, "")
        labels = labels.add_columns(ReferenceLabel(description, profile).label("description"))
    labels = labels.subquery()
    c = labels.c
    comment = c.title
    if lineage:
        comment = case(
            (_same(c.title, c.name), c.description),
            (or_(func.length(c.description) == 0, _same(c.description, c.title)), c.title),
            else_=c.title + " · " + c.description,
        )
    pattern = "%" + escape_like_keyword(keyword) + "%"
    columns = (c.name, c.title) if view == "mapping" else (c.name, c.kind, comment)
    return select(c.field_id, c.field_order, c.field_name).where(or_(*(
        FieldSearchText(column, keyword).like(pattern, escape=LIKE_ESCAPE_CHAR)
        for column in columns
    )))


def field_page(fetch, asset_id, *, view, profile, keyword="", page=None, page_size=None):
    f = asset_field.c
    page, size = resolve_paging(page, page_size)
    keys = _matching_keys(asset_id, view, keyword.strip(TrimBrowserLabel.spaces).lower(), profile).subquery()
    # Only carry narrow keys through the window and sort. Read descriptions
    # and flags for the selected page by primary key, never the enum payload.
    window = (
        select(keys.c.field_id, func.count().over().label("matched"))
        .order_by(keys.c.field_order, keys.c.field_name, keys.c.field_id)
        .limit(size).offset((page - 1) * size).subquery()
    )
    extra = {
        "lineage": (f.data_type, f.field_desc),
        "manual": (f.data_type, f.nullable_flag, f.pk_flag, f.partition_flag),
        "mapping": (),
    }[view]
    rows = fetch(
        select(window.c.matched, f.field_id, f.field_name, _title(f).label("title"), *extra)
        .select_from(window.join(asset_field, window.c.field_id == f.field_id))
        .order_by(f.field_order, f.field_name, f.field_id)
    )
    total = int(rows[0]["matched"]) if rows else 0
    if not rows and page > 1:
        total = int(fetch(select(func.count().label("n")).select_from(keys))[0]["n"])

    def project(row):
        item = {
            "assetId": asset_id, "fieldId": int(row["field_id"]),
            "name": redact_reference_text(row["field_name"], profile),
            "cn": redact_reference_text(row["title"], profile),
        }
        if view == "mapping":
            return item
        item["type"] = redact_reference_text(normalize_data_type(row["data_type"]), profile)
        if view == "lineage":
            item["description"] = redact_reference_text(row["field_desc"], profile)
        else:
            item.update(nullable=str(row["nullable_flag"]).upper() == "Y", pk=str(row["pk_flag"]).upper() == "Y",
                        part=str(row["partition_flag"]).upper() == "Y")
        return item

    return {"page": page, "pageSize": size, "items": [project(row) for row in rows], "total": total}
