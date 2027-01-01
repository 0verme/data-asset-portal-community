"""Project a single DAP pilot from existing Toolkit publication and fact records."""

from collections import defaultdict
from datetime import datetime, timedelta, timezone
import json
from urllib.parse import quote

from sqlalchemy import func, select

from ..application.errors import ApplicationError
from ..contracts import metadata_ingestion as lineage
from ..contracts.reconciliation import digest, instant
from ..contracts.reference_candidates import PilotScope
from ..db.lineage_time import publication_time
from ..db.reconciliation_v1 import batch, row, target
from ..db.reference_candidates import binding, release, scope
from ..db.service import CoreAccess
from ..db.tables import asset_table, lineage_edge, lineage_node, lineage_snapshot

SLOT = "1"
CLASSIFIER = "reconciliation-suppression-v2"


class CandidateUnavailable(ApplicationError):
    code = "REFERENCE_CANDIDATES_UNAVAILABLE"
    status_code = 503


db = CoreAccess(profile_getter=lambda: None, error_factory=CandidateUnavailable)


def read_scope(*, lock=False):
    if lock:
        # Serialize scoped admission with review. An UPDATE also takes the
        # SQLite writer lock before dependent reads in the same transaction.
        db.execute(scope.update().where(scope.c.slot == SLOT).values(config_json=scope.c.config_json))
    records = db.fetch_rows(select(scope).where(scope.c.slot == SLOT))
    if records:
        record = records[0]
        return record["scope_key"], PilotScope.model_validate_json(record["config_json"])
    return None, None


def admit(publication, batch_key, scope_key):
    """Called in the original publish transaction, after exact replay validation."""
    if db.fetch_rows(select(release.c.batch_key).where(release.c.batch_key == batch_key)):
        return
    db.execute(release.insert().values(batch_key=batch_key, scope_key=scope_key))
    bindings = [
        dict(batch_key=batch_key, table_key=name, asset_id=asset_id)
        for name, asset_id in publication.catalog_bindings.items()
    ]
    for start in range(0, len(bindings), 500):
        db.execute_many(binding.insert(), bindings[start:start + 500])


def _dominates(new, old):
    """Both sides must advance consistently. Equal times require equal batch IDs."""
    return all(
        t1 > t2 or (t1 == t2 and b1 == b2)
        for (t1, b1), (t2, b2) in zip(new, old, strict=True)
    ) and new != old


def _frontier(observations, keys):
    # Coalesce clocks during comparisons while keeping every release at a
    # maximal clock for the later per-target equality check.
    maximal = {}
    for key in keys:
        clock = observations[key]
        if clock in maximal:
            maximal[clock].append(key)
        elif not any(_dominates(other, clock) for other in maximal):
            maximal = {other: group for other, group in maximal.items() if not _dominates(clock, other)}
            maximal[clock] = [key]
    return maximal


def _scoped_name(config, name):
    return name.split(".", 1)[0] in config.schemas


def _selected_rows(scope_key, config):
    records = db.fetch_rows(
        select(batch).join(release, batch.c.batch_key == release.c.batch_key)
        .where(release.c.scope_key == scope_key)
        .order_by(batch.c.generated_at, batch.c.batch_key)
    )
    releases = {r["batch_key"]: {**json.loads(r["header_json"]), **r} for r in records}
    latest_error = next(reversed(releases.values()))["error"] if releases else None
    active = {
        key: tuple((instant(s["observed_at"]), s["batch_id"]) for s in (r["sql_snapshot"], r["schedule_snapshot"]))
        for key, r in releases.items() if not r["error"]
    }
    fulls = list(_frontier(active, (k for k in active if releases[k]["coverage"] == "FULL")).values())
    full_keys = [key for group in fulls for key in group]
    coverages = defaultdict(list)
    for r in db.fetch_rows(
        select(target).join(release, target.c.batch_key == release.c.batch_key)
        .where(release.c.scope_key == scope_key)
    ):
        key, name = r["batch_key"], r["target_table"]
        if key in active and _scoped_name(config, name):
            keys = coverages[name]
            if releases[key]["coverage"] == "TARGETS":
                keys.append(key)

    frontiers = {
        name: _frontier(active, [*full_keys, *keys])
        for name, keys in coverages.items()
    }
    # An absent target in a FULL is a legitimate empty observation.
    wanted = defaultdict(set)
    for name, frontier in frontiers.items():
        for keys in frontier.values():
            for key in keys:
                wanted[key].add(name)
    bindings = {}
    groups = defaultdict(list)
    keys = list(wanted)
    for start in range(0, len(keys), 100):
        part = keys[start:start + 100]
        bindings.update({
            (r["batch_key"], r["table_key"]): r["asset_id"]
            for r in db.fetch_rows(select(binding).where(binding.c.batch_key.in_(part)))
        })
        for r in db.fetch_rows(
            select(row).where(row.c.batch_key.in_(part)).order_by(row.c.relation_id)
        ):
            if r["target_table"] in wanted[r["batch_key"]]:
                groups[r["batch_key"], r["target_table"]].append(r)

    selected = []
    for name, frontier in frontiers.items():
        keys = [key for same_clock in frontier.values() for key in same_clock]
        if not keys:
            continue
        signatures = {
            digest([
                [r["relation_id"], r["category"], r["raw_status"], r["final_status"],
                 json.loads(r["evidence_json"]), bindings.get((key, r["source_table"])),
                 bindings.get((key, name))]
                for r in groups[key, name]
            ])
            for key in keys
        }
        conflict = len(frontier) > 1 or len(signatures) > 1
        if not conflict:
            # Stable representative for equivalent exports within this observation.
            keys = [min(keys, key=lambda k: (releases[k]["generated_at"], k))]
        for key in keys:
            selected.extend((r, releases[key], conflict) for r in groups[key, name])
    return selected, bindings, latest_error, bool(releases)


def _physical_identity(record):
    return [
        record[key] for key in
        ("asset_id", "source_key", "catalog_name", "database_name", "schema_name", "table_name",
         "asset_type", "external_id", "qualified_name")
    ]


def _physical_assets(config):
    assets = defaultdict(list)
    conditions = [
        asset_table.c.source_key == config.sourceKey,
        func.upper(asset_table.c.schema_name).in_(config.schemas),
        asset_table.c.is_deleted == "N",
    ]
    for column, value in ((asset_table.c.catalog_name, config.catalog), (asset_table.c.database_name, config.database)):
        conditions.append(column.is_(None) if value is None else column == value)
    for a in db.fetch_rows(select(*[asset_table.c[name] for name in (
        "asset_id", "source_key", "catalog_name", "database_name", "schema_name", "table_name",
        "asset_type", "external_id", "qualified_name",
    )]).where(*conditions)):
        # Recheck exact namespace in Python for databases with case-insensitive collations.
        if (a["source_key"], a["catalog_name"], a["database_name"]) == (
            config.sourceKey, config.catalog, config.database
        ) and a["asset_type"] == "table" and a["external_id"] and a["schema_name"].isascii() and a["table_name"].isascii():
            assets[f"{a['schema_name']}.{a['table_name']}".upper()].append(a)
    return assets


def _resolve(assets, bindings, key, name):
    records = assets.get(name, ())
    explicit = bindings.get((key, name))
    if len(records) > 1:
        return None, "AMBIGUOUS_ASSET"
    if not records or (explicit is not None and explicit != records[0]["asset_id"]):
        return None, "ASSET_UNAVAILABLE"
    return records[0], None


def _paired_snapshot_id(config, sql_batch):
    # Identity of the existing Toolkit adapter v2 export. It also prevents
    # an arbitrary DAP import ID or a task topology from supplying attribution.
    collector, adapter = lineage.PAIRED_TOOLKIT_COLLECTOR
    external = "lakehouse-toolkit:" + adapter + ":" + digest({
        "adapterVersion": adapter, "batchId": sql_batch,
        "environment": config.environment, "sourceProfile": config.sqlProfile,
    })
    source_key = digest(dict(type="lakehouse-toolkit", name=config.sqlProfile, namespace=config.environment, instance=""))
    return "metadata-" + digest(dict(source=source_key, importId=external))[:56]


def _table_node(environment, table):
    encoded = ":".join(quote(part, safe="-._~") for part in (environment, table))
    readable = "table:" + encoded
    if len(readable) <= 256:
        return readable
    return "table:sha256:" + digest([lineage.PAIRED_TOOLKIT_COLLECTOR[1], "table", environment, table])


def _programs(config, batches):
    by_snapshot = {_paired_snapshot_id(config, sql_batch): sql_batch for sql_batch in batches}
    programs = defaultdict(list)
    task = lineage_node.alias("reference_program")
    keys = list(by_snapshot)
    for start in range(0, len(keys), 8):
        part = keys[start:start + 8]
        for r in db.fetch_rows(
            select(
                lineage_edge.c.snapshot_id, lineage_edge.c.edge_id, lineage_edge.c.source_node_id,
                lineage_edge.c.target_node_id, task.c.node_id, task.c.node_name,
                publication_time(lineage_snapshot),
            )
            .select_from(lineage_edge.join(lineage_snapshot, lineage_edge.c.snapshot_id == lineage_snapshot.c.snapshot_id)
                         .join(task, (task.c.snapshot_id == lineage_edge.c.snapshot_id)
                               & (task.c.node_id == lineage_edge.c.source_record_id)))
            .where(
                lineage_edge.c.snapshot_id.in_(part),
                lineage_snapshot.c.generator_name == lineage.PAIRED_TOOLKIT_COLLECTOR[0],
                lineage_snapshot.c.generator_version == lineage.PAIRED_TOOLKIT_COLLECTOR[1],
                lineage_edge.c.kind_code == lineage.BUSINESS_FACT_KIND,
                lineage_edge.c.evidence_type == lineage.BUSINESS_PROGRAM_EVIDENCE,
                task.c.kind_code == "task",
            )
            .order_by(lineage_edge.c.edge_id)
        ):
            observed_at = r["generated_at"]
            if isinstance(observed_at, str):
                observed_at = datetime.fromisoformat(observed_at)
            if observed_at.tzinfo is None:
                observed_at = observed_at.replace(tzinfo=timezone.utc)
            key = (by_snapshot[r["snapshot_id"]], instant(observed_at.isoformat()),
                   r["source_node_id"], r["target_node_id"])
            programs[key].append(dict(
                factId=r["edge_id"], programId=r["node_id"], programName=r["node_name"],
            ))
    return programs


def discover(scope_key, config, *, now=None):
    now = now or datetime.now(timezone.utc)
    rows, bindings, latest_error, connected = _selected_rows(scope_key, config)
    possible = [
        (r, pub, conflict, json.loads(r["evidence_json"]))
        for r, pub, conflict in rows
        if r["category"] == r["final_status"] == "SUPPRESSED"
        and r["raw_status"] == "SQL_ONLY" and pub["classifier_version"] == CLASSIFIER
        and _scoped_name(config, r["source_table"])
    ]
    if not possible:
        return {}, latest_error, connected

    assets = _physical_assets(config)
    programs = _programs(config, {pub["sql_snapshot"]["batch_id"] for _, pub, _, _ in possible})
    candidates = defaultdict(list)
    for r, pub, conflict, counts in possible:
        if counts["suppression_reason"] != "NO_INTERNAL_PROGRAM":
            continue
        source, target_name = r["source_table"], r["target_table"]
        key = r["batch_key"]
        src, src_issue = _resolve(assets, bindings, key, source)
        dst, dst_issue = _resolve(assets, bindings, key, target_name)
        sql, schedule = pub["sql_snapshot"], pub["schedule_snapshot"]
        snapshot_id = _paired_snapshot_id(config, sql["batch_id"])
        matches = programs[(
            sql["batch_id"], instant(sql["observed_at"]),
            _table_node(config.environment, source), _table_node(config.environment, target_name),
        )]
        if not (len(matches) == len({m["programId"] for m in matches}) ==
                counts["sql_program_count"] == counts["sql_fact_count"] > 0):
            matches = []
        fresh = all(
            timedelta(0) <= now - datetime.fromisoformat(item["observed_at"]) <= timedelta(hours=config.maxAgeHours)
            for item in (sql, schedule)
        )
        state = (
            "CONFLICT" if conflict else
            src_issue or dst_issue or
            ("UNAVAILABLE" if latest_error else "EXPIRED" if not fresh else "UNPAIRED" if not matches else "READY")
        )
        candidates[source].append(dict(
            batchKey=key, publicationId=pub["publication_id"], publicationHash=pub["content_hash"],
            rowsSha256=pub["rows_sha256"], relationId=r["relation_id"],
            sourceAssetId=src["asset_id"] if src else None, targetAssetId=dst["asset_id"] if dst else None,
            sourcePhysicalHash=digest(_physical_identity(src)) if src else None,
            targetPhysicalHash=digest(_physical_identity(dst)) if dst else None,
            targetTable=target_name, coverage=pub["coverage"], sql=sql, schedule=schedule,
            classifier=pub["classifier_version"], rawStatus=r["raw_status"], finalStatus=r["final_status"],
            reason=counts["suppression_reason"], sqlProgramCount=counts["sql_program_count"],
            sqlFactCount=counts["sql_fact_count"], state=state,
            snapshotId=snapshot_id if matches else None, programs=matches,
        ))
    for evidence in candidates.values():
        evidence.sort(key=lambda e: (e["targetTable"], e["batchKey"], e["relationId"]))
    return candidates, latest_error, connected


def evidence_revision(relations):
    """Equal observations with equal facts remain equal across export replays."""
    return digest([
        [r["relationId"], r["sql"]["batch_id"], r["schedule"]["batch_id"],
         instant(r["sql"]["observed_at"]), instant(r["schedule"]["observed_at"]),
         r["sourcePhysicalHash"], r["targetPhysicalHash"], r["snapshotId"],
         [p["factId"] for p in r["programs"]]]
        for r in relations if r["state"] == "READY"
    ])
