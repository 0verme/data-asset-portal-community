"""Public wire replay and a real DAP catalog; the search peer is always synthetic."""

import json
import os
import unittest
from copy import deepcopy
from pathlib import Path
from threading import Event
from unittest.mock import patch

import httpx
from pydantic import ValidationError

from backend.app.application.identity import Identity
from backend.app.contracts.catalog_snapshot import content_hash
from backend.app.contracts.rag_search import RagSearchConfig
from backend.app.contracts.typed_indicator_search import (
    ERROR_STATUS, Publication, SearchError, SearchRequest, SearchResult, chunk_parts, verifies_chunks,
)
from backend.app.contracts.typed_indicator_snapshot import Entity
from backend.app.services.rag_search_http_client import RagHttpClientError, RagSearchHttpClient
from backend.app.services.typed_indicator_search import EvidenceRequirements, TypedIndicatorSearch
from backend.tests import test_typed_indicator_snapshot as fixture

GOLDEN = fixture.GOLDEN
CASES = json.loads((fixture.PUBLIC / "cases.json").read_text())
CONFIG = RagSearchConfig(enabled=True, retrievalMode="external", serviceUrl="http://127.0.0.1:15400", topK=3)
IDENTITY = Identity(user="snapshot-owner", role="irrelevant-session-role")
PROFILE = "snapshot_test"


def change(obj, path, value):
    def get(root, keys):
        for key in keys:
            root = root[key]
        return root

    parent, key = get(obj, path[:-1]), path[-1]
    if isinstance(value, dict) and "copyFrom" in value:
        value = deepcopy(get(obj, value["copyFrom"]))
    if isinstance(parent, list) and key == len(parent):
        parent.append(value)
    else:
        parent[key] = value


def receipt_for(**updates):
    raw = deepcopy(GOLDEN["publication"])
    raw.update(updates)
    raw.pop("indexGeneration")
    return dict(raw, indexGeneration=content_hash(raw))


class TypedWireTests(unittest.TestCase):
    def make_client(self, handle):
        client = RagSearchHttpClient(client=httpx.Client(transport=httpx.MockTransport(handle)))
        self.addCleanup(client.close)
        return client

    def send(self, client, *, config=CONFIG, **kwargs):
        args = dict(token="synthetic-token", query=GOLDEN["request"]["query"],
                    expected_generation=GOLDEN["publication"]["indexGeneration"])
        return client.search_indicators(config, **dict(args, **kwargs))

    def test_fixture_request_response_and_source_locators(self):
        def handle(request):
            self.assertEqual((request.method, request.url.path, request.url.query), ("POST", "/api/v2/search", b""))
            self.assertEqual(request.headers["Authorization"], "Bearer synthetic-token")
            self.assertEqual(request.headers["Accept"], "application/json")
            self.assertEqual(request.headers["If-Index-Generation"], GOLDEN["requestHeaders"]["If-Index-Generation"])
            self.assertEqual(json.loads(request.content), GOLDEN["request"])
            return httpx.Response(200, json=GOLDEN["result"])

        receipt = Publication.model_validate(GOLDEN["publication"])
        reply = self.send(self.make_client(handle))
        self.assertEqual(reply.wire(), GOLDEN["result"])
        self.assertTrue(verifies_chunks(reply.results[0], Entity.model_validate(fixture.ENTITY), receipt.templateVersion))

    def test_frozen_search_schema_examples(self):
        models = {"request": SearchRequest, "result": SearchResult, "error": SearchError}
        for label, key, path, value, valid in CASES["schemaCases"]:
            if key not in models:
                continue  # Producer examples are replayed by the unchanged public verifier.
            with self.subTest(label=label):
                message = deepcopy(GOLDEN[key])
                change(message, path, value)
                if valid:
                    models[key].model_validate(message)
                else:
                    with self.assertRaises(ValidationError):
                        models[key].model_validate(message)

    def test_frozen_contextual_response_cases(self):
        for label, path, value, expected in CASES["exchangeCases"]:
            if path[0] != "result":
                continue
            with self.subTest(label=label):
                x = deepcopy(GOLDEN)
                change(x, path, value)
                client = self.make_client(lambda request: httpx.Response(200, json=x["result"]))
                if expected in {"generation", "duplicate-ref", "duplicate-chunk"}:
                    with self.assertRaises(RagHttpClientError) as error:
                        self.send(client)
                    self.assertEqual(error.exception.reason_code,
                                     "generation_conflict" if expected == "generation" else "invalid_response")
                else:
                    hit, = self.send(client).results
                    entity = Entity.model_validate(fixture.ENTITY)
                    if expected == "entity-identity":
                        self.assertNotEqual(hit.ref, entity.ref)
                    else:
                        self.assertFalse(verifies_chunks(hit, entity, GOLDEN["publication"]["templateVersion"]))

    def test_error_matrix_and_v1_only_route(self):
        for code, status in ERROR_STATUS.items():
            with self.subTest(code=code):
                error_body = dict(GOLDEN["error"], code=code)
                client = self.make_client(lambda request: httpx.Response(status, json=error_body))
                with self.assertRaises(RagHttpClientError) as error:
                    self.send(client)
                self.assertEqual(error.exception.reason_code, code)
        with self.assertRaisesRegex(RagHttpClientError, "^unsupported_version$"):
            self.send(self.make_client(lambda request: httpx.Response(404, text="not found")))

    def test_non_contract_success_error_and_encoding_never_become_empty(self):
        good = json.dumps(GOLDEN["result"])
        replies = (
            httpx.Response(201, json=GOLDEN["result"]),
            httpx.Response(200, text=good),
            httpx.Response(503, json=dict(GOLDEN["error"], code="unavailable", results=[])),
            httpx.Response(406, json=dict(GOLDEN["error"], code="unauthorized")),
            httpx.Response(200, json={"results": [], "schemaVersion": "1.0"}),
            httpx.Response(200, json=dict(GOLDEN["result"], protocol="unknown/2")),
            *[httpx.Response(200, content=body, headers={"Content-Type": "application/json"}) for body in (
                '{"kind":"ignored",' + good[1:], good.replace('0.75', '1e999'),
                good.replace('"rank": 1', '"rank": 2'), good.replace('"entityType": "indicator",', ''),
                good.replace('"vector"', '"bm25"'), good.replace('"vector"', '"\\ud800"'),
            )],
        )
        for reply in replies:
            with self.subTest(status=reply.status_code), self.assertRaisesRegex(RagHttpClientError, "^invalid_response$"):
                self.send(self.make_client(lambda request: reply))

    def test_invalid_generation_no_transport_and_timeout(self):
        client = self.make_client(lambda request: self.fail("invalid request reached transport"))
        for generation in (None, "a" * 63, "f" * 64 + "\n"):
            with self.assertRaisesRegex(RagHttpClientError, "^invalid_request$"):
                self.send(client, expected_generation=generation)
        with self.assertRaisesRegex(RagHttpClientError, "^invalid_request$"):
            self.send(client, query="\ud800")

        def timeout(request):
            raise httpx.ReadTimeout("synthetic")

        with self.assertRaisesRegex(RagHttpClientError, "^timeout$"):
            self.send(self.make_client(timeout))

    def test_top_k_order_and_empty_coverage_context(self):
        other = deepcopy(GOLDEN["result"]["results"][0])
        other["ref"]["entityId"] = fixture.metric_id(2)
        other["rank"] = 2
        result = deepcopy(GOLDEN["result"])
        result["results"].append(other)
        client = self.make_client(lambda request: httpx.Response(200, json=result))
        self.assertEqual(len(self.send(client).results), 2)
        with self.assertRaisesRegex(RagHttpClientError, "^invalid_response$"):
            self.send(client, config=CONFIG.model_copy(update={"top_k": 1}))
        other["score"] = 0.8
        with self.assertRaisesRegex(RagHttpClientError, "^invalid_response$"):
            self.send(client)
        result.update(results=[], coverageByType={"indicator": "empty"}, truncated=True)
        with self.assertRaisesRegex(RagHttpClientError, "^invalid_response$"):
            self.send(client)


class TypedDiscoveryTests(fixture.TypedSnapshotFixture):
    def setUp(self):
        super().setUp()
        self.calls = []

    def make_receipt(self):
        grant, pages, manifest = self.receive(self.start())
        return receipt_for(binding=grant["binding"], entityCount=manifest["entityCount"],
                           chunkCount=3 * sum(len(page["items"]) for page in pages),
                           coverageByType=manifest["coverageByType"])

    def make_search(self, receipt, handler=None, *, config=CONFIG, config_getter=None):
        def handle(request):
            self.calls.append((request.method, request.url.path))
            self.assertEqual(request.url.path, "/api/v2/search")
            self.assertEqual(request.headers["If-Index-Generation"], receipt["indexGeneration"])
            result = dict(deepcopy(GOLDEN["result"]), indexGeneration=receipt["indexGeneration"])
            if handler is not None:
                return handler(result)
            return httpx.Response(200, json=result)

        client = RagSearchHttpClient(client=httpx.Client(transport=httpx.MockTransport(handle)))
        self.addCleanup(client.close)
        return TypedIndicatorSearch(
            profile=PROFILE, catalog_id=fixture.CATALOG, workload_id="snapshot-owner", policy_file=self.policy,
            publication=receipt, config_getter=config_getter or (lambda: config),
            token_getter=lambda: "synthetic-token", http_client=client,
        )

    def discover(self, service, **kwargs):
        return service.discover(GOLDEN["request"]["query"], **dict(profile=PROFILE, identity=IDENTITY, **kwargs))

    def test_search_checks_entire_large_partition_before_and_after_dispatch(self):
        self.expand_metrics(65)
        port, _ = self._start_listener(catalog=fixture.CATALOG, page_size=100,
                                       extra=("--typed-indicator-policy", self.policy))
        grant, pages, manifest = self.receive(port)
        self.assertEqual(manifest["entityCount"], 65)
        count = sum(len(chunk_parts(Entity.model_validate(e))) for p in pages for e in p["items"])
        receipt = receipt_for(binding=grant["binding"], coverageByType=manifest["coverageByType"],
                              entityCount=65, chunkCount=count)
        self.assertEqual(self.discover(self.make_search(receipt)).status, "ok")

        def change_last_row(result):
            with fixture.writer(self.database) as db:
                db.execute("UPDATE dwp.p_indicator_item SET status_code='disabled' WHERE indicator_pk=66")
            return httpx.Response(200, json=result)

        service = self.make_search(receipt, change_last_row)
        self.assertFalse(self.discover(service).candidates)
        self.assertFalse(self.discover(service).candidates)
        self.assertEqual(len(self.calls), 2)

    def test_real_authority_returns_only_reviewed_facts_and_preserves_top_k_ambiguity(self):
        receipt = self.make_receipt()
        service = self.make_search(receipt)
        dep = self.registered["metrics"][0]["sources"][0]
        source = (dep["assetId"], dep["fieldId"])
        result = self.discover(service, requirements=EvidenceRequirements(
            business_scope=fixture.ENTITY["businessScope"], formula="A / B", source=source,
        ))
        self.assertEqual(result.status, "ok")
        hit, = result.candidates
        self.assertEqual(hit.entity.wire(), fixture.ENTITY)
        self.assertEqual(hit.sources, (source,))
        # The other authorized same-name metrics did not make Top-K. Still no first-match selection.
        self.assertTrue(hit.same_name_ambiguous)
        self.assertTrue(hit.requirements_match)
        for requirements in (EvidenceRequirements(formula="B / A"), EvidenceRequirements(business_scope="合成年度"),
                             EvidenceRequirements(source=(source[0], 0))):
            self.assertFalse(self.discover(service, requirements=requirements).candidates[0].requirements_match)

    def test_subject_and_profile_do_not_come_from_wire_or_session_role(self):
        service = self.make_search(self.make_receipt())
        for options in (dict(identity=None), dict(identity=Identity(user="another-user", role="maintainer")),
                        dict(profile="different-profile")):
            outcome = service.discover("fixture", **(dict(profile=PROFILE, identity=IDENTITY) | options))
            self.assertEqual((outcome.status, outcome.reason_code, outcome.candidates), ("unavailable", "forbidden", ()))
        self.assertEqual(self.calls, [])
        self.assertEqual(self.discover(service).status, "ok")

    def test_missing_or_unverified_publication_and_disabled_local_stay_off_wire(self):
        receipt = self.make_receipt()
        for receipt, config, status in (
            (None, CONFIG, "unavailable"),
            (dict(receipt, indexGeneration="f" * 64), CONFIG, "unavailable"),
            (receipt_for(binding=receipt["binding"], chunkCount=receipt["chunkCount"] + 1), CONFIG, "unavailable"),
            (receipt_for(coverageByType={"indicator": "partial"}, binding=receipt["binding"]), CONFIG, "partial"),
            (receipt, CONFIG.model_copy(update={"retrieval_mode": "local"}), "unsupported"),
            (receipt, CONFIG.model_copy(update={"retrieval_mode": "hybrid"}), "unsupported"),
        ):
            outcome = self.discover(self.make_search(receipt, config=config))
            self.assertEqual((outcome.status, outcome.candidates), (status, ()))
        self.assertEqual(self.calls, [])

    def test_preflight_rejects_revocation_and_endpoint_drift_without_a_query(self):
        receipt = self.make_receipt()
        service = self.make_search(receipt)
        self._sql("DELETE FROM dwp.p_role_permission WHERE permission_code='metadata:read'")
        self.assertEqual(self.discover(service).status, "unavailable")
        self._sql("INSERT INTO dwp.p_role_permission VALUES ('maintainer','metadata:read')")
        self.assertEqual(self.discover(service).status, "unavailable")  # observed withdrawal fences receipt
        self._sql("UPDATE dwp.p_asset_field SET is_deleted='Y' WHERE field_name='amount'")
        self.assertEqual(self.discover(self.make_search(receipt)).status, "partial")
        self.assertEqual(self.calls, [])

    def test_current_service_config_disables_dispatch_and_endpoint_change_fences(self):
        receipt = self.make_receipt()
        config = CONFIG
        service = self.make_search(receipt, config_getter=lambda: config)
        for changed in (CONFIG.model_copy(update={"enabled": False}), CONFIG.model_copy(update={"retrieval_mode": "local"})):
            config = changed
            self.assertEqual(self.discover(service).reason_code, "disabled")
        config = CONFIG.model_copy(update={"service_url": "http://127.0.0.1:15401"})
        self.assertEqual(self.discover(service).reason_code, "stale")
        config = CONFIG
        self.assertEqual(self.discover(service).reason_code, "stale")
        self.assertEqual(self.calls, [])

    def test_closed_identity_ledger_fences_receipt_after_marker_is_removed(self):
        receipt = self.make_receipt()
        service = self.make_search(receipt)
        directory = self.database.parent
        generation = (directory / f"catalog-{fixture.CATALOG}").read_text()
        marker = directory / f"closed-{generation}"
        marker.touch(mode=0o600)
        self.assertEqual(self.discover(service).reason_code, "stale")
        marker.unlink()
        self.assertEqual(self.discover(service).reason_code, "stale")
        self.assertEqual(self.calls, [])

    def test_identity_directory_retarget_and_removed_db_profile_fence(self):
        config = Path(os.environ["ASSET_DB_CONFIG_PATH"])
        current = self.database.parent
        link = current / "identity-link"
        link.symlink_to(current, target_is_directory=True)
        alternative = current / "alternate"
        alternative.mkdir()
        config_text = config.read_text().replace(f"metric_identity_dir: {current.as_posix()}",
                                                f"metric_identity_dir: {link.as_posix()}")
        config.write_text(config_text)
        receipt = self.make_receipt()
        service = self.make_search(receipt)
        link.unlink()
        link.symlink_to(alternative, target_is_directory=True)
        self.assertEqual(self.discover(service).reason_code, "stale")
        link.unlink()
        link.symlink_to(current, target_is_directory=True)
        self.assertEqual(self.discover(service).reason_code, "stale")
        service = self.make_search(receipt)
        with patch("backend.app.services.typed_indicator_search.get_db_profile", side_effect=KeyError):
            self.assertEqual(self.discover(service).reason_code, "stale")
        self.assertEqual(self.discover(service).reason_code, "stale")
        self.assertEqual(self.calls, [])

    def test_admission_precedes_sql_and_cancel_reaches_catalog_view(self):
        service = self.make_search(self.make_receipt())
        for _ in range(4):
            self.assertTrue(service._capacity.acquire(blocking=False))
        with patch.object(service._projection, "subject") as subject:
            self.assertEqual(self.discover(service).reason_code, "busy")
            subject.assert_not_called()
        for _ in range(4):
            service._capacity.release()
        stop = Event()
        database = service._projection.database
        view = database.view

        def cancel(deadline, event):
            self.assertIs(event, stop)
            stop.set()
            return view(deadline, event)

        with patch.object(database, "view", side_effect=cancel):
            self.assertEqual(self.discover(service, cancel_event=stop).reason_code, "cancelled")
        self.assertEqual(self.calls, [])
        self.assertEqual(self.discover(service).status, "ok")

    def test_invalid_local_approval_fences_receipt_even_after_recovery(self):
        receipt = self.make_receipt()
        service = self.make_search(receipt)
        self.policy.write_text("{")
        first = self.discover(service)
        self.assertEqual((first.status, first.reason_code, first.candidates), ("unavailable", "unverified", ()))
        self.install_policy()
        self.assertEqual(self.discover(service).reason_code, "stale")
        self.assertEqual(self.calls, [])

        def handler(result):
            self.policy.write_text("{}")
            return httpx.Response(200, json=result)

        service = self.make_search(receipt, handler)
        result = self.discover(service)
        self.assertEqual((result.status, result.reason_code, result.candidates), ("unavailable", "unverified", ()))
        self.install_policy()
        self.assertEqual(self.discover(service).reason_code, "stale")
        self.assertEqual(len(self.calls), 1)

    def catalog_write(self, sql):
        with fixture.writer(self.database) as db:
            db.execute(sql)

    def test_live_authority_rejects_changes_during_http_even_for_non_hit_rows(self):
        receipt = self.make_receipt()
        for sql, undo in (
            ("DELETE FROM dwp.p_role_permission WHERE permission_code='metadata:read'",
             "INSERT INTO dwp.p_role_permission VALUES ('maintainer','metadata:read')"),
            ("UPDATE dwp.p_asset_field SET is_deleted='Y' WHERE field_name='amount'",
             "UPDATE dwp.p_asset_field SET is_deleted='N' WHERE field_name='amount'"),
            ("UPDATE dwp.p_indicator_item SET status_code='disabled' WHERE indicator_pk=3",
             "UPDATE dwp.p_indicator_item SET status_code='enabled' WHERE indicator_pk=3"),
            ("UPDATE dwp.p_indicator_item SET caliber_formula='B / A' WHERE indicator_pk=1",
             "UPDATE dwp.p_indicator_item SET caliber_formula='A / B' WHERE indicator_pk=1"),
            ("UPDATE dwp.p_indicator_source SET is_deleted='Y' WHERE source_pk=1",
             "UPDATE dwp.p_indicator_source SET is_deleted='N' WHERE source_pk=1"),
        ):
            with self.subTest(sql=sql):
                def handler(result):
                    self.catalog_write(sql)
                    return httpx.Response(200, json=result)

                service = self.make_search(receipt, handler)
                before = len(self.calls)
                outcome = self.discover(service)
                self.assertIn(outcome.status, {"partial", "unavailable"})
                self.assertEqual(outcome.candidates, ())
                self.catalog_write(undo)
                self.assertEqual(self.discover(service).status, "unavailable")
                self.assertEqual(len(self.calls), before + 1)

    def test_real_retirement_of_a_non_hit_invalidates_generation(self):
        receipt = self.make_receipt()

        def handler(result):
            self.catalog_write("UPDATE dwp.p_indicator_item SET is_deleted='Y' WHERE indicator_pk=3")
            return httpx.Response(200, json=result)

        result = self.discover(self.make_search(receipt, handler))
        self.assertEqual((result.status, result.candidates), ("partial", ()))
        self.assertEqual(len(self.calls), 1)

    def test_forged_identity_version_and_selector_discard_whole_result(self):
        receipt = self.make_receipt()
        for path, value in (
            (["ref", "catalogId"], "demo-other"), (["ref", "entityId"], fixture.metric_id(4)),
            (["ref", "entityId"], fixture.metric_id(2)), (["sourceVersion"], "b" * 64),
            (["matchedChunks", 0, "contentHash"], "b" * 64),
        ):
            with self.subTest(path=path, value=value):
                def handler(result):
                    change(result["results"][0], path, value)
                    return httpx.Response(200, json=result)

                outcome = self.discover(self.make_search(receipt, handler))
                self.assertEqual((outcome.status, outcome.reason_code, outcome.candidates),
                                 ("unavailable", "invalid_response", ()))

    def test_normal_miss_truncation_partial_unavailable_and_unsupported_stay_distinct(self):
        receipt = self.make_receipt()
        for status, handler in (
            ("ok", lambda r: httpx.Response(200, json=dict(r, results=[]))),
            ("truncated", lambda r: httpx.Response(200, json=dict(r, results=[], truncated=True))),
            ("partial", lambda r: httpx.Response(503, json=dict(GOLDEN["error"], code="incomplete"))),
            ("unavailable", lambda r: httpx.Response(503, json=dict(GOLDEN["error"], code="unavailable"))),
            ("unavailable", lambda r: httpx.Response(409, json=GOLDEN["error"])),
            ("unavailable", lambda r: httpx.Response(200, json=dict(r, coverageByType={"indicator": "empty"}, results=[]))),
            ("unsupported", lambda r: httpx.Response(404)),
        ):
            with self.subTest(status=status):
                outcome = self.discover(self.make_search(receipt, handler))
                self.assertEqual((outcome.status, outcome.candidates), (status, ()))
        self.assertEqual(self.calls, [("POST", "/api/v2/search")] * 7)

    def test_authorized_empty_projection(self):
        self.registered["metrics"] = []
        self.install_policy()
        receipt = self.make_receipt()
        response = self.discover(self.make_search(receipt, lambda result: httpx.Response(
            200, json=dict(result, results=[], coverageByType={"indicator": "empty"}),
        )))
        self.assertEqual((response.status, response.candidates), ("ok", ()))
