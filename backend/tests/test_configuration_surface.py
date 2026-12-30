import importlib.util
import json
import re
import subprocess
import sys
from pathlib import Path
import unittest


ROOT = Path(__file__).resolve().parents[2]


class ConfigurationSurfaceTests(unittest.TestCase):
    def test_registered_assets_match_deployment_and_build_entries(self):
        subprocess.run([sys.executable, str(ROOT / "scripts/configuration_inventory.py")],
                       cwd=ROOT, check=True)

    def test_configuration_drift_is_rejected(self):
        # Load the checker without changing backend discovery paths.
        spec = importlib.util.spec_from_file_location("inventory", ROOT / "scripts/configuration_inventory.py")
        inventory = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(inventory)
        data = json.loads((ROOT / inventory.REGISTRY).read_text(encoding="utf-8"))
        assets = inventory.validate(data)
        for path, code in [
            ("backend/app/settings.py", 'os.getenv("APP_NEW_INPUT")'),
            ("backend/app/settings.py", 'os.getenv("AI_ASK_ENABLED")'),
            ("backend/scripts/migrate_ai_llm_env.py", 'os.getenv("AI_LLM_MODEL")'),
            ("backend/app/settings.py", 'os.environ["FLASK_SECRET_KEY"]'),
            ("backend/app/settings.py", 'os.getenv("AI_LLM_API_KEY")'),
            ("backend/scripts/migrate_ai_llm_env.py", 'os.getenv("RAG_SEARCH_SERVICE_TOKEN")'),
            ("backend/app/db/facade.py", 'def other(): return os.getenv("ASSET_AUTH_DB_PROFILE")'),
            ("backend/app/service.py", 'from app.db.facade import AUTH_PROFILE_ENV as selector\nos.getenv(selector)'),
            ("frontend/vite.config.js", 'env.DAP_NEW_BUILD_FLAG'),
            ("frontend/src/auth.ts", 'import.meta.env?.["VITE_NEW_MODE"]'),
            ("scripts/start.sh", 'echo "${ASSET_NEW_INPUT}"'),
        ]:
            with self.subTest(path=path, code=code), self.assertRaises(ValueError):
                inventory.check_reads(path, code, assets)
        for change in [{"name": "VITE_SECRET_KEY", "secret": True}, {"requirement": "sometimes"},
                       {"lifecycle": "TYPO"}, {"scope": "?"}, {"required_when": " "}]:
            with self.subTest(change=change), self.assertRaises(ValueError):
                inventory.validate(dict(data, assets=[dict(data["assets"][0], **change), *data["assets"][1:]]))
        with self.assertRaisesRegex(ValueError, "duplicate asset"):
            inventory.validate(dict(data, assets=[*data["assets"], data["assets"][0]]))

    def test_compose_inputs_and_secret_wiring(self):
        import yaml

        source = (ROOT / "compose.yaml").read_text(encoding="utf-8")
        compose = yaml.safe_load(source)
        rows = json.loads((ROOT / "config/configuration-inventory.json").read_text(encoding="utf-8"))["assets"]
        inputs = {row["name"]: row for row in rows if row["scope"] == "Docker Compose"}
        secret_inputs = {
            "postgres_password": "DAP_POSTGRES_PASSWORD",
            "dap_db_password": "DAP_DB_PASSWORD",
            "dap_session_key": "DAP_SESSION_KEY",
        }
        self.assertEqual(compose["secrets"], {key: {"environment": name} for key, name in secret_inputs.items()})
        self.assertEqual({name for name, row in inputs.items() if row["secret"]}, set(secret_inputs.values()))
        self.assertEqual(set(inputs), set(secret_inputs.values()) | set(re.findall(r"\$\{(DAP_\w+)", source)))
        services = compose["services"]
        self.assertCountEqual(services["db"]["secrets"], ["postgres_password", "dap_db_password"])
        self.assertCountEqual(services["backend"]["secrets"], ["dap_db_password", "dap_session_key"])
        self.assertNotIn("secrets", services["web"])
        for service in services.values():
            self.assertFalse(set(secret_inputs.values()) & service.get("environment", {}).keys())
        self.assertNotIn("ports", services["db"])
        self.assertNotIn("ports", services["backend"])
        self.assertEqual(services["backend"]["environment"]["ASSET_TRUST_PROXY_HEADERS"], "true")
        nginx = (ROOT / "deploy/compose/nginx.conf").read_text(encoding="utf-8")
        self.assertEqual(re.findall(r"proxy_set_header\s+X-Forwarded-For\s+([^;]+);", nginx), ["$remote_addr"])
        self.assertNotIn("set_real_ip_from", nginx)
        entrypoint = (ROOT / "deploy/compose/backend.sh").read_text(encoding="utf-8")
        self.assertLess(entrypoint.index("schema_migrate apply"), entrypoint.index("schema_migrate verify"))
        self.assertLess(entrypoint.index("schema_migrate verify"), entrypoint.index("exec python -m uvicorn"))
        self.assertIn("--no-proxy-headers", entrypoint)
        self.assertEqual(services["web"]["ports"], ["127.0.0.1:${DAP_HTTP_PORT:-8080}:8080"])
        self.assertEqual(services["backend"]["environment"]["APP_ENV"], "${DAP_APP_ENV:-development}")
        self.assertEqual(services["backend"]["environment"]["PUBLIC_CATALOG_PROFILE"], "disabled")

    def test_registered_operational_fields_match_the_demo_baseline(self):
        from backend.app.contracts.ai_llm_quota import AiAskLlmConfigUpdate
        from backend.app.contracts.rag_search import RagSearchConfigUpdate
        from backend.app.services.branding_service import DEFAULT_BRANDING_CONFIG
        from deploy.demo.personal_overrides import HOMEPAGE_FIELDS, RECOMMENDATION_FIELDS

        rows = json.loads((ROOT / "config/configuration-inventory.json").read_text(encoding="utf-8"))["assets"]
        actual = {row["name"] for row in rows if row["kind"] == "后台字段"}
        brand_fields = {
            f"branding.{section}.{key}"
            for section, values in DEFAULT_BRANDING_CONFIG.items()
            for key in values
            if key != "quick_demo_login_enabled"
        }
        expected = {
            *brand_fields,
            "ai.llm.credential", "rag.credential",  # write-only, outside stored preferences
            *(f"ai.llm.{key}" for key in AiAskLlmConfigUpdate.model_json_schema()["properties"]),
            *(f"rag.{key}" for key in RagSearchConfigUpdate.model_json_schema()["properties"]),
            *(f"homepage.{key}" for key in (*HOMEPAGE_FIELDS, *RECOMMENDATION_FIELDS)),
        }
        self.assertEqual(actual, expected)
        secret_fields = {row["name"] for row in rows if row["kind"] == "后台字段" and row["secret"]}
        self.assertEqual({"ai.llm.credential", "rag.credential"}, secret_fields)

    def test_deployment_template_contains_core_only(self):
        template = (ROOT / "backend/.env.example").read_text(encoding="utf-8")
        for removed in (
            "ASSET_ADMIN_USER",
            "ASSET_ADMIN_PASSWORD",
            "ASSET_ADMIN_DISPLAY_NAME",
            "ASSET_AUTH_DB_PROFILE",
            "ASSET_RUNTIME_PROFILE",
            "TEST_DATABASE_PROFILE",
            "FLASK_SECRET_KEY",
            "FLASK_ENV",
            "FLASK_DEBUG",
            "FLASK_CORS_ORIGINS",
            "FLASK_MAX_CONTENT_LENGTH_MB",
        ):
            self.assertNotIn(removed, template)
        self.assertIn("APP_SECRET_KEY", template)
        self.assertIn("ASSET_DB_PROFILE", template)
        # Relative cwd-dependent path must not be the active default assignment.
        self.assertNotRegex(template, r"(?m)^ASSET_DB_CONFIG_PATH=backend/")

    def test_advanced_document_preserves_database_and_runtime_contracts(self):
        documentation = (ROOT / "docs/configuration.md").read_text(encoding="utf-8")
        for value in (
            "ASSET_DB_PASSWORD",
            "ASSET_DB_JAR_PATH",
            "TEST_DATABASE_PROFILE",
            "database.example.yaml",
            "database.community.yaml",
            "APP_*",
            "ASSET_AUTH_DB_PROFILE",
            "FLASK_SECRET_KEY",
            "HMAC-SHA256",
        ):
            self.assertIn(value, documentation)

    def test_mock_credentials_remain_discoverable_and_aligned(self):
        auth_ts = (ROOT / "frontend/src/auth.ts").read_text(encoding="utf-8")
        frontend_env = (ROOT / "frontend/.env.example").read_text(encoding="utf-8")
        readme = (ROOT / "README.md").read_text(encoding="utf-8")
        self.assertNotIn("VITE_MOCK_AUTH_PASSWORD", auth_ts)
        self.assertIn("123456", auth_ts)
        self.assertNotIn("community-demo-password", auth_ts)
        self.assertNotIn("VITE_MOCK_AUTH_PASSWORD", frontend_env)
        self.assertIn("admin / 123456", frontend_env)
        self.assertNotIn("community-demo-password", frontend_env)
        self.assertIn("admin` / `123456`", readme)
        self.assertNotIn("community-demo-password", readme)
        self.assertNotIn("the demo credentials configured by the mock demo", readme)


if __name__ == "__main__":
    unittest.main()
