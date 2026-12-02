"""Generate the isolated retail audit publication with the Toolkit on PYTHONPATH."""

import argparse
import json
from datetime import datetime, timedelta
from pathlib import Path
from tempfile import TemporaryDirectory

from shared.lineage import AuditPolicy, ProgramSource, audit_program_physical_dag, materialize_batch
from shared.lineage.physical_dag import build_program_physical_dag
from shared.lineage.materialization_dws import DWSActiveSnapshotMetadata
from shared.lineage.materialization_sqlite import SQLiteMaterializationStore
from tools.integrations.export_dap_audit import export_active

from demo.retail_lineage import ENVIRONMENT, PROFILE, GENERATED_AT, SNAPSHOT_ID
from demo.seed_loader import community_seed_plan

ORDER = "DWD.DWD_TRADE_ORDER"
MEMBER = "DWD.DWD_MEMBER_PROFILE"
PROGRAMS = (
    (
        "FIXTURE_BUILD_DWD_TRADE_ORDER",
        ORDER,
        f'execute("INSERT INTO {ORDER} SELECT * FROM {ORDER}")\n'
        f'execute("INSERT INTO {MEMBER} SELECT * FROM ODS.ONLINE_ORDER")',
    ),
    ("FIXTURE_BUILD_DWD_MEMBER_PROFILE", MEMBER, f"INSERT INTO {ORDER} SELECT * FROM ODS.ONLINE_ORDER"),
    ("FIXTURE_AUDIT_EMPTY", None, f"INSERT INTO {ORDER} SELECT * FROM ODS.ONLINE_ORDER WHERE 1=2"),
    (
        "FIXTURE_AUDIT_CYCLE",
        None,
        'execute("CREATE TEMPORARY TABLE TMP_A AS SELECT * FROM TMP_B")\n'
        'execute("CREATE TEMPORARY TABLE TMP_B AS SELECT * FROM TMP_A")',
    ),
    ("FIXTURE_AUDIT_DYNAMIC", None, "INSERT INTO DLO.{0} SELECT * FROM ODS.ONLINE_ORDER"),
    (
        "FIXTURE_AUDIT_MULTI",
        ORDER,
        f'execute("INSERT INTO {ORDER} SELECT * FROM ODS.ONLINE_ORDER")\n'
        f'execute("INSERT INTO {MEMBER} SELECT * FROM ODS.MEMBER")',
    ),
)


class RetailStore(SQLiteMaterializationStore):
    """The fixture owns exactly one complete environment/profile inventory."""

    def get_active_snapshot_metadata(self):
        batch_id = self.get_active_batch_id()
        if not batch_id:
            return None
        meta = self.get_batch_metadata(batch_id)
        return DWSActiveSnapshotMetadata(
            batch_id,
            ((ENVIRONMENT, PROFILE),),
            meta.observed_at,
            is_active=meta.is_active,
            complete_snapshot=True,
            snapshot_mode="FULL",
        )


def build():
    when = datetime.fromisoformat(GENERATED_AT)
    policy = AuditPolicy(
        policy_version="retail-demo-1",
        disposition_by_issue_type={
            "ORPHAN_BRANCH": "ACCEPTED",
            "STATIC_EMPTY_QUERY": "FALSE_POSITIVE",
        },
    )
    audits = [
        audit_program_physical_dag(
            build_program_physical_dag(
                ProgramSource(ENVIRONMENT, PROFILE, name, script, expected_target=target)
            ),
            observed_at=when,
            policy=policy,
        )
        for name, target, script in PROGRAMS
    ]
    batch = materialize_batch(
        audits, batch_id="retail-audit-active-001", observed_at=when, policy=policy
    )
    with TemporaryDirectory() as directory:
        store = RetailStore(Path(directory) / "audit.sqlite")
        store.publish(batch)
        package = export_active(
            store,
            environment=ENVIRONMENT,
            source_profile=PROFILE,
            publication="retail-audit-v1-001",
            generated_at=when + timedelta(minutes=5),
        )
    seed = community_seed_plan()
    targets = {r["target_table"] for r in package["rows"]}
    programs = {r["program"] for r in package["rows"]}
    assets = {}
    for values in seed["p_asset_table"]["rows"]:
        asset = dict(zip(seed["p_asset_table"]["columns"], values))
        name = f"{asset['schema_name']}.{asset['table_name']}".upper()
        if name in targets:
            assets[name] = asset["asset_id"]
    graphs = {}
    for snapshot, node_id, kind, name, _, schema, _ in seed["p_lineage_node"]["rows"]:
        key = f"{schema}.{name}".upper() if kind == "table" else name
        if snapshot == SNAPSHOT_ID and (
            (kind == "table" and key in targets) or (kind == "task" and key in programs)
        ):
            graphs[kind + ":" + key] = node_id
    return dict(
        package=package,
        catalog_visible=True,
        public_facts=[r["stable_key"] for r in package["rows"]],
        catalog_bindings=assets,
        graph_snapshot=SNAPSHOT_ID,
        graph_bindings=graphs,
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    args.output.write_text(json.dumps(build(), indent=2, sort_keys=True, ensure_ascii=False) + "\n")
