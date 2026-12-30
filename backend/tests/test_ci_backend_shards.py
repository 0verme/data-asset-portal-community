"""Contracts for the full-suite backend partition and required CI checks."""

import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from textwrap import dedent
from unittest.mock import patch

import yaml

from scripts import ci_backend_shard as runner


ROOT = Path(__file__).resolve().parents[2]
WORKFLOW = ROOT / ".github/workflows/ci.yml"
ROUTE_FULL = "github.event_name != 'pull_request' || needs.repository-guard.outputs.docs_only != 'true'"


class BackendPartitionTests(unittest.TestCase):
    def test_partition_preserves_module_fixtures_order_and_conditional_skip(self):
        events = []

        class Fixture(unittest.TestCase):
            @classmethod
            def setUpClass(cls):
                events.append((cls.__module__, "setup"))

            @classmethod
            def tearDownClass(cls):
                events.append((cls.__module__, "teardown"))

            def test_first(self):
                events.append((self.__module__, "first"))

            def test_second(self):
                events.append((self.__module__, "second"))

            @unittest.skipIf(sys.version_info[:2] == (3, 13), "3.13 condition")
            def test_version(self):
                events.append((self.__module__, "version"))

        # A fake class per module, with nested vanilla suites as in discover().
        modules = {"a": "test_open_metric", "b": "test_open_catalog"}
        instances = {}
        for shard, module in modules.items():
            cls = type("Fixture", (Fixture,), {"__module__": module})
            instances[shard] = [cls(name) for name in ("test_first", "test_second", "test_version")]
        suite = unittest.TestSuite(unittest.TestSuite(cases) for cases in instances.values())
        batches, digest = runner.partition(suite)
        self.assertRegex(digest, r"^[a-f0-9]{64}$")
        self.assertEqual(runner.partition(suite)[1], digest)
        self.assertNotEqual(runner.partition(unittest.TestSuite(reversed(list(suite))))[1], digest)
        for shard, batch in batches.items():
            self.assertEqual(list(batch), instances[shard])
            module = modules[shard]
            # unittest module fixtures are looked up on the discovered module.
            from types import ModuleType

            fake = ModuleType(module)
            fake.setUpModule = lambda: events.append((module, "module setup"))
            fake.tearDownModule = lambda: events.append((module, "module teardown"))
            events.clear()
            with patch.dict(sys.modules, {module: fake}):
                result = batch.run(unittest.TestResult())
            self.assertTrue(result.wasSuccessful())
            skipped = sys.version_info[:2] == (3, 13)
            self.assertEqual([reason for _, reason in result.skipped], ["3.13 condition"] if skipped else [])
            order = ["module setup", "setup", "first", "second"]
            if not skipped:
                order.append("version")
            self.assertEqual(events, [(module, event) for event in order + ["teardown", "module teardown"]])

    def test_duplicate_empty_and_custom_suites_fail_closed(self):
        case = unittest.TestCase()

        class CustomSuite(unittest.TestSuite):
            pass

        for suite, message in (
            (unittest.TestSuite([case, case]), "Duplicate discovered test ID"),
            (unittest.TestSuite([case]), "Empty backend shard"),
            (CustomSuite(), "Unsupported discovery node"),
        ):
            with self.subTest(message=message), self.assertRaisesRegex(ValueError, message):
                runner.partition(suite)

    def test_cli_failure_and_discovery_error_cannot_emit_receipt(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            tests = root / "backend/tests"
            tests.mkdir(parents=True)
            out = root / "outputs"
            env = {**os.environ, "PYTHONPATH": str(ROOT), "GITHUB_OUTPUT": str(out)}

            def invoke(shard):
                return subprocess.run(
                    [sys.executable, "-m", "scripts.ci_backend_shard", "--shard", shard],
                    cwd=root, env=env, capture_output=True, text=True,
                )

            (tests / "test_open_metric.py").write_text(
                "import unittest\nclass T(unittest.TestCase):\n def test_fails(self): self.fail('expected')\n"
            )
            (tests / "test_open_catalog.py").write_text(
                dedent("""\
                    import gc
                    import unittest
                    import weakref

                    class T(unittest.TestCase):
                        def test_first(self):
                            type(self).previous = weakref.ref(self)

                        def test_second(self):
                            gc.collect()
                            self.assertIsNone(self.previous(), "completed test case still retained")
                """)
            )
            failed = invoke("a")
            self.assertNotEqual(failed.returncode, 0)
            self.assertIn("AssertionError: expected", failed.stderr)
            self.assertFalse(out.exists())
            success = invoke("b")
            self.assertEqual(success.returncode, 0, success.stderr)
            self.assertIn("Ran 2 tests", success.stderr)
            self.assertRegex(out.read_text(), r"^plan=[a-f0-9]{64}\n$")
            out.unlink()
            (tests / "test_open_metric.py").write_text("raise RuntimeError('broken discovery')\n")
            for shard in runner.SHARDS:
                broken = invoke(shard)
                self.assertNotEqual(broken.returncode, 0)
                self.assertIn("Backend discovery failed", broken.stderr)
                self.assertFalse(out.exists())


class BackendWorkflowTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.jobs = yaml.safe_load(WORKFLOW.read_text())["jobs"]

    def test_exact_jobs_routes_and_receipt_bindings(self):
        for version in ("3.11", "3.13"):
            with self.subTest(version=version):
                short = version.replace(".", "")
                prefix = f"backend-{short}"
                name = f"Backend / Python {version}"
                self.assertEqual([k for k, v in self.jobs.items() if v.get("name") == name], [f"backend-gate-{short}"])
                gate = self.jobs[f"backend-gate-{short}"]
                self.assertEqual(gate["if"], "always()")
                self.assertEqual(gate["needs"], ["repository-guard", f"{prefix}-a", f"{prefix}-b"])
                self.assertEqual(gate["env"]["PYTHON_VERSION"], version)
                self.assertEqual(gate["env"]["GUARD_RESULT"], "${{ needs.repository-guard.result }}")
                self.assertEqual(gate["env"]["DOCS_ONLY"], "${{ needs.repository-guard.outputs.docs_only }}")
                self.assertEqual(gate["env"]["EVENT_NAME"], "${{ github.event_name }}")
                for shard in runner.SHARDS:
                    job = self.jobs[f"{prefix}-{shard}"]
                    self.assertEqual(job["needs"], ["repository-guard"])
                    self.assertEqual(job["if"], ROUTE_FULL)
                    self.assertEqual(job["env"], {"PYTHON_VERSION": version, "SHARD": shard})
                    self.assertNotIn("continue-on-error", job)
                    self.assertEqual(job["outputs"], {"receipt": "${{ steps.receipt.outputs.receipt }}"})
                    steps = {step["id"]: step for step in job["steps"] if "id" in step}
                    self.assertEqual(steps["discovery"]["run"], 'python -m scripts.ci_backend_shard --shard "$SHARD"')
                    self.assertIs(job["steps"][-1], steps["receipt"])
                    self.assertEqual(steps["receipt"]["env"], {"PLAN": "${{ steps.discovery.outputs.plan }}"})
                    for step in steps.values():
                        self.assertNotIn("if", step)
                        self.assertNotIn("continue-on-error", step)
                    for key, field in (("RESULT", "result"), ("RECEIPT", "outputs.receipt")):
                        self.assertEqual(gate["env"][f"SHARD_{shard.upper()}_{key}"], f"${{{{ needs.{prefix}-{shard}.{field} }}}}")

    def test_postgres_jobs_are_isolated_and_preserve_the_full_seed_contract(self):
        gate = self.jobs["postgres"]
        self.assertEqual([k for k, j in self.jobs.items() if j["name"] == "PostgreSQL Integration"], ["postgres"])
        self.assertEqual(gate["needs"], ["repository-guard", "postgres-a", "postgres-b"])
        self.assertEqual(gate["if"], "always()")
        self.assertEqual(gate["env"]["PYTHON_VERSION"], "pg-3.13")
        self.assertEqual(gate["steps"], self.jobs["backend-gate-313"]["steps"])
        for key in ("EVENT_NAME", "DOCS_ONLY", "GUARD_RESULT"):
            self.assertEqual(gate["env"][key], self.jobs["backend-gate-313"]["env"][key])
        for shard in runner.SHARDS:
            job = self.jobs[f"postgres-{shard}"]
            self.assertEqual(job["needs"], ["repository-guard"])
            self.assertEqual(job["if"], ROUTE_FULL)
            self.assertEqual(job["services"]["postgres"]["image"], "postgres:16")
            self.assertEqual(job["env"], {"TEST_DATABASE_PROFILE": "pg_ci",
                                           "TEST_DATABASE_CONFIG_PATH": "/tmp/pg-ci-config.yaml", "SHARD": shard})
            self.assertNotIn("continue-on-error", job)
            self.assertEqual(job["outputs"], {"receipt": "${{ steps.receipt.outputs.receipt }}"})
            for key, field in (("RESULT", "result"), ("RECEIPT", "outputs.receipt")):
                self.assertEqual(gate["env"][f"SHARD_{shard.upper()}_{key}"],
                                 f"${{{{ needs.postgres-{shard}.{field} }}}}")
            steps = job["steps"]
            for step in steps:
                self.assertNotIn("continue-on-error", step)
                self.assertNotIn("if", step)
            self.assertEqual(steps[-1]["id"], "receipt")
            self.assertIn("pg-3.13/%s/%s", steps[-1]["run"])
            self.assertEqual(steps[-1]["env"]["PLAN"], "${{ steps.discovery.outputs.plan }}")
            self.assertEqual(steps[-3]["id"], "discovery")
            self.assertIn('python -m scripts.ci_backend_shard --shard "$SHARD"', steps[-3]["run"])
            self.assertIn('test -s "$TEST_DATABASE_CONFIG_PATH"', steps[-3]["run"])
            self.assertIn("assert_seed_rejected", steps[-2]["run"])
            setup = "\n".join(step.get("run", "") for step in steps[:-3])
            for command in ("schema_migrate.py apply", "schema_migrate.py verify", "schema_migrate.py head",
                            "seed_postgres.py", "repeat apply was not a no-op", "missing canonical repository tables"):
                self.assertIn(command, setup)
        self.assertEqual(self.jobs["postgres-a"]["steps"], self.jobs["postgres-b"]["steps"])

    def test_postgres_gate_requires_matching_integration_receipts(self):
        gate = self.jobs["postgres"]
        digest = "a" * 64
        valid = dict(EVENT_NAME="push", DOCS_ONLY="false", GUARD_RESULT="success",
                     PYTHON_VERSION=gate["env"]["PYTHON_VERSION"], SHARD_A_RESULT="success",
                     SHARD_B_RESULT="success", SHARD_A_RECEIPT=f"pg-3.13/a/{digest}",
                     SHARD_B_RECEIPT=f"pg-3.13/b/{digest}")
        cases = [
            ({}, True),
            (dict(SHARD_A_RESULT="failure"), False),
            (dict(SHARD_B_RESULT="cancelled"), False),
            (dict(SHARD_A_RECEIPT=""), False),
            (dict(SHARD_B_RECEIPT=valid["SHARD_A_RECEIPT"]), False),
            (dict(SHARD_B_RECEIPT=f"3.13/b/{digest}"), False),
            (dict(SHARD_B_RECEIPT=f"pg-3.13/b/{'b' * 64}"), False),
            (dict(EVENT_NAME="pull_request", DOCS_ONLY="true", SHARD_A_RESULT="skipped",
                  SHARD_B_RESULT="skipped", SHARD_A_RECEIPT="", SHARD_B_RECEIPT=""), True),
        ]
        for override, expected in cases:
            with self.subTest(override=override):
                result = subprocess.run(["bash", "-e", "-c", gate["steps"][0]["run"]],
                                        env={**os.environ, **valid, **override}, capture_output=True)
                self.assertEqual(result.returncode == 0, expected, result.stdout + result.stderr)

    def test_gate_blocks_failures_cancellation_missing_and_duplicate_shards(self):
        gate = self.jobs["backend-gate-311"]["steps"][0]["run"]
        digest = "c" * 64
        valid = dict(
            EVENT_NAME="pull_request", DOCS_ONLY="false", GUARD_RESULT="success", PYTHON_VERSION="3.11",
            SHARD_A_RESULT="success", SHARD_B_RESULT="success",
            SHARD_A_RECEIPT=f"3.11/a/{digest}", SHARD_B_RECEIPT=f"3.11/b/{digest}",
        )
        docs = dict(DOCS_ONLY="true", SHARD_A_RESULT="skipped", SHARD_B_RESULT="skipped",
                    SHARD_A_RECEIPT="", SHARD_B_RECEIPT="")
        cases = [
            ({}, True),
            (dict(EVENT_NAME="push", DOCS_ONLY="true"), True),
            (docs, True),
            ({**docs, "EVENT_NAME": "push"}, False),
            ({**docs, "DOCS_ONLY": ""}, False),
            ({**docs, "SHARD_A_RESULT": "cancelled"}, False),
            ({**docs, "SHARD_B_RESULT": "failure"}, False),
            ({**docs, "SHARD_B_RESULT": "success"}, False),
            (dict(SHARD_B_RECEIPT=""), False),
            (dict(SHARD_A_RECEIPT=""), False),
            (dict(SHARD_B_RECEIPT=valid["SHARD_A_RECEIPT"]), False),
            (dict(SHARD_B_RECEIPT=f"3.13/b/{digest}"), False),
            (dict(SHARD_B_RECEIPT=f"3.11/b/{'d' * 64}"), False),
        ]
        for key in ("GUARD_RESULT", "SHARD_A_RESULT", "SHARD_B_RESULT"):
            cases.extend(({key: status}, False) for status in ("failure", "cancelled", "skipped", ""))
        cases.extend(({**docs, "GUARD_RESULT": status}, False) for status in ("failure", "cancelled", "skipped", ""))
        for override, expected in cases:
            with self.subTest(override=override):
                result = subprocess.run(["bash", "-e", "-c", gate],
                                        env={**os.environ, **valid, **override}, capture_output=True, text=True)
                self.assertEqual(result.returncode == 0, expected, result.stdout + result.stderr)
