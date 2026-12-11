"""Offline bindings for the synthetic retail catalog (no business database access)."""

import re
import sqlite3
from contextlib import closing


def mapping_endpoint(mapping, field):
    return {"sourceSystemId": mapping["upstreamSystemId"],
            "sourceTable": mapping["sourceTable"], "sourceField": field["source"],
            "targetLayer": mapping["targetLayer"], "targetTable": mapping["targetTable"],
            "targetField": field["target"]}


def _check_ids(rows, label, errors):
    seen = set()
    for row in rows:
        key = row.get("id")
        if type(key) is not int or key < 1 or key in seen:
            errors.append(f"{label}: missing, invalid or duplicate id {key}")
        seen.add(key)


def _unique(values, label, errors):
    if len(values) != len(set(values)) or any(not value for value in values):
        errors.append(f"{label}: missing or duplicate identity")


def _api_errors(apis, tables, fields, indicators, systems):
    errors = []
    types = {"integer", "string", "boolean", "decimal", "date", "datetime", "object", "array"}
    for child_key in ("params", "responseFields", "relations"):
        _check_ids((row for api in apis for row in api.get(child_key, [])), child_key, errors)
    for api in apis:
        code = api["code"]
        if api.get("systemId") not in systems:
            errors.append(f"{code}: unknown API system")
        relations = api.get("relations", [])
        related = {r["code"] for r in relations if r["type"] == "table"}
        if not related:
            errors.append(f"{code}: missing related table")
        _unique([(r["type"], r["code"]) for r in relations], code, errors)
        for rel in relations:
            target = {"table": tables, "indicator": indicators}.get(rel["type"], {}).get(rel["code"])
            if not target or target["name"] != rel.get("name"):
                errors.append(f"{code}: invalid relation {rel['code']}")
        path_params = set()
        for key in ("params", "responseFields"):
            rows = api.get(key, [])
            if not rows:
                errors.append(f"{code}: empty {key}")
            names = []
            for row in rows:
                name = row.get("name", "")
                label = f"{code}.{key}.{name}"
                if not name.strip() or row.get("dataType") not in types or not row.get("description", "").strip():
                    errors.append(f"{label}: incomplete contract")
                if key == "params":
                    location = row.get("in")
                    names.append((name, location))
                    if location not in {"path", "query", "body", "header"} or type(row.get("required")) is not bool:
                        errors.append(f"{label}: invalid parameter location or required flag")
                    if location == "path":
                        path_params.add(name)
                        if not row.get("required"):
                            errors.append(f"{label}: optional path parameter")
                    if location == "body" and api["method"] == "GET":
                        errors.append(f"{label}: GET body parameter")
                else:
                    names.append(name)
                    refs = row.get("sourceFields", [])
                    if not refs:
                        errors.append(f"{label}: missing source fields")
                    for ref in refs:
                        table, _, field = ref.partition(".")
                        if table not in related or field not in fields.get(table, ()):
                            errors.append(f"{label}: unresolved response source {ref}")
            _unique(names, f"{code}.{key}", errors)
        if path_params != set(re.findall(r"{([^{}]+)}", api["path"])):
            errors.append(f"{code}: path template/parameters differ")
    return errors


def _quote(identifier):
    return '"' + identifier.replace('"', '""') + '"'


def sql_binding_errors(indicators, tables, fields):
    """Compile SELECTs against empty, schema-qualified catalogs. Never evaluate facts."""
    errors = []
    with closing(sqlite3.connect(":memory:")) as db:
        for schema in sorted({t["layer"].lower() for t in tables.values()}):
            db.execute(f"ATTACH DATABASE ':memory:' AS {_quote(schema)}")
        for name, table in tables.items():
            if not fields.get(name):
                errors.append(f"{name}: missing field catalog")
                continue
            columns = ", ".join(_quote(col) for col in fields[name])
            db.execute(f"CREATE TABLE {_quote(table['layer'].lower())}.{_quote(name)} ({columns})")

        for item in indicators:
            sql = item.get("caliberSql", "").strip()
            code = item["code"]
            # Older SQLite versions can silently interpret unknown double-quoted
            # columns as strings. Only the seed's unquoted identifier dialect is certified.
            if not re.match(r"(SELECT|WITH)\b", sql, re.I) or '"' in sql:
                errors.append(f"{code}: SQL requires manual review (unsupported statement or quoting)")
                continue
            reads = set()
            columns_read = set()

            def authorize(action, table_name, column, schema, origin):
                if action == sqlite3.SQLITE_READ:
                    reads.add(table_name)
                    if column:
                        columns_read.add((table_name, column))
                if action in (sqlite3.SQLITE_SELECT, sqlite3.SQLITE_READ, sqlite3.SQLITE_FUNCTION):
                    return sqlite3.SQLITE_OK
                return sqlite3.SQLITE_DENY

            db.set_authorizer(authorize)
            try:
                db.execute("EXPLAIN QUERY PLAN " + sql)
            except sqlite3.Error as exc:
                message = str(exc)
                reason = "invalid catalog reference" if "no such column" in message or "no such table" in message else "SQL requires manual review"
                errors.append(f"{code}: {reason}: {message}")
            else:
                declared = {item["table"], *(s["table"] for s in item.get("additionalSources", []))}
                for table, column in sorted(columns_read):
                    if column not in fields.get(table, ()):
                        errors.append(f"{code}: undeclared catalog field {table}.{column}")
                for source in item.get("additionalSources", []):
                    if (source["table"], source["field"]) not in columns_read:
                        errors.append(f"{code}: secondary source field absent from SQL: {source['field']}")
                if reads != declared:
                    errors.append(f"{code}: SQL tables {sorted(reads)} differ from sources {sorted(declared)}")
            finally:
                db.set_authorizer(None)
    return errors


def retail_integrity_errors(data):
    errors = []
    def rows(name):
        return data[name + ".json"]

    for name in ("assets", "indicators", "api_assets", "reports", "systems", "data_sources", "mappings"):
        items = rows(name)
        _check_ids(items, name, errors)
        if name != "mappings":
            key = "table" if name == "assets" else "code"
            _unique([i[key].casefold() for i in items], name, errors)

    tables = {t["table"]: t for t in rows("assets")}
    indicators = {i["code"]: i for i in rows("indicators")}
    reports = {r["code"]: r for r in rows("reports")}
    systems = {s["id"] for s in rows("systems")}
    sources = {s["id"]: s["code"] for s in rows("data_sources")}
    fields = {}
    _check_ids((f for plan in rows("fields") for f in plan["fields"]), "fields", errors)
    valid_field_plan = True
    for plan in rows("fields"):
        table = plan["table"]
        names = [f["name"] for f in plan["fields"]]
        if table in fields or table not in tables:
            errors.append(f"{table}: invalid or duplicate field parent")
        folded = [n.casefold() for n in names]
        if not names or len(set(folded)) != len(names) or not all(folded):
            valid_field_plan = False
            errors.append(f"{table}: empty or duplicate field name")
        fields[table] = set(names)
    errors.extend(_api_errors(rows("api_assets"), tables, fields, indicators, systems))

    edges = {(e["source"], e["target"], e["type"]) for e in rows("lineage")}
    mappings = rows("mappings")
    _check_ids((f for m in mappings for f in m["fields"]), "mapping fields", errors)
    _unique([(m["upstreamSystemId"], m["sourceTable"]) for m in mappings], "mapping tables", errors)
    reference_fields = {
        item["reference"]["mappingFieldId"]: item["reference"]["mapping"]
        for item in rows("manual_code_governance") if item.get("reference", {}).get("documentedOnly") is True
    }
    for m in mappings:
        table = m["targetTable"]
        source = sources.get(m["dataSourceId"])
        # Community upstream PK and data source FK are both the source id.
        # Only explicit auxiliary-reference examples can omit a collected edge.
        documented = any(reference_fields.get(f["id"]) == mapping_endpoint(m, f) for f in m["fields"])
        has_edge = (source, table, "business_fact_v1") in edges
        if not source or m["upstreamSystemId"] != m["dataSourceId"] or not (documented or has_edge):
            errors.append(f"{m['sourceTable']}: upstream, data source or lineage mismatch")
        if tables.get(table, {}).get("layer") != m["targetLayer"]:
            errors.append(f"{table}: mapping target schema mismatch")
        _unique([f["source"].casefold() for f in m["fields"]], m["sourceTable"], errors)
        for f in m["fields"]:
            if f["target"] not in fields.get(table, ()) or not all(f.get(k, "").strip() for k in ("source", "type", "comment", "rule")):
                errors.append(f"mapping {f['id']} {m['sourceTable']}.{f['source']} -> {table}.{f['target']}: invalid binding or rule")

    source_refs = []
    indicator_edges = set()
    for code, item in indicators.items():
        if not all(item.get(k, "").strip() for k in ("meaning", "aggregation", "caliber", "caliberFormula", "caliberSql")):
            errors.append(f"{code}: incomplete indicator definition")
        refs = [item, *item.get("additionalSources", [])]
        source_refs.extend(refs)
        for ref in refs:
            table = ref["table"]
            indicator_edges.add((table, code, "indicator"))
            if ref["field"] not in fields.get(table, ()):
                errors.append(f"{code}: unresolved source {table}.{ref['field']}")
    _check_ids(source_refs, "indicator source", errors)
    if indicator_edges != {e for e in edges if e[2] == "indicator"}:
        errors.append("lineage: indicator edges differ from indicator sources")

    report_edges = set()
    for code, report in reports.items():
        report_edges.update((r["indicatorId"], code, "report") for r in report.get("relatedIndicators", []))
        for key, id_key, registry in (("relatedTables", "tableName", tables), ("relatedIndicators", "indicatorId", indicators)):
            refs = report.get(key, [])
            if not refs:
                errors.append(f"{code}: empty {key}")
            _unique([ref[id_key] for ref in refs], code, errors)
            for ref in refs:
                target = registry.get(ref[id_key])
                if not target or ("indicatorName" in ref and ref["indicatorName"] != target["name"]):
                    errors.append(f"{code}: invalid {key} reference {ref[id_key]}")

    if report_edges != {e for e in edges if e[2] == "report"}:
        errors.append("lineage: report edges differ from related indicators")

    programs = {}
    for relation in rows("lineage"):
        if relation["type"] != "business_fact_v1":
            continue
        code, name = relation.get("program", ""), relation.get("programName", "")
        if not code.startswith("FIXTURE_") or not name.strip() or not relation.get("desc", "").strip():
            errors.append(f"lineage: missing fixture program or processing evidence for {relation['target']}")
        if programs.setdefault(code, name) != name:
            errors.append(f"lineage: inconsistent fixture program name for {code}")

    jobs = {f"JOB_{p['code'].removeprefix('DEMO_')}_{p['id']:02d}" for p in rows("push_systems")}
    identities = [(r["type"], r["source"], r.get("program") if r["type"] == "business_fact_v1" else None,
                   r["target"]) for r in rows("lineage")]
    _unique(identities, "lineage edge", errors)
    for source, target, kind in sorted(edges):
        valid = False
        if kind == "business_fact_v1":
            valid = (source in tables or source in sources.values()) and target in tables
        elif kind == "indicator":
            valid = source in tables and target in indicators
        elif kind == "report":
            refs = reports.get(target, {}).get("relatedIndicators", [])
            valid = source in indicators and any(r["indicatorId"] == source for r in refs)
        elif kind == "push":
            valid = source in tables and target in jobs
        if not valid:
            errors.append(f"lineage {kind}: invalid endpoints {source} -> {target}")
    # A malformed field plan cannot be compiled into a catalog schema.
    if valid_field_plan and len({t.casefold() for t in tables}) == len(tables):
        errors.extend(sql_binding_errors(rows("indicators"), tables, fields))
    return errors
