"""Portal-only credentials and non-secret settings must have a single atomic lifecycle."""
import os
import unittest
from unittest.mock import patch

from backend.app.services.ai_credentials import lookup, matches_rag_token
from backend.app.services.ai_llm_settings import get_effective_ai_llm_config
from backend.app.services.operation_log_service import operation_log_service
from backend.app.services.rag_search_service import rag_search_service
from backend.tests import test_ai_llm_daily_quota_api as fixtures


class CredentialTests(unittest.TestCase):
    root = "https://models.example.invalid"
    base = root + "/v1"
    llm = "/api/system/ai-llm-daily-quota"
    rag = "/api/system/rag-search-config"
    value = "synthetic-credential-for-storage-test"

    def setUp(self):
        self.f = fixtures.AiLlmDailyQuotaApiTests()
        self.addCleanup(self.f.doCleanups)
        self.f.setUp()
        self.conn = self.f.connection
        self.conn.execute("""INSERT INTO dwp.p_code_category
            (category_id,category_code,category_name,is_active) VALUES (9002,'RAG_SEARCH_CONFIG','RAG','N')""")
        self.conn.execute("""INSERT INTO dwp.p_code_item
            (item_id,category_code,item_code,item_name,item_value,is_active,ext_json)
            VALUES (9002,'RAG_SEARCH_CONFIG','DEFAULT','RAG','DEFAULT','N','{}')""")
        self.conn.commit()
        self.admin = self.enterContext(self.f._client({"system:param:read", "system:param:write"}))
        self.viewer = self.enterContext(self.f._client({"system:param:read"}))
        self.enterContext(patch.dict(os.environ, {
            "AI_LLM_API_KEY": "obsolete-llm",
            "RAG_SEARCH_SERVICE_TOKEN": "obsolete-rag",
            "AI_LLM_FORCE_DISABLED": "0",
        }))

    def put(self, path, code=200, **params):
        resp = self.admin.put(path, json=params)
        self.assertEqual(code, resp.status_code, resp.text)
        self.assertNotIn(self.value, resp.text)
        return resp.json().get("data")

    def ciphertext(self, kind):
        row = self.conn.execute("SELECT ciphertext FROM dwp.p_ai_credential WHERE kind=?", (kind,)).fetchone()
        return row[0] if row else None

    def test_saving_is_independent_from_activation_and_old_variables_stay_inert(self):
        self.assertFalse(self.put(self.llm, baseUrl=self.base, model="fixture")["apiKeyConfigured"])
        self.put(self.llm, 422, enabled=True)
        self.assertFalse(self.put(self.rag, retrievalMode="external", serviceUrl=self.root)["tokenConfigured"])
        self.put(self.rag, 422, enabled=True)
        for path, field, address in ((self.llm, "baseUrl", self.base), (self.rag, "serviceUrl", self.root)):
            self.assertEqual(403, self.viewer.put(path, json={field: address, "credential": self.value}).status_code)
            for value in ("", "bad key", "x" * 4097, True):
                self.put(path, 422, **{field: address, "credential": value})
            self.assertFalse(self.put(path, **{field: address, "credential": self.value})["enabled"])
            self.assertTrue(self.put(path, enabled=True)["enabled"])
            self.put(path, 422, credential=None)
            self.put(path, 422, **{field: "https://other.example.invalid"})
            self.assertNotIn(self.value, self.viewer.get(path).text)
        self.assertEqual(self.value, get_effective_ai_llm_config().api_key)
        self.assertTrue(rag_search_service.is_configured())
        self.assertTrue(matches_rag_token(self.value))
        self.assertEqual("", lookup("rag", self.base))
        self.assertNotEqual(self.ciphertext("llm"), self.ciphertext("rag"))
        for table in ("p_ai_credential", "p_code_item", "p_operation_log"):
            self.assertNotIn(self.value, repr(self.conn.execute(f"SELECT * FROM dwp.{table}").fetchall()))
        for path in (self.llm, self.rag):
            self.put(path, enabled=False)
            self.put(path, credential=None)
        self.assertIsNone(get_effective_ai_llm_config())
        self.assertFalse(rag_search_service.is_configured())
        self.assertFalse(matches_rag_token(self.value))

    def test_replacement_tampering_and_root_rotation(self):
        self.put(self.llm, baseUrl=self.base, credential=self.value, model="fixture")
        self.put(self.llm, 422, model=self.value)
        first = self.ciphertext("llm")
        self.put(self.llm, baseUrl=self.base, credential=self.value)
        self.assertNotEqual(first, self.ciphertext("llm"))
        with patch.dict(os.environ, {"APP_SECRET_KEY": "different-root"}):
            self.assertFalse(self.admin.get(self.llm).json()["data"]["apiKeyConfigured"])
            self.assertIsNone(get_effective_ai_llm_config())
        self.assertEqual(self.value, lookup("llm", self.base))
        self.conn.execute("UPDATE dwp.p_ai_credential SET ciphertext=?", (first[:-6] + "AAAAAA",))
        self.conn.commit()
        self.assertFalse(lookup("llm", self.base))
        self.put(self.llm, baseUrl=self.base, credential="replacement")
        self.assertEqual("replacement", lookup("llm", self.base))

    def test_required_audit_failure_rolls_back_credentials_and_preferences(self):
        self.put(self.llm, baseUrl=self.base, model="before", credential=self.value)
        first = self.ciphertext("llm")
        with patch.object(operation_log_service, "record_required_audit", side_effect=RuntimeError("test rollback")):
            with self.assertRaises(RuntimeError):
                self.f.service.update_ai_llm_daily_quota(dict(
                    baseUrl=self.base, credential="replacement", model="after",
                ))
        self.assertEqual(first, self.ciphertext("llm"))
        self.assertEqual("before", get_effective_ai_llm_config().model)
