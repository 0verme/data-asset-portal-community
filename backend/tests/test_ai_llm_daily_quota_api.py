from __future__ import annotations

import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch

from fastapi.testclient import TestClient

from backend.app.application import Identity
from backend.app.authorization.core import AuthorizationService, AuthorizationSubject
from backend.app.db.sqlite_adapter import connect
from backend.app.fastapi_app import create_fastapi_app
from backend.app.migrations.schema import initialize
from backend.app.services.ai_llm_daily_quota import current_business_date
from backend.app.services.ai_llm_provider import get_effective_ai_llm_config
from backend.app.services.system_management_service import SystemManagementService


class AiLlmDailyQuotaApiTests(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory(prefix="ai-llm-daily-quota-api-")
        self.addCleanup(self.temp_dir.cleanup)
        root = Path(self.temp_dir.name)
        self.database = root / "system.sqlite"
        self.config_path = root / "database.yaml"
        self.config_path.write_text(
            "profiles:\n"
            "  primary:\n"
            "    type: sqlite\n"
            f"    database: '{self.database.as_posix()}'\n",
            encoding="utf-8",
        )
        self.environment = patch.dict(os.environ, {
            "ASSET_DB_CONFIG_PATH": str(self.config_path),
            "ASSET_DB_PROFILE": "primary",
            "APP_SECRET_KEY": "synthetic-root-for-credential-tests",
        }, clear=False)
        self.environment.start()
        self.addCleanup(self.environment.stop)
        config = {"type": "sqlite", "database": str(self.database)}
        self.connection = connect(config)
        self.addCleanup(self.connection.close)
        self.assertTrue(initialize(self.connection, config, "sqlite"))
        self.connection.execute(
            "INSERT INTO dwp.p_code_category "
            "(category_id, category_code, category_name, category_desc, display_order, "
            "is_active, created_by, updated_by) "
            "VALUES (9001, 'AI_LLM_QUOTA_CONFIG', 'AI 问答配置', 'Reserved', 999, 'N', 'system', 'system')"
        )
        self.connection.execute(
            "INSERT INTO dwp.p_code_item "
            "(item_id, category_code, item_code, item_name, item_value, item_desc, "
            "display_order, is_active, created_by, updated_by) "
            "VALUES (9001, 'AI_LLM_QUOTA_CONFIG', 'AI_LLM_DAILY_LIMIT', '每日 AI 问答上限', '50', 'Global', 1, 'N', 'system', 'system')"
        )
        self.connection.execute(
            "INSERT INTO dwp.p_ai_llm_daily_usage (scope_key, business_date, used_count) "
            "VALUES ('GLOBAL', ?, 4)",
            (current_business_date().isoformat(),),
        )
        self.connection.commit()
        self.service = SystemManagementService()

    def _client(self, permissions):
        repository = MagicMock()
        repository.get_subject.return_value = AuthorizationSubject("quota-admin", "admin")
        repository.get_permissions.return_value = set(permissions)
        authorization = AuthorizationService(repository)
        return TestClient(create_fastapi_app(
            identity_resolver=lambda _request: Identity("quota-admin", "admin", "Quota Admin"),
            authorization_service_instance=authorization,
            system_management_service_instance=self.service,
        ))

    def test_read_and_update_use_system_permissions_and_required_operation_audit(self):
        client = self._client({"system:param:read", "system:param:write"})
        current = client.get("/api/system/ai-llm-daily-quota")
        self.assertEqual(200, current.status_code, current.text)
        self.assertEqual(50, current.json()["data"]["dailyLimit"])
        self.assertEqual(4, current.json()["data"]["used"])
        self.assertEqual("Asia/Shanghai", current.json()["data"]["timezone"])

        updated = client.put("/api/system/ai-llm-daily-quota", json={"dailyLimit": 17})
        self.assertEqual(200, updated.status_code, updated.text)
        self.assertEqual(17, updated.json()["data"]["dailyLimit"])
        self.assertEqual(4, updated.json()["data"]["used"])
        setting = self.connection.execute(
            "SELECT item_value FROM dwp.p_code_item WHERE item_code = 'AI_LLM_DAILY_LIMIT'"
        ).fetchone()
        audit = self.connection.execute(
            "SELECT module_name, operation_object, request_params FROM dwp.p_operation_log "
            "ORDER BY id DESC LIMIT 1"
        ).fetchone()
        self.assertEqual(("17",), setting)
        self.assertEqual("系统配置", audit[0])
        self.assertEqual("AI_LLM_DAILY_LIMIT", audit[1])
        self.assertIn('"dailyLimit": 17', audit[2])
        self.assertNotIn("secret", audit[2].lower())

    def test_read_only_permission_cannot_update_and_generic_dictionary_hides_reserved_config(self):
        client = self._client({"system:param:read"})
        denied = client.put("/api/system/ai-llm-daily-quota", json={"indicatorDevelopmentEnabled": True, "dailyLimit": 70})
        self.assertEqual(403, denied.status_code, denied.text)
        self.assertEqual([], self.service.get_param_dicts(category_code="AI_LLM_QUOTA_CONFIG"))
        self.assertEqual([], [
            item for item in self.service.get_param_dict_categories()
            if item["code"] == "AI_LLM_QUOTA_CONFIG"
        ])
        value = self.connection.execute(
            "SELECT item_value FROM dwp.p_code_item WHERE item_code = 'AI_LLM_DAILY_LIMIT'"
        ).fetchone()
        self.assertEqual(("50",), value)

    def test_child_switch_defaults_off_until_migrated_or_explicitly_saved(self):
        url = "/api/system/ai-llm-daily-quota"
        client = self._client({"system:param:read", "system:param:write"})
        env_name = "AI_INDICATOR_DEVELOPMENT_ENABLED"
        with patch.dict(os.environ):
            os.environ.pop(env_name, None)
            self.assertFalse(client.get(url).json()["data"]["indicatorDevelopmentEnabled"])
            legacy = {"enabled": True, "baseUrl": "https://example.invalid", "model": "fixture",
                      "maxTokens": 1000, "timeoutMs": 5000, "disableThinking": True}
            self.connection.execute(
                "UPDATE dwp.p_code_item SET ext_json = ? WHERE item_code = 'AI_LLM_DAILY_LIMIT'",
                (json.dumps(legacy),),
            )
            self.connection.commit()
            self.assertEqual(200, client.put(url, json={"baseUrl": legacy["baseUrl"], "credential": "test-key"}).status_code)
            with patch.dict(os.environ, {env_name: "true"}):
                updated = client.put(url, json={"dailyLimit": 42, "timeoutMs": 5000})
                self.assertEqual(updated.status_code, 200, updated.text)
                self.assertFalse(updated.json()["data"]["indicatorDevelopmentEnabled"])
                self.assertFalse(get_effective_ai_llm_config().indicator_development_enabled)
                from backend.scripts.migrate_ai_llm_env import migrate
                self.assertEqual(["indicatorDevelopmentEnabled"], migrate(apply=True))
                self.assertTrue(get_effective_ai_llm_config().indicator_development_enabled)
                for enabled in (True, False):
                    self.assertEqual(client.put(url, json={"indicatorDevelopmentEnabled": enabled}).status_code, 200)
                    # Old clients send all the original fields and omit the child.
                    self.assertEqual(client.put(url, json=legacy).status_code, 200)
                    fresh_read = SystemManagementService().get_ai_llm_daily_quota()
                    self.assertEqual(fresh_read["indicatorDevelopmentEnabled"], enabled)
                    self.assertEqual({k: fresh_read[k] for k in legacy}, legacy)
                    self.assertEqual(fresh_read["dailyLimit"], 42)
                    self.assertEqual(get_effective_ai_llm_config().indicator_development_enabled, enabled)
            for invalid in ("false", None, 1):
                self.assertEqual(client.put(url, json={"indicatorDevelopmentEnabled": invalid}).status_code, 422)

    def test_migration_backfills_only_the_missing_child_without_a_bound_key(self):
        from backend.scripts.migrate_ai_llm_env import MigrationError, migrate

        client = self._client({"system:param:read", "system:param:write"})
        for enabled, child_enabled in ((True, True), (True, False), (False, True)):
            saved = {
                "enabled": enabled, "baseUrl": "https://example.invalid", "model": "fixture",
                "maxTokens": 1000, "timeoutMs": 5000, "disableThinking": False,
            }
            child = "AI_INDICATOR_DEVELOPMENT_ENABLED"
            with self.subTest(enabled=enabled, child=child_enabled), patch.dict(os.environ, {
                "AI_ASK_ENABLED": str(not enabled), child: str(child_enabled),
                "AI_LLM_MODEL": "other", "AI_LLM_DISABLE_THINKING": "true",
                "AI_LLM_API_KEY": "ignored-legacy-test-value",
            }):
                self.connection.execute(
                    "UPDATE dwp.p_code_item SET ext_json = ? WHERE item_code = 'AI_LLM_DAILY_LIMIT'",
                    (json.dumps(saved),),
                )
                self.connection.commit()
                if enabled:
                    # The public endpoint cannot opt into the CLI-only backfill.
                    for extra in ({}, {"backfill_missing_child": True}):
                        response = client.put("/api/system/ai-llm-daily-quota", json={
                            "indicatorDevelopmentEnabled": True, **extra,
                        })
                        self.assertEqual(422, response.status_code, response.text)
                self.assertEqual(["indicatorDevelopmentEnabled"], migrate())
                with self.assertRaises(MigrationError):
                    migrate(verify=True)
                self.assertEqual(["indicatorDevelopmentEnabled"], migrate(apply=True))
                os.environ[child] = str(not child_enabled)
                self.assertEqual([], migrate(apply=True))
                self.assertEqual([], migrate(verify=True))
                raw = self.connection.execute(
                    "SELECT ext_json FROM dwp.p_code_item WHERE item_code = 'AI_LLM_DAILY_LIMIT'"
                ).fetchone()[0]
                self.assertEqual(saved | {"indicatorDevelopmentEnabled": child_enabled}, json.loads(raw))
                self.assertIsNone(get_effective_ai_llm_config())
                self.assertEqual({"enabled": False}, client.get("/api/ai/status").json())
                self.assertEqual(4, self.service.get_ai_llm_daily_quota()["used"])

    def test_legacy_environment_is_an_explicit_idempotent_migration(self):
        from backend.scripts.migrate_ai_llm_env import MigrationError, migrate

        legacy = {
            "AI_ASK_ENABLED": "true", "AI_INDICATOR_DEVELOPMENT_ENABLED": "true",
            "AI_LLM_BASE_URL": "http://127.0.0.1:18000/v1/", "AI_LLM_MODEL": "fixture",
            "AI_LLM_TIMEOUT_MS": "5000", "AI_LLM_MAX_TOKENS": "512",
            "AI_LLM_DISABLE_THINKING": "false",
        }
        with patch.dict(os.environ, {**legacy, "AI_LLM_API_KEY": "synthetic-key"}):
            self.assertIsNone(get_effective_ai_llm_config())
            self.assertEqual(7, len(migrate()))
            with self.assertRaises(MigrationError):
                migrate(verify=True)
            self.assertEqual(7, len(migrate(apply=True)))
            self.assertEqual([], migrate(verify=True))
            self.assertFalse(self.service.get_ai_llm_daily_quota()["enabled"])
            with patch.dict(os.environ, {"AI_ASK_ENABLED": "false", "AI_LLM_MODEL": "different"}):
                self.assertEqual([], migrate(apply=True))
            for name in legacy:
                del os.environ[name]
            self.assertIsNone(get_effective_ai_llm_config())
            self.service.update_ai_llm_daily_quota({
                "enabled": True, "baseUrl": legacy["AI_LLM_BASE_URL"], "credential": "synthetic-key",
            })
            effective = get_effective_ai_llm_config()
            self.assertTrue(effective.enabled)
            self.assertTrue(effective.indicator_development_enabled)
            self.assertEqual("fixture", effective.model)
            self.assertEqual("http://127.0.0.1:18000/v1", effective.base_url)
            self.assertEqual(5000, effective.timeout_ms)
            self.assertEqual(512, effective.max_tokens)
            self.assertFalse(effective.disable_thinking)
        raw = self.connection.execute(
            "SELECT ext_json FROM dwp.p_code_item WHERE item_code = 'AI_LLM_DAILY_LIMIT'"
        ).fetchone()[0]
        self.assertNotIn("synthetic-key", raw)

    def test_migration_refuses_invalid_inputs_without_changing_quota(self):
        from backend.scripts.migrate_ai_llm_env import MigrationError, migrate

        for values in (
            {"AI_LLM_BASE_URL": "http://remote.example.invalid"},
            {"AI_LLM_BASE_URL": "https://example.invalid/v1?key=untrusted"},
            {"AI_LLM_TIMEOUT_MS": "60001"},
            {"AI_ASK_ENABLED": "typo"},
        ):
            with self.subTest(values=values), patch.dict(os.environ, values):
                with self.assertRaises(MigrationError):
                    migrate(apply=True)
        self.assertIsNone(self.connection.execute(
            "SELECT ext_json FROM dwp.p_code_item WHERE item_code = 'AI_LLM_DAILY_LIMIT'"
        ).fetchone()[0])
        self.assertEqual(4, self.service.get_ai_llm_daily_quota()["used"])

    def test_missing_row_is_seeded_and_corruption_is_never_replaced(self):
        from backend.app.services.ai_llm_daily_quota import StoredLLMConfigInvalid, daily_llm_quota_service
        from backend.scripts.migrate_ai_llm_env import migrate

        self.connection.execute("DELETE FROM dwp.p_code_item WHERE item_code = 'AI_LLM_DAILY_LIMIT'")
        self.connection.commit()
        with patch.dict(os.environ, {"AI_ASK_ENABLED": "false"}):
            self.assertEqual(["enabled"], migrate(apply=True))
            self.assertEqual([], migrate(apply=True))
            source, stored = daily_llm_quota_service.read_stored_llm_config()
            self.assertEqual("legacy", source)
            self.assertFalse(stored.enabled)
            self.connection.execute("UPDATE dwp.p_code_item SET ext_json='{}' WHERE item_code='AI_LLM_DAILY_LIMIT'")
            self.connection.commit()
            with self.assertRaises(StoredLLMConfigInvalid):
                migrate(apply=True)

    def test_invalid_limits_are_rejected_without_mutation(self):
        client = self._client({"system:param:read", "system:param:write"})
        for invalid in (0, -1, True, "1.5", 2_147_483_648):
            with self.subTest(value=invalid):
                response = client.put("/api/system/ai-llm-daily-quota", json={"dailyLimit": invalid})
                self.assertEqual(422, response.status_code, response.text)
        value = self.connection.execute(
            "SELECT item_value FROM dwp.p_code_item WHERE item_code = 'AI_LLM_DAILY_LIMIT'"
        ).fetchone()
        self.assertEqual(("50",), value)
        audits = self.connection.execute(
            "SELECT COUNT(*) FROM dwp.p_operation_log WHERE operation_object = 'AI_LLM_DAILY_LIMIT'"
        ).fetchone()[0]
        self.assertEqual(0, audits)

    def test_llm_settings_persist_hot_reload_and_keep_api_key_server_only(self):
        client = self._client({"system:param:read", "system:param:write"})
        with patch.dict(os.environ, {"AI_LLM_API_KEY": "ignored-legacy-test-value"}, clear=False):
            initial = client.get("/api/system/ai-llm-daily-quota")
            self.assertEqual(200, initial.status_code, initial.text)
            data = initial.json()["data"]
            self.assertFalse(data["enabled"])
            self.assertFalse(data["apiKeyConfigured"])
            self.assertEqual(30000, data["timeoutMs"])
            self.assertEqual(3072, data["maxTokens"])
            self.assertFalse(data["disableThinking"])

            # An environment variable cannot enable an unconfigured provider.
            missing_key = client.put("/api/system/ai-llm-daily-quota", json={
                "enabled": True,
                "baseUrl": "https://llm.example.invalid/v1",
                "model": "deepseek-chat",
            })
            self.assertEqual(422, missing_key.status_code, missing_key.text)

        # Reject legacy and ambiguous aliases.
        for secret_field in ("apiKey", "api_key", "token", "authorization"):
            with self.subTest(secret_field=secret_field):
                rejected = client.put("/api/system/ai-llm-daily-quota", json={
                    "dailyLimit": 50,
                    secret_field: "sk-must-not-be-accepted",
                })
                self.assertEqual(422, rejected.status_code, rejected.text)

        # Reject non-loopback HTTP baseUrl.
        bad_url = client.put("/api/system/ai-llm-daily-quota", json={
            "baseUrl": "http://llm.example.invalid:8000/v1",
        })
        self.assertEqual(422, bad_url.status_code, bad_url.text)

        # Save the write-only credential, with an unrelated old variable still present.
        with patch.dict(os.environ, {"AI_LLM_API_KEY": "ignored-legacy-test-value"}, clear=False):
            updated = client.put("/api/system/ai-llm-daily-quota", json={
                "dailyLimit": 88,
                "credential": "sk-test-secret-value",
                "enabled": True,
                "baseUrl": "https://llm.example.invalid/v1/",
                "model": "deepseek-chat",
                "timeoutMs": 15000,
                "maxTokens": 2048,
                "disableThinking": True,
            })
            self.assertEqual(200, updated.status_code, updated.text)
            body = updated.json()["data"]
            self.assertTrue(body["enabled"])
            self.assertEqual("https://llm.example.invalid/v1", body["baseUrl"])
            self.assertEqual("deepseek-chat", body["model"])
            self.assertEqual(15000, body["timeoutMs"])
            self.assertEqual(2048, body["maxTokens"])
            self.assertTrue(body["disableThinking"])
            self.assertEqual(88, body["dailyLimit"])
            self.assertTrue(body["apiKeyConfigured"])
            self.assertNotIn("sk-test-secret-value", updated.text)

            # Hot-reload check: runtime config reflects DB changes immediately.
            effective = get_effective_ai_llm_config()
            self.assertIsNotNone(effective)
            assert effective is not None
            self.assertTrue(effective.enabled)
            self.assertEqual("https://llm.example.invalid/v1", effective.base_url)
            self.assertEqual("deepseek-chat", effective.model)
            self.assertEqual(15000, effective.timeout_ms)
            self.assertEqual(2048, effective.max_tokens)
            self.assertTrue(effective.disable_thinking)
            self.assertEqual("sk-test-secret-value", effective.api_key)

            # Disabling in DB overrides AI_ASK_ENABLED=true in env immediately.
            with patch.dict(os.environ, {"AI_ASK_ENABLED": "true"}, clear=False):
                disabled = client.put("/api/system/ai-llm-daily-quota", json={"enabled": False})
                self.assertEqual(200, disabled.status_code, disabled.text)
                effective_after = get_effective_ai_llm_config()
                self.assertIsNotNone(effective_after)
                assert effective_after is not None
                self.assertFalse(effective_after.enabled)

        # Secret never persisted in ext_json or audit log.
        stored_ext = self.connection.execute(
            "SELECT ext_json FROM dwp.p_code_item WHERE item_code = 'AI_LLM_DAILY_LIMIT'"
        ).fetchone()[0]
        self.assertNotIn("sk-test-secret-value", str(stored_ext))
        audit_row = self.connection.execute(
            "SELECT request_params FROM dwp.p_operation_log ORDER BY id DESC LIMIT 1"
        ).fetchone()[0]
        self.assertNotIn("sk-test-secret-value", str(audit_row))


if __name__ == "__main__":
    unittest.main()
