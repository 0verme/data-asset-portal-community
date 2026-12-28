"""Opt-in loopback integration. Requires an independent Lab installation and offline BGE weights."""

import json
import os
import secrets
import socket
import subprocess
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch

import httpx

from backend.app.navigation.persistence import seed_menus_for_profile
from backend.app.contracts.ai_ask import AiAskRequest
from backend.app.services.ai_ask_execution_service import AIAskExecutionService
from backend.app.services.ai_ask_service import AIAskService, local_retrieval_provider
from backend.app.services.ai_llm_provider import OpenAICompatibleLLMProvider
from backend.app.services.rag_index_verification import current_catalog_access
from backend.app.services.rag_search_http_client import RagSearchHttpClient
from backend.app.services.rag_search_service import RagSearchService
from backend.app.services.retrieval_provider import ModeAwareRetrievalProvider
from backend.tests import test_snapshot_listener
from backend.tests.test_ai_ask_execution_service import StubLLMProvider


@unittest.skipUnless(all(os.getenv(k) for k in ("LAB_TEST_PYTHON", "LAB_TEST_SOURCE", "LAB_TEST_BGE_MODEL")),
                     "requires RAG Lab checkout, independent Python and offline BGE weights")
class MigratedExternalCrossRepoTests(unittest.TestCase):
    def test_published_generation_and_sqlite_question(self):
        fixture_class = test_snapshot_listener.SnapshotListenerTests
        fixture_class.setUpClass()
        self.addCleanup(fixture_class.doClassCleanups)
        fixture = fixture_class()
        self.addCleanup(fixture.doCleanups)
        fixture.setUp()
        seed_menus_for_profile("snapshot_test")
        fixture._sql("INSERT INTO dwp.p_ai_llm_daily_usage (scope_key, business_date, used_count) "
                     "VALUES ('GLOBAL', '2026-01-01', 0)")
        dap_port, _ = fixture.start_listener()
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        index = Path(directory.name) / "index"
        python = os.environ["LAB_TEST_PYTHON"]
        model = os.environ["LAB_TEST_BGE_MODEL"]
        with socket.socket() as sock:
            sock.bind(("127.0.0.1", 0))
            port = sock.getsockname()[1]
        origin = f"http://127.0.0.1:{port}"
        token = secrets.token_urlsafe(32)
        env = {
            "PATH": os.environ["PATH"], "HOME": directory.name, "PYTHONDONTWRITEBYTECODE": "1",
            "PYTHONPATH": str(Path(os.environ["LAB_TEST_SOURCE"]) / "src"),
            "DAP_SNAPSHOT_CA": str(fixture.pki / "ca.pem"),
            "DAP_SNAPSHOT_CERT": str(fixture.pki / "builder.pem"),
            "DAP_SNAPSHOT_KEY": str(fixture.pki / "builder.key"),
            "DAP_RAG_INDEX_PATH": str(index), "DAP_RAG_MODEL_PATH": model,
            "DAP_RAG_PORT": str(port), "DAP_RAG_SERVICE_TOKEN": token,
            "HF_HUB_OFFLINE": "1", "TOKENIZERS_PARALLELISM": "false",
        }
        opts = ["--snapshot-mtls", "--base-url", f"https://127.0.0.1:{dap_port}", "--index", str(index)]

        def lab(command, *args):
            subprocess.run([python, "-m", "dap_rag_lab.cli", command, *opts, *args], check=True,
                           env=env, cwd=directory.name, stdout=subprocess.DEVNULL, timeout=150)

        lab("init", "--model-path", model)
        generation = json.loads((index / "manifest.json").read_text())["indexGeneration"]
        server = subprocess.Popen([python, "-c", "from dap_rag_lab.http_service import main; main()"],
                                  env=env, cwd=directory.name, stdout=subprocess.DEVNULL)
        def stop():
            server.terminate()
            server.wait(timeout=20)
        self.addCleanup(stop)
        with httpx.Client(trust_env=False) as client:
            deadline = time.monotonic() + 90
            while time.monotonic() < deadline:
                self.assertIsNone(server.poll(), "RAG service exited")
                try:
                    if client.get(origin + "/healthz", timeout=1).is_success:
                        break
                except httpx.TransportError:
                    pass
                time.sleep(.1)
            else:
                self.fail("RAG service did not start")
        lab("publish", "--expect-generation", generation, "--service-url", origin)
        lab("verify")
        config = {"retrievalMode": "external", "requireIndexProof": True, "enabled": True, "serviceUrl": origin, "timeoutMs": 5000}
        with patch.dict(os.environ, {"DAP_SNAPSHOT_CATALOG_ID": "synthetic-catalog",
                                     "DAP_SNAPSHOT_WORKLOAD_ID": "snapshot-owner"}):
            http = RagSearchHttpClient()
            self.addCleanup(http.close)
            external = RagSearchService(fixture.assets, lambda: config, lambda: token, http_client=http)
            provider = ModeAwareRetrievalProvider(local_retrieval_provider, external, lambda: config, current_catalog_access)
            subject = fixture.authorization.current_subject(fixture.viewer)
            plan = provider.for_question("internal", subject)
            self.assertIsNone(plan.external_block_reason)
            table_id = fixture._sql("SELECT asset_id FROM dwp.p_asset_table")[0][0]
            llm = (OpenAICompatibleLLMProvider() if os.getenv("LAB_TEST_REAL_LLM") == "1"
                   else StubLLMProvider(answer={"questionType": "asset_list", "claims": [
                       {"candidateKey": "e1", "relevance": "direct"},
                   ]}))
            executor = AIAskExecutionService(AIAskService(provider, llm, fixture.assets), fixture.assets)
            events = []
            answer = executor.ask(AiAskRequest(query="orders"), profile="internal", subject=subject,
                                  request_id="697-loopback", event_callback=lambda e, p: events.append((e, p)))
            reports = [p["data"] for e, p in events if e == "step_complete"
                       and p["step_id"].startswith("search-")]
            self.assertEqual({"external"}, {r["providerBranch"] for r in reports if r["verifiedCount"]})
            self.assertEqual(1, len(reports))
            self.assertTrue(any(r["providerBranch"] == "external" and r["requestCount"] == 1 for r in reports))
            self.assertIn(answer.status, {"answered", "partial_answer"}, answer.reason_code)
            self.assertTrue(answer.citations)
            self.assertTrue(all(c.asset_id == table_id and c.source == "dap_catalog" for c in answer.citations))
            if os.getenv("LAB_TEST_REAL_LLM") == "1":
                self.assertEqual([(1,)], fixture._sql("SELECT used_count FROM dwp.p_ai_llm_daily_usage"))
                print("Real generation:", generation, answer.status,
                      [(c.asset_type, c.asset_id, c.field_id) for c in answer.citations],
                      [(r["providerBranch"], r["verifiedCount"]) for r in reports])
            fixture._sql("UPDATE dwp.p_asset_table SET table_desc='Changed in DAP'")
            self.assertEqual("index_content_stale", provider.for_question("internal", subject).external_block_reason)
