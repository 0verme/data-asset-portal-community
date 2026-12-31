"""P3 backend route permission and direct API bypass tests."""

# pyright: reportMissingImports=false

from __future__ import annotations

import unittest
from unittest.mock import MagicMock

from fastapi.routing import APIRoute
from fastapi.testclient import TestClient

from backend.app.application.identity import Identity
from backend.app.authorization.core import (
    AuthorizationDecision,
    AuthorizationService,
    AuthorizationSubject,
)
from backend.app.fastapi_app import create_fastapi_app


class RoutePermissionInventoryTests(unittest.TestCase):
    PUBLIC_GETS = {
        "/api/capabilities",
        "/api/portal/stats",
        "/api/portal/readiness",
        "/api/search",
        "/api/search/hot-keywords",
        "/api/search/recommendations",
        "/api/ai/status",
        "/api/assets/references/tables",
        "/api/assets/references/fields",
        "/api/assets/tables",
        "/api/assets/tables/{table_name}",
        "/api/assets/tables/{table_name}/catalog",
        "/api/assets/{asset_id}/catalog",
        "/api/assets/tables/{table_name}/fields",
        "/api/assets/tables/{table_name}/ddl",
        "/api/assets/{asset_id}",
        "/api/assets/{asset_id}/fields",
        "/api/assets/{asset_id}/ddl",
        "/api/assets/domains",
        "/api/assets/layers",
        "/api/field-mappings/source-systems",
        "/api/field-mappings/stats",
        "/api/field-mappings/fields",
        "/api/field-mappings/tables",
        "/api/lineage/bootstrap",
        "/api/lineage/assets",
        "/api/lineage/subgraph",
        "/api/lineage/impact",
        "/api/lineage/audit/current",
        "/api/lineage/audit/issues",
        "/api/lineage/audit/issues/{stable_key}",
        "/api/lineage/coverage/current",
        "/api/lineage/reconciliation/current",
        "/api/lineage/reconciliation/rows",
        "/api/lineage/reconciliation/overlay",
        "/api/lineage/reconciliation/relations/{relation_id}",

        "/api/lineage/initial-view",
        "/api/roots",
        "/api/roots/_page",
        "/api/roots/_abbreviations",
        "/api/roots/_lookup",
        "/api/roots/categories",
        "/api/roots/{abbr}",
        "/api/indicators",
        "/api/indicators/dimensions",
        "/api/indicators/references/items",
        "/api/indicators/{indicator_id}",
        "/api/indicators/{indicator_id}/detail",
        "/api/indicator-path/tree",
        "/api/reports",
        "/api/reports/{report_code}",
        "/api/reports/{report_code}/detail",
        "/api/api-assets",
        "/api/api-assets/page",
        "/api/api-assets/downstream-systems",
        "/api/api-assets/systems",
        "/api/api-assets/{api_code}",
        "/api/manual-code-tables",
        "/api/manual-code-tables/page",
        "/api/manual-code-tables/export",
        "/api/manual-code-tables/{table_id}",
        "/api/manual-code-tables/{table_id}/items/page",
        "/api/manual-code-tables/{table_id}/items/{item_id}",
        "/api/upstreams/systems",
        "/api/upstreams/systems/{system_id}",
        "/api/push/systems",
        "/api/push/systems/{system_id}",
        "/api/system/menus",
        "/api/system/public-config",
    }

    EXPECTED = {
        ("GET", "/api/governance-todos"): "governance_todo:read",
        ("GET", "/api/governance-todos/reports"): "metadata:read",
        ("GET", "/api/governance-todos/reports/{report_id}"): "metadata:read",
        ("GET", "/api/governance-todos/{todo_id}"): "governance_todo:read",
        ("GET", "/api/governance-todos/{todo_id}/history"): "governance_todo:read",
        ("GET", "/api/governance-todos/assets"): "governance_todo:read",
        ("GET", "/api/governance-todos/assignees"): "governance_todo:read",
        ("GET", "/api/governance-todos/export"): "governance_todo:export:read",
        ("POST", "/api/governance-todos"): "governance_todo:write",
        ("PUT", "/api/governance-todos/{todo_id}"): "governance_todo:write",
        ("POST", "/api/governance-todos/{todo_id}/actions"): "governance_todo:read",
        ("POST", "/api/governance-todos/batch"): "governance_todo:write",
        ("POST", "/api/assets/tables"): "asset:write",
        ("PUT", "/api/assets/tables/{table_name}"): "asset:write",
        ("PUT", "/api/assets/{asset_id}"): "asset:write",
        ("PUT", "/api/assets/{asset_id}/fields"): "asset:write",
        ("DELETE", "/api/assets/{asset_id}"): "asset:write",
        ("POST", "/api/roots"): "root:write",
        ("POST", "/api/indicators"): "indicator:write",
        ("POST", "/api/reports"): "report:write",
        ("GET", "/api/reports/options"): "report:write",
        ("GET", "/api/reports/references/values"): "report:write",
        ("POST", "/api/api-assets"): "api_asset:write",
        (
            "GET",
            "/api/upstreams/systems/{system_id}/admin-detail",
        ): "upstream:read",
        ("POST", "/api/upstreams/systems"): "upstream:write",
        ("GET", "/api/upstreams/options"): "upstream:write",
        (
            "GET",
            "/api/push/systems/{system_id}/admin-detail",
        ): "push:read",
        ("POST", "/api/push/systems"): "push:write",
        ("PUT", "/api/push/systems/{system_id}/metadata"): "push:write",
        ("GET", "/api/push/options"): "push:write",
        ("GET", "/api/push/system-id"): "push:write",
        ("POST", "/api/manual-code-tables"): "code_table:write",
        ("POST", "/api/manual-code-tables/{table_id}/items"): "code_table:write",
        ("PUT", "/api/manual-code-tables/{table_id}/items/{item_id}"): "code_table:write",
        ("PATCH", "/api/manual-code-tables/{table_id}/items/{item_id}/status"): "code_table:write",
        ("DELETE", "/api/manual-code-tables/{table_id}/items/{item_id}"): "code_table:write",
        ("POST", "/api/field-mappings/import"): "field_mapping:write",
        (
            "POST",
            "/api/metadata/assets/ingestions",
        ): "metadata:write",
        (
            "POST",
            "/api/metadata/assets:bulk-upsert",
        ): "metadata:write",
        (
            "POST",
            "/api/metadata/lineage/ingestions",
        ): "metadata:write",
        (
            "POST",
            "/api/metadata/lineage:snapshots",
        ): "metadata:write",
        (
            "GET",
            "/api/metadata/ingestions/{ingestion_id}",
        ): "metadata:read",
        ("GET", "/api/operation-logs"): (
            "operation_log:all:read",
            "operation_log:read",
        ),
        ("GET", "/api/operation-logs/{log_id}"): (
            "operation_log:all:read",
            "operation_log:read",
        ),
        ("GET", "/api/system/users"): "system:user:read",
        ("GET", "/api/system/users/page"): "system:user:read",
        ("POST", "/api/system/users"): "system:user:write",
        ("PATCH", "/api/system/users/{username}/role"): "system:user:write",
        ("GET", "/api/system/permissions"): "system:role:read",
        ("GET", "/api/system/roles"): "system:role:read",
        ("GET", "/api/system/roles/page"): "system:role:read",
        ("GET", "/api/system/roles/options"): "system:role:read",
        ("POST", "/api/system/roles"): "system:role:write",
        ("PUT", "/api/system/roles/{role_code}"): "system:role:write",
        ("DELETE", "/api/system/roles/{role_code}"): "system:role:write",
        ("POST", "/api/system/menus"): "system:menu:write",
        ("GET", "/api/system/menus/page"): "system:menu:read",
        ("GET", "/api/system/param-dicts"): "system:param:read",
        ("GET", "/api/system/param-dicts/page"): "system:param:read",
        ("POST", "/api/system/param-dicts"): "system:param:write",
        ("GET", "/api/system/branding-config"): "system:param:read",
        ("PUT", "/api/system/branding-config"): "system:param:write",
        ("POST", "/api/system/branding-config/reset"): "system:param:write",
        ("POST", "/api/system/branding-config/assets/{kind}"): "system:param:write",
        ("GET", "/api/system/ai-llm-daily-quota"): "system:param:read",
        ("PUT", "/api/system/ai-llm-daily-quota"): "system:param:write",
        ("POST", "/api/system/ai-llm-daily-quota/test"): "system:param:write",
        ("POST", "/api/system/rag-search-config/test"): "system:param:write",
        ("GET", "/api/system/rag-search-config"): "system:param:read",
        ("PUT", "/api/system/rag-search-config"): "system:param:write",
        ("GET", "/api/system/rag-search-config/diagnostics"): "system:param:read",
        ("GET", "/api/system/search-hot-keywords"): "system:param:read",
        ("POST", "/api/system/search-hot-keywords"): "system:param:write",
        ("POST", "/api/system/search-hot-keywords/restore-defaults"): "system:param:write",
        ("GET", "/api/system/search-hot-keywords/groups"): "system:param:read",
        ("PUT", "/api/system/search-hot-keywords/groups"): "system:param:write",
        ("PUT", "/api/system/search-hot-keywords/{item_id}"): "system:param:write",
        ("PATCH", "/api/system/search-hot-keywords/{item_id}/status"): "system:param:write",
        ("DELETE", "/api/system/search-hot-keywords/{item_id}"): "system:param:write",
    }

    @staticmethod
    def _concrete_path(path: str) -> str:
        return "/".join(
            "contract-value" if segment.startswith("{") else segment
            for segment in path.split("/")
        )

    @staticmethod
    def _denying_authorization_service() -> MagicMock:
        subject = AuthorizationSubject("contract-user", "contract-role")
        service = MagicMock(spec=AuthorizationService)
        service.repository = MagicMock()
        authenticated = AuthorizationDecision(
            authenticated=True,
            allowed=True,
            subject=subject,
            reason="authenticated",
        )
        service.authenticate.return_value = authenticated

        def deny(_identity, permission, *, authentication=None):
            return AuthorizationDecision(
                authenticated=True,
                allowed=False,
                permission=permission,
                subject=subject,
                reason="missing_permission",
            )

        service.authorize.side_effect = deny
        return service

    def test_sensitive_routes_are_registered_with_the_declared_permission(self):
        authorization = self._denying_authorization_service()
        app = create_fastapi_app(
            identity_resolver=lambda _request: Identity(
                "contract-role", "contract-user", "Contract"
            ),
            authorization_service_instance=authorization,
        )
        client = TestClient(app)

        for (method, path), permission in self.EXPECTED.items():
            with self.subTest(route=(method, path)):
                # Hidden compatibility aliases are intentionally omitted from
                # OpenAPI, so the request below is the registration check for
                # those routes as well as the permission check for every route.
                payload = None if method in {"GET", "HEAD", "OPTIONS"} else {}
                response = client.request(
                    method,
                    self._concrete_path(path),
                    json=payload,
                )
                self.assertEqual(403, response.status_code)
                self.assertEqual("FORBIDDEN", response.json()["error"]["code"])
                expected_permissions = (
                    permission
                    if isinstance(permission, tuple)
                    else (permission,)
                )
                checked_permissions = tuple(
                    call.args[1] for call in authorization.authorize.call_args_list
                )
                self.assertEqual(expected_permissions, checked_permissions)
                authorization.authorize.reset_mock()

    def test_only_non_public_routes_require_authentication_by_default(self):
        app = create_fastapi_app(identity_resolver=lambda _request: None)
        client = TestClient(app)
        explicit_auth = {
            ("POST", "/api/auth/login"),
            ("GET", "/api/auth/me"),
            ("POST", "/api/auth/logout"),
            ("GET", "/api/capabilities"),
            ("GET", "/api/version"),
            ("GET", "/api/public-catalog/config"),
            ("POST", "/api/ai/ask"),
            ("POST", "/api/ai/ask/progress"),
            ("POST", "/api/ai/ask/stream"),
        }
        for path, operations in app.openapi()["paths"].items():
            for method in operations:
                if method == "parameters":
                    continue
                key = (method.upper(), path)
                if key in explicit_auth or (
                    method.upper() == "GET" and path in self.PUBLIC_GETS
                ):
                    continue
                with self.subTest(route=key):
                    payload = None if method in {"get", "head", "options"} else {}
                    response = client.request(
                        method.upper(),
                        self._concrete_path(path),
                        json=payload,
                    )
                    self.assertEqual(401, response.status_code, response.text)
                    self.assertEqual("UNAUTHORIZED", response.json()["error"]["code"])

    def test_public_catalog_gets_do_not_carry_authentication_guard(self):
        app = create_fastapi_app(identity_resolver=lambda _request: None)
        routes = {
            route.path: route
            for wrapper in app.routes
            for route in getattr(
                getattr(wrapper, "original_router", None), "routes", []
            )
            if isinstance(route, APIRoute) and "GET" in (route.methods or ())
        }
        for path in self.PUBLIC_GETS:
            with self.subTest(path=path):
                self.assertIn(path, routes)
                dependency_names = {
                    getattr(dependency.call, "__name__", "")
                    for dependency in routes[path].dependant.dependencies
                }
                self.assertNotIn("require_authenticated", dependency_names)

    def test_ordinary_business_reads_are_registered(self):
        registered = {
            (method.upper(), path)
            for path, operations in create_fastapi_app(
                identity_resolver=lambda _request: None
            )
            .openapi()["paths"]
            .items()
            for method in operations
            if method != "parameters"
        }
        ordinary_reads = {
            ("GET", "/api/assets/tables"),
            ("GET", "/api/indicators"),
            ("GET", "/api/search"),
            ("GET", "/api/search/hot-keywords"),
            ("GET", "/api/lineage/bootstrap"),
            ("GET", "/api/field-mappings/fields"),
            ("GET", "/api/system/menus"),
        }
        for key in ordinary_reads:
            with self.subTest(route=key):
                self.assertIn(key, registered)


class DirectApiBypassTests(unittest.TestCase):
    def test_missing_permission_returns_403_before_mutation_service(self):
        current_identity: Identity | None = Identity(
            "indicator-maintainer", "custom-user", "Custom"
        )
        repository = MagicMock()
        repository.get_subject.return_value = AuthorizationSubject(
            "custom-user", "indicator-maintainer"
        )
        repository.get_permissions.return_value = {"indicator:read"}
        service = AuthorizationService(repository)
        indicator_service = MagicMock()
        indicator_service.get_indicators.return_value = []

        app = create_fastapi_app(
            identity_resolver=lambda _request: current_identity,
            authorization_service_instance=service,
            indicator_service_instance=indicator_service,
        )
        client = TestClient(app)

        forbidden = client.post("/api/indicators", json={})
        self.assertEqual(403, forbidden.status_code)
        indicator_service.create_indicator.assert_not_called()

        authenticated_read = client.get("/api/indicators")
        self.assertEqual(200, authenticated_read.status_code)
        self.assertEqual([], authenticated_read.json()["items"])

        current_identity = None
        anonymous_read = client.get("/api/indicators")
        self.assertEqual(200, anonymous_read.status_code)
        self.assertEqual([], anonymous_read.json()["items"])
        anonymous_mutation = client.post("/api/indicators", json={})
        self.assertEqual(401, anonymous_mutation.status_code)

    def test_operation_log_routes_scope_maintainer_to_self_and_allow_global_audit_permission(self):
        current_identity: Identity | None = Identity("maintainer", "devp", "业务维护员")
        current_permissions: set[str] = {"operation_log:read"}
        repository = MagicMock()
        repository.get_subject.side_effect = lambda identity: AuthorizationSubject(
            identity.user or "",
            identity.role,
        )
        repository.get_permissions.side_effect = lambda _role: set(current_permissions)
        service = AuthorizationService(repository)
        op_service = MagicMock()
        op_service.get_logs.return_value = {"items": [], "total": 0}
        op_service.get_log_detail.return_value = {"id": 1, "userId": "devp"}

        app = create_fastapi_app(
            identity_resolver=lambda _request: current_identity,
            authorization_service_instance=service,
            operation_log_service_instance=op_service,
        )
        client = TestClient(app)

        # Maintainer with only operation_log:read is strictly scoped to own userId.
        own_list = client.get("/api/operation-logs")
        self.assertEqual(200, own_list.status_code)
        self.assertEqual("devp", op_service.get_logs.call_args.kwargs["scoped_user_id"])

        own_detail = client.get("/api/operation-logs/1")
        self.assertEqual(200, own_detail.status_code)
        self.assertEqual("devp", op_service.get_log_detail.call_args.kwargs["scoped_user_id"])

        # Role with operation_log:all:read (even without operation_log:read) reads all logs.
        op_service.reset_mock()
        current_identity = Identity("auditor", "audit-bot", "审计员")
        current_permissions = {"operation_log:all:read"}

        all_list = client.get("/api/operation-logs")
        self.assertEqual(200, all_list.status_code)
        self.assertIsNone(op_service.get_logs.call_args.kwargs["scoped_user_id"])

        all_detail = client.get("/api/operation-logs/1")
        self.assertEqual(200, all_detail.status_code)
        self.assertIsNone(op_service.get_log_detail.call_args.kwargs["scoped_user_id"])

        # Role with neither permission receives 403 without hitting the service.
        op_service.reset_mock()
        current_permissions = {"indicator:write"}
        denied_list = client.get("/api/operation-logs")
        self.assertEqual(403, denied_list.status_code)
        denied_detail = client.get("/api/operation-logs/1")
        self.assertEqual(403, denied_detail.status_code)
        op_service.get_logs.assert_not_called()
        op_service.get_log_detail.assert_not_called()


if __name__ == "__main__":
    unittest.main()
