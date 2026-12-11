"""Read-only catalog projections shared by the seed audit and Remote preflight."""

import hashlib
import json
from pathlib import Path
from urllib.parse import quote

from demo.seed_loader import DOMAIN_CODE_BY_NAME, community_seed_plan

DATASET = Path(__file__).with_name("retail-v4.json")
GOLD_VERSIONS = ("retail-v2", "retail-v3", DATASET.stem)
COLLECTION = {"table": "assets/tables", "report": "reports", "indicator": "indicators", "api": "api-assets"}
MODULE = {"table": "data-warehouse", "field": "data-warehouse", "report": "report-assets",
          "indicator": "indicator-maintenance", "api": "api-assets"}


class EvalError(Exception):
    """Messages contain only local labels, never server-provided text."""


def digest(value):
    raw = json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode()
    return hashlib.sha256(raw).hexdigest()


def identity(ref):
    return ref["assetType"], ref["assetId"], ref.get("fieldId")


def detail_paths(ref):
    kind, asset_id, field_id = identity(ref)
    if kind in ("table", "field"):
        table = quote(ref.get("parent") or ref["name"], safe="")
        route = f"/data-warehouse/{table}?assetId={asset_id}"
        if field_id is not None:
            route += f"&fieldId={field_id}"
        return route, f"/api/assets/{asset_id}"
    code = quote(asset_id, safe="")
    return f"/{MODULE[kind]}/{code}", f"/api/{COLLECTION[kind]}/{code}"


def seed_collections():
    plan = community_seed_plan()

    def rows(table):
        spec = plan[table]
        return [dict(zip(spec["columns"], values, strict=True)) for values in spec["rows"]]

    domains = {code: name for name, code in DOMAIN_CODE_BY_NAME.items()}
    tables = {r["asset_id"]: dict(assetId=r["asset_id"], name=r["table_name"], cn=r["table_cn_name"],
                                  desc=r["table_desc"], layer=r["layer_code"], domain=domains[r["domain_code"]],
                                  fields=[]) for r in rows("p_asset_table")}
    for r in rows("p_asset_field"):
        tables[r["asset_id"]]["fields"].append(dict(assetId=r["asset_id"], fieldId=r["field_id"],
                                                   name=r["field_name"], cn=r["field_cn_name"],
                                                   description=r["field_desc"]))
    return {
        "table": list(tables.values()),
        "indicator": [dict(id=r["indicator_id"], name=r["indicator_name"], meaning=r["meaning_desc"],
                           caliber=r["caliber_desc"], caliberFormula=r["caliber_formula"],
                           sourceAssetId=r["source_asset_id"], resultFieldId=r["result_field_id"],
                           resultFieldName=r["result_field_name"], resultTableName=r["result_table_name"])
                      for r in rows("p_indicator_item")],
        "report": [dict(code=r["report_code"], name=r["report_name"], statPeriod=r["stat_period_code"],
                        dateCaliber=r["date_caliber_code"], specialRule=r["special_rule_desc"],
                        relatedTables=json.loads(r["related_tables_json"]),
                        relatedIndicators=json.loads(r["related_indicators_json"])) for r in rows("p_report_asset")],
        "api": [dict(code=r["api_code"], name=r["api_name"], method=r["method_code"], path=r["path_text"])
                for r in rows("p_api_asset")],
    }


def project_catalog(collections):
    """Sorted multisets retain duplicates, missing fields and incorrect parent bindings."""
    catalog = {kind: [] for kind in (*COLLECTION, "field")}
    for table in collections["table"]:
        catalog["table"].append([table[k] for k in ("assetId", "name", "cn", "domain", "layer", "desc")])
        for field in table["fields"]:
            catalog["field"].append([table["assetId"], *(field[k] for k in
                                     ("assetId", "fieldId", "name", "cn", "description"))])
    for kind, key in (("indicator", "id"), ("api", "code"), ("report", "code")):
        catalog[kind] = [[row[key], row["name"]] for row in collections[kind]]
    return {kind: sorted(rows) for kind, rows in catalog.items()}


def catalog_identities(catalog):
    ids = {(kind, row[0], None) for kind in COLLECTION for row in catalog[kind]}
    return ids | {("field", parent, field_id) for parent, _, field_id, *_ in catalog["field"]}


def detail_facts(kind, row):
    if kind == "report":
        return [row["code"], row["name"], row["statPeriod"], row["dateCaliber"], row["specialRule"],
                sorted((t["assetId"], t["tableName"]) for t in row["relatedTables"]),
                sorted(i["indicatorId"] for i in row["relatedIndicators"])]
    if kind == "indicator":
        return [row[k] for k in ("id", "name", "meaning", "caliber", "caliberFormula", "sourceAssetId",
                                 "resultFieldId", "resultTableName", "resultFieldName")]
    if kind == "api":
        return [row[k] for k in ("code", "name", "method", "path")]
    projection = project_catalog({"table": [row], "report": [], "indicator": [], "api": []})
    return [projection["table"], projection["field"]]


def load_gold(dataset=DATASET, *, seed=None):
    gold = json.loads(dataset.read_text(encoding="utf-8"))
    seed = seed_collections() if seed is None else seed
    catalog = project_catalog(seed)
    facts = {}
    for ref in gold["assets"].values():
        kind, asset_id, field_id = identity(ref)
        collection = "table" if kind == "field" else kind
        key = {"table": "assetId", "indicator": "id"}.get(collection, "code")
        row = next((r for r in seed[collection] if r[key] == asset_id), None)
        if not row:
            raise EvalError("gold_asset_missing")
        if field_id is not None:
            if row["name"] != ref["parent"]:
                raise EvalError("gold_field_parent")
            subject = next((f for f in row["fields"] if f["fieldId"] == field_id), {})
        else:
            subject = row
        if (subject.get("cn", subject.get("name")) != ref["displayName"] or
                ("name" in ref and subject.get("name") != ref["name"])):
            raise EvalError("gold_asset_identity")
        facts[detail_paths(ref)[1]] = (collection, detail_facts(collection, row))
    counts = {kind: len(rows) for kind, rows in catalog.items()}
    if counts != gold["counts"] or digest([catalog, facts]) != gold["seedDigest"]:
        raise EvalError("local_seed_drift")
    for case in gold["cases"]:
        if "count" in case:
            spec = case["count"]
            filters = spec["filters"]
            count = len(seed["report"]) if spec["metric"] == "report_count" else sum(
                all((DOMAIN_CODE_BY_NAME[t[k]] if k == "domain" else t[k]) == v for k, v in filters.items())
                for t in seed["table"])
            if count != spec["value"]:
                raise EvalError("gold_scope_count")
    return gold, catalog, facts
