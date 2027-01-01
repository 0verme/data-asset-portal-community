"""Observe complete Core reads through the candidate HTTP endpoints."""

from datetime import timedelta
import unittest
from unittest.mock import patch

from backend.app.db.service import CoreAccess
from backend.app.db.tables import asset_table
from backend.tests import test_reference_candidates as ref


class CandidateReadTests(unittest.TestCase):
    def setUp(self):
        self.case = ref.ReferenceCandidatesTests()
        self.addCleanup(self.case.doCleanups)
        self.case.setUp()
        self.case.setup_scope()

    def _read(self, path):
        calls = []
        fetch, stream = CoreAccess.fetch_rows, CoreAccess.iter_row_batches

        def measure(access, statement):
            rows = fetch(access, statement)
            calls.append(len(rows))
            return rows

        def measure_stream(access, statement, batch_size):
            calls.append(0)
            iterator = stream(access, statement, batch_size)
            try:
                for rows in iterator:
                    calls[-1] += len(rows)
                    yield rows
            finally:
                iterator.close()

        with (
            patch.object(CoreAccess, "fetch_rows", measure),
            patch.object(CoreAccess, "iter_row_batches", measure_stream),
        ):
            result = self.case.request("GET", ref.API + path, 200)["data"]
        self.assertTrue(calls)
        self.assertLessEqual(len(calls), 8)
        self.assertLessEqual(sum(calls), 14, (path, calls))
        return result, (len(calls), sum(calls))

    def test_pages_do_not_expand_with_other_sources_or_unpaired_relations(self):
        # All targets exist, but only X and Y have matching programs. They
        # are outside the displayed interval and both must affect confirmation.
        case = self.case
        CoreAccess(profile_getter=lambda: case.profile, error_factory=RuntimeError).insert_rows(
            asset_table,
            [
                dict(asset_id=100000 + i, source_key=case.source_key, schema_name="demo",
                     database_name="fixture_db", asset_type="table", table_name=f"t{i:03}",
                     qualified_name=f"demo.t{i:03}", external_id=f"fixture-{i}")
                for i in range(180)
            ],
        )
        costs = []
        for offset, width in enumerate((8, 180)):
            pairs = (
                [(ref.SOURCE, t) for t in ref.TARGETS]
                + [(ref.SOURCE, f"DEMO.T{i:03}") for i in range(width)]
                + [(f"DEMO.S{i:03}", "DEMO.X") for i in range(width)]
            )
            case.publish(ref.comparison(
                f"sources-{width}", pairs=pairs, schedule_batch=f"schedule-{width}",
                schedule_at=ref.NOW + timedelta(seconds=offset),
            ))
            first, page_cost = self._read("?size=3")
            self.assertEqual(width + 1, first["total"])
            self.assertEqual(3, len(first["items"]))
            selected = first["items"][0]
            self.assertEqual(ref.SOURCE, selected["sourceTable"])
            self.assertTrue(selected["canConfirm"])
            key = selected["key"]
            detail, detail_cost = self._read(f"/{key}?size=1")
            self.assertEqual(width + 2, detail["relationCount"])
            self.assertEqual(["UNPAIRED"], [e["state"] for e in detail["evidence"]])
            outside, over_cost = self._read(f"/{key}?page=500&size=1")
            self.assertEqual([], outside["evidence"])
            self.assertEqual(selected["evidenceRevision"], outside["evidenceRevision"])
            self.assertEqual(selected["evidenceRevision"], detail["evidenceRevision"])
            self.assertTrue(outside["canConfirm"])
            empty, empty_cost = self._read("?page=500&size=3")
            self.assertEqual((width + 1, []), (empty["total"], empty["items"]))
            costs.append((page_cost, detail_cost, over_cost, empty_cost))

        self.assertEqual(costs[0], costs[1])
        case.decide(detail, "all-ready")
        self.assertEqual(2, len(case.fixture.rows(ref.evidence)))
        ref.ingest_physical(case.profile, "y", external_id="second-physical-y")
        changed, _ = self._read(f"/{key}?size=1")
        self.assertEqual("NEEDS_REVIEW", changed["reviewState"])
        self.assertNotEqual(detail["evidenceRevision"], changed["evidenceRevision"])
        case.decide({**detail, "version": 1}, "stale", status=409)

    def test_locale_cannot_hide_an_ambiguous_physical_name(self):
        from backend.app.db import sqlite_adapter

        case = self.case
        ref.ingest_physical(case.profile, "input")
        ref.ingest_physical(case.profile, "index")
        payload = ref.lineage_payload()
        payload["snapshot"]["externalSnapshotId"] = "lakehouse-toolkit:dap-lineage-adapter-v2:" + ref.digest({
            "adapterVersion": "dap-lineage-adapter-v2", "batchId": "locale",
            "environment": "DEMO", "sourceProfile": "fixture",
        })
        for old, new in (("A", "INPUT"), ("X", "INDEX")):
            before, after = "table:DEMO:DEMO." + old, "table:DEMO:DEMO." + new
            for node in payload["nodes"]:
                if node["externalId"] == before:
                    node.update(externalId=after, name=new, qualifiedName="DEMO." + new)
            for edge in payload["edges"]:
                for field in ("sourceId", "targetId"):
                    if edge[field] == before:
                        edge[field] = after
        ref.MetadataIngestionService().ingest_lineage(ref.LineageMetadataIngestionRequest.model_validate(payload))
        case.publish(ref.comparison(sql_batch="locale", pairs=[("DEMO.INPUT", "DEMO.INDEX")]))
        original = case.candidate("DEMO.INPUT")
        self.assertTrue(original["canConfirm"])
        register = sqlite_adapter.register_catalog_functions

        def localized(connection):
            register(connection)
            # Simulate a database where ASCII i would map to U+0130.
            connection.create_function("upper", 1, lambda s: s.replace("i", "İ").upper() if s else s)

        with patch.object(sqlite_adapter, "register_catalog_functions", localized):
            self.assertEqual(original, case.candidate("DEMO.INPUT"))
            for name in ("INDEX", "INPUT"):
                ref.ingest_physical(case.profile, name, external_id="second-" + name)
                listing = case.request("GET", ref.API, 200)["data"]
                self.assertFalse(listing["items"][0]["canConfirm"])
                item = case.candidate("DEMO.INPUT")
                self.assertEqual("AMBIGUOUS_ASSET", item["evidence"][0]["state"])
                case.decide(original, "ambiguous", status=409)
        self.assertFalse(case.fixture.rows(ref.decision))

    def test_full_absence_conflicts_with_each_equivalent_export_and_targeted_empty_supersedes(self):
        case = self.case
        case.publish(ref.comparison("one"))
        first = case.candidate()
        case.decide(first, "save-original")
        case.publish(ref.comparison("same", generated=ref.NOW + timedelta(seconds=1)))
        replay = case.candidate()
        self.assertEqual(first["evidenceRevision"], replay["evidenceRevision"])
        self.assertEqual(2, replay["relationCount"])
        # Same observation clocks. The third FULL omits X and agrees about Y.
        case.publish(ref.comparison("without-x", pairs=[(ref.SOURCE, "DEMO.Y")]))
        current = case.candidate()
        self.assertEqual("NEEDS_REVIEW", current["reviewState"])
        self.assertEqual(
            [("DEMO.X", "CONFLICT"), ("DEMO.X", "CONFLICT"), ("DEMO.Y", "READY")],
            [(e["targetTable"], e["state"]) for e in current["evidence"]],
        )
        case.publish(ref.comparison(
            "remove-x", at=ref.NOW + timedelta(seconds=1), targets=["DEMO.X"], pairs=[],
        ))
        last = case.candidate()
        self.assertEqual(["DEMO.Y"], [e["targetTable"] for e in last["evidence"]])
        self.assertEqual(current["evidenceRevision"], last["evidenceRevision"])
        case.publish(ref.comparison("clear", at=ref.NOW + timedelta(seconds=2), pairs=[]))
        empty = case.candidate()
        self.assertEqual((first["key"], 0, None), (empty["key"], empty["relationCount"], empty["sourceAssetId"]))
        self.assertFalse(empty["canConfirm"])
        case.decide(empty, "revoke-original", action="revoke")
        self.assertEqual("REVOKED", case.candidate()["reviewState"])

    def test_same_clock_and_same_programs_do_not_hide_a_binding_conflict(self):
        case = self.case
        case.publish(ref.comparison("unbound"))
        changed = ref.comparison("different-binding")
        changed["catalog_bindings"] = {"DEMO.X": case.x}
        case.publish(changed)
        detail = case.candidate()
        self.assertEqual(["CONFLICT", "CONFLICT", "READY"], [e["state"] for e in detail["evidence"]])
        self.assertTrue(all(len(e["programs"]) == 1 for e in detail["evidence"]))
        self.assertEqual(case.source, detail["sourceAssetId"])

    def test_admission_versions_the_locked_row_even_after_the_first_configuration(self):
        from sqlalchemy.dialects import postgresql

        from backend.app.services import reference_candidate_index as index

        statements = []
        fetch, execute = CoreAccess.fetch_rows, CoreAccess.execute

        def capture(access, statement):
            if access is index.db and index.scope in statement.get_final_froms():
                if "FOR UPDATE" in str(statement.compile(dialect=postgresql.dialect())):
                    statements.append("lock")
            return fetch(access, statement)

        def mutate(access, statement):
            if access is index.db and statement.is_update and statement.table is index.scope:
                statements.append("version")
            return execute(access, statement)

        with patch.object(CoreAccess, "fetch_rows", capture), patch.object(CoreAccess, "execute", mutate):
            self.case.publish(ref.comparison())
        # A waiter in REPEATABLE READ must see a serialization failure if the
        # winning publication removed a previously confirmable source.
        self.assertEqual(["lock", "version"], statements)

    def test_replay_after_a_unique_race_still_admits_the_winning_package(self):
        from backend.app.services import reconciliation, reference_candidate_index as index

        case = self.case
        publication = ref.comparison()
        # The winning transaction first saw the empty slot. The losing
        # publisher found the scope but did not see the other batch yet.
        with patch.object(reconciliation, "read_scope", return_value=(None, None)):
            case.publish(publication)
        self.assertFalse(case.fixture.rows(index.release))
        replay = reconciliation._replay
        first = True

        def competing(*args):
            nonlocal first
            if first:
                first = False
                return None
            return replay(*args)

        with patch.object(reconciliation, "_replay", competing):
            self.assertEqual("already_applied", case.publish(publication)["status"])
        self.assertEqual(1, len(case.fixture.rows(index.release)))
        self.assertTrue(case.candidate()["canConfirm"])

    def test_recovery_after_a_legacy_publish_and_failed_directory_transaction(self):
        from backend.app.services import reference_candidate_index as index

        case = self.case
        release = ref.comparison()
        # Simulate an older writer while the additive schema is retained.
        with patch.object(index, "_prepare", return_value=None):
            case.publish(release)
        case.request("GET", ref.API, 503)
        with patch.object(index, "_sources", side_effect=RuntimeError("stop after admission")):
            with self.assertRaisesRegex(RuntimeError, "stop after admission"):
                index.prepare_directory(case.profile)
        case.request("GET", ref.API, 503)
        self.assertEqual([], case.fixture.rows(index.directory))
        index.prepare_directory(case.profile)
        previous = case.candidate()
        self.assertTrue(previous["canConfirm"])
        before = [case.fixture.rows(t) for t in (index.directory, index.source, index.pair)]
        original = index.db.insert_rows

        def interrupt(table, rows):
            original(table, rows)
            if table is index.pair:
                raise RuntimeError("stop after writing pairs")

        with patch.object(index.db, "insert_rows", side_effect=interrupt):
            with self.assertRaisesRegex(RuntimeError, "stop after writing pairs"):
                case.publish(ref.comparison("later", generated=ref.NOW + timedelta(seconds=1)))
        self.assertEqual(before, [case.fixture.rows(t) for t in (index.directory, index.source, index.pair)])
        self.assertEqual(previous, case.candidate())
        index.prepare_directory(case.profile)
        case.publish(release)
        self.assertEqual(previous, case.candidate())

    def test_confirmation_keeps_one_snapshot_and_retries_only_an_explicit_serialization_abort(self):
        from backend.app.db import facade
        from backend.app.services import reference_candidates as service

        case = self.case
        case.publish(ref.comparison())
        candidate = case.candidate()
        original = service.read_scope
        begin = facade._begin_repeatable_write

        def abort(state):
            error = service.CandidateUnavailable("try again")
            error.__cause__ = OSError()
            error.__cause__.sqlstate = state
            return error

        with patch.object(service, "read_scope", side_effect=abort("08006")) as read:
            case.decide(candidate, "connection-loss", status=503)
        self.assertEqual(1, read.call_count)
        self.assertEqual([], case.fixture.rows(ref.decision))

        attempts = []

        def scope(**options):
            value = original(**options)
            attempts.append(value[0])
            if len(attempts) == 1:
                raise abort("40001")
            return value

        with (
            patch.object(service, "read_scope", scope),
            patch.object(facade, "_begin_repeatable_write", wraps=begin) as start,
        ):
            result = case.decide(candidate, "review")
        self.assertEqual(2, start.call_count)
        self.assertEqual(2, len(attempts))
        self.assertEqual(result, case.decide(candidate, "review"))
        self.assertEqual(1, len(case.fixture.rows(ref.decision)))
        self.assertEqual(2, len(case.fixture.rows(ref.evidence)))
