"""Personal and site-wide audit reads on the real pagination providers."""

import os
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from datetime import datetime
from secrets import token_hex
from unittest.mock import patch

from fastapi.testclient import TestClient
from sqlalchemy import delete, select
from sqlalchemy.sql import visitors
from sqlalchemy.sql.elements import Case
from sqlalchemy.sql.selectable import Subquery

from backend.app.application import Identity, RequestContext, request_context_scope
from backend.app.authorization.core import AuthorizationService
from backend.app.authorization.persistence import seed_rbac_for_profile
from backend.app.authorization.repository import DatabaseAuthorizationRepository
from backend.app.contracts.reconciliation import digest
from backend.app.contracts.reference_candidates import CandidateAction
from backend.app.db.core import _compile_for_jdbc
from backend.app.db.facade import database_transaction
from backend.app.db.reference_candidates import decision, evidence
from backend.app.db.tables import admin_user, operation_log, root_change_log, root_item
from backend.app.fastapi.auth import (
    SESSION_COOKIE_NAME, SESSION_PAYLOAD_KEY, get_native_session_identity, get_session_codec,
)
from backend.app.fastapi_app import create_fastapi_app
from backend.app.services import reference_candidates as review
from backend.app.services.auth_service import AuthService, build_password_hash
from backend.app.services.operation_log_service import OperationLogNotFoundError, OperationLogService
from backend.app.services.root_service import RootService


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
        sql = [s for s, _, _ in self.executed_sql if s.lstrip().lower().startswith(("select", "with"))]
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
        limit = page._limit_clause
        if isinstance(limit, Case):
            self.assertEqual("sqlite", self.provider)
            self.assertEqual(0, limit.else_.value)
            self.assertEqual(1, len(limit.whens))
            limit = limit.whens[0][1]
        self.assertEqual(2, limit.value)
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
            with self._audit_reads(service._db, [2]) as reads:
                result = service.get_logs(dict(module=self.prefix, page=2, pageSize=2), scoped_user_id=owner)
            self.assertEqual(total, result["total"])
            self.assertEqual(["x" * 1024] * 2, [row["requestParams"] for row in result["items"]])
            self._assert_page_keys(reads[-1][0], ["id"])
            for page in (total + 1, 2**31 + 1, 2**62, 2**65):
                with self._audit_reads(service._db, [1]):
                    empty = service.get_logs(dict(module=self.prefix, page=page, pageSize=2))
                self.assertEqual(dict(total=total, items=[]), empty)
        with self._audit_reads(service._db, [1]):
            self.assertEqual(dict(total=0, items=[]), service.get_logs(scoped_user_id=owner + "-absent"))

    def test_audit_scope_summary_filters_and_exact_projection(self):
        service, owner = self._log_fixture()
        self._insert_logs(service, [owner, owner + "-other"] * 4)
        summary = {
            "id", "userName", "deptName", "moduleName", "operationType", "operationObject",
            "operationDesc", "resultStatus", "ipAddress", "costTimeMs", "createdAt",
        }
        filters = dict(module=self.prefix, keyword=self.prefix, page=2, pageSize=2,
                       startTime="2026-01-02T03:04:05", endTime="2026-01-02 03:04:05.000000")
        for actor, total in ((owner, 4), (None, 8)):
            kwargs = {"scoped_user_id": actor}
            full = service.get_logs(filters, **kwargs)
            with self._audit_reads(service._db, [2]) as reads:
                page = service.get_logs(dict(filters, summary=True), **kwargs)
            self.assertEqual(total, page["total"])
            self.assertEqual([{k: row[k] for k in summary} for row in full["items"]], page["items"])
            self.assertEqual(["x" * 1024] * 2, [row["requestParams"] for row in full["items"]])
            query = reads[0][0]
            self._assert_page_keys(query, ["id"])
            # Guard the database read itself, including subqueries. Dropping wide
            # values in the serializer alone would still pass the payload check.
            columns = {node.name for node in visitors.iterate(query)
                       if getattr(node, "table", None) is operation_log}
            self.assertTrue({"id", "created_at", "operation_desc"} <= columns)
            self.assertFalse(columns & {"request_params", "user_agent", "request_url", "remark", "error_message"})
            for override in (dict(startTime="2026-01-02 03:04:05.000001"),
                             dict(endTime="2026-01-02T03:04"), dict(result="failure")):
                with self._audit_reads(service._db, [1]):
                    result = service.get_logs(dict(filters, summary=True, **override), **kwargs)
                self.assertEqual(dict(total=0, items=[]), result)

    def test_audit_scope_log_insert_between_count_and_page_cannot_mix_versions(self):
        service, owner = self._log_fixture()
        self._insert_logs(service, [owner] * 4)
        filters = dict(keyword=self.prefix, page=2, pageSize=2)
        before = service.get_logs(filters, scoped_user_id=owner)
        sizes = []
        fetch = service._db.fetch_rows

        def append_after_read(statement):
            rows = fetch(statement)
            sizes.append(len(rows))
            if len(sizes) == 1:
                # Write on this transaction so even a repeatable read would
                # see the newer row if the page were fetched separately.
                service._db.execute(operation_log.insert().values(
                    user_id=owner, module_name=self.prefix, operation_type="update", result_status="success",
                    cost_time_ms=1, created_at=datetime(2026, 1, 2, 3, 4, 5),
                ))
            return rows

        with patch.object(service._db, "fetch_rows", side_effect=append_after_read):
            observed = service.get_logs(filters, scoped_user_id=owner)
        after = service.get_logs(filters, scoped_user_id=owner)
        self.assertEqual(4, before["total"])
        self.assertEqual(5, after["total"])
        self.assertNotEqual(before["items"], after["items"])
        self.assertEqual(before, observed)
        self.assertEqual([2], sizes)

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
            result = service.get_logs(dict(module=self.prefix, pageSize=20, summary=True), scoped_user_id=owner)
            self.assertTrue(set(ids) <= {row["id"] for row in result["items"]})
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
            self._assert_page_keys(reads[0][0], ["version"])
            for name in ("request_hash", "request_key", "evidence_revision"):
                self.assertNotIn(name, reads[0][0].selected_columns.keys())
            self.assertEqual(dict(items=[], total=len(expected)), review.history(key, 99, 2, **access))
        for user in ("", None, self.prefix + "absent"):
            with self._audit_reads(review.db, [1]), self.assertRaises(review.CandidateMissing):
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

    def test_legacy_decision_replay_requires_full_session_key(self):
        key, _ = self._history_fixture()
        owner = "à" * 33
        previous = owner + "\u0300" * 33
        stored = previous[:64]
        token = self.prefix + "retry"
        body = CandidateAction(action="revoke", expectedVersion=1, reason="2")
        receipt = decision.update().where(decision.c.candidate_key == key, decision.c.version == 2)
        # A permissive MySQL writer could store only the first 64 characters
        # while deriving the idempotency key from the full session spelling.
        review.db.execute(receipt.values(
            actor_id=stored, request_key=digest([previous, token]), request_hash=digest(body.model_dump()),
        ))

        def session(old):
            return request_context_scope(RequestContext(
                identity=Identity("admin", owner), previous_session_user=old,
            ))

        with patch.object(review, "read_scope", return_value=(self.prefix, object())):
            with session(previous):
                with self._audit_reads(review.db, [1]):
                    replay = review.change(key, body, token)
                self.assertEqual((2, stored), (replay["version"], replay["actor"]))
                with self.assertRaisesRegex(review.CandidateConflict, "其他内容"):
                    review.change(key, body.model_copy(update={"reason": "changed"}), token)
                with self.assertRaises(review.CandidateMissing):
                    review.history(key, 1, 10, user=owner, read_all=False)
            for old in (None, stored, previous + "\u0300"):
                with session(old), self.assertRaisesRegex(review.CandidateConflict, "版本已变"):
                    review.change(key, body, token)
            review.db.execute(receipt.values(actor_id=stored.upper()))
            with session(previous), self.assertRaisesRegex(review.CandidateConflict, "版本已变"):
                review.change(key, body, token)

    def test_audit_scope_session_uses_registered_name_for_writes_and_reads(self):
        service, owner = self._log_fixture()
        alias = owner.lower() if self.provider == "mysql" else owner
        if self.provider == "sqlite":
            seed_rbac_for_profile(self.profile)
        abbr = self.prefix.lower().replace("_", "") + "word"
        pk = service._db.next_pk(admin_user, admin_user.c.id)
        password = token_hex(16)
        service._db.execute(admin_user.insert().values(
            id=pk, username=owner, display_name="Example", password_hash=build_password_hash(password),
            role="maintainer", status="ACTIVE",
        ))
        self.addCleanup(service._db.execute, delete(admin_user).where(admin_user.c.id == pk, admin_user.c.username == owner))
        self.addCleanup(service._db.execute, delete(root_item).where(root_item.c.root_abbr == abbr))
        self.addCleanup(service._db.execute, delete(root_change_log).where(root_change_log.c.root_abbr == abbr))
        self.addCleanup(service._db.execute, delete(operation_log).where(operation_log.c.user_id.in_((owner, alias))))
        repository = DatabaseAuthorizationRepository()
        with patch.dict(os.environ, dict(APP_ENV="development", APP_SECRET_KEY=token_hex(32))), TestClient(
            create_fastapi_app(
                identity_resolver=get_native_session_identity, auth_service_instance=AuthService(),
                authorization_service_instance=AuthorizationService(repository),
                operation_log_service_instance=service, root_service_instance=RootService(),
            )
        ) as client:
            login = client.post("/api/auth/login", json={"username": alias, "password": password})
            self.assertEqual(200, login.status_code)
            signed = get_session_codec().decode(client.cookies.get(SESSION_COOKIE_NAME))
            with self.subTest("login"):
                self.assertEqual(owner, login.json()["data"]["user"])
                self.assertEqual(owner, signed[SESSION_PAYLOAD_KEY]["user"])
            with self.subTest("personal login audit"):
                result = client.get("/api/operation-logs").json()
                self.assertEqual(1, result["total"])
                self.assertEqual(owner, result["items"][0]["userId"])
            # A verified cookie issued before the normalization change.
            signed[SESSION_PAYLOAD_KEY]["user"] = alias
            client.cookies.clear()
            client.cookies.set(SESSION_COOKIE_NAME, get_session_codec().encode(signed))
            with patch.object(repository, "get_subject", wraps=repository.get_subject) as subjects, patch(
                "backend.app.services.root_service.operation_log_service", service,
            ):
                created = client.post("/api/roots", json=dict(abbr=abbr, cn="测试", cat="业务"))
                self.assertEqual(201, created.status_code, created.text)
                self.assertEqual(1, subjects.call_count)
            item = service._db.fetch_rows(select(root_item.c.created_by).where(root_item.c.root_abbr == abbr))
            self.assertEqual([{"created_by": owner}], item)
            result = client.get("/api/operation-logs").json()
            self.assertEqual(2, result["total"])
            for row in result["items"]:
                detail = client.get("/api/operation-logs/" + str(row["id"]))
                self.assertEqual(owner, detail.json()["data"]["userId"])

            self.assertEqual(200, client.post("/api/auth/logout").status_code)
            self.assertEqual(3, service.get_logs(scoped_user_id=owner)["total"])
            client.cookies.clear()
            client.cookies.set(SESSION_COOKIE_NAME, get_session_codec().encode(signed))
            service._db.execute(admin_user.update().where(admin_user.c.id == pk).values(status="DISABLED"))
            self.assertEqual(401, client.get("/api/operation-logs").status_code)
            self.assertEqual(401, client.post("/api/roots", json={}).status_code)
            with patch.object(repository, "get_subject", side_effect=RuntimeError("unavailable")):
                logout = client.post("/api/auth/logout")
            self.assertEqual(200, logout.status_code)
            self.assertIn("max-age=0", logout.headers["set-cookie"].lower())

    def test_audit_scope_empty_history_is_one_snapshot(self):
        key, own = self._history_fixture()
        record = review.db.fetch_rows(select(decision).where(
            decision.c.candidate_key == key, decision.c.version == 9,
        ))[0]
        record.update(version=13, evidence_version=13, request_key="later")
        reads = []
        fetch = review.db.fetch_rows

        def append_after_read(statement):
            rows = fetch(statement)
            reads.append(len(rows))
            if len(reads) == 1:
                with ThreadPoolExecutor(max_workers=1) as pool:
                    pool.submit(review.db.execute, decision.insert().values(**record)).result(timeout=10)
            return rows

        with patch.object(review.db, "fetch_rows", side_effect=append_after_read):
            first = review.history(key, 8, 1, **own)
        self.assertEqual(dict(total=7, items=[]), first)
        self.assertEqual([1], reads)
        changed = review.history(key, 8, 1, **own)
        self.assertEqual(8, changed["total"])
        self.assertEqual([2], [item["version"] for item in changed["items"]])
