"""Fixed identity DDL shared by opt-in registration and pre-restore checks."""

from ..security.machine_policy import MachineError

# SQL identifiers come exclusively from this closed registry.
_TABLES = {
    "report": ("p_report_asset", "report_pk", "report_code"),
    "api": ("p_api_asset", "api_pk", "api_code"),
    "root": ("p_root_item", "root_id", "root_abbr"),
    "code_table": ("p_manual_code_table", "table_id", "table_code"),
    "system": ("p_system", "system_id", "system_code"),
}


def objects(kind):
    table, pk, code = _TABLES[kind]
    ledger = f"p_machine_{kind}_id"
    generation = "(SELECT generation FROM p_machine_metric_generation)"
    retire = f"""
        SELECT dap_retire_metric({generation}, entity_id) FROM {ledger} WHERE source_pk = OLD.{pk};
        UPDATE {ledger} SET source_pk = NULL WHERE source_pk = OLD.{pk};"""
    create = f"""
        SELECT dap_check_metric_generation({generation});
        INSERT INTO {ledger} VALUES (dap_new_metric_id(), NEW.{pk});"""
    # Manual headers use physical DELETE and have no soft-delete flag.
    hard_only = kind == "code_table"
    active = "" if hard_only else "WHEN NEW.is_deleted = 'N' "
    soft_delete_triggers = () if hard_only else (
        f"""CREATE TRIGGER machine_{kind}_retire BEFORE UPDATE OF is_deleted ON {table}
        WHEN OLD.is_deleted = 'N' AND NEW.is_deleted <> 'N' BEGIN {retire} END""",
        f"""CREATE TRIGGER machine_{kind}_restore AFTER UPDATE OF is_deleted ON {table}
        WHEN OLD.is_deleted <> 'N' AND NEW.is_deleted = 'N' BEGIN {create} END""",
    )
    statements = (
        f"CREATE TABLE {ledger} (entity_id TEXT PRIMARY KEY NOT NULL, source_pk INTEGER UNIQUE)",
        f"""CREATE TRIGGER machine_{kind}_insert BEFORE INSERT ON {table} BEGIN
        SELECT RAISE(ABORT, 'identity replacement prohibited') WHERE EXISTS (
          SELECT 1 FROM {table} WHERE {pk} = NEW.{pk} OR {code} = NEW.{code});
        END""",
        f"""CREATE TRIGGER machine_{kind}_created AFTER INSERT ON {table}
        {active}BEGIN {create} END""",
        f"""CREATE TRIGGER machine_{kind}_update BEFORE UPDATE ON {table} BEGIN
        SELECT RAISE(ABORT, 'identity reassignment prohibited')
          WHERE NEW.{pk} <> OLD.{pk} OR EXISTS (
            SELECT 1 FROM {table} WHERE {code} = NEW.{code} AND {pk} <> OLD.{pk});
        END""",
        *soft_delete_triggers,
        f"""CREATE TRIGGER machine_{kind}_remove BEFORE DELETE ON {table} BEGIN {retire} END""",
    )
    return {sql.split()[2]: sql for sql in statements}


def business_history(source, target):
    """Reject partial or mismatched installations before touching the live database."""
    for kind in _TABLES:
        expected = objects(kind)
        query = "SELECT name, sql FROM sqlite_master WHERE name IN (%s)" % ",".join("?" for _ in expected)
        previous, current = (dict(db.execute(query, tuple(expected))) for db in (source, target))
        if not previous and not current:
            continue
        if previous != expected or current != expected:
            raise MachineError()
        yield f"SELECT entity_id, source_pk FROM p_machine_{kind}_id ORDER BY entity_id"
