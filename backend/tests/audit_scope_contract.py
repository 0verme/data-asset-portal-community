"""Personal and site-wide audit reads on the real pagination providers."""

from contextlib import contextmanager
from datetime import datetime
from unittest.mock import patch

from sqlalchemy import delete, select
from sqlalchemy.sql import visitors
from sqlalchemy.sql.selectable import Subquery

from backend.app.db.core import _compile_for_jdbc
from backend.app.db.facade import database_transaction
from backend.app.db.reference_candidates import decision, evidence
from backend.app.db.tables import operation_log
from backend.app.services import reference_candidates as review
from backend.app.services.operation_log_service import OperationLogNotFoundError, OperationLogService


class AuditScopeContract:
    @contextmanager
    def _audit_reads(self, core, sizes):
        results = []
        fetch = core.fetch_rows

        def observe(statement):
            rows = fetch(statement)
            results.append((statement, len(rows)))
            return rows

        self.executed_sql.clear()
        with patch.object(core, "fetch_rows", side_effect=observe):
            yield results
        self.assertEqual(sizes, [size for _, size in results])
        sql = [s for s, _, _ in self.executed_sql if s.lstrip().lower().startswith("select")]
        self.assertEqual(len(sizes), len(sql), sql)
        if self.provider == "sqlite":
            for statement, _ in results:
                jdbc, params, provider = _compile_for_jdbc(
                    "offline", statement, config={"type": "gaussdb", "schema": "dap"},
                )
                self.assertEqual("gaussdb", provider.name)
                self.assertIn("dap.p_", jdbc)
                self.assertNotIn(self.prefix, jdbc)
                self.assertEqual(jdbc.count("?"), len(params))

    def _assert_page_keys(self, query, columns):
        pages = {part.element for part in visitors.iterate(query)
                 if isinstance(part, Subquery) and part.element._limit_clause is not None}
        self.assertEqual(1, len(pages))
        page = pages.pop()
        self.assertEqual(columns, list(page.selected_columns.keys()))
        self.assertEqual(2, page._limit_clause.value)
        self.assertEqual(2, page._offset_clause.value)

    def _log_fixture(self):
        service = OperationLogService()
        owner = self.prefix + "user"
        self.addCleanup(service._db.execute, delete(operation_log).where(operation_log.c.module_name == self.prefix))
        return service, owner

    def _insert_logs(self, service, actors):
        with database_transaction():
            service._db.insert_rows(operation_log, [
                dict(user_id=actor, module_name=self.prefix, operation_type="update", result_status="success",
                     cost_time_ms=1, request_params="x" * 1024, created_at=datetime(2026, 1, 2, 3, 4, 5))
                for actor in actors
            ])

    def test_audit_scope_log_keys_and_exact_empty_pages(self):
        service, owner = self._log_fixture()
        for total in (5, 85):
            self._insert_logs(service, [owner] * (5 if total == 5 else 80))
            with self._audit_reads(service._db, [1, 2]) as reads:
                result = service.get_logs(dict(module=self.prefix, page=2, pageSize=2), scoped_user_id=owner)
            self.assertEqual(total, result["total"])
            self.assertEqual(["x" * 1024] * 2, [row["requestParams"] for row in result["items"]])
            self._assert_page_keys(reads[-1][0], ["id"])
            for page in (total + 1, 2**65):
                with self._audit_reads(service._db, [1]):
                    empty = service.get_logs(dict(module=self.prefix, page=page, pageSize=2))
                self.assertEqual(dict(total=total, items=[]), empty)
        with self._audit_reads(service._db, [1]):
            self.assertEqual(dict(total=0, items=[]), service.get_logs(scoped_user_id=owner + "-absent"))

    def test_audit_scope_log_actor_detail_and_ties(self):
        service, owner = self._log_fixture()
        actors = [owner, owner.upper(), owner + " ", owner, self.prefix + "usér", self.prefix + "ｕser", owner]
        self._insert_logs(service, actors)
        ids = service._db.fetch_rows(
            select(operation_log.c.id, operation_log.c.user_id)
            .where(operation_log.c.module_name == self.prefix).order_by(operation_log.c.id.desc())
        )
        self.assertEqual(len(actors), len(ids))
        for actor in (owner, None):
            visible = [r["id"] for r in ids if actor is None or r["user_id"] == actor]
            for page in range(1, 6):
                result = service.get_logs(dict(module=self.prefix, page=page, pageSize=2), scoped_user_id=actor)
                self.assertEqual(len(visible), result["total"])
                self.assertEqual(visible[2 * page - 2:2 * page], [r["id"] for r in result["items"]])
            for row in ids:
                key = "０" + str(row["id"])
                if row["id"] in visible:
                    self.assertEqual(row["id"], service.get_log_detail(key, scoped_user_id=actor)["id"])
                else:
                    with self.assertRaises(OperationLogNotFoundError):
                        service.get_log_detail(key, scoped_user_id=actor)
        for key in (2**31, 2**53 + 1, 2**63 - 1, 2**63, "²", "9" * 4600):
            with self.assertRaises(OperationLogNotFoundError):
                service.get_log_detail(key, scoped_user_id=owner)

        if self.provider == "sqlite":  # Private fixture. Never advance shared sequences.
            ids = (0, 2**53, 2**53 + 1, 2**63 - 1)
            service._db.insert_rows(operation_log, [
                dict(id=value, user_id=owner, module_name=self.prefix, operation_type="update",
                     result_status="success", cost_time_ms=1) for value in ids
            ])
            for value in ids:
                with self._audit_reads(service._db, [1]):
                    self.assertEqual(value, service.get_log_detail(value, scoped_user_id=owner)["id"])
            with self.assertRaises(OperationLogNotFoundError):
                service.get_log_detail("²", scoped_user_id=owner)

    def _history_fixture(self):
        key, owner = self.prefix + "key", self.prefix + "user"
        # Isolate scope selection without replacing the shared pilot configuration.
        stub = patch.object(review, "read_scope", return_value=(self.prefix, None))
        stub.start()
        self.addCleanup(stub.stop)
        self.addCleanup(review.db.execute, delete(decision).where(decision.c.candidate_key == key))
        self.addCleanup(review.db.execute, delete(evidence).where(evidence.c.candidate_key == key))
        actors = [owner.upper(), owner, self.prefix + "usér", owner, owner + " ", owner,
                  self.prefix + "ｕser", owner, owner, owner, owner, owner]
        with database_transaction():
            review.db.insert_rows(decision, [
                dict(candidate_key=key, version=i, scope_key=self.prefix if i != 11 else self.prefix + "other",
                     source_table="INPUT", asset_id=1, classification="STATIC_REFERENCE" if i % 2 else None,
                     reason=str(i), evidence_revision="revision", evidence_version=i if i % 2 else i - 1,
                     actor_id=actor, decided_at="2026-01-02T03:04:05Z", request_key=str(i), request_hash="hash")
                for i, actor in enumerate(actors, 1)
            ])
            review.db.insert_rows(evidence, [
                dict(candidate_key=key, version=v, relation_id=str(i % 2), fact_id=str(i),
                     batch_key=self.prefix, snapshot_id=self.prefix, program_id=self.prefix,
                     target_table="B" if i < 4 else "A", target_asset_id=v,
                     source_physical_hash="source", target_physical_hash="target")
                for v in (1, 9) for i in range(7)
            ])
        return key, dict(user=owner, read_all=False)

    def test_audit_scope_history_version_page_and_total(self):
        key, own = self._history_fixture()
        for access, expected in ((own, [12, 10, 9, 8, 6, 4, 2]), (dict(own, read_all=True), [12, *range(10, 0, -1)])):
            with self._audit_reads(review.db, [2]) as reads:
                page = review.history(key, 2, 2, **access)
            self.assertEqual(expected[2:4], [r["version"] for r in page["items"]])
            self.assertEqual(len(expected), page["total"])
            self._assert_page_keys(reads[0][0], ["version", "total"])
            for name in ("request_hash", "request_key", "evidence_revision"):
                self.assertNotIn(name, reads[0][0].selected_columns.keys())
            self.assertEqual(dict(items=[], total=len(expected)), review.history(key, 99, 2, **access))
        for user in ("", None, self.prefix + "absent"):
            with self._audit_reads(review.db, [0]), self.assertRaises(review.CandidateMissing):
                review.history(key, 1, 2, user=user, read_all=False)

    def test_audit_scope_evidence_recheck_and_page(self):
        key, own = self._history_fixture()
        with self._audit_reads(review.db, [1, 1, 2]) as reads:
            result = review.historical_evidence(key, 10, 2, 2, **own)
        self._assert_page_keys(reads[-1][0], ["relation_id", "fact_id"])
        self.assertEqual(10, result["decision"]["version"])
        self.assertEqual(9, result["decision"]["evidenceVersion"])
        self.assertEqual(7, result["total"])
        self.assertEqual(["5", "0"], [r["factId"] for r in result["items"]])
        self.assertEqual([9, 9], [r["targetAssetId"] for r in result["items"]])
        with self._audit_reads(review.db, [1, 1]):
            empty = review.historical_evidence(key, 9, 5, 2, **own)
        self.assertEqual((7, []), (empty["total"], empty["items"]))
        for version in (2, 4, 6, 8, 12):
            with self._audit_reads(review.db, [1]), self.assertRaisesRegex(review.CandidateMissing, "治理证据不可用"):
                review.historical_evidence(key, version, 1, 2, **own)
        for version in (1, 3, 5, 7, 11, 2**31, 2**63 - 1, 2**63, 10**70):
            with self.assertRaisesRegex(review.CandidateMissing, "治理历史不可用"):
                review.historical_evidence(key, version, 1, 2, **own)
        with self.assertRaisesRegex(review.CandidateMissing, "治理证据不可用"):
            review.historical_evidence(key, 12, 1, 2, user=None, read_all=True)
        site = review.historical_evidence(key, 2, 2, 2, user=None, read_all=True)
        self.assertEqual([1, 1], [r["targetAssetId"] for r in site["items"]])
