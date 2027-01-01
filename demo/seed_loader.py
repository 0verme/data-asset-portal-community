#!/usr/bin/env python3
"""Shared repository demo seed loader.

Every demo seed (SQLite / PostgreSQL / DWS) draws from the same fictional
retail datasets and plans rows for every repository module using the canonical
migration schema. External execution remains metadata-only and fictional.

``backend/schema`` is the schema source of truth: the columns planned here
match the baseline SQL exactly (e.g. ``p_asset_domain`` keys on
``domain_code``, not ``domain_id``).
"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

try:
    from .indicator_path_contract import (
        flatten_indicator_path_tree,
        validate_indicator_path_contract,
    )
except ImportError:  # imported as a top-level script from demo/
    from indicator_path_contract import (
        flatten_indicator_path_tree,
        validate_indicator_path_contract,
    )

DATASETS_DIR = Path(__file__).resolve().parent / "datasets"

# Keep code-table seed IDs outside the small IDs used by the forward migration.
# Natural-key conflict handling then lets the demo seed run after migrations and
# remain compatible with older databases that used IDs starting at one.
DEMO_CODE_CATEGORY_ID_BASE = 1000
DEMO_CODE_ITEM_ID_BASE = 10000
# Older demo installations can already have operator-created rows starting at 9.
STOCK_EVENTS_ID = 1001

# Keep demo push rows inside the backend PUSH_AUTH_TYPE contract. The legacy
# value is retained only so seeders can repair databases created by older
# Community releases.
DEMO_PUSH_AUTH_TYPE = "密钥认证"
LEGACY_DEMO_PUSH_AUTH_TYPE = "演示占位配置"

# Canonical asset domain codes (baseline: p_asset_domain.domain_code PK).
DOMAIN_CODE_BY_NAME = {
    "商品": "PRODUCT",
    "会员": "MEMBER",
    "交易": "TRADE",
    "门店": "STORE",
    "库存": "INVENTORY",
    "营销": "MARKETING",
    "履约": "FULFILLMENT",
    "售后": "SERVICE",
}

DOMAIN_OWNER_BY_NAME = {
    "商品": "商品数据组",
    "会员": "会员增长数据组",
    "交易": "交易数仓组",
    "门店": "门店经营分析组",
    "库存": "供应链数据组",
    "营销": "营销归因数据组",
    "履约": "履约物流数据组",
    "售后": "客户体验数据组",
}

# Community demo admin account. Seed scripts hash the password themselves.
ADMIN_USER = {
    "id": 1,
    "username": "admin",
    "password": "123456",
    "display_name": "演示管理员",
    "role": "admin",
    "status": "ACTIVE",
}

# Compatibility projection consumed by the demo seed plan; canonical values live
# in config/default-menus.json. portal has no menu row: it is the fixed landing page.
_DEFAULT_MENU_MANIFEST = json.loads(
    (Path(__file__).resolve().parents[1] / "config" / "default-menus.json").read_text(encoding="utf-8")
)
DEMO_MENUS = [
    (
        item["id"], item["code"], item["name"], item["icon"], item["path"],
        item["order"], item["navPlacement"], "Y" if item["adminOnly"] else "N",
        "Y" if item["status"] == "enabled" else "N", item["desc"],
    )
    for item in _DEFAULT_MENU_MANIFEST
]


def load_dataset(name: str) -> list[dict]:
    path = DATASETS_DIR / name
    return __import__("json").loads(path.read_text(encoding="utf-8"))


def validate_demo_indicator_path_contract() -> list[dict]:
    """Reject mismatched Demo paths before a seed plan can be applied."""
    path_tree = load_dataset("indicator_paths.json")
    indicators = load_dataset("indicators.json")
    validate_indicator_path_contract(path_tree, indicators)
    return path_tree


def demo_push_system_codes() -> tuple[str, ...]:
    """Return the exact push-system codes owned by the Community demo."""
    return tuple(item["code"] for item in load_dataset("push_systems.json"))


def normalized_seed_key(column, value, *, exported_sql=False):
    # Use normalization to detect collisions, never to accept a different identity.
    if column in {"table_code", "category_code", "source_key", "asset_type", "external_id",
                  "field_name", "source_table_name", "target_layer_code", "target_table_name",
                  "load_mode", "source_field_name", "target_field_name"}:
        if exported_sql:
            return f"lower(btrim({value}, E' \\t\\n\\r\\013\\f'))"
        return f"lower(trim({value}, char(32, 9, 10, 13, 11, 12)))"
    return value


# The first two unbound retail headers shipped with different descriptions.
# Only these exact descriptions are interchangeable with today's seed text.
LEGACY_HEADER_REMARKS = {
    "ORDER_STATUS": "全渠道零售订单生命周期状态。历史共享条目保留为只读示例。",
    "CHANNEL_TYPE": "全渠道销售与会员来源渠道标准枚举（线上/门店/小程序/直播）。",
}


def legacy_code_conflict(code, *, exported_sql=False):
    """Only the exact shared ORDER_STATUS group is expected before registration."""
    key = normalized_seed_key("category_code", "category_code", exported_sql=exported_sql)
    condition = f"{key} = ?"
    if code == "ORDER_STATUS":
        return condition + " AND category_code <> ?", (code.lower(), code)
    return condition, (code.lower(),)


REFERENCE_IDENTITY_COLUMNS = ("field_pk", "table_id", "asset_id", "field_id", "standard_version_id", "source_role")


def reference_seed_history(plan, schema_prefix, reference_ids):
    """Match the lookup identity, not the UUID assigned by the first author."""
    rows = [row for row in plan["p_mapping_reference"]["rows"] if row[0] in reference_ids]
    key = " AND ".join(f"{column} = ?" for column in REFERENCE_IDENTITY_COLUMNS)
    keys = " OR ".join(f"({key})" for _ in rows)
    params = tuple(value for row in rows for value in row[1:7])
    return f"EXISTS (SELECT 1 FROM {schema_prefix}p_mapping_reference WHERE {keys})", params


def reference_seed_inputs(plan):
    """Protect reference-fixture inputs used by seeded or operator-authored history."""
    assets = {row[1] for row in plan.get("p_manual_code_registration", {}).get("rows", ()) if len(row) > 2}
    fields = plan.get("p_field_mapping_field", {}).get("rows", ())
    linked_fields = {row[1] for row in plan.get("p_mapping_reference", {}).get("rows", ())}
    mapping_ids = {row[1] for row in fields if row[0] in linked_fields}
    inputs = {("p_asset_table", asset_id): ("asset_id", (asset_id,)) for asset_id in assets}
    inputs.update({("p_asset_field", row[0]): ("asset_id", (row[1],))
                   for row in plan.get("p_asset_field", {}).get("rows", ()) if row[1] in assets})
    for table_id in mapping_ids:
        field_ids = tuple(row[0] for row in fields if row[1] == table_id)
        inputs[("p_field_mapping_table", table_id)] = ("field_pk", field_ids)
        inputs.update({("p_field_mapping_field", pk): ("field_pk", field_ids) for pk in field_ids})
    return inputs


def endpoint_history(schema_prefix, endpoint):
    column, params = endpoint
    placeholders = ", ".join("?" for _ in params)
    return f"EXISTS (SELECT 1 FROM {schema_prefix}p_mapping_reference WHERE {column} IN ({placeholders}))", params


def reference_seed_guards(plan, schema_prefix=""):
    """Match only IDs/identities used by the synthetic registrations."""
    bindings = plan["p_manual_code_registration"]["rows"]
    header_ids = {row[0] for row in bindings}
    asset_ids = {row[1] for row in bindings}
    refs = plan["p_mapping_reference"]["rows"]
    reference_fields = {row[1] for row in refs}
    mapping_ids = {row[1] for row in plan["p_field_mapping_field"]["rows"] if row[0] in reference_fields}
    mappings = [row for row in plan["p_field_mapping_table"]["rows"] if row[0] in mapping_ids]
    # The interval example is independent of the registered mapping and
    # must always check for ID conflicts, including soft-deleted objects.
    source_ids = {row[1] for row in mappings} | {STOCK_EVENTS_ID}
    upstream_ids = {row[2] for row in mappings} | {STOCK_EVENTS_ID}
    # Once the reference exists, let the product retain its original snapshot
    # and report REVIEW/UNAVAILABLE if the user edits the live mapping.
    pending = tuple(row[0] for row in refs)
    inputs = reference_seed_inputs(plan)
    for table, keys, extra, subset in (
        ("p_manual_code_table", (("table_id",), ("table_code",)), ("table_name", "table_style", "created_by"),
         lambda row: row[0] in header_ids),
        ("p_asset_table", (("asset_id",), ("source_key", "asset_type", "external_id")),
         ("table_name", "schema_name", "qualified_name", "is_deleted"), lambda row: row[0] in asset_ids),
        ("p_asset_field", (("field_id",), ("asset_id", "field_name")),
         ("data_type", "pk_flag", "is_deleted"), lambda row: row[1] in asset_ids),
        ("p_field_mapping_table", (("table_pk",), ("upstream_system_id", "source_table_name", "target_layer_code",
                                                  "target_table_name", "load_mode")),
         ("data_source_id", "is_deleted"), lambda row: row[0] in mapping_ids),
        ("p_field_mapping_field", (("field_pk",), ("table_pk", "source_field_name", "target_field_name")),
         ("mapping_rule", "is_deleted"), lambda row: row[1] in mapping_ids),
        ("p_upstream_system", (("system_pk",), ("system_id",)),
         ("data_source_id", "is_deleted"), lambda row: row[0] in upstream_ids),
        ("p_upstream_change_log", (("change_id",),), ("system_pk", "system_id", "change_type"),
         lambda row: row[0] == STOCK_EVENTS_ID),
        ("p_data_source", (("source_id",), ("source_code",)),
         ("is_deleted",), lambda row: row[0] in source_ids),
        ("p_manual_code_table_standard", (("standard_version_id",), ("table_id", "edition_key")),
         ("authority", "standard_code", "scheme", "edition", "evidence_ref", "effective_from"), lambda row: True),
        ("p_mapping_reference", (("reference_id",),),
         ("field_pk", "table_id", "asset_id", "field_id", "standard_version_id", "source_role",
          "join_condition", "processing_note", "mapping_snapshot"), lambda row: True),
    ):
        spec = plan[table]
        columns = [column for key in keys for column in key] + list(extra)
        # Directory and mapping rows default to active; refuse a soft-deleted identity.
        indices = [spec["columns"].index(column) if column != "is_deleted" else None for column in columns]
        grouped = {}
        for row in spec["rows"]:
            if subset(row):
                endpoint = inputs.get((table, row[0]))
                history = (endpoint_history(schema_prefix, endpoint) if endpoint else
                           reference_seed_history(plan, schema_prefix, pending)
                           if table in {"p_upstream_system", "p_data_source"} and row[0] != STOCK_EVENTS_ID else ("", ()))
                grouped.setdefault(history, []).append([row[i] if i is not None else "N" for i in indices])
        for (history, params), rows in grouped.items():
            yield table, {"columns": columns, "rows": rows}, keys, history, params


def legacy_upstream_source(plan, source_id, schema_prefix=""):
    """Old system edits copied system_id into source_code. Require the original binding and edit history."""
    system = next(row for row in plan["p_upstream_system"]["rows"] if row[1] == source_id)
    return (
        f"EXISTS (SELECT 1 FROM {schema_prefix}p_data_source d "
        f"JOIN {schema_prefix}p_upstream_system u ON u.data_source_id = d.source_id "
        f"JOIN {schema_prefix}p_upstream_change_log h ON h.system_pk = u.system_pk "
        "WHERE d.source_id = ? AND u.system_pk = ? AND u.system_id = ? "
        "AND d.source_code = u.system_id AND h.system_id = u.system_id AND h.change_type = 'UPDATE_SYSTEM' "
        "AND d.is_deleted = 'N' AND u.is_deleted = 'N')",
        (source_id, system[0], system[2]),
    )


def reference_seed_condition(table, row, plan, schema_prefix, inputs):
    """Guard new dependent rows against existing governance edits on seed replay.

    Use parameters for values in SQLite and the SQL generator's normal literal
    serializer for exported SQL. Existing editions/references stay insert-only.
    """
    def planned(table_name, pk):
        spec = plan[table_name]
        values = next(candidate for candidate in spec["rows"] if candidate[0] == pk)
        return dict(zip(spec["columns"], values, strict=True))

    def live(table_name, pk, *columns):
        values = planned(table_name, pk)
        columns = (plan[table_name]["columns"][0], *columns)
        predicates = " AND ".join(f"{column} = ?" for column in columns)
        if table_name == "p_asset_table":
            predicates += " AND catalog_name IS NULL AND database_name IS NULL"
        return (f"EXISTS (SELECT 1 FROM {schema_prefix}{table_name} WHERE {predicates} AND is_deleted = 'N')",
                tuple(values[column] for column in columns))

    def unchanged_header(table_id):
        header = planned("p_manual_code_table", table_id)
        remarks = [header.pop("remark")]
        if header["table_code"] in LEGACY_HEADER_REMARKS:
            remarks.append(LEGACY_HEADER_REMARKS[header["table_code"]])
        predicates = " AND ".join(f"{column} = ?" for column in header)
        marks = ", ".join("?" for _ in remarks)
        return (f"EXISTS (SELECT 1 FROM {schema_prefix}p_manual_code_table "
                f"WHERE {predicates} AND remark IN ({marks}))", (*header.values(), *remarks))

    def unambiguous(table_name, pk, *columns):
        pk_column = plan[table_name]["columns"][0]
        values = planned(table_name, pk)
        def key(column, value):
            return normalized_seed_key(column, value, exported_sql=bool(schema_prefix))
        predicates = " AND ".join(f"{key(column, column)} = {key(column, '?')}" for column in columns)
        return (f"NOT EXISTS (SELECT 1 FROM {schema_prefix}{table_name} "
                f"WHERE {pk_column} <> ? AND {predicates} AND is_deleted = 'N')",
                (pk, *(values[column] for column in columns)))

    if table == "p_data_source" and row[0] != STOCK_EVENTS_ID:
        history, params = legacy_upstream_source(plan, row[0], schema_prefix)
        return f"NOT {history}", params

    if table == "p_upstream_unload_time":
        # Replaying the seed must not restore fixed points after an operator
        # changed a schedule. The same predicate is used for SQLite and SQL.
        parent = planned("p_upstream_system", row[1])
        return (f"EXISTS (SELECT 1 FROM {schema_prefix}p_upstream_system "
                "WHERE system_pk = ? AND system_id = ? AND unload_interval_minutes IS NULL "
                "AND updated_at = ? AND is_deleted = 'N')",
                (row[1], parent["system_id"], parent["updated_at"]))

    if table not in {"p_manual_code_registration", "p_manual_code_table_standard", "p_mapping_reference"}:
        endpoint = inputs.get((table, row[0]))
        if not endpoint:
            return "", ()
        condition, params = endpoint_history(schema_prefix, endpoint)
        condition = f"NOT {condition}"
        if table == "p_field_mapping_field":
            parent, parent_params = live("p_field_mapping_table", row[1], "upstream_system_id", "source_table_name",
                                         "target_layer_code", "target_table_name", "load_mode")
            condition += f" AND {parent}"
            params += parent_params
        return condition, params
    if "columns" not in plan["p_asset_table"]:
        return "", ()
    table_id = row[plan[table]["columns"].index("table_id")]
    registration = planned("p_manual_code_registration", table_id)
    asset_id = registration["asset_id"]
    # Recheck physical identity here as preflight retains operator-authored
    # history even when its original endpoint has changed or disappeared.
    identity = ("source_key", "asset_type", "external_id")
    asset, asset_params = live("p_asset_table", asset_id, *identity, "schema_name", "table_name", "qualified_name")
    unique, unique_params = unambiguous("p_asset_table", asset_id, *identity)
    header, header_params = unchanged_header(table_id)
    condition = f"{header} AND {asset} AND {unique}"
    params = (*header_params, *asset_params, *unique_params)
    if table == "p_manual_code_registration":
        return condition, params
    # A manual claim may also have row_version=1. Do not add a seed edition
    # or an auxiliary mapping to an operator's different registration.
    predicates = " AND ".join(f"{column} = ?" for column in registration)
    condition += f" AND EXISTS (SELECT 1 FROM {schema_prefix}p_manual_code_registration WHERE {predicates})"
    params += tuple(registration.values())
    if table == "p_mapping_reference":
        condition += (f" AND EXISTS (SELECT 1 FROM {schema_prefix}p_manual_code_table_standard "
                      "WHERE standard_version_id = ? AND table_id = ? AND status = 'active')"
                      f" AND EXISTS (SELECT 1 FROM {schema_prefix}p_manual_code_table "
                      "WHERE table_id = ? AND status_code = 'enabled')")
        history, history_params = reference_seed_history(plan, schema_prefix, (row[0],))
        condition += f" AND NOT {history}"
        params += (row[5], table_id, table_id, *history_params)
        field = planned("p_field_mapping_field", row[1])
        mapping = planned("p_field_mapping_table", field["table_pk"])
        for live_check, live_params in (
            live("p_asset_field", row[4], "asset_id", "field_name", "data_type"),
            live("p_field_mapping_field", row[1], "table_pk", "source_field_name", "target_field_name", "mapping_rule"),
            live("p_field_mapping_table", field["table_pk"], "upstream_system_id", "data_source_id", "source_table_name",
                 "target_layer_code", "target_table_name", "load_mode"),
            live("p_upstream_system", mapping["upstream_system_id"], "system_id", "data_source_id"),
            live("p_data_source", mapping["data_source_id"], "source_code"),
            unambiguous("p_field_mapping_field", row[1], "table_pk", "source_field_name", "target_field_name"),
            unambiguous("p_field_mapping_table", field["table_pk"], "upstream_system_id", "source_table_name",
                        "target_layer_code", "target_table_name", "load_mode"),
        ):
            condition += f" AND {live_check}"
            params += live_params
    return condition, params


def community_seed_plan() -> dict[str, dict]:
    """Return canonical Community seed rows keyed by table name.

    Each value is ``{"columns": [...], "rows": [[...], ...]}``; rows are
    ordered exactly like columns so dialect seeders can emit parameterized or
    literal SQL without their own business mapping.
    """

    validate_demo_indicator_path_contract()

    def spec(columns, rows):
        return {"columns": list(columns), "rows": [list(row) for row in rows]}

    systems = [
        (
            item["id"], item["code"], item["name"], item["shortName"],
            item["description"], item["type"], item["department"], item["status"],
        )
        for item in load_dataset("systems.json")
    ]
    sources = [
        (
            item["id"], item["code"], item["name"], item["type"],
            item["description"], item["status"],
        )
        for item in load_dataset("data_sources.json")
    ]
    api_dataset = load_dataset("api_assets.json")
    api_assets = [
        (
            item["id"], item["code"], item["name"], item["method"], item["path"],
            item["version"], item["systemId"], item["type"], item["status"],
            item["ownerDepartment"], item["owner"], item["description"],
        )
        for item in api_dataset
    ]
    api_relation_rows = []
    api_params = []
    api_response_fields = []
    for item in api_dataset:
        for sort_no, param in enumerate(item["params"], start=1):
            api_params.append((
                param["id"], item["code"], param["name"], param["in"], param["dataType"],
                "Y" if param["required"] else "N", param["description"], sort_no,
            ))
        for sort_no, field in enumerate(item["responseFields"], start=1):
            api_response_fields.append((
                field["id"], item["code"], field["name"], field["dataType"], field["description"], sort_no,
            ))
        for sort_no, rel in enumerate(item.get("relations", []), start=1):
            api_relation_rows.append(
                (
                    rel["id"],
                    item["code"],
                    rel["type"],
                    rel["code"],
                    rel.get("name") or rel["code"],
                    sort_no,
                )
            )

    mapping_tables = []
    mapping_fields = []
    mapping_endpoints = {}
    from demo.retail_integrity import mapping_endpoint

    for mapping in load_dataset("mappings.json"):
        mapping_tables.append(
            (
                mapping["id"], mapping["dataSourceId"], mapping["upstreamSystemId"],
                mapping["sourceTable"], mapping["sourceTableName"], mapping["targetLayer"],
                mapping["targetTable"], mapping["loadMode"],
                len(mapping["fields"]), len(mapping["fields"]),
            )
        )
        for field in mapping["fields"]:
            mapping_endpoints[field["id"]] = mapping_endpoint(mapping, field)
            mapping_fields.append(
                (
                    field["id"], mapping["id"], field["source"], field["type"],
                    field["comment"], field["target"], field["rule"], field["order"],
                )
            )

    from backend.app.contracts.metadata_ingestion import MetadataSource, metadata_source_key

    assets = load_dataset("assets.json")
    reference_specs = {item["qualifiedName"]: item for item in load_dataset("manual_code_bindings.json")}
    reference_source_key = metadata_source_key(MetadataSource(
        type="fixture", namespace="RETAIL_DEMO", name="retail-demo-warehouse",
    ))
    # Canonical p_asset_domain: domain_code is the primary key (no domain_id).
    domains = []
    seen_domains = set()
    for item in assets:
        name = item["domain"]
        if name in seen_domains:
            continue
        seen_domains.add(name)
        domains.append(
            (DOMAIN_CODE_BY_NAME[name], name, len(domains) + 1, "Y", "N")
        )
    # Canonical p_asset_layer: layer_code is the primary key (no layer_id).
    layers = []
    seen_layers = set()
    for item in assets:
        code = item["layer"]
        if code in seen_layers:
            continue
        seen_layers.add(code)
        layers.append((code, code, len(layers) + 1, "Y", "N"))

    # Field plan keyed by table name; field ids are stable so re-seeding is
    # deterministic and idempotent (INSERT OR IGNORE on p_asset_field.field_id).
    field_plan = load_dataset("fields.json")
    asset_id_by_table = {item["table"]: item["id"] for item in assets}
    field_counts = {spec_item["table"]: len(spec_item["fields"]) for spec_item in field_plan}
    asset_field_rows = []
    field_id_by_asset_and_name = {}
    for spec_item in field_plan:
        asset_id = asset_id_by_table[spec_item["table"]]
        for order, field in enumerate(spec_item["fields"], start=1):
            field_id = field["id"]
            field_id_by_asset_and_name[(spec_item["table"], field["name"])] = field_id
            asset_field_rows.append(
                (
                    field_id, asset_id, field["name"], field["cn"], field["type"],
                    order,
                    "Y" if field.get("nullable") else "N",
                    "Y" if field.get("pk") else "N",
                    "Y" if field.get("part") else "N",
                    field.get("enum"),
                    field.get("desc"),
                )
            )

    def _cycle_desc(table_name, layer_code):
        if "_DI" in table_name:
            return "每日增量"
        if "_DD" in table_name:
            return "每日全量"
        return "每日汇总" if layer_code == "DWS" else "每日"

    grain_by_layer = {
        "DWD": "一行一条标准业务明细记录",
        "DWM": "一行一个业务主题维度组合",
        "DWS": "一行一个统计维度聚合汇总",
    }

    asset_meta_by_table = {}
    physical_assets = {}
    asset_tables = []
    for item in assets:
        index = item["id"]
        schema_name = item["layer"].lower()
        owner_name = DOMAIN_OWNER_BY_NAME.get(item["domain"], "零售数据治理组")
        qualified_name = f"{schema_name}.{item['table']}"
        reference = reference_specs.get(qualified_name)
        if reference:
            physical_assets[qualified_name] = item
        asset_meta_by_table[item["table"]] = {
            "assetId": index,
            "tableName": item["table"],
            "tableCn": item["name"],
            "schemaName": schema_name,
            "layer": item["layer"],
            "domain": item["domain"],
        }
        asset_tables.append(
            (
                index, item["table"], item["name"], schema_name,
                item["layer"], DOMAIN_CODE_BY_NAME[item["domain"]],
                owner_name, reference["grain"] if reference else grain_by_layer.get(item["layer"], "按业务主题汇总"),
                reference["cycle"] if reference else _cycle_desc(item["table"], item["layer"]),
                item.get("desc"),
                field_counts.get(item["table"], 0),
                reference_source_key if reference else None, "table" if reference else None,
                qualified_name if reference else None, qualified_name if reference else None,
            )
        )

    # Keep the historical reference groups in their original positions so
    # DEMO IDs remain stable. Only registered portal categories are editable.
    code_categories = load_dataset("common_codes.json")
    code_category_rows = [
        (
            DEMO_CODE_CATEGORY_ID_BASE + index, category["categoryCode"], category["categoryName"],
            category.get("categoryDesc"), index, "Y",
        )
        for index, category in enumerate(code_categories, start=1)
    ]
    code_item_rows = []
    code_item_id = DEMO_CODE_ITEM_ID_BASE
    for category in code_categories:
        for order, item in enumerate(category.get("items", []), start=1):
            code_item_rows.append(
                (
                    code_item_id, category["categoryCode"], item["code"],
                    item["name"], item.get("value"), item.get("desc"),
                    order, "Y",
                )
            )
            code_item_id += 1

    indicator_path_rows = [
        (
            path["id"], path["parentId"], path["pathCode"], path["pathName"],
            path["dimensionCode"], path["pathLevel"], path["fullPath"],
            path["sortOrder"], path["status"], path["remark"],
        )
        for path in flatten_indicator_path_tree(
            load_dataset("indicator_paths.json")
        )
    ]

    roots_dataset = load_dataset("roots.json")
    root_categories = []
    seen_root_categories = set()
    for item in roots_dataset:
        cat_name = item.get("category") or "零售标准词根"
        if cat_name not in seen_root_categories:
            seen_root_categories.add(cat_name)
            root_categories.append((len(root_categories) + 1, cat_name, len(root_categories) + 1))

    root_items = [
        (
            index,
            item["code"],
            item.get("en") or item["code"].lower(),
            item["name"],
            item.get("category") or "零售标准词根",
            item.get("desc") or "",
            item.get("example") or "",
        )
        for index, item in enumerate(roots_dataset, start=1)
    ]

    indicators_dataset = load_dataset("indicators.json")
    indicator_name_by_code = {item["code"]: item["name"] for item in indicators_dataset}
    indicator_items = []
    indicator_source_rows = []
    for item in indicators_dataset:
        index = item["id"]
        source_asset_id = asset_id_by_table[item["table"]]
        result_field_id = field_id_by_asset_and_name[item["table"], item["field"]]
        indicator_items.append(
            (
                index, item["code"], item["name"], item.get("meaning") or item.get("caliber", ""),
                item["table"], item["field"], source_asset_id, result_field_id,
                item.get("aggregation"), item.get("semanticState", "certified"),
                item["code"][:3].lower(),
                item.get("caliber", ""), item.get("caliberFormula", ""), item.get("caliberSql", ""),
                item.get("pathDesc", ""),
                "enabled", item.get("registrar", "交易数仓组"), item.get("registeredDate", "2026-10-15"),
            )
        )
        sources_for_indicator = [
            {"id": index, "table": item["table"], "field": item["field"]},
            *item.get("additionalSources", []),
        ]
        for order, source in enumerate(sources_for_indicator, start=1):
            timestamp = f"{item['registeredDate']} 10:00:00"
            indicator_source_rows.append((
                source["id"], index, asset_id_by_table[source["table"]],
                field_id_by_asset_and_name[source["table"], source["field"]], order, "N",
                "demo", timestamp, "demo", timestamp,
            ))

    upstream_specs = [
        (1, "up_member", "MEM", "会员中心", "PostgreSQL", "会员运营部", "会员增长数据组",
         "承接全渠道会员档案、等级变动与积分账户日终卸数。", ["00:30", "12:30"], "2026-11-18 09:00:00"),
        (2, "up_product", "PIM", "商品中心", "MySQL", "商品运营部", "商品数据组",
         "提供商品 SPU/SKU 主数据、类目树与价格变更定时卸数。", ["01:00", "13:00"], "2026-11-19 09:15:00"),
        (3, "up_order", "OMS", "订单中心", "PostgreSQL", "交易运营部", "交易数仓组",
         "承担线上与全渠道零售订单头及商品行多批次高频卸数。", ["00:20", "06:20", "12:20", "18:20"], "2026-11-22 08:30:00"),
        (4, "up_pos", "POS", "门店 POS", "SQL Server", "门店运营部", "门店经营分析组",
         "同步线下门店日终收银小票、导购业绩与班次对账记录。", ["01:15", "13:15"], "2026-11-20 10:00:00"),
        (5, "up_inventory", "IMS", "库存中心", "Oracle", "供应链部", "供应链数据组",
         "同步大仓与门店实时可售、锁定与安全库存切片快照。", ["00:40", "08:40", "16:40"], "2026-11-21 08:45:00"),
        (6, "up_marketing", "MKT", "营销平台", "MongoDB", "市场营销部", "营销归因数据组",
         "同步促销活动配置、优惠券核销与渠道曝光点击日志。", ["02:00", "14:00"], "2026-11-17 11:20:00"),
        (7, "up_fulfillment", "FUL", "履约平台", "Kafka", "履约运营部", "履约物流数据组",
         "准实时同步出库包裹揽收、中转路由与签收异常轨迹事件。", ["00:15", "00:30", "00:45"], "2026-11-23 09:40:00"),
        (8, "up_service", "SVC", "售后中心", "Object Storage", "客户服务部", "客户体验数据组",
         "归档同步退换货申请单、质检记录与商品评价文件（当前维护暂停）。", ["03:00"], "2026-11-10 16:00:00"),
        (STOCK_EVENTS_ID, "up_stock_events", "AVL", "可售库存事件", "Kafka", "供应链部", "供应链数据组",
         "登记门店可售库存变动的分钟级卸数计划。", [], "2026-12-01 08:00:00"),
    ]
    upstream_system_rows = []
    upstream_unload_rows = []
    upstream_change_rows = []
    source_status = {source[0]: source[-1] for source in sources}
    for source_id, system_id, abbr, name, db_type, dept, owner_name, desc, times, ts in upstream_specs:
        status = source_status[source_id]
        minutes = 5 if system_id == "up_stock_events" else None
        start = "00:00" if minutes else None
        count = (1440 + minutes - 1) // minutes if minutes else len(times)
        upstream_system_rows.append(
            (
                source_id, source_id, system_id, abbr, name, db_type,
                f"{abbr.lower()}.demo.invalid", f"RETAIL_{abbr}",
                f"RETAIL_{abbr}_RO", status, owner_name, dept,
                desc, count, minutes, start, None, "N", "demo", ts, "demo", ts,
            )
        )
        for order, value in enumerate(times, start=1):
            upstream_unload_rows.append(
                (source_id * 10 + order, source_id, value, order, "N", "demo", ts, "demo", ts)
            )
        upstream_change_rows.append(
            (
                source_id, source_id, system_id, "SEED", f"初始化上游系统 {name} 卸数配置", None,
                json.dumps({"id": system_id, "status": status}, ensure_ascii=False),
                "demo", ts,
            )
        )

    push_owner_by_code = {
        "DEMO_BI": ("经营分析组", "交易数仓组", "DWS_TRADE_SALES_STAT_1D", "消费全渠道销售汇总日表，驱动管理层经营看板与大盘日报。", "2026-11-22 08:00:00"),
        "DEMO_REPL": ("供应链运营组", "供应链数据组", "DWS_INVENTORY_STOCK_SNAP_DD", "消费仓店库存快照日表，支持大仓与门店缺货预警及智能补货。", "2026-11-21 07:45:00"),
        "DEMO_CDP": ("会员运营组", "会员增长数据组", "DWS_MEMBER_ACTIVITY_STAT_1D", "消费会员活跃与复购日汇总，驱动会员分层权益与私域触达。", "2026-11-20 08:30:00"),
        "DEMO_MKT": ("活动投放组", "营销归因数据组", "DWS_MARKETING_CONVERSION_STAT_1D", "消费营销转化日汇总，回传渠道投放 ROI 与定向促活名单。", "2026-11-19 09:00:00"),
        "DEMO_FUL": ("仓配调度组", "履约物流数据组", "DWS_FULFILLMENT_DELIVERY_STAT_1D", "消费履约时效与异常路由汇总，支撑承运商 SLA 监控与告警。", "2026-11-23 08:15:00"),
        "DEMO_VOC": ("客服体验组", "客户体验数据组", "DWS_SERVICE_REVIEW_DI", "消费商品评价与退货分析表，辅助品控与客服声音洞察（暂挂）。", "2026-11-10 17:30:00"),
    }
    push_system_rows = []
    push_job_rows = []
    push_field_rows = []
    push_change_rows = []
    push_job_name_by_code = {}
    push_source_by_job = {}
    for item in load_dataset("push_systems.json"):
        # pi-lens-ignore: unchecked-throwing-call-python
        system_id = int(item["id"])
        code = item["code"]
        abbr = code.removeprefix("DEMO_")
        contact_name, dev_owner, src_table, sys_desc, ts = push_owner_by_code.get(
            code,
            ("业务对接组", "交易数仓组", f"DWS_{abbr}_STAT_1D", f"{item['name']}消费零售主题汇总数据。", "2026-11-20 08:00:00"),
        )
        table_name = src_table.lower()
        job_id = system_id * 10
        job_code = f"JOB_{abbr}_{system_id:02d}"
        job_name = f"{item['name']}每日推送"
        push_job_name_by_code[job_code] = job_name
        push_source_by_job[job_code] = src_table
        push_system_rows.append(
            (
                system_id, system_id, code, item["name"], abbr, item["protocol"],
                f"{abbr.lower()}.consumer.demo.invalid", 443 if item["protocol"] == "HTTP" else 9000,
                f"SVC_{abbr}_PUSH", DEMO_PUSH_AUTH_TYPE, contact_name, dev_owner,
                item["department"], sys_desc,
                item["status"], "important" if code in {"DEMO_REPL", "DEMO_FUL"} else "normal",
                ts[11:16], 1, "N", "demo",
                ts, "demo", ts,
            )
        )
        push_job_rows.append(
            (
                job_id, system_id, job_code, job_name,
                f"/warehouse/dws/{table_name}/dt={{yyyy-MM-dd}}", f"{table_name}_{{yyyyMMdd}}.json",
                f"/incoming/{abbr.lower()}/", f"{table_name}_{{yyyyMMdd}}.json",
                "每日 07:30 定时推送", "T+1", ",", "UTF-8", "约 1.2 万行", "Y" if item["status"] == "enabled" else "N",
                f"将 {src_table} 日汇总数据定时推送至{item['name']}", 3, "N", "demo", ts, "demo", ts,
            )
        )
        for field_order, (field_name, field_cn, data_type, meaning) in enumerate(
            (
                ("record_id", "记录标识", "string", "推送记录业务主键"),
                ("business_date", "统计日期", "string", "数据归属自然日（YYYY-MM-DD）"),
                ("metric_value", "核心指标值", "decimal(18,2)", "推送核心度量数值"),
            ),
            start=1,
        ):
            push_field_rows.append(
                (
                    job_id * 10 + field_order, job_id, field_name, field_cn,
                    field_order, "DWS", data_type,
                    meaning, "N", "demo", ts, "demo", ts,
                )
            )
        push_change_rows.append(
            (
                system_id, system_id, job_id, "JOB", job_code, "SEED",
                f"初始化下游推送作业 {job_code}", None, json.dumps({"jobCode": job_code}, ensure_ascii=False),
                "demo", ts, f"demo-push-{system_id}",
            )
        )

    report_dataset = load_dataset("reports.json")
    report_name_by_code = {item["code"]: item["name"] for item in report_dataset}
    report_rows = []
    for item in report_dataset:
        related_tables = []
        for related in item.get("relatedTables", []):
            table_upper = str(related.get("tableName") or "").upper()
            meta = asset_meta_by_table.get(table_upper, {})
            related_tables.append(
                {
                    **meta,
                    **related,
                    "tableName": table_upper,
                }
            )
        report_rows.append(
            (
                item["id"], item["code"], item["name"], item.get("alias", ""), item["type"],
                item.get("domain", ""), item.get("freq", ""), item.get("statPeriod", ""),
                item.get("dateCaliber", ""), item.get("dateCaliberOther", ""),
                item.get("dataTimeliness", ""), item.get("dataTimelinessCustom", ""), item["status"],
                item.get("effectiveDate", ""), item.get("expireDate", ""), item.get("purpose", ""),
                item.get("statObject", ""), item.get("statScope", ""), item.get("timeCaliber", ""),
                item.get("filterCondition", ""), item.get("specialRule", ""), item.get("ownerDept", ""),
                item.get("ownerName", ""), item.get("maintainerName", ""),
                json.dumps(related_tables, ensure_ascii=False),
                json.dumps(item.get("relatedIndicators", []), ensure_ascii=False), item.get("remark", ""),
                "N", "demo", item.get("updatedAt", "2026-11-20 09:30:00"), "demo", item.get("updatedAt", "2026-11-20 09:30:00"),
            )
        )

    headers = {item["tableCode"]: item for item in load_dataset("manual_code_tables.json")}
    governance = {item["tableCode"]: item for item in load_dataset("manual_code_governance.json")}
    manual_code_table_rows = [
        (int(item["id"]), item["tableCode"], item["tableName"], item["style"], item["owner"],
         item["status"], item["remark"], "demo", item["updatedAt"], "demo", item["updatedAt"])
        for item in headers.values()
    ]

    # Catalog structure and a manual lookup description, not warehouse rows or lineage facts.
    from backend.app.contracts.manual_governance import Binding, StandardEdition

    reference_rows = []
    standard_rows = []
    mapping_reference_rows = []
    for qualified_name, item in reference_specs.items():
        asset = physical_assets[qualified_name]
        header = headers[item["tableCode"]]
        enrichment = governance.get(item["tableCode"], {})
        table_id = int(header["id"])
        binding = Binding(
            assetId=asset["id"], governanceKind=enrichment.get("kind", "BUSINESS_CODE"),
            purpose=item["purpose"], maintenanceSourceKind="WAREHOUSE_MANAGED",
            maintenanceRef=qualified_name, maintainer=header["owner"],
            status=header["status"], reason="初始化零售演示目录登记",
        )
        reference_rows.append((
            table_id, binding.assetId, binding.governanceKind,
            binding.purpose, binding.maintenanceSourceKind, binding.maintenanceRef,
            binding.maintainer, 1,
        ))
        if "standard" not in enrichment:
            continue
        edition_data = dict(enrichment["standard"])
        edition_id = edition_data.pop("id")
        edition = StandardEdition(**edition_data, reason=binding.reason)
        parts = [edition.authority, edition.standardCode, edition.scheme, edition.edition]
        # Same edition identity as the governance service.
        key = hashlib.sha256(json.dumps(parts, ensure_ascii=False).encode()).hexdigest()
        standard_rows.append((edition_id, table_id, *parts, key, edition.evidenceRef,
                              edition.effectiveFrom.isoformat() if edition.effectiveFrom else None,
                              "active", header["updatedAt"]))
        if "reference" not in enrichment:
            continue
        ref = enrichment["reference"]
        if mapping_endpoints.get(ref["mappingFieldId"]) != ref["mapping"]:
            raise ValueError("Demo auxiliary reference does not match its mapping endpoints")
        field_pk, mapping_id, source, _, _, target, rule, _ = next(
            row for row in mapping_fields if row[0] == ref["mappingFieldId"]
        )
        _, _, upstream_id, source_table, _, layer, target_table, *_ = next(
            row for row in mapping_tables if row[0] == mapping_id
        )
        # The existing mapping reference read model compares this snapshot to the live row.
        snapshot = {"tablePk": mapping_id, "sourceSystemId": upstream_id,
                    "sourceTable": source_table, "sourceField": source,
                    "targetLayer": layer, "targetTable": target_table,
                    "targetField": target, "rule": rule}
        if (target_table, target) not in field_id_by_asset_and_name:
            raise ValueError(f"Demo mapping target is missing from the catalog: {target_table}.{target}")
        mapping_reference_rows.append((
            ref["id"], field_pk, table_id, binding.assetId,
            field_id_by_asset_and_name[(asset["table"], ref["field"])], edition_id,
            "AUX_LOOKUP", ref["join"], ref["note"], json.dumps(snapshot, ensure_ascii=False), "ACTIVE",
        ))

    from demo.retail_lineage import SCOPE, lineage_seed_rows

    registry = {}

    def register(code, kind, display_name, namespace, **attrs):
        registry[code] = {
            "externalId": code, "type": kind, "name": code, "namespace": namespace,
            "attributes": {**SCOPE, "displayName": display_name, "timezone": "Asia/Shanghai", **attrs},
        }

    for code, meta in asset_meta_by_table.items():
        register(code, "table", meta["tableCn"], meta["schemaName"], schema=meta["schemaName"],
                 layer=meta["layer"], domain=meta["domain"])
    for source in load_dataset("data_sources.json"):
        register(source["code"], "table", source["name"], "ods", schema="ods", layer="ODS")
    for code, name in indicator_name_by_code.items():
        register(code, "indicator", name, "indicator", indicatorId=code)
    for code, name in report_name_by_code.items():
        register(code, "report", name, "report", reportCode=code)
    for code, name in push_job_name_by_code.items():
        register(code, "push_job", name, "push_job", jobCode=code)
    relations = load_dataset("lineage.json")
    for relation in relations:
        if relation["type"] == "push" and push_source_by_job.get(relation["target"]) != relation["source"]:
            raise ValueError(f"lineage differs from push job source: {relation['target']}")
    snapshot_row, lineage_node_rows, lineage_edge_rows = lineage_seed_rows(relations, registry)

    return {
        "p_menu": spec(
            (
                "menu_id", "menu_code", "menu_name", "menu_icon", "menu_path",
                "display_order", "nav_placement", "admin_only", "is_active",
                "menu_desc", "remark",
            ),
            [
                (*menu, "系统初始化")
                for menu in DEMO_MENUS
            ],
        ),
        "p_system": spec(
            (
                "system_id", "system_code", "system_name", "system_abbr",
                "description_text", "system_type", "department_name", "status_code",
            ),
            systems,
        ),
        "p_data_source": spec(
            (
                "source_id", "source_code", "source_name", "source_type",
                "description_text", "status_code",
            ),
            sources,
        ),
        "p_api_asset": spec(
            (
                "api_pk", "api_code", "api_name", "method_code", "path_text",
                "version_text", "system_id", "api_type", "status_code",
                "owner_dept_name", "owner_name", "description_text",
            ),
            api_assets,
        ),
        "p_api_param": spec(
            ("param_pk", "api_code", "param_name", "param_in", "data_type", "required_flag", "description_text", "sort_no"),
            api_params,
        ),
        "p_api_response_field": spec(
            ("field_pk", "api_code", "field_name", "data_type", "description_text", "sort_no"),
            api_response_fields,
        ),
        "p_api_relation": spec(
            (
                "relation_pk", "api_code", "relation_type", "target_code",
                "target_name", "sort_no",
            ),
            api_relation_rows,
        ),
        "p_asset_domain": spec(
            ("domain_code", "domain_name", "display_order", "is_active", "is_deleted"),
            domains,
        ),
        "p_asset_layer": spec(
            ("layer_code", "layer_name", "display_order", "is_active", "is_deleted"),
            layers,
        ),
        "p_asset_table": spec(
            (
                "asset_id", "table_name", "table_cn_name", "schema_name",
                "layer_code", "domain_code", "owner_name", "grain_desc",
                "cycle_desc", "table_desc", "field_count",
                "source_key", "asset_type", "external_id", "qualified_name",
            ),
            asset_tables,
        ),
        "p_asset_field": spec(
            (
                "field_id", "asset_id", "field_name", "field_cn_name",
                "data_type", "field_order", "nullable_flag", "pk_flag",
                "partition_flag", "enum_desc", "field_desc",
            ),
            asset_field_rows,
        ),
        "p_code_category": spec(
            (
                "category_id", "category_code", "category_name",
                "category_desc", "display_order", "is_active",
            ),
            code_category_rows,
        ),
        "p_code_item": spec(
            (
                "item_id", "category_code", "item_code", "item_name",
                "item_value", "item_desc", "display_order", "is_active",
            ),
            code_item_rows,
        ),
        "p_indicator_path_config": spec(
            (
                "id", "parent_id", "path_code", "path_name", "dimension_code",
                "path_level", "full_path", "sort_order", "status", "remark",
            ),
            indicator_path_rows,
        ),
        "p_root_category": spec(
            ("category_id", "category_name", "display_order"),
            root_categories,
        ),
        "p_root_item": spec(
            (
                "root_id", "root_abbr", "root_en_name", "root_cn_name",
                "category_name", "root_desc", "root_example",
            ),
            root_items,
        ),
        "p_indicator_item": spec(
            (
                "indicator_pk", "indicator_id", "indicator_name", "meaning_desc",
                "result_table_name", "result_field_name", "source_asset_id", "result_field_id",
                "aggregation_code", "semantic_state", "dimension_code", "caliber_desc",
                "caliber_formula", "caliber_sql", "path_desc",
                "status_code", "registrar_name", "registered_date",
            ),
            indicator_items,
        ),
        "p_indicator_source": spec(
            (
                "source_pk", "indicator_pk", "source_asset_id", "source_field_id",
                "source_order", "is_deleted", "created_by", "created_at",
                "updated_by", "updated_at",
            ),
            indicator_source_rows,
        ),
        "p_upstream_system": spec(
            (
                "system_pk", "data_source_id", "system_id", "system_abbr", "system_name",
                "db_type", "host_name", "db_name", "schema_name", "status_code",
                "owner_name", "dept_name", "system_desc", "unload_count",
                "unload_interval_minutes", "unload_start_time", "unload_end_time", "is_deleted",
                "created_by", "created_at", "updated_by", "updated_at",
            ),
            upstream_system_rows,
        ),
        "p_upstream_unload_time": spec(
            (
                "time_pk", "system_pk", "unload_time", "display_order", "is_deleted",
                "created_by", "created_at", "updated_by", "updated_at",
            ),
            upstream_unload_rows,
        ),
        "p_upstream_change_log": spec(
            (
                "change_id", "system_pk", "system_id", "change_type", "change_summary",
                "before_json", "after_json", "operator_name", "change_time",
            ),
            upstream_change_rows,
        ),
        # Mapping rows depend on the upstream-system primary key, so seed them
        # only after the upstream entity has been inserted.
        "p_field_mapping_table": spec(
            (
                "table_pk", "data_source_id", "upstream_system_id", "source_table_name",
                "source_table_cn", "target_layer_code", "target_table_name",
                "load_mode", "field_total_count", "mapped_field_count",
            ),
            mapping_tables,
        ),
        "p_field_mapping_field": spec(
            (
                "field_pk", "table_pk", "source_field_name", "source_field_type",
                "source_field_comment", "target_field_name", "mapping_rule",
                "field_order",
            ),
            mapping_fields,
        ),
        "p_push_system": spec(
            (
                "system_id", "master_system_id", "system_code", "system_name", "system_abbr", "protocol_type",
                "host_name", "port_no", "account_name", "auth_type", "contact_name",
                "data_developer_contact_name", "dept_name", "system_desc", "status_code",
                "importance_level_code", "latest_output_time", "job_count", "is_deleted",
                "created_by", "created_at", "updated_by", "updated_at",
            ),
            push_system_rows,
        ),
        "p_push_job": spec(
            (
                "job_id", "system_id", "job_code", "job_name", "source_path",
                "source_file_name", "target_path", "target_file_name", "freq_desc", "freq_type",
                "delimiter_code", "encoding_type", "row_count_desc", "enabled_flag", "job_desc",
                "field_count", "is_deleted", "created_by", "created_at", "updated_by", "updated_at",
            ),
            push_job_rows,
        ),
        "p_push_job_field": spec(
            (
                "field_id", "job_id", "field_name", "field_cn_name", "field_order", "source_code",
                "data_type", "field_meaning", "is_deleted", "created_by", "created_at", "updated_by", "updated_at",
            ),
            push_field_rows,
        ),
        "p_push_change_log": spec(
            (
                "change_id", "system_id", "job_id", "object_type", "object_code", "change_type",
                "change_summary", "before_json", "after_json", "operator_name", "change_time", "trace_id",
            ),
            push_change_rows,
        ),
        "p_report_asset": spec(
            (
                "report_pk", "report_code", "report_name", "report_alias", "report_type", "domain_name",
                "freq_code", "stat_period_code", "date_caliber_code", "date_caliber_other_desc",
                "data_timeliness_code", "data_timeliness_custom_desc", "status_code", "effective_date",
                "expire_date", "purpose_desc", "stat_object_desc", "stat_scope_desc", "time_caliber_desc",
                "filter_condition_desc", "special_rule_desc", "owner_dept_name", "owner_name", "maintainer_name",
                "related_tables_json", "related_indicators_json", "remark_desc", "is_deleted", "created_by",
                "created_at", "updated_by", "updated_at",
            ),
            report_rows,
        ),
        "p_manual_code_table": spec(
            (
                "table_id", "table_code", "table_name", "table_style", "owner_name", "status_code",
                "remark", "created_by", "created_at", "updated_by", "updated_at",
            ),
            manual_code_table_rows,
        ),
        "p_manual_code_registration": spec(
            ("table_id", "asset_id", "governance_kind", "purpose", "maintenance_source_kind",
             "maintenance_ref", "maintainer_principal", "row_version"),
            reference_rows,
        ),
        "p_manual_code_table_standard": spec(
            ("standard_version_id", "table_id", "authority", "standard_code", "scheme", "edition",
             "edition_key", "evidence_ref", "effective_from", "status", "created_at"),
            standard_rows,
        ),
        "p_mapping_reference": spec(
            ("reference_id", "field_pk", "table_id", "asset_id", "field_id", "standard_version_id",
             "source_role", "join_condition", "processing_note", "mapping_snapshot", "status"),
            mapping_reference_rows,
        ),
        "p_lineage_snapshot": spec(
            ("snapshot_id", "generated_at", "generator_name", "generator_version", "import_batch_id",
             "source_key", "content_hash", "status_code", "generated_at_utc"),
            [snapshot_row],
        ),
        "p_lineage_node": spec(
            ("snapshot_id", "node_id", "kind_code", "node_name", "display_name", "namespace_name", "attributes_json"),
            lineage_node_rows,
        ),
        "p_lineage_edge": spec(
            (
                "snapshot_id", "edge_id", "source_node_id", "target_node_id", "kind_code", "evidence_type",
                "source_record_id", "evidence_description", "confidence_code", "generated_at", "diagnostics_json", "generated_at_utc",
            ),
            lineage_edge_rows,
        ),
    }


def rbac_seed_plan() -> dict[str, dict]:
    """Return deterministic RBAC seed rows for PostgreSQL/DWS demo SQL."""
    from backend.app.authorization import (
        BUILTIN_ROLE_PERMISSION_CODES,
        PERMISSION_CODES,
        PERMISSION_DEFINITIONS,
    )

    def spec(columns, rows):
        return {"columns": list(columns), "rows": [list(row) for row in rows]}

    roles = [
        ("admin", "系统管理员", "Community 内置系统管理员角色。", "Y", "Y"),
        ("maintainer", "业务维护员", "兼容现有业务资产维护和本人操作日志读取能力。", "Y", "Y"),
    ]
    permissions = [
        (item.code, item.resource, item.action, item.name, item.description)
        for item in PERMISSION_DEFINITIONS
    ]
    mappings = [
        (role_code, permission_code)
        for role_code in ("admin", "maintainer")
        for permission_code in PERMISSION_CODES
        if permission_code in BUILTIN_ROLE_PERMISSION_CODES[role_code]
    ]
    return {
        "p_role": spec(
            ("role_code", "name", "description", "builtin", "enabled"),
            roles,
        ),
        "p_permission": spec(
            ("permission_code", "resource", "action", "name", "description"),
            permissions,
        ),
        "p_role_permission": spec(
            ("role_code", "permission_code"),
            mappings,
        ),
    }
