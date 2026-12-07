"""Keep the bilingual product entry points, configuration and API contracts in sync."""

from __future__ import annotations

import os
from pathlib import Path
import re
import unittest
from unittest.mock import MagicMock, patch

from scripts import public_docs_contracts as facts

ROOT = Path(__file__).resolve().parents[2]
DOCS_WITH_ROUTE_CLAIMS = facts.DOCS_WITH_OPENAPI_ROUTE_CLAIMS
HTTP_METHOD = r"(?:GET|POST|PUT|PATCH|DELETE|HEAD|OPTIONS)"
API_PATH = re.compile(rf"`(?:({HTTP_METHOD}(?:[,/] *{HTTP_METHOD})*) )?(/api/[^`\s]*)`")
# Two registered ingestion compatibility aliases intentionally hidden from OpenAPI.
HIDDEN_ALIASES = {"/api/metadata/assets:bulk-upsert", "/api/metadata/lineage:snapshots"}


def _read(relative: str) -> str:
    return (ROOT / relative).read_text(encoding="utf-8")


def _normalize(documented: str) -> re.Pattern[str]:
    """Compare documented segments to OpenAPI paths independent of parameter names."""
    path = re.split(r"[?#]", documented, maxsplit=1)[0].rstrip("/")
    pattern = re.escape(path).replace(r"\*", "[^/]*")
    pattern = re.sub(r"\\\{[^}]*\\\}", r"\\{[^/{}]+\\}", pattern)
    return re.compile(f"^{pattern}/?$")


class PublicDocsRouteTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        from backend.app.authorization.core import AuthorizationService
        from backend.app.core.capabilities import resolve_capabilities
        from backend.app.fastapi_app import create_fastapi_app
        from fastapi.testclient import TestClient

        env = patch.dict(os.environ, {
            "APP_ENV": "development",
            "APP_SECRET_KEY": "public-docs-consistency-secret",
            "PUBLIC_CATALOG_PROFILE": "internal",
        })
        env.start()
        cls.addClassCleanup(env.stop)
        app = create_fastapi_app(
            capabilities=resolve_capabilities(),
            identity_resolver=lambda _request: None,
            search_provider_instance=MagicMock(),
            rag_search_service_instance=MagicMock(),
            authorization_service_instance=AuthorizationService(),
            openapi_enabled=True,
        )
        cls.client = TestClient(app)
        cls.addClassCleanup(cls.client.close)
        cls.paths = cls.client.get("/openapi.json").json()["paths"]

    def test_documented_api_paths_exist_in_the_runtime_route_table(self) -> None:
        for relative in DOCS_WITH_ROUTE_CLAIMS:
            for line in _read(relative).splitlines():
                for methods, path in API_PATH.findall(line):
                    for method in re.split(r"[,/] *", methods):
                        with self.subTest(relative=relative, method=method, path=path):
                            self._check_route(relative, method, path, line)

    def _check_route(self, relative, method, path, line):
        from starlette.routing import Match

        # External RAG search API and explicitly retired WAIT_DB surface.
        if relative == "docs/api-contract.md" and (method, path) == ("POST", "/api/v1/search"):
            return
        if relative in {"docs/modules.md", "docs/api-contract.md"} and path in {"/api/common-codes", "/api/common-codes/*"}:
            return
        if path in HIDDEN_ALIASES:
            scope = {"type": "http", "method": method, "path": path}
            self.assertTrue(any(
                route.matches(scope)[0] == Match.FULL for route in self.client.app.routes
            ))
            return
        if relative == "docs/api-contract.md" and not method and (
            line.startswith("Base Path:") or "| 已注册" in line
        ):
            self.assertTrue(any(
                candidate == path or candidate.startswith(path + "/")
                for candidate in self.paths
            ))
            return
        matcher = _normalize(path)
        self.assertTrue(any(
            matcher.fullmatch(candidate) and (not method or method.lower() in operations)
            for candidate, operations in self.paths.items()
        ), "documented operation missing from OpenAPI")

    def test_route_contract_rejects_wrong_method_and_unregistered_path(self) -> None:
        relative = "docs/api-contract.md"
        self._check_route(relative, "POST", "/api/ai/ask/stream", "")
        for method, path in (("GET", "/api/ai/ask/stream"), ("POST", "/api/ai/ask/stream-v0")):
            with self.subTest(method=method, path=path):
                with self.assertRaisesRegex(AssertionError, "missing from OpenAPI"):
                    self._check_route(relative, method, path, "")

    def test_ai_and_recommendation_endpoints_are_documented(self) -> None:
        self.assertEqual([], facts.check_api_registry(ROOT))
        for operation in facts.API_TRANSPORTS:
            method, path = operation.split()
            with self.subTest(operation=operation):
                self.assertIn(method.lower(), self.paths.get(path, {}))


class PublicDocsContentTests(unittest.TestCase):
    def test_traditional_search_is_documented_as_independent_of_rag_and_llm(self) -> None:
        self.assertEqual([], facts.check_keyword_search(ROOT))

    def test_ai_capability_is_documented_as_opt_in_and_disabled_by_default(self) -> None:
        self.assertEqual([], facts.check_ai_configuration(ROOT))

    def test_retired_ai_out_of_scope_assertion_does_not_return(self) -> None:
        self.assertEqual([], facts.check_product_scope(ROOT))

    def test_public_demo_is_documented_as_real_backend_not_static_mock(self) -> None:
        self.assertEqual([], facts.check_demo_modes(ROOT))

    def test_mock_mode_cannot_fall_back_to_a_remote_ai_response(self) -> None:
        # The isolation guarantee lives in the client; assert the guard exists
        # rather than trusting the prose.
        execution = _read("frontend/src/api/aiAskExecution.ts")
        self.assertIn('VITE_API_MODE === "mock"', execution)
        self.assertIn("当前运行模式未启用真实 AI 问答服务", execution)
        self.assertIn("/ai/ask/stream", execution)


if __name__ == "__main__":
    unittest.main()
