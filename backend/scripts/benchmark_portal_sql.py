"""Opt-in SQLite HTTP benchmark. A fresh database is built for each invocation."""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import os
import platform
import secrets
import sqlite3
import statistics
import tempfile
import time
import tracemalloc
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

PROFILE = "portal_sql_synthetic"
SIZES = {
    # tables, fields per table, mapping tables, mapping fields per table, logs
    "smoke": (60, 8, 100, 10, 1000),
    "check": (240, 12, 400, 20, 10000),
    "audit": (2000, 40, 4000, 50, 100000),
    "large": (10000, 100, 20000, 50, 1000000),
}


def seed(db, size):
    tables, width, mappings, mapping_width, logs = SIZES[size]
    db.execute("CREATE TEMP TABLE seq (n INTEGER PRIMARY KEY)")
    db.execute(
        "WITH RECURSIVE s(i) AS (SELECT 1 UNION ALL SELECT i+1 FROM s WHERE i<?) "
        "INSERT INTO seq SELECT i FROM s",
        (max(tables * width, mappings * mapping_width, logs),),
    )
    db.execute(
        "CREATE TEMP VIEW labels AS SELECT n, printf('Synthetic%06d',n) || "
        "CASE WHEN n<=3 THEN ' lessset' ELSE '' END || CASE WHEN n<=5 THEN ' equalset' ELSE '' END || "
        "CASE WHEN n<=9 THEN ' overset' ELSE '' END || CASE WHEN n<=8 THEN ' customer' ELSE '' END || "
        "CASE WHEN n BETWEEN 6 AND 12 THEN ' user' ELSE '' END AS label FROM seq"
    )
    # One source and one system serve the mapping tables. Entity labels are
    # deterministic so that the search thresholds can be checked at every size.
    db.execute("INSERT INTO dwp.p_data_source(source_id,source_code,source_name,source_type) "
               "VALUES(1, 'SYN', 'Synthetic', 'synthetic')")
    prefix = (
        ("p_asset_table(asset_id,table_name,table_cn_name,layer_code,schema_name,qualified_name)",
         "n,printf('table_%06d',n),label,'DWD','dwp',printf('dwp.table_%06d',n)"),
        ("p_upstream_system(system_pk,data_source_id,system_id,system_abbr,system_name,db_type,host_name)",
         "n,1,'S'||n,'SYS_'||n,label,'SQLite','synthetic.invalid'"),
        ("p_push_system(system_id,system_code,system_name,system_abbr,protocol_type,host_name,port_no)",
         "n,'PUSH_'||n,label,'PS'||n,'SFTP','synthetic.invalid',1234"),
        ("p_push_job(job_id,system_id,job_code,job_name,target_file_name)",
         "n,n,'JOB'||n,'job_'||n,'file_'||n"),
        ("p_root_item(root_id,root_abbr,root_cn_name,category_name)",
         "n,'ROOT'||n,label,'category'"),
        ("p_indicator_item(indicator_pk,indicator_id,indicator_name,dimension_code,status_code,registrar_name,registered_date)",
         "n,'METRIC_'||n,label,'D'||(n%5),'enabled','tester','2026-01-01'"),
        ("p_report_asset(report_pk,report_code,report_name,report_type,owner_dept_name,owner_name)",
         "n,'REPORT_'||n,label,'type','dept','tester'"),
        ("p_api_asset(api_pk,api_code,api_name,method_code,path_text,owner_dept_name,owner_name)",
         "n,'API_'||n,label,'GET','/test/'||n,'dept','tester'"),
        ("p_manual_code_table(table_id,table_code,table_name,table_style,status_code,owner_name)",
         "n,'CODE_'||n,label,'enum','enabled','tester'"),
    )
    for table, columns in prefix:
        db.execute(
            f"INSERT INTO dwp.{table[:-1]},created_at,updated_at) SELECT {columns},"
            "'2026-01-01 00:00:00','2026-01-01 00:00:00' FROM labels WHERE n<=?", (tables,),
        )
    db.execute(
        "INSERT INTO dwp.p_asset_field(field_id,asset_id,field_order,field_name,field_desc) "
        "SELECT n,1+(n-1)/?,1+(n-1)%?,'field_'||(1+(n-1)%?),'description '||n "
        "FROM seq WHERE n<=?", (width, width, width, tables * width),
    )
    db.execute(
        "INSERT INTO dwp.p_field_mapping_table(table_pk,data_source_id,upstream_system_id,source_table_name,"
        "source_table_cn,target_layer_code,target_table_name,load_mode,created_at,updated_at) "
        "SELECT n,1,1,printf('table_%06d',n),label,'DWD',CASE WHEN n%11<>0 THEN 'target_'||n ELSE '' END,'FULL',"
        "'2026-12-29 00:00:00','2026-12-29 00:00:00' "
        "FROM labels WHERE n<=?", (mappings,),
    )
    db.execute(
        "INSERT INTO dwp.p_field_mapping_field(field_pk,table_pk,source_field_name,source_field_type,"
        "source_field_comment,target_field_name,mapping_rule,field_order,created_at,updated_at) "
        "SELECT n,1+(n-1)/?, 'field_'||(1+(n-1)%?), 'varchar', "
        "CASE WHEN n<=9 THEN label WHEN n%10=0 THEN '' ELSE 'comment '||n END, "
        "CASE WHEN n%5<3 THEN 'target_'||(1+(n-1)%?) ELSE '' END,'copy',1+(n-1)%?,"
        "'2026-12-29 00:00:00','2026-12-29 00:00:00' "
        "FROM labels WHERE n<=?", (mapping_width,) * 4 + (mappings * mapping_width,),
    )
    db.execute(
        "INSERT INTO dwp.p_operation_log(id,user_id,module_name,operation_type,operation_object,request_params,created_at) "
        "SELECT n,'user-'||(n%100),'module-'||(n%9),'read','entity-'||n,printf('%0100d',n),"
        "datetime('2026-01-01','+'||(n/3)||' seconds') FROM seq WHERE n<=?", (logs,),
    )
    db.execute("ANALYZE dwp")
    db.commit()
    expected = dict(p_asset_table=tables, p_asset_field=tables * width, p_field_mapping_table=mappings,
                    p_field_mapping_field=mappings * mapping_width, p_operation_log=logs)
    for table, count in expected.items():
        if db.execute(f"SELECT COUNT(*) FROM dwp.{table}").fetchone()[0] != count:
            raise RuntimeError(f"Unexpected synthetic row count for {table}")
    return expected


def instrument(calls, *, steps=False):
    """Count rows received by the application, including streaming cursor reads."""
    class Cursor(sqlite3.Cursor):
        active = None
        _tick = None

        def execute(self, sql, params=()):
            call = {"sql": sql, "params": params, "rows": 0, "ms": 0.0}
            if steps:
                # Quantized work, not a measurement of rows scanned. The
                # normal timing benchmark does not install progress callbacks.
                call["vm_steps"] = 0

                def tick():
                    call["vm_steps"] += 100
                    return 0

                self._tick = tick
                self.connection.set_progress_handler(tick, 100)
            start = time.perf_counter()
            result = super().execute(sql, params)
            call["ms"] = (time.perf_counter() - start) * 1000
            self.active = None
            if self.description is not None and not sql.lstrip().upper().startswith("PRAGMA"):
                calls.append(call)
                self.active = call
            return result

        def _read(self, method, *args, many=False):
            # Progress handlers belong to the connection. Another cursor
            # (even an unrecorded PRAGMA) may have run between fetches.
            if self._tick is not None:
                self.connection.set_progress_handler(self._tick, 100)
            start = time.perf_counter()
            value = method(*args)
            if self.active is not None:
                self.active["ms"] += (time.perf_counter() - start) * 1000
                self.active["rows"] += len(value) if many else int(value is not None)
            return value

        def fetchone(self):
            return self._read(super().fetchone)

        def fetchall(self):
            return self._read(super().fetchall, many=True)

        def fetchmany(self, size=None):
            return self._read(super().fetchmany, self.arraysize if size is None else size, many=True)

        def __next__(self):
            return self._read(super().__next__)

    class RecordingConnection(sqlite3.Connection):
        def cursor(self, factory=Cursor):
            return super().cursor(factory)

        def execute(self, sql, params=()):
            return self.cursor().execute(sql, params)

    return SimpleNamespace(Connection=RecordingConnection, connect=sqlite3.connect)


def cases(size):
    tables, _, mappings, width, logs = SIZES[size]
    for label, page in (("first", 1), ("last", tables // 20)):
        yield "assets-" + label, "assets/tables", {"page": page, "pageSize": 20, "summary": "true"}
    yield "mapping-stats", "field-mappings/stats", {}
    for endpoint, count in (("tables", mappings), ("fields", mappings * width)):
        for label, page in (("first", 1), ("last", count // 50)):
            yield "mapping-" + endpoint + "-" + label, "field-mappings/" + endpoint, {"page": page, "pageSize": 50}
    for label, count in (("all", logs), ("own", logs // 100)):
        for suffix, page in (("first", 1), ("last", math.ceil(count / 20))):
            yield label + "-" + suffix, "operation-logs", {"page": page, "pageSize": 20}
    for term in ("lessset", "equalset", "overset", "zzsyntheticmiss", "客户"):
        yield "search-" + term, "search", {"q": term, "limit": 5, "scope": "all"}


def metrics(times):
    data = {"median": round(statistics.median(times), 3)}
    if len(times) >= 20:
        data["p95"] = round(sorted(times)[math.ceil(len(times) * 0.95) - 1], 3)
    return data


def check_response(label, params, payload, size):
    """Compute expectations from the generator, independently of the SQL."""
    tables, fields, mappings, width, logs = SIZES[size]
    if label == "mapping-stats":
        data = payload["data"]
        count = mappings * width
        return all(data[k] == v for k, v in {
            "sourceSystemCount": 1, "sourceTableCount": mappings, "fieldCount": count,
            "mappedFieldCount": count * 3 // 5, "unmappedFieldCount": count * 2 // 5,
            "emptyCommentCount": count // 10, "emptyCommentRate": 10, "coverage": 60,
            # Synthetic legacy "FULL" is not a configured load mode.
            "configuredTableCount": 0, "incompleteTableCount": mappings, "tableConfigCoverage": 0,
        }.items())

    if label.startswith("search-"):
        # Even HTTP 200 with no matches may represent a failed group.
        if payload.get("partial") or payload.get("failedGroups"):
            return False
        if payload["query"] != params["q"] or payload["scope"] != params["scope"]:
            return False
        if params["q"] == "客户":
            if payload.get("expandedFrom") != "客户" or payload.get("expandedTerms") != ["customer", "user"]:
                return False
        elif payload.get("expandedFrom") or payload.get("expandedTerms"):
            return False
        # Customer/user overlap in rows 6..8. Only the first nine
        # mapping field labels participate in the synthetic hit set.
        count = {"lessset": 3, "equalset": 5, "overset": 9, "zzsyntheticmiss": 0, "客户": 12}[params["q"]]
        groups = payload["groups"]
        kinds = {group["type"] for group in groups}
        # Each ordinary term matches a prefix of at most nine entities.
        # For the expansion the first five items all come from "customer".
        patterns = {
            "asset": "table_{0:06d}", "system": "S{0}", "field": "table_000001.field_{0}",
            "root": "ROOT{0}", "indicator": "METRIC_{0}", "downstream": "PUSH_{0}.JOB{0}",
            "report": "REPORT_{0}", "api": "API_{0}", "codeTable": "CODE_{0}",
        }
        expected = {kind: (min(count, 9) if kind == "field" else count) for kind in patterns if count}
        return (
            len(groups) == len(kinds) == len(expected)
            and {g["type"]: g["count"] for g in groups} == expected
            and payload["total"] == payload["estimatedTotal"] == sum(expected.values())
            and payload["hasMore"] == (count > params["limit"])
            and all(
                [item["id"] for item in g["items"]] == [
                    patterns[g["type"]].format(n) for n in range(1, min(g["count"], params["limit"]) + 1)
                ]
                and g["hasMore"] == (g["count"] > params["limit"])
                for g in groups
            )
        )

    items = payload["items"]
    if label.startswith(("assets-", "mapping-")):
        if any(payload[key] != params[key] for key in ("page", "pageSize")):
            return False
    if label.startswith("assets-"):
        ids, key = range(1, tables + 1), "assetId"
        if any(row["fields"] or row["fieldCount"] != fields for row in items):
            return False
    elif label.startswith("mapping-tables-"):
        ids, key = range(1, mappings + 1), "tablePk"
    elif label.startswith("mapping-fields-"):
        ids, key = range(1, mappings * width + 1), "fieldPk"
    elif label.startswith("own-"):
        ids, key = range(logs - 100 + 7, 0, -100), "id"
        if any(row["userId"] != "user-7" for row in items):
            return False
    else:
        ids, key = range(logs, 0, -1), "id"
    offset = (params["page"] - 1) * params["pageSize"]
    return (
        payload["total"] == len(ids)
        and [row[key] for row in items] == list(ids[offset:offset + params["pageSize"]])
    )


def measure(client, db, calls, label, path, params, samples, size):
    http, sql, work = [], [], []
    valid = True
    checksum = None
    for attempt in range(samples + 1):
        calls.clear()
        start = time.perf_counter()
        response = client.get("/api/" + path, params=params)
        elapsed = (time.perf_counter() - start) * 1000
        response.raise_for_status()
        payload = response.json()
        if not calls or payload.get("errors"):
            raise RuntimeError(f"Incomplete SQL recording or partial response at {path}: {payload.get('errors')}")
        digest = hashlib.sha256(response.content).hexdigest()
        if checksum is None:
            checksum = digest
        database_ms = sum(call["ms"] for call in calls)
        work.append({
            "queries": len(calls), "rows": sum(call["rows"] for call in calls),
            "vm_steps": sum(call.get("vm_steps", 0) for call in calls),
            "http_ms": round(elapsed, 3), "sql_ms": round(database_ms, 3),
        })
        valid = valid and checksum == digest and check_response(label, params, payload, size)
        if attempt:
            http.append(elapsed)
            sql.append(database_ms)
    for call in calls:
        call["plan"] = db.execute("EXPLAIN QUERY PLAN " + call["sql"], call.pop("params")).fetchall()
        call["ms"] = round(call["ms"], 3)
    return {
        "correct": valid, "work": work,
        "path": path, "params": params, "samples": samples,
        "bytes": len(response.content), "sha256": checksum,
        "rows": len(payload.get("items", payload.get("groups", []))), "total": payload.get("total"),
        "sql_count": len(calls), "sql_rows": sum(call["rows"] for call in calls),
        "http_ms": metrics(http), "sql_ms": metrics(sql), "last_sample": list(calls),
    }


def benchmark(directory, args):
    database = directory / "data.sqlite"
    config = {"type": "sqlite", "database": str(database)}
    config_path = directory / "synthetic.yaml"
    config_path.write_text(json.dumps({"profiles": {PROFILE: config}}), encoding="utf-8")
    os.environ.update(
        APP_ENV="test", APP_SECRET_KEY=secrets.token_hex(32),
        ASSET_DB_CONFIG_PATH=str(config_path), ASSET_DB_PROFILE=PROFILE,
        ASSET_AUTH_DB_PROFILE="", ASSET_DB_PASSWORD="", PUBLIC_CATALOG_PROFILE="internal",
        DAP_BUSINESS_SEARCH_DIR="", DAP_INDICATOR_SEARCH_DIR="",
    )

    from fastapi.testclient import TestClient
    from backend.app.application.identity import Identity
    from backend.app.authorization.core import AuthorizationService, AuthorizationSubject
    from backend.app.db import sqlite_adapter
    from backend.app.db.facade import clear_engine_cache, get_db_profile
    from backend.app.fastapi_app import create_fastapi_app
    from backend.app.migrations.schema import initialize
    from backend.app.services.search_provider import KeywordSearchProvider

    active = get_db_profile(PROFILE)
    if active["type"] != "sqlite" or Path(active["database"]) != database:
        raise RuntimeError("Expected the temporary synthetic database")
    db = sqlite_adapter.connect(config)
    result = {
        "python": platform.python_version(), "sqlite": sqlite3.sqlite_version,
        "scale": args.scale, "steps": args.steps, "results": {},
    }
    try:
        db.execute("PRAGMA dwp.synchronous=OFF")
        initialize(db, config, "sqlite")
        result["counts"] = seed(db, args.scale)
        auth = MagicMock()
        auth.get_subject.side_effect = lambda ident: AuthorizationSubject(ident.user or "", ident.role)
        permissions = set()
        auth.get_permissions.side_effect = lambda _role: set(permissions)
        app = create_fastapi_app(
            identity_resolver=lambda r: Identity("synthetic", "user-7", "Synthetic") if "operation-logs" in r.url.path else None,
            authorization_service_instance=AuthorizationService(auth),
        )
        codes = sorted({entity["module"] for entity in KeywordSearchProvider().ENTITY_CONFIGS})
        db.executemany(
            "INSERT OR IGNORE INTO dwp.p_menu(menu_code, menu_name, is_active) VALUES(?, ?, 'Y')",
            [(code, code) for code in codes],
        )
        db.commit()
        result["db_bytes"] = database.stat().st_size
        result["entities"] = len(KeywordSearchProvider()._visible_configs("all"))
        if result["entities"] != 9:
            raise RuntimeError("Expected all nine entity types")
        calls = []
        clear_engine_cache()
        with patch.object(sqlite_adapter, "sqlite3", instrument(calls, steps=args.steps)), TestClient(app) as client:
            for label, path, params in cases(args.scale):
                permissions.clear()
                permissions.add("operation_log:read" if label.startswith("own") else "operation_log:all:read")
                row = measure(client, db, calls, label, path, params, args.samples, args.scale)
                if args.memory:
                    calls.clear()
                    tracemalloc.start()
                    try:
                        response = client.get("/api/" + path, params=params)
                        response.raise_for_status()
                        row["peak_python_bytes"] = tracemalloc.get_traced_memory()[1]
                        if hashlib.sha256(response.content).hexdigest() != row["sha256"]:
                            row["correct"] = False
                    finally:
                        tracemalloc.stop()
                result["results"][label] = row
    finally:
        db.close()
        clear_engine_cache()
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--scratch-dir", type=Path, required=True)
    parser.add_argument("--scale", choices=SIZES, default="smoke")
    parser.add_argument("--samples", type=int, default=3)
    parser.add_argument("--steps", action="store_true", help="Count approximate SQLite VM work (adds overhead)")
    parser.add_argument("--memory", action="store_true", help="Trace Python peak bytes in a separate request")
    args = parser.parse_args()
    if args.samples < 1:
        parser.error("--samples must be positive")
    with patch.dict(os.environ), tempfile.TemporaryDirectory(dir=args.scratch_dir.resolve(strict=True)) as scratch:
        report = benchmark(Path(scratch), args)
        print(json.dumps(report, indent=2))
        failures = [name for name, case in report["results"].items() if not case["correct"]]
        if failures:
            raise SystemExit("Unexpected responses: " + ", ".join(failures))


if __name__ == "__main__":
    main()
