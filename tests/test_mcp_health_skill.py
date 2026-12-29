"""Check the read-only assessment skill against the published MCP tool schemas."""

import json
import re
import unittest
from pathlib import Path

from test_mcp_skill import error_codes


MCP = Path(__file__).resolve().parents[1] / "adapters/mcp"
SUMMARY, ISSUES, EVIDENCE = "get_health_summary", "list_health_issues", "get_health_evidence"
LINEAGE = "get_table_lineage"


class HealthSkillContract(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.skill = (MCP / "skills/dap-asset-health/SKILL.md").read_text(encoding="utf-8")
        tools = json.loads((MCP / "tools.json").read_text(encoding="utf-8"))
        cls.tools = {name: tools[name] for name in (SUMMARY, ISSUES, EVIDENCE, LINEAGE)}

    def test_only_reviewed_read_operations_and_parameters(self):
        rows = [line.strip("|").split("|") for line in self.skill.splitlines() if line.startswith("| `")]
        self.assertCountEqual([name.strip(" `") for name, _, _ in rows], self.tools)
        for name, required, optional in rows:
            tool = name.strip(" `")
            with self.subTest(tool=tool):
                inputs = self.tools[tool]["inputSchema"]
                self.assertCountEqual(re.findall(r"`(\w+)`", required), inputs["required"])
                self.assertCountEqual(re.findall(r"`(\w+)`", required + optional), inputs["properties"])
        errors = {code for tool in self.tools.values() for code in error_codes(tool["outputSchema"])}
        self.assertEqual(set(re.findall(r"`([A-Z][A-Z_]+)`", self.skill)), errors)

    def test_reviewed_scope_status_and_impact(self):
        terms = set(re.findall(r"`([\w.]+)`", self.skill))
        self.assertTrue({"catalog.health", "catalog.lineage"} <= terms)
        self.assertIn("reviewed_only", terms)
        required = {
            SUMMARY: "modules module status checked affected issues excluded unknown",
            ISSUES: "moduleStatus items page mode truncated nextCursor",
            EVIDENCE: "moduleStatus issue evidenceKind missingFields relatedRuleCodes impact downstreamCount truncated snapshotId",
        }
        for tool, fields in required.items():
            with self.subTest(tool=tool):
                models = [v["properties"] for v in self.tools[tool]["outputSchema"]["$defs"].values()]
                names = set().union(*models)
                self.assertLessEqual({"catalogId", "policyRevision", "observedAt", *fields.split()}, names)
                self.assertTrue(any(m.get("coverage", {}).get("const") == "reviewed_only" for m in models))
                for model in models:
                    for key in ("module", "status", "moduleStatus", "severity", "coverage", "evidenceKind"):
                        for value in model.get(key, {}).get("enum", []):
                            self.assertIn(value, terms)
                if tool == SUMMARY:
                    stats = next(m for m in models if "checked" in m)
                    for key in ("checked", "affected", "issues", "excluded", "unknown"):
                        self.assertIn({"type": "null"}, stats[key]["anyOf"])

    def test_bounded_paging_and_one_hop_lineage(self):
        limit = self.tools[ISSUES]["inputSchema"]["properties"]["limit"]
        self.assertIn(f"`limit={limit['default']:g}`", self.skill)
        self.assertIn(f"`{limit['minimum']:g}..{limit['maximum']:g}`", self.skill)
        graph = self.tools[LINEAGE]["inputSchema"]["properties"]
        for key, value in (("direction", "downstream"), ("level", "table")):
            self.assertIn(value, graph[key]["enum"])
            self.assertIn(f"`{key}={value}`", self.skill)
        for key, value in (("depth", 1), ("maxNodes", 15)):
            self.assertLessEqual(graph[key]["minimum"], value)
            self.assertLessEqual(value, graph[key]["maximum"])
            self.assertIn(f"`{key}={value}`", self.skill)
