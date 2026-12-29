"""Catalog joins shared by enrollment, report visibility and the P1 task boundary."""

from dataclasses import dataclass

from sqlalchemy import and_, false, or_, select

from .health_reports_v1 import binding
from .tables import (
    api_asset, asset_table, indicator_item, manual_code_table, mapping_table, push_job,
    push_system, report_asset, root_item, upstream_system,
)


@dataclass(frozen=True)
class Target:
    table: object
    pk: object
    key: object
    name: object
    route: object
    native: str | None = None

    def source(self):
        if self.table is mapping_table:
            return self.table.join(upstream_system, self.table.c.upstream_system_id == upstream_system.c.system_pk)
        if self.table is push_job:
            return self.table.join(push_system, self.table.c.system_id == push_system.c.system_id)
        return self.table

    def match(self, pk, key, parent, parent_key):
        terms = [self.pk == pk]
        if self.table is not indicator_item:
            # Metrics use the existing UUID ledger. Their editable business code
            # is for the portal route only, never the persistent identity.
            terms.append(self.key == key)
        if self.table is not manual_code_table:
            terms.append(self.table.c.is_deleted == "N")
        if self.table is asset_table:
            terms.append(or_(asset_table.c.asset_type.is_(None), asset_table.c.asset_type == "table"))
        if self.table is mapping_table:
            c = upstream_system.c
            terms.extend((c.system_pk == parent, c.system_id == parent_key, c.is_deleted == "N"))
        if self.table is push_job:
            c = push_system.c
            terms.extend((c.system_id == parent, c.system_code == parent_key, c.is_deleted == "N"))
        return and_(*terms)

    def bound(self):
        b = binding.c
        return self.match(b.asset_pk, b.asset_key, b.parent_pk, b.parent_key)


a, i, r, api = asset_table.c, indicator_item.c, report_asset.c, api_asset.c
u, m, j, root, ct = upstream_system.c, mapping_table.c, push_job.c, root_item.c, manual_code_table.c
TABLE = Target(asset_table, a.asset_id, a.table_name, a.table_name, a.asset_id, "table")
TARGETS = {
    "dwm": TABLE,
    "lineage": TABLE,
    "indicator": Target(indicator_item, i.indicator_pk, i.indicator_id, i.indicator_name, i.indicator_id, "indicator"),
    "report": Target(report_asset, r.report_pk, r.report_code, r.report_name, r.report_code, "report"),
    "apiAsset": Target(api_asset, api.api_pk, api.api_code, api.api_name, api.api_code, "api"),
    "upstream": Target(upstream_system, u.system_pk, u.system_id, u.system_name, u.system_pk),
    "mapping": Target(mapping_table, m.table_pk, m.source_table_name, m.source_table_name, m.table_pk),
    "push": Target(push_job, j.job_id, j.job_code, j.job_name, j.job_id),
    "root": Target(root_item, root.root_id, root.root_abbr, root.root_cn_name, root.root_id),
    "codeTable": Target(manual_code_table, ct.table_id, ct.table_code, ct.table_name, ct.table_id),
}


def allowed_binding(modules):
    return and_(binding.c.active == "Y", or_(false(), *(
        and_(binding.c.module == name, select(1).select_from(target.source())
             .where(target.bound()).correlate(binding).exists())
        for name, target in TARGETS.items() if name in modules
    )))


def load_assets(read, rows):
    """One set query per represented module. Fail closed on a missing or retired ID."""
    assets = {}
    for module, target in TARGETS.items():
        ids = {r["binding_id"] for r in rows if r["module"] == module}
        if not ids:
            continue
        query = (
            select(binding.c.binding_id, target.route.label("route"), target.name.label("name"))
            .select_from(binding.join(target.source(), target.bound()))
            .where(binding.c.binding_id.in_(ids), binding.c.module == module, binding.c.active == "Y")
        )
        for row in read(query):
            key = row["binding_id"]
            assets[key] = dict(bindingId=key, module=module, assetId=str(row["route"]), name=row["name"])
    return assets
