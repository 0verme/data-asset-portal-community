from __future__ import annotations

import json
import unittest
from unittest.mock import MagicMock, patch

from backend.app.services.system_management_service import (
    RagConfigConflictError,
    SystemDataSourceError,
    SystemManagementService,
    SystemValidationError,
)


class RagSearchConfigStorageTests(unittest.TestCase):
    def _inactive_update(self):
        return {
            "enabled": False,
            "serviceUrl": "",
            "strategy": "keyword",
            "topK": 5,
            "timeoutMs": 2000,
        }

    def test_update_refuses_to_write_when_reserved_category_is_active(self):
        service = SystemManagementService()
        service._core_fetch = MagicMock(return_value=[{
            "item_id": 1,
            "item_active": "N",
            "category_active": "Y",
        }])
        service._core_execute = MagicMock(return_value=1)

        with self.assertRaises(SystemDataSourceError):
            service.update_rag_search_config(self._inactive_update())

        service._core_execute.assert_not_called()

    def test_update_refuses_to_write_when_reserved_item_is_active(self):
        service = SystemManagementService()
        service._core_fetch = MagicMock(return_value=[{
            "item_id": 1,
            "item_active": "Y",
            "category_active": "N",
        }])
        service._core_execute = MagicMock(return_value=1)

        with self.assertRaises(SystemDataSourceError):
            service.update_rag_search_config(self._inactive_update())

        service._core_execute.assert_not_called()

    def test_browser_supplied_token_is_rejected_before_any_database_write(self):
        service = SystemManagementService()
        service._core_fetch = MagicMock()
        service._core_execute = MagicMock(return_value=1)

        with self.assertRaises(SystemValidationError):
            service.update_rag_search_config({
                **self._inactive_update(),
                "serviceToken": "never-store-this-browser-token",
            })

        service._core_fetch.assert_not_called()
        service._core_execute.assert_not_called()

    def test_public_config_only_reports_server_secret_presence(self):
        service = SystemManagementService()
        service._core_fetch = MagicMock(return_value=[])
        with patch("backend.app.services.ai_credentials.lookup", return_value="server-only-secret"):
            public = service.get_rag_search_config_public()

        self.assertFalse(public["enabled"])
        self.assertTrue(public["tokenConfigured"])
        self.assertNotIn("serviceToken", public)
        self.assertNotIn("token", public)
        self.assertNotIn("server-only-secret", str(public))

    def test_reserved_configuration_update_does_not_persist_secret_material(self):
        service = SystemManagementService()
        legacy_config = {
            "enabled": True,
            "serviceUrl": "https://rag.example.invalid",
            "strategy": "keyword",
            "topK": 3,
            "timeoutMs": 3000,
        }
        updated_config = {**legacy_config, "strategy": "hybrid"}
        service._core_fetch = MagicMock(side_effect=[
            [{
                "item_id": 7, "ext_json": json.dumps(legacy_config),
                "item_active": "N",
                "category_active": "N",
            }],
            [{
                "ext_json": json.dumps(updated_config),
                "item_active": "N",
                "category_active": "N",
            }],
        ])
        service._core_execute = MagicMock(return_value=1)
        from backend.app.services import system_management_service as module

        with patch.object(module.operation_log_service, "audit") as audit:
            audit.return_value.__enter__.return_value = MagicMock()
            audit.return_value.__exit__.return_value = False
            with patch("backend.app.services.ai_credentials.lookup", return_value="server-only-secret"):
                public = service.update_rag_search_config({
                    "enabled": True,
                    "strategy": "hybrid",
                })

        statement = service._core_execute.call_args.args[0][0]
        stored_values = statement.compile().params
        stored_json = next(value for key, value in stored_values.items() if key.startswith("ext_json"))
        stored_config = json.loads(stored_json)
        self.assertNotIn("server-only-secret", str(stored_json))
        self.assertNotIn("serviceToken", str(stored_json))
        self.assertNotIn("retrievalMode", stored_config)
        self.assertEqual("https://rag.example.invalid", stored_config["serviceUrl"])
        self.assertEqual(3, stored_config["topK"])
        self.assertEqual("external", public["retrievalMode"])
        self.assertTrue(public["tokenConfigured"])

    def test_stored_hybrid_is_read_only_until_an_explicit_migration(self):
        service = SystemManagementService()
        saved = {**self._inactive_update(), "retrievalMode": "hybrid", "strategy": "hybrid"}
        migrated = {**saved, "retrievalMode": "local", "requireIndexProof": True}
        row = {"item_id": 7, "item_active": "N", "category_active": "N"}
        for current, patch_data, expected in [
            (saved, {"topK": 3}, {**saved, "topK": 3}),
            (saved, {"retrievalMode": "local"}, migrated),
            (saved, {"retrievalMode": "external"}, {**migrated, "retrievalMode": "external"}),
            (migrated, {"retrievalMode": "external"}, {**migrated, "retrievalMode": "external"}),
        ]:
            with self.subTest(patch=patch_data, case=current["retrievalMode"]):
                service._core_fetch = MagicMock(side_effect=[
                    [{**row, "ext_json": json.dumps(current)}],
                    [{**row, "ext_json": json.dumps(expected)}],
                ])
                service._core_execute = MagicMock(return_value=1)
                with patch("backend.app.services.system_management_service.operation_log_service.audit"):
                    public = service.update_rag_search_config(patch_data)
                params = service._core_execute.call_args.args[0][0].compile().params
                self.assertEqual(expected, json.loads(params["ext_json"]))
                self.assertEqual(patch_data.get("retrievalMode", "local"), public["retrievalMode"])
                self.assertEqual("retrievalMode" not in patch_data, public.get("legacyHybrid", False))
                self.assertTrue(public["requireIndexProof"])
                self.assertEqual("hybrid", public["strategy"])
                self.assertFalse(public["enabled"])

    def test_enabled_legacy_migration_checks_proposed_endpoint_and_preserves_failed_row(self):
        service = SystemManagementService()
        saved = {**self._inactive_update(), "enabled": True, "retrievalMode": "hybrid",
                 "serviceUrl": "https://old.example.invalid"}
        row = {"item_id": 7, "item_active": "N", "category_active": "N", "ext_json": json.dumps(saved)}
        service._core_fetch = MagicMock(return_value=[row])
        service._core_execute = MagicMock(return_value=1)
        change = {"retrievalMode": "external", "serviceUrl": saved["serviceUrl"]}
        with patch("backend.app.services.ai_credentials.lookup", return_value="server-only-secret"):
            public = service.get_rag_search_config_public()
            self.assertEqual("external", public["retrievalMode"])
            self.assertTrue(public["legacyHybrid"] and public["requireIndexProof"])
            service._core_execute.assert_not_called()
            for reason in ("scope_policy_mismatch", "index_review_required", "index_coverage_incomplete"):
                check = MagicMock(return_value=reason)
                with self.subTest(reason=reason), self.assertRaisesRegex(SystemValidationError, "管理员"):
                    service.update_rag_search_config(change, check_migration=check)
                proposed = check.call_args.args[0]
                self.assertEqual(change["serviceUrl"], proposed.service_url)
                self.assertTrue(proposed.require_index_proof and proposed.enabled)
            with self.assertRaises(SystemValidationError):
                service.update_rag_search_config(change)
            service._core_execute.assert_not_called()
            with patch("backend.app.services.system_management_service.operation_log_service.audit"):
                service.update_rag_search_config(change, check_migration=lambda _: None)
            params = service._core_execute.call_args.args[0][0].compile().params
            self.assertEqual({**saved, **change, "requireIndexProof": True}, json.loads(params["ext_json"]))

    def test_admin_cannot_reenable_hybrid_or_drop_migrated_proof(self):
        service = SystemManagementService()
        service._core_execute = MagicMock(return_value=1)
        for mode in ("local", "external", "hybrid"):
            service._core_fetch = MagicMock(return_value=[{
                "item_id": 7, "item_active": "N", "category_active": "N",
                "ext_json": json.dumps({**self._inactive_update(), "retrievalMode": mode, "requireIndexProof": True}),
            }])
            for payload in ({"retrievalMode": "hybrid"}, {"retrieval_mode": "hybrid"},
                            {"requireIndexProof": False}, {"require_index_proof": False}):
                with self.subTest(mode=mode, payload=payload), self.assertRaises(SystemValidationError):
                    service.update_rag_search_config(payload)
        service._core_execute.assert_not_called()

    def test_partial_update_requires_the_same_raw_row_or_reports_conflict(self):
        raw = json.dumps({**self._inactive_update(), "retrievalMode": "hybrid"}, indent=2)
        service = SystemManagementService()
        service._core_fetch = MagicMock(return_value=[{
            "item_id": 7, "item_active": "N", "category_active": "N", "ext_json": raw,
        }])
        service._core_execute = MagicMock(return_value=0)
        with patch("backend.app.services.system_management_service.operation_log_service.audit"):
            with self.assertRaises(RagConfigConflictError):
                service.update_rag_search_config({"topK": 7})
        statement = service._core_execute.call_args.args[0][0]
        self.assertIn(raw, statement.whereclause.compile().params.values())
        service._core_fetch.assert_called_once()
        service._core_execute.assert_called_once()

    def test_explicit_local_mode_can_run_without_external_url_or_token(self):
        service = SystemManagementService()
        local_config = {
            "enabled": True,
            "retrievalMode": "local",
            "serviceUrl": "",
            "strategy": "auto",
            "topK": 5,
            "timeoutMs": 2000,
        }
        legacy_config = {
            "enabled": True,
            "serviceUrl": "https://rag.example.invalid",
            "strategy": "hybrid",
            "topK": 4,
            "timeoutMs": 3000,
        }
        local_config.update({key: value for key, value in legacy_config.items() if key != "enabled"})
        service._core_fetch = MagicMock(side_effect=[
            [{
                "item_id": 8, "ext_json": json.dumps(legacy_config),
                "item_active": "N",
                "category_active": "N",
            }],
            [{
                "ext_json": json.dumps(local_config),
                "item_active": "N",
                "category_active": "N",
            }],
        ])
        service._core_execute = MagicMock(return_value=1)
        from backend.app.services import system_management_service as module

        with patch.object(module.operation_log_service, "audit") as audit:
            audit.return_value.__enter__.return_value = MagicMock()
            audit.return_value.__exit__.return_value = False
            with patch.object(module.ai_credentials, "lookup", return_value=""):
                public = service.update_rag_search_config({
                    "enabled": True,
                    "retrievalMode": "local",
                })

        stored_values = service._core_execute.call_args.args[0][0].compile().params
        stored_json = next(value for key, value in stored_values.items() if key.startswith("ext_json"))
        stored_config = json.loads(stored_json)
        self.assertEqual("local", stored_config["retrievalMode"])
        self.assertEqual("https://rag.example.invalid", stored_config["serviceUrl"])
        self.assertTrue(public["enabled"])
        self.assertEqual("local", public["retrievalMode"])
        self.assertEqual("https://rag.example.invalid", public["serviceUrl"])
        self.assertFalse(public["tokenConfigured"])


if __name__ == "__main__":
    unittest.main()
