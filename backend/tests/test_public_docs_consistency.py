"""Keep the bilingual product entry points, configuration and API contracts in sync."""

from __future__ import annotations

import json
import os
from pathlib import Path
import re
import unittest
from unittest.mock import MagicMock, patch

ROOT = Path(__file__).resolve().parents[2]
READMES = ("README.md", "README.en.md")
DOCS_WITH_ROUTE_CLAIMS = (
    *READMES,
    "docs/api-contract.md",
    "docs/modules.md",
    "docs/configuration.md",
    "docs/ai-ask-mvp.md",
    "docs/rbac/authenticated-read-model.md",
)

API_PATH = re.compile(r"`(?:(GET|POST|PUT|PATCH|DELETE) )?(/api/[^`\s]*)`")
# Two registered ingestion compatibility aliases intentionally hidden from OpenAPI.
HIDDEN_ALIASES = {"/api/metadata/assets:bulk-upsert", "/api/metadata/lineage:snapshots"}
API_TRANSPORTS = {
    "GET /api/search": "UI",
    "GET /api/search/recommendations": "UI",
    "GET /api/ai/status": "UI",
    "POST /api/ai/ask/stream": "UI · SSE",
    "POST /api/ai/ask": "兼容",
    "POST /api/ai/ask/progress": "兼容",
}


def _read(relative: str) -> str:
    return (ROOT / relative).read_text(encoding="utf-8")


def _rows(relative: str) -> list[list[str]]:
    return [
        [cell.strip() for cell in line.strip().strip("|").split("|")]
        for line in _read(relative).splitlines()
        if line.startswith("|")
    ]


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
        from starlette.routing import Match

        for relative in DOCS_WITH_ROUTE_CLAIMS:
            for line in _read(relative).splitlines():
                for method, path in API_PATH.findall(line):
                    with self.subTest(relative=relative, method=method, path=path):
                        # External RAG search API and explicitly retired WAIT_DB surface.
                        if path.startswith("/api/v1/") or path in {"/api/common-codes", "/api/common-codes/*"}:
                            continue
                        if path in HIDDEN_ALIASES:
                            scope = {"type": "http", "method": method, "path": path}
                            self.assertTrue(any(
                                route.matches(scope)[0] == Match.FULL for route in self.client.app.routes
                            ))
                            continue
                        if relative == "docs/api-contract.md" and not method and (
                            line.startswith("Base Path:") or "| 已注册" in line
                        ):
                            self.assertTrue(any(
                                candidate == path or candidate.startswith(path + "/")
                                for candidate in self.paths
                            ))
                            continue
                        matcher = _normalize(path)
                        self.assertTrue(any(
                            matcher.fullmatch(candidate) and (not method or method.lower() in operations)
                            for candidate, operations in self.paths.items()
                        ), "documented operation missing from OpenAPI")


class PublicDocsContentTests(unittest.TestCase):
    def test_ai_and_recommendation_endpoints_are_documented(self) -> None:
        documented = {row[0].strip("`"): row[-1] for row in _rows("docs/api-contract.md")}
        for operation, transport in API_TRANSPORTS.items():
            with self.subTest(operation=operation):
                self.assertEqual(documented.get(operation), transport)

    def test_traditional_search_is_documented_as_independent_of_rag_and_llm(self) -> None:
        for relative, row in zip(READMES, (
            ["关键词搜索", "关系数据库", "无需", "无需"],
            ["Keyword search", "Relational database", "None required", "None required"],
        )):
            with self.subTest(relative=relative):
                self.assertIn(row, _rows(relative))

    def test_ai_capability_is_documented_as_opt_in_and_disabled_by_default(self) -> None:
        assets = json.loads(_read("config/configuration-inventory.json"))["assets"]
        retired = [row["name"] for row in assets if row["lifecycle"] == "REMOVED"
                   and row["name"].startswith("AI_")]
        for relative in READMES:
            text = _read(relative)
            with self.subTest(relative=relative):
                defaults = [
                    value for line in text.splitlines()
                    if re.search(r"默认|default", line, re.I)
                    for value in re.findall(r"`enabled=(true|false)`", line)
                ]
                self.assertEqual(["false"], defaults)
                for key in retired:
                    self.assertNotIn(key, text, f"{relative}: retired deployment setting")
        for relative in ("DEPLOYMENT.md", "docs/configuration.md", "docs/ai-ask-mvp.md"):
            with self.subTest(relative=relative):
                defaults = [row[1] for row in _rows(relative) if row[0] == "DB `enabled`"]
                self.assertEqual(["`false`"], defaults)

    def test_retired_ai_out_of_scope_assertion_does_not_return(self) -> None:
        for relative, label, vector in (
            (READMES[0], "范围外", "向量"), (READMES[1], "Out of scope", "vector"),
        ):
            text = _read(relative)
            with self.subTest(relative=relative):
                self.assertNotIn("向量检索、Embedding 与 LLM 语义推荐", text)
                boundaries = [line.casefold() for line in text.splitlines()
                              if line.startswith(f"**{label}**")]
                self.assertEqual(len(boundaries), 1)
                self.assertIn(vector, boundaries[0])
                self.assertIn("nl2sql", boundaries[0])
                # Optional external retrieval is checked separately in the demo matrix.

    def test_public_demo_is_documented_as_real_backend_not_static_mock(self) -> None:
        for relative, backend, rag, llm, mock_source, offline in (
            (READMES[0], "DAP 后端", "可选", "在线问答", "前端内置数据", "不调用"),
            (READMES[1], "DAP backend", "Optional", "Live Q&A", "Bundled frontend data", "No calls"),
        ):
            with self.subTest(relative=relative):
                rows = _rows(relative)
                demo = next(row for row in rows if "`remote`" in row[0])
                self.assertIn("(https://data.overme.cn/)", demo[0])
                self.assertEqual(demo[1:], [backend, rag, llm])
                mock = next(row for row in rows if "`VITE_API_MODE=mock`" in row[0])
                self.assertEqual(mock[1:], [mock_source, offline, offline])
                for obsolete in ("静态 mock bundle", "公网静态 Demo"):
                    self.assertNotIn(obsolete, _read(relative))
        static = _read("docs/ai-ask-static-mock.md")
        self.assertIn("VITE_API_MODE=mock", static)
        self.assertRegex(static, r"不(?:会)?执行真实 AI[^。\n]*RAG[^。\n]*LLM")

    def test_mock_mode_cannot_fall_back_to_a_remote_ai_response(self) -> None:
        # The isolation guarantee lives in the client; assert the guard exists
        # rather than trusting the prose.
        execution = _read("frontend/src/api/aiAskExecution.ts")
        self.assertIn('VITE_API_MODE === "mock"', execution)
        self.assertIn("当前运行模式未启用真实 AI 问答服务", execution)
        self.assertIn("/ai/ask/stream", execution)


if __name__ == "__main__":
    unittest.main()
