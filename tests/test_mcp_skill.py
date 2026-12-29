"""Check the executable tool vocabulary of the metric evidence skill against the exported MCP contract."""
import json
import re
import unittest
from pathlib import Path


MCP = Path(__file__).resolve().parents[1] / "adapters/mcp"


def error_codes(schema):
    """OpenAPI has both reusable ErrorDetail definitions and inline per-status lineage errors."""
    if isinstance(schema, list):
        for node in schema:
            yield from error_codes(node)
    if isinstance(schema, dict):
        yield from schema.get("properties", {}).get("code", {}).get("enum", [])
        for node in schema.values():
            yield from error_codes(node)


class MetricEvidenceContract(unittest.TestCase):
    def test_skill_operations_parameters_and_failures(self):
        tools = json.loads((MCP / "tools.json").read_text(encoding="utf-8"))
        # This existing skill only requests the original four grants.
        metric_tools = {"search_assets", "get_table_schema", "get_metric_definition", "get_table_lineage"}
        self.assertEqual(set(tools), metric_tools | {
            "get_health_summary", "list_health_issues", "get_health_evidence",
            "submit_health_report", "submit_health_todos", "get_health_results",
        })
        tools = {name: tools[name] for name in metric_tools}
        skill = (MCP / "skills/dap-metric-evidence/SKILL.md").read_text(encoding="utf-8")
        rows = [line.strip("|").split("|") for line in skill.splitlines() if line.startswith("| `")]
        self.assertCountEqual([name.strip(" `") for name, _, _ in rows], tools.keys())
        for name, required, optional in rows:
            tool = name.strip(" `")
            with self.subTest(tool=tool):
                schema = tools[tool]["inputSchema"]
                inputs = schema["properties"]
                filters = [key for option in schema.get("anyOf", []) for key in option["required"]]
                self.assertCountEqual(re.findall(r"`(\w+)`", required), schema["required"] + filters)
                self.assertCountEqual(re.findall(r"`(\w+)`", required + optional), inputs.keys())
        errors = {code for tool in tools.values() for code in error_codes(tool["outputSchema"])}
        self.assertEqual(set(re.findall(r"`([A-Z][A-Z_]+)`", skill)), errors)
