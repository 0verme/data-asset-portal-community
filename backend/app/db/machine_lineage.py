"""Install the bounded ACTIVE lookup for an explicitly prepared file SQLite catalog."""

import sqlite3
from contextlib import closing


ACTIVE_LOOKUP_INDEX = "idx_p_machine_lineage_active"


def prepare_lineage_index(path):
    with closing(sqlite3.connect(path.as_uri() + "?mode=rw", uri=True)) as db, db:
        db.execute("BEGIN IMMEDIATE")
        db.execute(
            f"CREATE INDEX IF NOT EXISTS {ACTIVE_LOOKUP_INDEX} "
            "ON p_lineage_snapshot (source_key, status_code, snapshot_id)"
        )
        columns = [row[2] for row in db.execute(f"PRAGMA index_info({ACTIVE_LOOKUP_INDEX})")]
        if columns != ["source_key", "status_code", "snapshot_id"]:
            raise ValueError("incompatible ACTIVE lookup index")
