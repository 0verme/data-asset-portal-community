"""Offline fixtures: disposable seeded SQLite + real Local pipeline with an injected selector."""

import json
import os
import sqlite3
import tempfile
import unittest
from contextlib import closing, contextmanager
from pathlib import Path
from unittest.mock import patch

import httpx

from backend.app.application import Identity
from backend.app.db.facade import clear_engine_cache, connect_with_profile
from backend.app.fastapi_app import create_fastapi_app
from backend.app.migrations.schema import initialize
from backend.app.services.ai_ask_service import AIAskService, assets_service, local_retrieval_provider, report_service
from demo.seed_sqlite import seed


class FirstCandidate:
    def is_enabled(self):
        return True

    def complete_json(self, *, system_prompt, user_payload, cancel_event=None):
        candidates = user_payload.get("candidates")
        if candidates is None:
            query = user_payload["query"]
            return json.dumps(dict(queryType="natural_language", queries=[query], keyConcepts=[query]))
        return json.dumps(dict(questionType="field_explanation", claims=[
            {k: candidates[0][k] for k in ("assetType", "assetId", "fieldId")} | {"relevance": "direct"}
        ] if candidates else []))


@contextmanager
def sqlite_catalog(snapshot: Path | None = None):
    with tempfile.TemporaryDirectory() as folder:
        database = Path(folder) / "retail.sqlite"
        config = Path(folder) / "config.yaml"
        config.write_text(f"profiles:\n  retail_eval:\n    type: sqlite\n    database: '{database.as_posix()}'\n")
        with patch.dict(os.environ, dict(ASSET_DB_CONFIG_PATH=str(config), ASSET_DB_PROFILE="retail_eval",
                                         APP_ENV="development", APP_SECRET_KEY=os.urandom(32).hex(),
                                         PUBLIC_CATALOG_PROFILE="internal")):
            try:
                if snapshot is None:
                    conn = connect_with_profile("retail_eval")
                    try:
                        initialize(conn, {"type": "sqlite", "database": str(database)}, "sqlite")
                    finally:
                        conn.close()
                    seed(database)
                else:
                    with closing(sqlite3.connect(snapshot.resolve().as_uri() + "?mode=ro", uri=True)) as source:
                        with closing(sqlite3.connect(database)) as target:
                            source.backup(target)
                yield
            finally:
                clear_engine_cache()


@contextmanager
def mock_transport():
    with sqlite_catalog():
        stub = AIAskService(local_retrieval_provider, FirstCandidate(), assets_service, report_service)
        app = create_fastapi_app(ai_ask_service_instance=stub,
                                 identity_resolver=lambda _: Identity("admin", "admin", "评测"))
        yield httpx.ASGITransport(app=app)


FAULTS = {
    "catalog-access-denied": "api.AiAskApiTests.test_public_catalog_disabled_requires_authentication",
    "wrong-citation": "service.AiAskServiceTests.test_invalid_model_json_and_invalid_ids_fail_closed",
    "wrong-parent-or-stale-field": "execution_service.AIAskExecutionServiceTests.test_field_with_wrong_parent_or_missing_detail_never_becomes_evidence",
    "timeout-terminal": "resource_lifecycle.AIAskResourceLifecycleTests.test_blocking_jdbc_read_ends_the_sse_stream_with_a_terminal_event",
    "cancel-reclaim-and-next-request": "resource_lifecycle.AIAskResourceLifecycleTests.test_two_cancelled_requests_leave_admission_available",
    "disconnect-reclaim": "resource_lifecycle.AIAskResourceLifecycleTests.test_abrupt_client_disconnect_reaps_worker_and_frees_admission",
    "sse-contract": "sse_contract.AiAskSseContractTests.test_backend_emits_exactly_the_committed_contract_sample",
}


def fault_checks():
    checks = {}
    for name, test in FAULTS.items():
        suite = unittest.defaultTestLoader.loadTestsFromName("backend.tests.test_ai_ask_" + test)
        result = unittest.TestResult()
        suite.run(result)
        checks[name] = ("NOT RUN" if result.skipped or not result.testsRun
                        else "PASS" if result.wasSuccessful() else "FAIL")
    return checks
