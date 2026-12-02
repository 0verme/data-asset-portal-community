"""Rebuild the synthetic offline package with the Toolkit checkout on PYTHONPATH."""

import argparse
from dataclasses import asdict
from datetime import datetime
import json
from pathlib import Path
from types import SimpleNamespace

from shared.lineage.domain import LineageEdge, ProgramState
from shared.lineage.reconciliation import (
    ActiveSnapshotNotFoundError,
    reconcile_active_dws_lineage,
    SQLBusinessLineageSnapshot,
    ScheduleLineageSnapshot,
    apply_reconciliation_suppressions,
    reconcile_lineage_snapshots,
)
from shared.lineage.reconciliation_suppression import (
    DWSReconciliationSuppressionRow,
    classify_reconciliation_suppressions,
    usable_suppressed_edge_keys,
)
from shared.lineage.schedule import ScheduleLineageEdge
from tools.integrations.export_dap_reconciliation import envelope, export_result

from demo.retail_lineage import ENVIRONMENT, GENERATED_AT, PROFILE
from demo.seed_loader import community_seed_plan, load_dataset


def build(missing_side=None):
    seed = community_seed_plan()
    tables = {}
    for _, _, kind, name, _, schema, _ in seed["p_lineage_node"]["rows"]:
        if kind == "table":
            tables[name] = f"{schema}.{name}".upper()
    bindings = {}
    for values in seed["p_asset_table"]["rows"]:
        asset = dict(zip(seed["p_asset_table"]["columns"], values))
        bindings[f"{asset['schema_name']}.{asset['table_name']}".upper()] = asset["asset_id"]
    schedule = json.loads((Path(__file__).parent / "fixtures/retail_schedule.json").read_text())
    sql_time = datetime.fromisoformat(GENERATED_AT)
    schedule_time = datetime.fromisoformat(schedule["observed_at"])
    sql_batch = "retail-reconciliation-sql-fixture-001"
    source = dict(environment=ENVIRONMENT, source_profile=PROFILE)
    facts = [
        LineageEdge(
            **source,
            source_table=tables[r["source"]],
            target_table=tables[r["target"]],
            program_name=r["program"],
            batch_id=sql_batch,
            observed_at=sql_time,
        )
        for r in load_dataset("lineage.json")
        if r["type"] == "business_fact_v1"
    ]
    # The governance-only SQL snapshot extends the 38 formal facts with a second
    # program and a self read. These fixtures are never sent to business BFS.
    for upstream, program in (
        ("ONLINE_ORDER", "FIXTURE_ORDER_REFRESH"),
        ("DWD_TRADE_ORDER", "FIXTURE_ORDER_MERGE"),
    ):
        facts.append(
            LineageEdge(
                **source,
                source_table=tables[upstream],
                target_table=tables["DWD_TRADE_ORDER"],
                program_name=program,
                batch_id=sql_batch,
                observed_at=sql_time,
            )
        )
    sql = SQLBusinessLineageSnapshot(sql_batch, tuple(facts), sql_time, ((ENVIRONMENT, PROFILE),))
    configured = ScheduleLineageSnapshot(
        schedule["batch_id"],
        tuple(
            ScheduleLineageEdge(
                environment=ENVIRONMENT,
                source_profile=schedule["source_profile"],
                process_name=job,
                project_version_key="RETAIL:1",
                raw_source_table=src,
                raw_target_table=tgt,
            )
            for job, src, tgt in schedule["jobs"]
        ),
        schedule_time,
    )
    generated = datetime.fromisoformat("2026-12-02T03:01:00+08:00")
    if missing_side:
        sql_reader = SimpleNamespace(
            get_active_snapshot_metadata=lambda: None if missing_side == "sql" else sql,
            read_edges=lambda **_: sql.edges,
        )
        empty_schedule = SimpleNamespace(
            get_active_snapshot_metadata=lambda: None, get_active_batch_id=lambda: None
        )
        try:
            reconcile_active_dws_lineage(
                sql_reader,
                empty_schedule,
                environment=ENVIRONMENT,
                sql_source_profile=PROFILE,
                schedule_source_profile=schedule["source_profile"],
            )
        except ActiveSnapshotNotFoundError as error:
            package = envelope(
                environment=ENVIRONMENT,
                sql_profile=PROFILE,
                schedule_profile=schedule["source_profile"],
                publication=f"fixture-missing-{missing_side}",
                generated_at=generated,
            )
            package["error"] = error.code
            return dict(package=package, catalog_visible=True, public_relations=[], catalog_bindings={})
        raise AssertionError("Missing ACTIVE snapshot unexpectedly produced a comparison")
    raw = reconcile_lineage_snapshots(
        sql,
        configured,
        environment=ENVIRONMENT,
        sql_source_profile=PROFILE,
        schedule_source_profile=schedule["source_profile"],
    )
    inventory = [
        ProgramState(
            **source,
            program_name=f"005:{target}:1:00",
            source_hash=None,
            first_seen_at=sql_time,
            last_seen_at=sql_time,
            batch_id=sql_batch,
        )
        for target in sorted({edge.target_table for edge in facts})
    ]
    candidates = classify_reconciliation_suppressions(raw, sql, configured, program_states=inventory)
    audit = [
        DWSReconciliationSuppressionRow(
            **asdict(c),
            row_key=c.row_key,
            suppression_key=c.suppression_key,
            first_seen_at=c.observed_at,
            last_seen_at=c.observed_at,
            is_active=True,
            created_at=c.observed_at,
            updated_at=c.observed_at,
        )
        for c in candidates
    ]
    final = apply_reconciliation_suppressions(raw, usable_suppressed_edge_keys(raw, audit))
    package = export_result(final, publication="retail-reconciliation-v1-001", generated_at=generated)
    touched = {t for r in package["rows"] for t in (r["target_table"], r["source_table"])}
    return dict(
        package=package,
        catalog_visible=True,
        public_relations=[r["relation_id"] for r in package["rows"]],
        catalog_bindings={name: pk for name, pk in bindings.items() if name in touched},
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    parser.add_argument("--missing-side", choices=("sql", "schedule"))
    args = parser.parse_args()
    args.output.write_text(
        json.dumps(build(args.missing_side), ensure_ascii=False, indent=2, sort_keys=True) + "\n"
    )
