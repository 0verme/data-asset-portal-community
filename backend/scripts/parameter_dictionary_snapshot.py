#!/usr/bin/env python3
"""Dry-run reconciliation of the P2 tables on a quiesced, isolated database.

Print IDs and per-row digests without printing codes, values, or configuration.
Two captures from the same dialect can be diffed across the P2 cutover.
"""

import argparse
import hashlib
import json
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from sqlalchemy import select

from backend.app.db.core import fetch_all_core
from backend.app.db.facade import database_transaction
from backend.app.db.tables import code_category, code_item, manual_code_table


def capture(profile: str) -> dict:
    result = {}
    with database_transaction():
        for table in (code_category, code_item, manual_code_table):
            (key,) = table.primary_key.columns
            columns, rows = fetch_all_core(profile, select(table).order_by(key))
            key_index = columns.index(key.name)
            result[table.name] = {
                str(row[key_index]): hashlib.sha256(
                    json.dumps(dict(zip(columns, row, strict=True)), sort_keys=True,
                               ensure_ascii=False, default=str).encode("utf-8")
                ).hexdigest()
                for row in rows
            }
    return result


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--profile", required=True)
    parser.add_argument("--config", type=Path, required=True)
    args = parser.parse_args()
    os.environ["ASSET_DB_CONFIG_PATH"] = str(args.config.resolve(strict=True))
    print(json.dumps(capture(args.profile), indent=2, ensure_ascii=False))


if __name__ == "__main__":
    main()
