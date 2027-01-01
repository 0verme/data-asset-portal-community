"""Resolve the static part of the pilot once per published revision."""

from collections import defaultdict
import json
from urllib.parse import quote

from sqlalchemy import select

from ..application.errors import ApplicationError
from ..contracts import metadata_ingestion as lineage
from ..contracts.reconciliation import digest, instant
from ..contracts.reference_candidates import PilotScope
from ..db.facade import database_transaction
from ..db.reconciliation_v1 import batch, row, target
from ..db.reference_candidates import binding, decision, release, scope
from ..db.reference_directory import FORMAT, SLOT, current, directory, inventory, pair, source
from ..db.service import CoreAccess

CLASSIFIER = "reconciliation-suppression-v2"


class CandidateUnavailable(ApplicationError):
    code = "REFERENCE_CANDIDATES_UNAVAILABLE"
    status_code = 503


db = CoreAccess(profile_getter=lambda: None, error_factory=CandidateUnavailable)


def read_scope(*, lock=False, access=db):
    if lock:
        # Serialize scoped admission with review. An UPDATE also takes the
        # SQLite writer lock before dependent reads in the same transaction.
        access.execute(scope.update().where(scope.c.slot == SLOT).values(config_json=scope.c.config_json))
    query = select(scope).where(scope.c.slot == SLOT)
    # On READ COMMITTED the empty-slot UPDATE can miss a just-committed
    # first configuration. Lock the actual row we use in that case too.
    records = access.fetch_rows(access.for_update(query) if lock else query)
    if records:
        record = records[0]
        return record["scope_key"], PilotScope.model_validate_json(record["config_json"])
    return None, None


def admit(publication, batch_key, scope_key, config):
    """Maintain the same directory on first admission, replay and rollback recovery."""
    released = db.fetch_rows(select(release.c.scope_key).where(release.c.batch_key == batch_key))
    if not released:
        db.execute(release.insert().values(batch_key=batch_key, scope_key=scope_key))
        _write(db, binding, [
            dict(batch_key=batch_key, table_key=name, asset_id=asset_id)
            for name, asset_id in publication.catalog_bindings.items()
        ])
    elif released[0]["scope_key"] != scope_key:
        raise CandidateUnavailable("对账包的试点作用域已变化")
    _prepare(db, scope_key, config)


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


def _selected_rows(access, scope_key, config):
    """Resolve the two observation clocks during admission, never on a page read."""
    records = access.fetch_rows(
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
    fulls = _frontier(active, (k for k in active if releases[k]["coverage"] == "FULL"))
    full_keys = [key for group in fulls.values() for key in group]
    coverages = defaultdict(list)
    for r in access.fetch_rows(
        select(target.c.batch_key, target.c.target_table).join(release, target.c.batch_key == release.c.batch_key)
        .where(release.c.scope_key == scope_key)
    ):
        key, name = r["batch_key"], r["target_table"]
        if key in active and _scoped_name(config, name):
            coverages[name].append(key)

    # Absent targets in FULL contribute an empty observation. Keep their
    # multiplicity without building a FULL x target matrix of empty groups.
    wanted = defaultdict(set)
    fronts = {}
    for name, listed in coverages.items():
        partial = [k for k in listed if releases[k]["coverage"] == "TARGETS"]
        frontier = _frontier(active, [*full_keys, *partial]) if partial else fulls
        present = [key for key in listed if active[key] in frontier]
        if present:
            total = sum(map(len, frontier.values())) if partial else len(full_keys)
            fronts[name] = (present, len(frontier) > 1, len(present) < total)
            for key in present:
                wanted[key].add(name)

    bindings = {}
    groups = defaultdict(list)
    keys = list(wanted)
    for start in range(0, len(keys), 100):
        part = keys[start:start + 100]
        bindings.update({
            (r["batch_key"], r["table_key"]): r["asset_id"]
            for r in access.fetch_rows(select(binding).where(binding.c.batch_key.in_(part)))
        })
        for r in access.fetch_rows(
            select(row).where(row.c.batch_key.in_(part)).order_by(row.c.relation_id)
        ):
            if r["target_table"] in wanted[r["batch_key"]]:
                groups[r["batch_key"], r["target_table"]].append(r)

    def signature(key, name):
        # Include non-candidates and both bindings even for a single visible pair.
        return digest([
            [r["relation_id"], r["category"], r["raw_status"], r["final_status"],
             json.loads(r["evidence_json"]), bindings.get((key, r["source_table"])), bindings.get((key, name))]
            for r in groups.get((key, name), ())
        ])

    selected = []
    for name, (keys, crossed, absent) in fronts.items():
        if not any((key, name) in groups for key in keys):
            continue
        conflict = crossed or absent or (len(keys) > 1 and len({signature(k, name) for k in keys}) > 1)
        if not conflict:
            keys = [min(keys, key=lambda k: (releases[k]["generated_at"], k))]
        for key in keys:
            selected.extend((r, releases[key], conflict) for r in groups.get((key, name), ()))
    return selected, bindings, latest_error, len(records)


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


def _sources(access, key, config):
    rows, bindings, latest_error, count = _selected_rows(access, key, config)
    found = defaultdict(list)
    # A vanished source stays reachable for review and revocation. Decisions
    # cannot introduce an identity that is absent from this directory.
    for saved in access.fetch_rows(
        select(decision.c.source_table).where(decision.c.scope_key == key).distinct()
    ):
        found[saved["source_table"]] = []
    snapshots = {}
    for record, pub, conflict in rows:
        name = record["source_table"]
        if not (record["category"] == record["final_status"] == "SUPPRESSED"
                and record["raw_status"] == "SQL_ONLY" and pub["classifier_version"] == CLASSIFIER
                and _scoped_name(config, name)):
            continue
        counts = json.loads(record["evidence_json"])
        if counts["suppression_reason"] != "NO_INTERNAL_PROGRAM":
            continue
        batch_key, dest = record["batch_key"], record["target_table"]
        sql = pub["sql_snapshot"]
        if batch_key not in snapshots:
            snapshots[batch_key] = _paired_snapshot_id(config, sql["batch_id"])
        schema, table = dest.split(".")
        found[name].append(dict(
            scope_key=key, batch_key=batch_key, relation_id=record["relation_id"],
            target_schema=schema, target_name=table, has_conflict="Y" if conflict else "N",
            source_binding=bindings.get((batch_key, name)), target_binding=bindings.get((batch_key, dest)),
            snapshot_id=snapshots[batch_key], source_node_id=_table_node(config.environment, name),
            target_node_id=_table_node(config.environment, dest),
            sql_batch=sql["batch_id"], schedule_batch=pub["schedule_snapshot"]["batch_id"],
            sql_observed=instant(sql["observed_at"]), schedule_observed=instant(pub["schedule_snapshot"]["observed_at"]),
            program_count=counts["sql_program_count"], fact_count=counts["sql_fact_count"],
        ))
    return found, latest_error, count


def _write(access, table, items):
    for start in range(0, len(items), 500):
        access.insert_rows(table, items[start:start + 500])


def _rebuild(access, key, config, release_count):
    found, error, count = _sources(access, key, config)
    if count != release_count:
        raise CandidateUnavailable("试点发布记录不完整")
    for table in (pair, source, directory):
        access.execute(table.delete().where(table.c.scope_key == key))

    # Preserve Python ordering of punctuation as well as letters across
    # database collations. No offset scans or live evidence are stored.
    candidates = []
    pair_count = 0
    details = []
    for number, name in enumerate(sorted(found), start=1):
        identity = digest([key, name])
        relations = found[name]
        schema, table = name.split(".")
        candidates.append(dict(
            candidate_key=identity, scope_key=key, position_no=number,
            source_schema=schema, source_name=table,
            has_unbound="Y" if any(r["source_binding"] is None for r in relations) else "N",
            relation_count=len(relations),
        ))
        relations.sort(key=lambda r: (r["target_schema"] + "." + r["target_name"], r["batch_key"], r["relation_id"]))
        for position, record in enumerate(relations, start=1):
            details.append(dict(record, candidate_key=identity, position_no=position))
            pair_count += 1
            if len(details) == 500:
                access.insert_rows(pair, details)
                details = []
    _write(access, source, candidates)
    _write(access, pair, details)
    access.execute(directory.insert().values(
        scope_key=key, format_version=FORMAT, release_count=count,
        source_count=len(candidates), pair_count=pair_count,
        latest_error_json=json.dumps(error) if error is not None else None,
    ))


def current_directory():
    rows = db.fetch_rows(inventory().where(scope.c.slot == SLOT))
    if not rows:
        return None, None
    record = rows[0]
    if not current(record):
        raise CandidateUnavailable("试点候选需重新核验，请执行数据库升级")
    return record, PilotScope.model_validate_json(record["config_json"])


def _prepare(access, key, config, *, verify=False):
    record, = access.fetch_rows(inventory(verify=verify).where(scope.c.slot == SLOT))
    if record["scope_key"] != key:
        raise CandidateUnavailable("试点作用域已变化")
    if not current(record):
        _rebuild(access, key, config, record["admitted"])


def prepare_directory(profile):
    """Recover old releases on apply, including an already upgraded ledger."""
    access = CoreAccess(profile_getter=lambda: profile, error_factory=CandidateUnavailable)
    with database_transaction():
        key, config = read_scope(lock=True, access=access)
        if config is not None:
            _prepare(access, key, config, verify=True)
