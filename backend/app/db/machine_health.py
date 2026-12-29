"""Bounded target lookups on the machine listener's read-only SQLite connection."""

from sqlalchemy import text


def open_audit_rows(read, batch_key, live, limit):
    # With two or more targets SQLite may prefer the release index and read
    # the entire public batch. Probe each distinct target once even when
    # several sources share a schema.table. Check the exact pair before LIMIT.
    placeholders = []
    params = {"batch": batch_key, "limit": limit}
    for i, (asset, target) in enumerate(live.items()):
        placeholders.append(f"(:asset_{i},:target_{i})")
        params[f"asset_{i}"] = asset
        params[f"target_{i}"] = target
    stmt = text("""
        WITH approved(asset, target) AS (VALUES """ + ",".join(placeholders) + """)
        SELECT json_extract(f.detail_json, '$.asset_id') AS asset_id, f.issue_type, f.severity = 'HIGH' AS severe
        FROM (SELECT DISTINCT target FROM approved) AS a
        CROSS JOIN p_audit_fact AS f INDEXED BY idx_p_audit_target
        WHERE f.batch_key = :batch AND f.target_table = a.target
          AND f.is_public = 'Y' AND f.disposition = 'OPEN'
          AND json_type(f.detail_json, '$.asset_id') = 'integer'
          AND (json_extract(f.detail_json, '$.asset_id'), f.target_table) IN (SELECT asset, target FROM approved)
        LIMIT :limit
    """).bindparams(**params)
    return read(stmt)
