"""Public documentation facts shared by the lightweight CI guard and backend tests."""

from __future__ import annotations

import json
from pathlib import Path
import re

READMES = ("README.md", "README.en.md")
CONFIG_DOCS = ("DEPLOYMENT.md", "docs/configuration.md", "docs/ai-ask-mvp.md")
DOCS_WITH_OPENAPI_ROUTE_CLAIMS = frozenset((
    *READMES, "docs/api-contract.md", "docs/modules.md", "docs/configuration.md",
    "docs/ai-ask-mvp.md", "docs/rbac/authenticated-read-model.md",
))
API_TRANSPORTS = {
    "GET /api/search": "UI",
    "GET /api/search/recommendations": "UI",
    "GET /api/ai/status": "UI",
    "POST /api/ai/ask/stream": "UI · SSE",
    "POST /api/ai/ask": "兼容",
    "POST /api/ai/ask/progress": "兼容",
}


def _rows(text: str) -> list[list[str]]:
    return [
        [cell.strip() for cell in line.strip().strip("|").split("|")]
        for line in text.splitlines() if line.lstrip().startswith("|")
    ]


def _table(text: str, header: list[str]) -> list[list[str]]:
    """Read rows only from the table with these column meanings."""
    for block in re.split(r"\n\s*\n", text):
        rows = _rows(block)
        if rows and rows[0] == header:
            return rows[2:]
    return []


def _mode_rows(root: Path, relative: str) -> list[list[str]]:
    header = (["使用场景", "数据来源", "RAG 服务", "LLM 服务"] if relative == READMES[0]
              else ["Use case", "Data source", "RAG service", "LLM service"])
    return _table(_read(root, relative), header)


def _read(root: Path, relative: str) -> str:
    return (root / relative).read_text(encoding="utf-8")


def check_api_registry(root: Path) -> list[str]:
    relative = "docs/api-contract.md"
    rows = _rows(_read(root, relative))
    return [
        f"{relative}: expected {operation} transport {transport}"
        for operation, transport in API_TRANSPORTS.items()
        if [row[-1] for row in rows if row[0] == f"`{operation}`"] != [transport]
    ]


def check_keyword_search(root: Path) -> list[str]:
    errors = []
    for relative, source, database, none in (
        ("README.md", "关键词搜索", "关系数据库", "无需"),
        ("README.en.md", "Keyword search", "Relational database", "None required"),
    ):
        rows = [row[1:] for row in _mode_rows(root, relative) if row[0] == source]
        if rows != [[database, none, none]]:
            errors.append(f"{relative}: keyword search must require neither RAG nor LLM")
    return errors


def check_ai_configuration(root: Path) -> list[str]:
    assets = json.loads(_read(root, "config/configuration-inventory.json"))["assets"]
    retired = {row["name"] for row in assets if row["lifecycle"] == "REMOVED"
               and row["name"].startswith("AI_")}
    errors = []
    for relative in (*CONFIG_DOCS, *READMES):
        text = _read(root, relative)
        # Legacy keys can be named in the one-time migration mapping, but not
        # presented as current settings in a deployment or README.
        runtime_text = text
        if relative == "docs/configuration.md":
            runtime_text = re.sub(
                r"(?ms)^### Upgrade from legacy AI environment settings\n.*?(?=^#{1,3} |\Z)",
                "", text,
            )
        for name in sorted(retired):
            if name in runtime_text:
                errors.append(f"{relative}: retired runtime setting {name}")
        if relative in CONFIG_DOCS:
            defaults = [row[1:2] for row in _rows(text) if row[0] == "DB `enabled`"]
            if defaults != [["`false`"]]:
                errors.append(f"{relative}: expected DB enabled default false")
            continue

        if relative == READMES[0]:
            header = ["设置", "配置入口", "默认值或来源"]
            admin = "管理员 · 系统管理 → AI 管理"
            expected = {
                "启用问答": [admin, "数据库 · `enabled=false`"],
                "模型参数": [admin, "OpenAI 兼容模型"],
                "模型访问密钥": [admin, "后端加密存储"],
                "外部 RAG Token": [admin, "后端加密存储"],
            }
        else:
            header = ["Setting", "Configured through", "Default or source"]
            admin = "Administrator · AI management"
            expected = {
                "Enable Ask AI": [admin, "Database · `enabled=false`"],
                "Model parameters": [admin, "OpenAI-compatible model"],
                "Model API key": [admin, "Encrypted by the backend"],
                "External RAG token": [admin, "Encrypted by the backend"],
            }
        rows = _table(text, header)
        for setting, values in expected.items():
            if [row[1:] for row in rows if row[0] == setting] != [values]:
                errors.append(f"{relative}: invalid AI configuration for {setting}")
    return errors


def check_product_scope(root: Path) -> list[str]:
    errors = []
    for relative, engine, sql, external, retired in (
        (READMES[0], r"不内置[^。\n]{0,30}推理[^。\n]{0,30}向量", r"不(?:生成|执行)[^。\n]{0,55}NL2SQL",
         r"可选[^。\n]{0,35}外部\s*(?:RAG|检索)", r"向量检索、Embedding 与 LLM 语义推荐"),
        (READMES[1], r"(?:does not (?:include|bundle)|no built-in)(?=[^.;\n]{0,60}inference)(?=[^.;\n]{0,75}vector)",
         r"(?:does not|never) execute[^.\n]{0,32}NL2SQL", r"optional external (?:retrieval|RAG)",
         r"(?:vector (?:search|retrieval)|embedding).{0,65}LLM.{0,32}out of scope"),
    ):
        text = _read(root, relative)
        for fact, pattern in (("inference engines", engine), ("NL2SQL", sql),
                              ("optional external retrieval", external)):
            if not re.search(pattern, text, re.I):
                errors.append(f"{relative}: missing scope boundary: {fact}")
        if re.search(retired, text, re.I):
            errors.append(f"{relative}: obsolete out-of-scope claim")
    return errors


def check_demo_modes(root: Path) -> list[str]:
    errors = []
    for relative, backend, rag, llm, mock, none in (
        (READMES[0], "DAP 后端", "可选", "在线问答", "前端内置数据（不调用后端）", "不调用"),
        (READMES[1], "DAP backend", "Optional", "Live Q&A", "Bundled frontend data (no backend calls)", "No calls"),
    ):
        text = _read(root, relative)
        rows = _mode_rows(root, relative)
        demos = [row[1:] for row in rows if "`remote`" in row[0] and "(https://data.overme.cn/)" in row[0]]
        if demos != [[backend, rag, llm]]:
            errors.append(f"{relative}: public demo must use Remote API on the DAP backend")
        previews = [row[1:] for row in rows if "`VITE_API_MODE=mock`" in row[0]]
        if previews != [[mock, none, none]]:
            errors.append(f"{relative}: static mock must call no backend, RAG or LLM")
        if re.search(r"静态 mock bundle|公网静态 Demo|public demo.{0,60}(?:static mock|mock bundle)", text, re.I):
            errors.append(f"{relative}: obsolete static public demo claim")
    static = _read(root, "docs/ai-ask-static-mock.md")
    if "VITE_API_MODE=mock" not in static or not re.search(r"不(?:会)?执行真实 AI[^。\n]*RAG[^。\n]*LLM", static):
        errors.append("docs/ai-ask-static-mock.md: missing static mock isolation contract")
    return errors


def check_public_docs_prose_contracts(repo_root: Path) -> list[str]:
    errors = []
    for check in (check_api_registry, check_keyword_search, check_ai_configuration, check_product_scope, check_demo_modes):
        try:
            errors.extend(check(repo_root))
        except (OSError, ValueError) as exc:
            errors.append(f"{check.__name__}: {exc}")
    return errors
