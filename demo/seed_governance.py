"""Publish the reviewed demo packages and retail graph in one SQLite transaction."""

from pathlib import Path

from backend.app.db.facade import database_transaction, get_db_profile, resolve_db_profile_name
from backend.app.services import lineage_audit, lineage_coverage, reconciliation
from demo.retail_lineage import SNAPSHOT_ID
from demo.seed_loader import community_seed_plan
from demo.seed_sqlite import insert_rows, prepare_snapshot, seed_rows

EXAMPLES = Path(__file__).resolve().parents[1] / "examples" / "metadata_ingestion"


def upgrade_lineage(connection):
    plan = community_seed_plan()
    tables = ("p_lineage_snapshot", "p_lineage_node", "p_lineage_edge")
    active = connection.execute(
        "SELECT snapshot_id, generator_name, generator_version, import_batch_id "
        "FROM p_lineage_snapshot WHERE status_code = 'ACTIVE'"
    ).fetchall()
    if len(active) != 1:
        raise ValueError("Expected a single active retail Demo snapshot")
    snapshot, generator, version, batch = active[0]
    legacy = snapshot in {"demo-lineage-20260712-001", "demo-lineage-20261125-001"}
    if generator != "demo-seed" or not (snapshot == SNAPSHOT_ID or (legacy and version == "1.0" and batch == snapshot)):
        raise ValueError("Refusing to replace another lineage source")
    # Publication catalog bindings refer to the deterministic retail asset IDs.
    assets = plan["p_asset_table"]
    actual = dict(connection.execute("SELECT asset_id, table_name FROM p_asset_table WHERE is_deleted='N'"))
    for row in assets["rows"]:
        if actual.get(row[assets["columns"].index("asset_id")]) != row[assets["columns"].index("table_name")]:
            raise ValueError("Retail asset identity differs from the Demo catalog")
    prepare_snapshot(connection, plan)
    insert_rows(connection, {table: plan[table] for table in tables})
    for table in tables:
        spec = plan[table]
        columns = ", ".join(spec["columns"])
        actual_rows = connection.execute(f"SELECT {columns} FROM {table} WHERE snapshot_id=?", (SNAPSHOT_ID,))
        if set(actual_rows) != set(map(tuple, spec["rows"])):
            raise ValueError("Stored retail snapshot differs from the reviewed seed")


def seed_demo(database: Path, *, lineage_only=False):
    profile = resolve_db_profile_name()
    if profile not in {"community_sqlite", "public_demo"}:
        raise ValueError("Governance examples require an explicit demo profile")
    config = get_db_profile(profile)
    if config["type"] != "sqlite" or Path(config["database"]).resolve() != database:
        raise ValueError("Demo profile and authorized SQLite database differ")
    if not database.is_file():
        raise ValueError("Apply the Demo migrations before seeding")
    publications = [
        (reconciliation.publish, reconciliation.Publication, "retail-reconciliation.json"),
        (lineage_audit.publish, lineage_audit.Publication, "retail-audit.json"),
        (lineage_coverage.publish, lineage_coverage.CoveragePublication, "coverage/all.publication.json"),
    ]
    with database_transaction() as transaction:
        connection = transaction.connection_for(profile, config)
        if lineage_only:
            upgrade_lineage(connection)
        else:
            seed_rows(connection, database)
        for publish, model, filename in publications:
            body = model.model_validate_json((EXAMPLES / filename).read_bytes())
            publish(body, transaction=transaction)
