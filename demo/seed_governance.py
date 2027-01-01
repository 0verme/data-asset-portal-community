"""Publish the reviewed demo packages and retail graph in one SQLite transaction."""

from pathlib import Path

from backend.app.db.facade import database_transaction, get_db_profile, resolve_db_profile_name
from backend.app.services import lineage_audit, lineage_coverage, reconciliation
from demo.retail_lineage import SNAPSHOT_ID
from demo.seed_loader import community_seed_plan
from demo.seed_sqlite import insert_rows, prepare_snapshot, seed_rows

EXAMPLES = Path(__file__).resolve().parents[1] / "examples" / "metadata_ingestion"


def complete_retail_fields(connection, plan, lineage_tables):
    """Add missing V5 fields only to exact, unbound retail seed tables."""
    fields = plan["p_asset_field"]
    assets = plan["p_asset_table"]
    asset_columns = ", ".join(assets["columns"])
    field_columns = ", ".join(fields["columns"])
    for asset in assets["rows"]:
        if asset[assets["columns"].index("table_name")] not in lineage_tables:
            continue
        asset_id = asset[assets["columns"].index("asset_id")]
        expected = {tuple(row) for row in fields["rows"] if row[1] == asset_id}
        stored = set(connection.execute(
            f"SELECT {field_columns} FROM p_asset_field WHERE asset_id=?", (asset_id,)
        ))
        if stored == expected:
            continue
        current = connection.execute(
            f"SELECT {asset_columns} FROM p_asset_table WHERE asset_id=? AND is_deleted='N' "
            "AND source_key IS NULL AND external_id IS NULL", (asset_id,)
        ).fetchone()
        # Only the count can differ on a recognized legacy seed table.
        old_asset = list(asset)
        old_asset[assets["columns"].index("field_count")] = len(stored)
        if current != tuple(old_asset) or not stored.issubset(expected):
            raise ValueError("Cannot complete fields on a modified or externally bound retail asset")
        missing = sorted(expected - stored)
        marks = ", ".join("?" for _ in fields["columns"])
        connection.executemany(f"INSERT INTO p_asset_field ({field_columns}) VALUES ({marks})", missing)
        connection.execute("UPDATE p_asset_table SET field_count=? WHERE asset_id=?", (len(expected), asset_id))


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
    nodes = plan["p_lineage_node"]
    lineage_tables = {
        row[nodes["columns"].index("node_name")] for row in nodes["rows"]
        if row[nodes["columns"].index("kind_code")] == "table"
    }
    actual = dict(connection.execute("SELECT asset_id, table_name FROM p_asset_table WHERE is_deleted='N'"))
    for row in assets["rows"]:
        name = row[assets["columns"].index("table_name")]
        if name in lineage_tables and actual.get(row[assets["columns"].index("asset_id")]) != name:
            raise ValueError("Retail asset identity differs from the Demo catalog")
    complete_retail_fields(connection, plan, lineage_tables)
    prepare_snapshot(connection, plan)
    insert_rows(connection, {table: plan[table] for table in tables})
    for table in tables:
        spec = plan[table]
        columns = ", ".join(spec["columns"])
        actual_rows = connection.execute(f"SELECT {columns} FROM {table} WHERE snapshot_id=?", (SNAPSHOT_ID,))
        actual = set(actual_rows)
        expected = set(map(tuple, spec["rows"]))
        if spec["columns"][-1] == "generated_at_utc":
            # An old seed replay may have a mix of preserved rows and newly
            # completed rows. Only the added clock may be absent on a match.
            expected = {row if row in actual else (*row[:-1], None) for row in expected}
        if actual != expected:
            raise ValueError("Stored retail snapshot differs from the reviewed seed")


def seed_demo(database: Path, *, lineage_only=False, include_demo_admin=True):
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
            seed_rows(connection, database, include_demo_admin=include_demo_admin)
        for publish, model, filename in publications:
            body = model.model_validate_json((EXAMPLES / filename).read_bytes())
            publish(body, transaction=transaction)
