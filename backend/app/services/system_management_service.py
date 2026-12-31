# Copyright 2025 Jearhe
#
# Licensed under the Apache License, Version 2.0 (the "License");
# you may not use this file except in compliance with the License.
# You may obtain a copy of the License at
#
#     http://www.apache.org/licenses/LICENSE-2.0
#
# Unless required by applicable law or agreed to in writing, software
# distributed under the License is distributed on an "AS IS" BASIS,
# WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
# See the License for the specific language governing permissions and
# limitations under the License.

# pyright: reportMissingImports=false

from __future__ import annotations

import json
import os
import re
import unicodedata
from datetime import datetime

# pi-lens-ignore: python-hallucinated-import
from pydantic import ValidationError
from sqlalchemy import case, delete, func, insert, or_, select, update

from ..application import AuditActorMixin, actor_aware
from ..contracts.parameter_dictionary import PORTAL_PARAM_CATEGORIES, RESERVED_PARAM_CATEGORY_CODES
from ..contracts.rag_search import (
    DEFAULT_RAG_SEARCH_CONFIG,
    RagSearchConfig,
    RagSearchConfigUpdate,
    RagSearchConfigView,
    resolve_retrieval_mode,
)
from ..contracts.ai_llm_quota import (
    AI_LLM_DAILY_LIMIT_CODE,
    AI_LLM_QUOTA_CATEGORY_CODE,
    AiAskLlmConfigUpdate,
    AiAskLlmStoredConfig,
    parse_daily_limit,
)
from ..authorization import permissions as permission_contract
from ..db.service import CoreAccess
from . import ai_credentials
from ..db.tables import (
    account_activity,
    admin_user,
    code_category,
    code_item,
    menu_table,
    rbac_role,
    rbac_role_permission,
)
from ..utils.catalog_id import decimal_catalog_id
from .auth_service import build_password_hash, new_session_version
from .portal_categories import category_payload, headers, ownership_check, portal_categories
from .write_conflicts import ConcurrentWriteError, key_write, resolve_write_conflicts
from .role_options import ENABLED_ROLE_FLAGS, role_options_statement
from .governance_todos import sync_assignee
from .ai_llm_daily_quota import DailyLLMQuotaUnavailable, StoredLLMConfigInvalid, daily_llm_quota_service
from .ai_llm_settings import ResolvedLLMSettings, resolve_llm_settings
from .common_code_service import common_code_service
from .operation_log_service import (
    OPERATION_TYPE_CREATE,
    OPERATION_TYPE_DELETE,
    OPERATION_TYPE_DISABLE,
    OPERATION_TYPE_ENABLE,
    OPERATION_TYPE_RESET_PASSWORD,
    OPERATION_TYPE_UPDATE,
    operation_log_service,
)

USER_STATUSES = {"enabled", "disabled"}
ROLE_STATUSES = {"enabled", "disabled"}
DICT_STATUSES = {"enabled", "disabled"}
MENU_STATUSES = {"enabled", "disabled"}
MENU_NAV_PLACEMENTS = {"primary", "more"}
MAX_USERNAME_LENGTH = 64
DICT_CODE_RE = re.compile(r"^[A-Za-z][A-Za-z0-9_]{0,63}$")
MENU_CODE_RE = re.compile(r"^[A-Za-z][A-Za-z0-9_-]{1,31}$")
ROLE_CODE_RE = re.compile(r"^[a-z][a-z0-9_-]{0,63}$")


def _reviewed_indicator_installation():
    from .indicator_admission import directory, managed
    from ..settings import get_indicator_search_dir
    return bool(get_indicator_search_dir()) and managed(directory())


def _rotate_session_version():
    # Rotate without fetching any credential state in the directory queries.
    candidate = new_session_version()
    return case(
        (admin_user.c.session_version == candidate, 1 if candidate != 1 else 2),
        else_=candidate,
    )


class SystemManagementError(Exception):
    code = "SYSTEM_MANAGEMENT_ERROR"

    def __init__(self, message: str, details=None):
        self.message = message
        self.details = details
        super().__init__(message)

    def to_dict(self):
        data = {"code": self.code, "message": self.message}
        if self.details is not None:
            data["details"] = self.details
        return data


class SystemValidationError(SystemManagementError):
    code = "SYSTEM_VALIDATION_FAILED"


class RagConfigConflictError(SystemManagementError):
    code = "RAG_CONFIG_CONFLICT"


class SystemDataSourceError(SystemManagementError):
    code = "SYSTEM_DATA_SOURCE_ERROR"


class SystemUserNotFoundError(SystemManagementError):
    code = "SYSTEM_USER_NOT_FOUND"


class SystemUserAlreadyExistsError(SystemManagementError):
    code = "SYSTEM_USER_ALREADY_EXISTS"


class SystemRoleNotFoundError(SystemManagementError):
    code = "SYSTEM_ROLE_NOT_FOUND"


class SystemRoleAlreadyExistsError(SystemManagementError):
    code = "SYSTEM_ROLE_ALREADY_EXISTS"


class SystemRoleProtectedError(SystemManagementError):
    code = "SYSTEM_ROLE_PROTECTED"


class SystemRoleAssignedError(SystemManagementError):
    code = "SYSTEM_ROLE_ASSIGNED"


class ParamDictNotFoundError(SystemManagementError):
    code = "PARAM_DICT_NOT_FOUND"


class ParamDictAlreadyExistsError(SystemManagementError):
    code = "PARAM_DICT_ALREADY_EXISTS"


class ParamCategoryNotFoundError(SystemManagementError):
    code = "PARAM_CATEGORY_NOT_FOUND"


class MenuNotFoundError(SystemManagementError):
    code = "MENU_NOT_FOUND"


class MenuAlreadyExistsError(SystemManagementError):
    code = "MENU_ALREADY_EXISTS"


class SystemManagementService(AuditActorMixin):
    def __init__(self):
        self._db_profile = os.getenv("ASSET_DB_PROFILE", "").strip()
        self._core = CoreAccess(
            profile_getter=lambda: self._db_profile,
            error_factory=SystemDataSourceError,
        )

    def _core_fetch(self, statement):
        return self._core.fetch_rows(statement)

    def _core_execute(self, statements):
        return self._core.execute_statements(statements)

    def _core_next_pk(self):
        return self._core.next_pk(admin_user, admin_user.c.id)

    def _core_next(self, table, column):
        return self._core.next_pk(table, column)

    def _now_text(self):
        return datetime.now().strftime("%Y-%m-%d %H:%M:%S")

    @staticmethod
    def _contains_query(columns, query: str):
        value = str(query or "").strip().lower()
        if not value:
            return None
        escaped = value.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
        pattern = f"%{escaped}%"
        return or_(*[
            func.lower(func.coalesce(column, "")).like(pattern, escape="\\")
            for column in columns
        ])

    @staticmethod
    def _page_envelope(items, total: int, page: int, page_size: int):
        return {"items": items, "total": total, "page": page, "pageSize": page_size}

    def _parse_item_id(self, dict_id: str):
        item_id = decimal_catalog_id(dict_id)
        if item_id is None:
            raise ParamDictNotFoundError(f"Parameter not found: {dict_id}")
        return item_id

    def _normalize_user_status(self, status: str):
        value = str(status or "").strip().lower()
        if value not in USER_STATUSES:
            raise SystemValidationError("User validation failed", [{"field": "status", "message": "status is invalid"}])
        return value

    def _db_status_to_user_status(self, status: str):
        mapping = {"ACTIVE": "enabled", "DISABLED": "disabled"}
        return mapping.get(str(status or "").upper(), "disabled")

    def _user_status_to_db_status(self, status: str):
        mapping = {"enabled": "ACTIVE", "disabled": "DISABLED"}
        return mapping[self._normalize_user_status(status)]

    def _db_status_to_role_status(self, status):
        return "enabled" if str(status or "").strip().upper() in ENABLED_ROLE_FLAGS else "disabled"

    def _role_status_to_db_status(self, status: str):
        value = str(status or "").strip().lower()
        if value not in ROLE_STATUSES:
            raise SystemValidationError("Role validation failed", [{"field": "enabled", "message": "enabled is invalid"}])
        return "Y" if value == "enabled" else "N"

    def _normalize_role_payload(self, payload: dict, *, role_code: str | None = None):
        if not isinstance(payload, dict):
            raise SystemValidationError("Role validation failed", [{"field": "body", "message": "Request body must be a JSON object"}])
        details = []
        body_code = str(payload.get("roleCode") or "").strip().lower()
        code = str(role_code or body_code).strip().lower()
        name = str(payload.get("name") or "").strip()
        description = str(payload.get("description", payload.get("desc")) or "").strip()
        raw_enabled = payload.get("enabled", payload.get("status", "enabled"))
        if isinstance(raw_enabled, bool):
            enabled = "enabled" if raw_enabled else "disabled"
        else:
            enabled = str(raw_enabled or "").strip().lower()
        permission_values = payload.get("permissionCodes", [])

        if not code:
            details.append({"field": "roleCode", "message": "roleCode is required"})
        elif not ROLE_CODE_RE.fullmatch(code):
            details.append({"field": "roleCode", "message": "roleCode format is invalid"})
        if role_code and body_code and body_code != str(role_code).strip().lower():
            details.append({"field": "roleCode", "message": "roleCode cannot change"})
        if not name:
            details.append({"field": "name", "message": "name is required"})
        elif len(name) > 128:
            details.append({"field": "name", "message": "name is too long"})
        if len(description) > 2000:
            details.append({"field": "description", "message": "description is too long"})
        if enabled not in ROLE_STATUSES:
            details.append({"field": "enabled", "message": "enabled is invalid"})
        if not isinstance(permission_values, list):
            details.append({"field": "permissionCodes", "message": "permissionCodes must be an array"})
            permission_values = []
        permission_codes = []
        for value in permission_values:
            permission = str(value or "").strip().lower()
            if not permission_contract.is_registered_permission(permission):
                details.append({"field": "permissionCodes", "message": f"unknown permission: {permission or value}"})
            elif permission_contract.is_role_assignable_permission(permission) and permission not in permission_codes:
                permission_codes.append(permission)
        if details:
            raise SystemValidationError("Role validation failed", details)
        return {
            "roleCode": code,
            "name": name,
            "description": description,
            "enabled": enabled,
            "permissionCodes": sorted(permission_codes),
        }

    def _get_role_row(self, role_code: str):
        code = str(role_code or "").strip().lower()
        rows = self._core_fetch(
            select(
                rbac_role.c.role_code,
                rbac_role.c.name,
                rbac_role.c.description,
                rbac_role.c.builtin,
                rbac_role.c.enabled,
                rbac_role.c.created_at,
                rbac_role.c.updated_at,
            ).where(rbac_role.c.role_code == code)
        )
        if not rows:
            raise SystemRoleNotFoundError(f"Role not found: {code}")
        return rows[0]

    def _role_permission_codes(self, role_code: str):
        rows = self._core_fetch(
            select(rbac_role_permission.c.permission_code)
            .where(rbac_role_permission.c.role_code == role_code)
            .order_by(rbac_role_permission.c.permission_code)
        )
        return [
            code
            for code in (
                str(row["permission_code"]).strip().lower()
                for row in rows
                if row.get("permission_code")
            )
            if permission_contract.is_role_assignable_permission(code)
        ]

    def _role_payload(self, row, *, user_count: int | None = None, permission_codes: list[str] | None = None):
        role_code = str(row.get("role_code") or "").strip().lower()
        if user_count is None:
            user_rows = self._core_fetch(
                select(func.count().label("count"))
                .select_from(admin_user)
                .where(admin_user.c.role == role_code)
            )
            user_count = int(user_rows[0].get("count") or 0) if user_rows else 0
        if permission_codes is None:
            permission_codes = self._role_permission_codes(role_code)
        return {
            "roleCode": role_code,
            "name": str(row.get("name") or ""),
            "description": str(row.get("description") or ""),
            "builtin": str(row.get("builtin") or "N").upper() == "Y",
            "enabled": self._db_status_to_role_status(row.get("enabled")),
            "permissionCodes": permission_codes,
            "userCount": user_count,
            "createdAt": str(row.get("created_at") or ""),
            "updatedAt": str(row.get("updated_at") or ""),
        }

    def _ensure_assignable_role(self, role_code: str, *, for_user: bool = False):
        code = str(role_code or "").strip().lower()
        if code in permission_contract.BUILTIN_ROLE_PERMISSION_CODES:
            return code
        try:
            row = self._get_role_row(code)
        except SystemRoleNotFoundError:
            if for_user:
                raise SystemValidationError("User validation failed", [{"field": "role", "message": "role does not exist"}]) from None
            raise
        if self._db_status_to_role_status(row.get("enabled")) != "enabled":
            raise SystemValidationError("User validation failed", [{"field": "role", "message": "role is disabled"}])
        return code

    def get_permissions(self):
        return [
            {
                "code": item.code,
                "resource": item.resource,
                "action": item.action,
                "name": item.name,
                "description": item.description,
            }
            for item in permission_contract.PERMISSION_DEFINITIONS
        ]

    def get_role_assignable_permissions(self):
        """Return only permissions that a role can grant as an incremental delta."""
        return [
            item
            for item in self.get_permissions()
            if permission_contract.is_role_assignable_permission(item["code"])
        ]

    def _role_payloads(self, rows):
        role_codes = [str(row.get("role_code") or "").strip().lower() for row in rows]
        if not role_codes:
            return []
        user_counts = {
            str(row.get("role") or "").strip().lower(): int(row.get("count") or 0)
            for row in self._core_fetch(
                select(admin_user.c.role, func.count().label("count"))
                .where(admin_user.c.role.in_(role_codes))
                .group_by(admin_user.c.role)
            )
        }
        permissions: dict[str, list[str]] = {code: [] for code in role_codes}
        for row in self._core_fetch(
            select(rbac_role_permission.c.role_code, rbac_role_permission.c.permission_code)
            .where(rbac_role_permission.c.role_code.in_(role_codes))
            .order_by(rbac_role_permission.c.role_code, rbac_role_permission.c.permission_code)
        ):
            code = str(row.get("role_code") or "").strip().lower()
            permission = str(row.get("permission_code") or "").strip().lower()
            if code in permissions and permission_contract.is_role_assignable_permission(permission):
                permissions[code].append(permission)
        return [
            self._role_payload(
                row,
                user_count=user_counts.get(code, 0),
                permission_codes=permissions[code],
            )
            for row, code in zip(rows, role_codes)
        ]

    def get_roles(self):
        rows = self._core_fetch(
            select(
                rbac_role.c.role_code,
                rbac_role.c.name,
                rbac_role.c.description,
                rbac_role.c.builtin,
                rbac_role.c.enabled,
                rbac_role.c.created_at,
                rbac_role.c.updated_at,
            ).order_by(rbac_role.c.builtin.desc(), rbac_role.c.role_code)
        )
        return self._role_payloads(rows)

    def get_roles_page(self, *, keyword: str = "", page: int = 1, page_size: int = 20):
        clauses = []
        search = self._contains_query(
            (rbac_role.c.role_code, rbac_role.c.name, rbac_role.c.description), keyword
        )
        if search is not None:
            clauses.append(search)
        total_rows = self._core_fetch(
            select(func.count().label("count")).select_from(rbac_role).where(*clauses)
        )
        total = int(total_rows[0].get("count") or 0) if total_rows else 0
        rows = self._core_fetch(
            select(
                rbac_role.c.role_code,
                rbac_role.c.name,
                rbac_role.c.description,
                rbac_role.c.builtin,
                rbac_role.c.enabled,
                rbac_role.c.created_at,
                rbac_role.c.updated_at,
            )
            .where(*clauses)
            .order_by(rbac_role.c.builtin.desc(), rbac_role.c.role_code)
            .limit(page_size)
            .offset((page - 1) * page_size)
        )
        return self._page_envelope(self._role_payloads(rows), total, page, page_size)

    def get_role_options(self, *, keyword="", role_code="", page=1, page_size=20):
        code = str(role_code or "").strip().lower()
        rows = self._core_fetch(role_options_statement(
            keyword=keyword, role_code=code, page=page, page_size=page_size,
        ))
        items, selected = [], None
        for row in rows:
            if row["role_code"] is None:
                continue
            item = {
                "roleCode": str(row["role_code"]).strip().lower(),
                "name": str(row.get("name") or ""),
                "enabled": self._db_status_to_role_status(row["enabled"]),
            }
            if not row["picked"]:
                items.append(item)
            elif item["roleCode"] == code:
                selected = item
        total = int(rows[0]["matched_total"]) if rows else 0
        return {**self._page_envelope(items, total, page, page_size), "selected": selected}

    @actor_aware
    def create_role(self, payload):
        with operation_log_service.audit(
            module_name="角色管理",
            operation_type=OPERATION_TYPE_CREATE,
            operation_object=str((payload or {}).get("roleCode") or "") if isinstance(payload, dict) else "",
            operation_desc="新增角色",
        ) as audit:
            result = self._create_role(payload)
            audit.operation_object = result["roleCode"]
            audit.after = result
            return result

    def _create_role(self, payload):
        role = self._normalize_role_payload(payload)
        if role["roleCode"] in permission_contract.BUILTIN_ROLE_PERMISSION_CODES:
            raise SystemRoleProtectedError(f"Built-in role cannot be created: {role['roleCode']}")
        if self._core_fetch(select(rbac_role.c.role_code).where(rbac_role.c.role_code == role["roleCode"])):
            raise SystemRoleAlreadyExistsError(f"Role already exists: {role['roleCode']}")
        statements = [
            insert(rbac_role).values(
                role_code=role["roleCode"],
                name=role["name"],
                description=role["description"],
                builtin="N",
                enabled=self._role_status_to_db_status(role["enabled"]),
            )
        ]
        statements.extend(
            insert(rbac_role_permission).values(role_code=role["roleCode"], permission_code=permission)
            for permission in role["permissionCodes"]
        )
        self._core_execute(statements)
        return self._role_payload(self._get_role_row(role["roleCode"]))

    @actor_aware
    def update_role(self, role_code: str, payload):
        code = str(role_code or "").strip().lower()
        with operation_log_service.audit(
            module_name="角色管理",
            operation_type=OPERATION_TYPE_UPDATE,
            operation_object=code,
            operation_desc="编辑角色",
        ) as audit:
            before, after = self._update_role(code, payload)
            audit.before = before
            audit.after = after
            return after

    def _update_role(self, role_code: str, payload):
        current = self._get_role_row(role_code)
        if str(current.get("builtin") or "N").upper() == "Y":
            raise SystemRoleProtectedError(f"Built-in role cannot be updated: {role_code}")
        role = self._normalize_role_payload(payload, role_code=role_code)
        before = self._role_payload(current)
        statements = [
            update(rbac_role)
            .where(rbac_role.c.role_code == role["roleCode"])
            .values(
                name=role["name"],
                description=role["description"],
                enabled=self._role_status_to_db_status(role["enabled"]),
                updated_at=func.current_timestamp(),
            ),
            delete(rbac_role_permission).where(rbac_role_permission.c.role_code == role["roleCode"]),
        ]
        statements.extend(
            insert(rbac_role_permission).values(role_code=role["roleCode"], permission_code=permission)
            for permission in role["permissionCodes"]
        )
        # In an enrolled partition a disable/enable cycle between two reads
        # must invalidate the previous authorization fingerprint atomically.
        if _reviewed_indicator_installation() and (
            before["enabled"] != role["enabled"]
            or set(before["permissionCodes"]) != set(role["permissionCodes"])
        ):
            statements.append(update(admin_user).where(admin_user.c.role == role_code).values(
                session_version=_rotate_session_version(),
            ))
        self._core_execute(statements)
        return before, self._role_payload(self._get_role_row(role["roleCode"]))

    @actor_aware
    def delete_role(self, role_code: str):
        code = str(role_code or "").strip().lower()
        with operation_log_service.audit(
            module_name="角色管理",
            operation_type=OPERATION_TYPE_DELETE,
            operation_object=code,
            operation_desc="删除角色",
        ) as audit:
            before = self._delete_role(code)
            audit.before = before

    def _delete_role(self, role_code: str):
        current = self._get_role_row(role_code)
        code = str(current.get("role_code") or "").strip().lower()
        builtin = str(current.get("builtin") or "N").strip().upper()
        if code in permission_contract.BUILTIN_ROLE_PERMISSION_CODES or builtin in {"Y", "YES", "TRUE", "1"}:
            raise SystemRoleProtectedError(f"Built-in role cannot be deleted: {code}")
        assigned = self._core_fetch(
            select(func.count().label("count"))
            .select_from(admin_user)
            .where(admin_user.c.role == code)
        )
        # pi-lens-ignore: unchecked-throwing-call-python
        assigned_count = int(assigned[0].get("count") or 0) if assigned else 0
        if assigned_count > 0:
            raise SystemRoleAssignedError(
                f"Role is assigned to {assigned_count} user(s); unassign them before deleting: {code}"
            )
        before = self._role_payload(current)
        # The audit() context owns one database transaction for both statements.
        self._core_execute([
            delete(rbac_role_permission).where(rbac_role_permission.c.role_code == code),
            delete(rbac_role).where(rbac_role.c.role_code == code),
        ])
        return before

    @actor_aware
    def update_user_role(self, username: str, payload):
        with operation_log_service.audit(
            module_name="用户管理",
            operation_type=OPERATION_TYPE_UPDATE,
            operation_object=username,
            operation_desc="绑定用户角色",
        ) as audit:
            before, after = self._update_user_role(username, payload)
            audit.before = before
            audit.after = after
            return after

    def _update_user_role(self, username: str, payload):
        if not isinstance(payload, dict):
            raise SystemValidationError("User validation failed", [{"field": "body", "message": "Request body must be a JSON object"}])
        role = str(payload.get("role", payload.get("roleCode")) or "").strip().lower()
        if not ROLE_CODE_RE.fullmatch(role):
            raise SystemValidationError("User validation failed", [{"field": "role", "message": "role is invalid"}])
        self._ensure_assignable_role(role, for_user=True)
        row = self._user_row(username)
        before = self._user_payload(row)
        if before["role"] == "admin" and role != "admin":
            self._ensure_administrator_remains(exclude_username=username)
        self._core_execute([
            update(admin_user)
            # pi-lens-ignore: unchecked-throwing-call-python
            .where(admin_user.c.id == int(row["id"]), admin_user.c.username == username)
            .values(role=role, updated_at=func.current_timestamp(),
                    session_version=(_rotate_session_version() if _reviewed_indicator_installation()
                                     and before["role"] != role else admin_user.c.session_version))
        ])
        after = self._user_payload(self._user_row(username, expected_id=row["id"]))
        return before, after

    def _normalize_user_payload(self, payload: dict):
        if not isinstance(payload, dict):
            raise SystemValidationError("User validation failed", [{"field": "body", "message": "Request body must be a JSON object"}])
        details = []
        username = str(payload.get("username") or "").strip()
        display_name = str(payload.get("displayName") or "").strip()
        status = str(payload.get("status") or "").strip().lower()
        role = str(payload.get("role") or "admin").strip().lower()
        email = str(payload.get("email") or "").strip()
        remark = str(payload.get("remark") or "").strip()

        if not username:
            details.append({"field": "username", "message": "username is required"})
        elif len(username) > MAX_USERNAME_LENGTH:
            details.append({"field": "username", "message": "username is too long"})
        elif any(unicodedata.category(char) == "Cc" for char in username):
            details.append({"field": "username", "message": "username contains control characters"})
        if not display_name:
            details.append({"field": "displayName", "message": "displayName is required"})
        if status not in USER_STATUSES:
            details.append({"field": "status", "message": "status is invalid"})
        if not role or not ROLE_CODE_RE.fullmatch(role):
            details.append({"field": "role", "message": "role is invalid"})
        if details:
            raise SystemValidationError("User validation failed", details)

        return {
            "username": username,
            "displayName": display_name,
            "status": status,
            "role": role,
            "email": email,
            "remark": remark,
        }

    def _normalize_param_payload(self, payload: dict):
        if not isinstance(payload, dict):
            raise SystemValidationError("Parameter validation failed", [{"field": "body", "message": "Request body must be a JSON object"}])
        details = []
        category_code = str(payload.get("categoryCode") or "").strip().upper()
        code = str(payload.get("code") or "").strip().upper()
        name = str(payload.get("name") or "").strip()
        value = str(payload.get("value") or "").strip()
        status = str(payload.get("status") or "").strip().lower()
        desc = str(payload.get("desc") or "").strip()

        if not category_code:
            details.append({"field": "categoryCode", "message": "categoryCode is required"})
        elif not DICT_CODE_RE.fullmatch(category_code):
            details.append({"field": "categoryCode", "message": "categoryCode format is invalid"})
        elif category_code in RESERVED_PARAM_CATEGORY_CODES:
            details.append({"field": "categoryCode", "message": "categoryCode is reserved for system configuration"})
        if category_code == "SYSTEM_STATUS" and value not in DICT_STATUSES:
            details.append({"field": "value", "message": "SYSTEM_STATUS accepts enabled or disabled"})
        if not code:
            details.append({"field": "code", "message": "code is required"})
        elif not DICT_CODE_RE.fullmatch(code):
            details.append({"field": "code", "message": "code format is invalid"})
        if not name:
            details.append({"field": "name", "message": "name is required"})
        if not value:
            details.append({"field": "value", "message": "value is required"})
        if status not in DICT_STATUSES:
            details.append({"field": "status", "message": "status is invalid"})
        if details:
            raise SystemValidationError("Parameter validation failed", details)

        return {
            "categoryCode": category_code,
            "code": code,
            "name": name,
            "value": value,
            "status": status,
            "desc": desc,
        }

    def _write_parameter(self, statement, *, recheck=None):
        with key_write(recheck):
            return self._core_execute([statement])

    def _ensure_portal_category(self, category_code: str, *, initialize=False, lock=False):
        if category_code not in PORTAL_PARAM_CATEGORIES:
            raise SystemValidationError(
                "该分类不属于门户运行参数，历史数据仅供读取",
                [{"field": "categoryCode", "message": "该分类不属于可维护的门户参数"}],
            )
        statement = headers((category_code,))
        rows = self._core_fetch(self._core.for_update(statement) if lock else statement)
        check = ownership_check(category_code, configured=bool(rows))
        conflict = self._core_fetch(check)[0]["conflict"]
        if conflict:
            # A concurrent first insert can commit both header and item
            # between these reads. Do not report its item as a legacy orphan.
            if initialize and not rows and self._core_fetch(statement):
                raise ConcurrentWriteError()
            raise SystemValidationError(conflict, [{"field": "categoryCode", "message": conflict}])
        if rows:
            return rows[0]
        if not initialize:
            raise ParamCategoryNotFoundError(f"Parameter category not found: {category_code}")
        name, usage = PORTAL_PARAM_CATEGORIES[category_code]
        self._write_parameter(insert(code_category).values(
            category_id=self._core_next(code_category, code_category.c.category_id),
            category_code=category_code, category_name=name, category_desc=usage,
            display_order=999, is_active="Y",
            created_by=self._default_operator, updated_by=self._default_operator,
        ))

    def _user_payload(self, row):
        return {
            # pi-lens-ignore: unchecked-throwing-call-python
            "id": f"USR{int(row['id']):03d}",
            "username": row["username"],
            "displayName": row.get("display_name") or row["username"],
            "status": self._db_status_to_user_status(str(row.get("status") or "")),
            "role": str(row.get("role") or "").strip().lower(),
            "lastLoginAt": str(row.get("last_login_at") or ""),
            "createdAt": str(row.get("created_at") or ""),
            "email": "",
            "remark": "",
        }

    @staticmethod
    def _user_search_clause(keyword: str):
        value = str(keyword or "").strip().lower()
        clauses = []
        search = SystemManagementService._contains_query(
            (admin_user.c.username, admin_user.c.display_name, admin_user.c.status, admin_user.c.role),
            value,
        )
        if search is not None:
            clauses.append(search)
        if value and (value in "启用" or value in "enabled"):
            clauses.append(admin_user.c.status == "ACTIVE")
        if value and (value in "禁用" or value in "disabled"):
            clauses.append(admin_user.c.status == "DISABLED")
        if value and value in "系统管理员":
            clauses.append(admin_user.c.role != "maintainer")
        elif value and value in "业务维护员":
            clauses.append(admin_user.c.role == "maintainer")
        return or_(*clauses) if clauses else None

    @staticmethod
    def _user_select():
        return select(
            admin_user.c.id,
            admin_user.c.username,
            admin_user.c.display_name,
            admin_user.c.status,
            admin_user.c.role,
            admin_user.c.last_login_at,
            admin_user.c.created_at,
        )

    def _user_row(self, username: str, *, expected_id=None, identity_only=False):
        columns = select(admin_user.c.id, admin_user.c.username) if identity_only else self._user_select()
        statement = columns.where(admin_user.c.username == username)
        if expected_id is not None:
            statement = statement.where(admin_user.c.id == expected_id)
        rows = self._core_fetch(statement)
        # MySQL may equate two differently spelled names. A database match
        # alone must never substitute a different account in the audit.
        if not rows or rows[0]["username"] != username:
            raise SystemUserNotFoundError(f"User not found: {username}")
        return rows[0]

    def _user_rows(self, *, keyword: str = "", page: int | None = None, page_size: int | None = None):
        clauses = []
        search = self._user_search_clause(keyword)
        if search is not None:
            clauses.append(search)
        statement = (
            self._user_select()
            .where(*clauses)
            .order_by(admin_user.c.created_at.desc(), admin_user.c.username)
        )
        return clauses, statement.limit(page_size).offset((page - 1) * page_size) if page is not None and page_size is not None else statement

    def get_users(self):
        _, statement = self._user_rows()
        return [self._user_payload(row) for row in self._core_fetch(statement)]

    def get_users_page(self, *, keyword: str = "", page: int = 1, page_size: int = 20):
        clauses, statement = self._user_rows(keyword=keyword, page=page, page_size=page_size)
        total_rows = self._core_fetch(
            select(func.count().label("count")).select_from(admin_user).where(*clauses)
        )
        total = int(total_rows[0].get("count") or 0) if total_rows else 0
        return self._page_envelope(
            [self._user_payload(row) for row in self._core_fetch(statement)],
            total,
            page,
            page_size,
        )

    @actor_aware
    def create_user(self, payload):
        with operation_log_service.audit(
            module_name="用户管理",
            operation_type=OPERATION_TYPE_CREATE,
            operation_object=str((payload or {}).get("username") or "") if isinstance(payload, dict) else "",
            operation_desc="新增用户",
        ) as audit:
            result = self._create_user(payload)
            audit.operation_object = (result or {}).get("username") or audit.operation_object
            audit.after = result
            return result

    @actor_aware
    def create_bootstrap_admin(self, username: str, display_name: str, password: str):
        """Create the initial administrator without exposing a default password."""
        if not isinstance(password, str) or not password.strip():
            raise SystemValidationError("Admin password must not be empty")
        user = self._normalize_user_payload({
            "username": username,
            "displayName": display_name,
            "status": "enabled",
            "role": "admin",
        })
        existing = self._core_fetch(
            select(admin_user.c.id).where(admin_user.c.username == user["username"])
        )
        if existing:
            raise SystemUserAlreadyExistsError(f"User already exists: {user['username']}")
        self._core_execute([
            insert(admin_user).values(
                id=self._core_next_pk(),
                username=user["username"],
                password_hash=build_password_hash(password),
                session_version=new_session_version(),
                display_name=user["displayName"],
                status=self._user_status_to_db_status("enabled"),
                role="admin",
            )
        ])
        return user["username"]

    def _create_user(self, payload):
        user = self._normalize_user_payload(payload)
        self._ensure_assignable_role(user["role"], for_user=True)
        existing = self._core_fetch(
            select(admin_user.c.id).where(admin_user.c.username == user["username"])
        )
        if existing:
            raise SystemUserAlreadyExistsError(f"User already exists: {user['username']}")

        next_id = self._core_next_pk()
        self._core_execute([
            insert(admin_user).values(
                id=next_id,
                username=user["username"],
                password_hash=build_password_hash(user["username"]),
                session_version=new_session_version(),
                display_name=user["displayName"],
                status=self._user_status_to_db_status(user["status"]),
                role=user["role"],
            )
        ])
        return self._user_payload(self._user_row(user["username"], expected_id=next_id))

    @actor_aware
    def update_user(self, username: str, payload):
        with operation_log_service.audit(
            module_name="用户管理",
            operation_type=OPERATION_TYPE_UPDATE,
            operation_object=username,
            operation_desc="编辑用户",
        ) as audit:
            after, before, new_username = self._update_user(username, payload)
            audit.operation_object = new_username
            audit.before = before
            audit.after = after
            return after

    def _update_user(self, username: str, payload):
        user = self._normalize_user_payload(payload)
        self._ensure_assignable_role(user["role"], for_user=True)
        row = self._user_row(username)
        before = self._user_payload(row)
        if user["username"] != username:
            duplicate = self._core_fetch(
                select(admin_user.c.id).where(admin_user.c.username == user["username"])
            )
            if duplicate:
                raise SystemUserAlreadyExistsError(f"User already exists: {user['username']}")
        if before["role"] == "admin" and user["role"] != "admin":
            self._ensure_administrator_remains(exclude_username=username)

        changed = self._core_execute([
            update(admin_user)
            # pi-lens-ignore: unchecked-throwing-call-python
            .where(admin_user.c.id == int(row["id"]), admin_user.c.username == username)
            .values(
                username=user["username"],
                session_version=(_rotate_session_version() if user["username"] != username or (
                    _reviewed_indicator_installation() and (
                        user["role"] != before["role"] or user["status"] != before["status"]
                    )
                ) else admin_user.c.session_version),
                display_name=user["displayName"],
                status=self._user_status_to_db_status(user["status"]),
                role=user["role"],
                updated_at=func.current_timestamp(),
            )
        ])
        if user["username"] != username:
            if changed != 1:
                raise SystemUserNotFoundError(f"User not found: {username}")
            sync_assignee(self._core, username, user["username"])
        after = self._user_payload(self._user_row(user["username"], expected_id=row["id"]))
        return after, before, user["username"]

    @actor_aware
    def update_user_status(self, username: str, status: str):
        operation_type = OPERATION_TYPE_ENABLE if str(status).strip().lower() == "enabled" else OPERATION_TYPE_DISABLE
        with operation_log_service.audit(
            module_name="用户管理",
            operation_type=operation_type,
            operation_object=username,
            operation_desc=f"{operation_type}用户",
        ) as audit:
            before, after = self._update_user_status(username, status)
            audit.before = before
            audit.after = after
            return after

    def _update_user_status(self, username: str, status: str):
        row = self._user_row(username)
        before = self._user_payload(row)
        normalized = self._user_status_to_db_status(status)
        if before["role"] == "admin" and normalized != "ACTIVE":
            self._ensure_administrator_remains(exclude_username=username)
        self._core_execute([
            update(admin_user)
            .where(admin_user.c.id == row["id"], admin_user.c.username == username)
            .values(
                status=normalized, updated_at=func.current_timestamp(),
                session_version=(_rotate_session_version() if _reviewed_indicator_installation()
                                 and normalized != self._user_status_to_db_status(before["status"])
                                 else admin_user.c.session_version),
            )
        ])
        return before, self._user_payload(self._user_row(username, expected_id=row["id"]))

    @actor_aware
    def reset_user_password(self, username: str):
        with operation_log_service.audit(
            module_name="用户管理",
            operation_type=OPERATION_TYPE_RESET_PASSWORD,
            operation_object=username,
            operation_desc="重置用户密码",
        ) as audit:
            row = self._user_row(username, identity_only=True)
            # pi-lens-ignore: unchecked-throwing-call-python
            target_id = int(row["id"])
            current_username = str(row["username"] or "").strip()
            changed = self._core_execute([
                update(admin_user)
                .where(admin_user.c.id == target_id, admin_user.c.username == username)
                .values(
                    password_hash=build_password_hash(current_username),
                    session_version=_rotate_session_version(),
                    updated_at=func.current_timestamp(),
                )
            ])
            if changed != 1:
                raise SystemUserNotFoundError(f"User not found: {username}")
            audit.operation_object = current_username
            audit.after = {
                "targetUserId": target_id,
                "targetUsername": current_username,
                "result": "success",
            }
            return {"username": current_username, "resetAt": self._now_text()}

    @actor_aware
    def delete_user(self, username: str):
        with operation_log_service.audit(
            module_name="用户管理",
            operation_type=OPERATION_TYPE_DELETE,
            operation_object=username,
            operation_desc="删除用户",
        ) as audit:
            audit.before = self._delete_user(username)

    def _delete_user(self, username: str):
        row = self._user_row(username)
        before = self._user_payload(row)
        if before["role"] == "admin":
            self._ensure_administrator_remains(exclude_username=username)
        changed = self._core_execute([
            # pi-lens-ignore: unchecked-throwing-call-python
            delete(admin_user).where(admin_user.c.id == int(row["id"]), admin_user.c.username == username)
        ])
        if changed != 1:
            raise SystemUserNotFoundError(f"User not found: {username}")
        # IDs may be reused after deletion. This runs in the same audited
        # transaction as the user deletion, before any new owner can see it.
        self._core_execute([delete(account_activity).where(account_activity.c.user_id == int(row["id"]))])
        sync_assignee(self._core, username, None)
        return before

    def _ensure_administrator_remains(self, exclude_username: str):
        rows = self._core_fetch(
            select(func.count().label("count"))
            .select_from(admin_user)
            .where(
                admin_user.c.role == "admin",
                admin_user.c.status == "ACTIVE",
                admin_user.c.username != exclude_username,
            )
        )
        # pi-lens-ignore: unchecked-throwing-call-python
        if not rows or int(rows[0].get("count") or 0) < 1:
            raise SystemValidationError("User validation failed", [{"field": "role", "message": "at least one active administrator must remain"}])

    def get_param_dict_categories(self, *, portal_only=False):
        if portal_only:
            return portal_categories(self._core_fetch)

        rows = self._core_fetch(
            select(
                code_category.c.category_code,
                code_category.c.category_name,
                code_category.c.category_desc,
                code_category.c.is_active,
                func.count(code_item.c.item_id).label("item_count"),
            )
            .select_from(code_category.outerjoin(
                code_item,
                code_category.c.category_code == code_item.c.category_code,
            ))
            .group_by(
                code_category.c.category_code,
                code_category.c.category_name,
                code_category.c.category_desc,
                code_category.c.is_active,
                code_category.c.display_order,
            )
            .where(func.upper(func.trim(code_category.c.category_code)).not_in(
                RESERVED_PARAM_CATEGORY_CODES
            ))
            .order_by(code_category.c.display_order, code_category.c.category_code)
        )
        return [category_payload(row, row["item_count"]) for row in rows]

    def _param_dict_rows(self, *, category_code: str | None = None, keyword: str = "", page: int | None = None, page_size: int | None = None, portal_only=False):
        clauses = [
            code_category.c.category_code.in_(PORTAL_PARAM_CATEGORIES)
            if portal_only else func.upper(func.trim(code_item.c.category_code)).not_in(
                RESERVED_PARAM_CATEGORY_CODES
            )
        ]
        if portal_only and category_code and category_code not in PORTAL_PARAM_CATEGORIES:
            clauses.append(code_category.c.category_code.in_(()))
        if category_code:
            clauses.append(code_item.c.category_code == category_code)
        search = self._contains_query(
            (
                code_item.c.category_code,
                code_category.c.category_name,
                code_item.c.item_code,
                code_item.c.item_name,
                code_item.c.item_value,
                code_item.c.item_desc,
            ),
            keyword,
        )
        if search is not None:
            clauses.append(search)
        statement = (
            select(
                code_item.c.item_id,
                code_item.c.category_code,
                code_category.c.category_name,
                code_item.c.item_code,
                code_item.c.item_name,
                code_item.c.item_value,
                code_item.c.item_desc,
                code_item.c.is_active,
                code_item.c.updated_at,
            )
            .select_from(code_item.join(
                code_category,
                code_category.c.category_code == code_item.c.category_code,
            ))
            .where(*clauses)
            .order_by(
                code_item.c.category_code,
                code_item.c.display_order,
                code_item.c.item_code,
                code_item.c.item_id,
            )
        )
        if page is not None and page_size is not None:
            statement = statement.limit(page_size).offset((page - 1) * page_size)
        return clauses, statement

    @staticmethod
    def _param_dict_payload(row):
        return {
            "id": str(row["item_id"]),
            "categoryCode": row["category_code"],
            "categoryName": row["category_name"],
            "code": row["item_code"],
            "name": row["item_name"],
            "value": row.get("item_value") or row["item_name"],
            "status": "enabled" if str(row.get("is_active") or "").upper() == "Y" else "disabled",
            "updatedAt": str(row.get("updated_at") or ""),
            "desc": row.get("item_desc") or "",
        }

    def get_param_dicts(self, category_code: str | None = None, *, portal_only=False):
        if str(category_code or "").strip().upper() in RESERVED_PARAM_CATEGORY_CODES:
            return []
        _, statement = self._param_dict_rows(category_code=category_code, portal_only=portal_only)
        return [self._param_dict_payload(row) for row in self._core_fetch(statement)]

    def get_param_dicts_page(self, *, category_code: str | None = None, keyword: str = "", page: int = 1, page_size: int = 20, portal_only=False):
        if str(category_code or "").strip().upper() in RESERVED_PARAM_CATEGORY_CODES:
            return self._page_envelope([], 0, page, page_size)
        clauses, statement = self._param_dict_rows(
            category_code=category_code,
            keyword=keyword,
            page=page,
            page_size=page_size,
            portal_only=portal_only,
        )
        total_rows = self._core_fetch(
            select(func.count().label("count"))
            .select_from(code_item.join(
                code_category,
                code_category.c.category_code == code_item.c.category_code,
            ))
            .where(*clauses)
        )
        total = int(total_rows[0].get("count") or 0) if total_rows else 0
        return self._page_envelope(
            [self._param_dict_payload(row) for row in self._core_fetch(statement)],
            total,
            page,
            page_size,
        )

    def _read_ai_llm_settings(self) -> ResolvedLLMSettings:
        try:
            return resolve_llm_settings()
        except StoredLLMConfigInvalid as exc:
            raise SystemDataSourceError(str(exc)) from None
        except DailyLLMQuotaUnavailable:
            raise SystemDataSourceError("AI 配置存储不可用，模型调用已停用。") from None

    @staticmethod
    def _split_credential(payload, field):
        try:
            return ai_credentials.split_credential(payload, field)
        except ai_credentials.CredentialError as error:
            raise SystemValidationError(str(error)) from None

    @staticmethod
    def _effective_credential(kind, old_url, new_url, change):
        try:
            return ai_credentials.effective(kind, old_url, new_url, change)
        except ai_credentials.CredentialError as error:
            raise SystemValidationError(str(error)) from None

    def get_ai_llm_daily_quota(self, *, transaction=None):
        settings = self._read_ai_llm_settings()
        try:
            snapshot = daily_llm_quota_service.snapshot(transaction=transaction).as_dict()
        except DailyLLMQuotaUnavailable:
            raise SystemDataSourceError("Daily LLM quota storage is unavailable") from None
        return {
            **snapshot,
            **settings.preferences.model_dump(by_alias=True),
            "configurationSource": settings.source,
            "availability": settings.availability,
            "apiKeyConfigured": bool(ai_credentials.lookup("llm", settings.preferences.base_url)),
            "credentialEditable": True,
        }

    @actor_aware
    def update_ai_llm_daily_quota(self, payload, *, transaction=None, backfill_missing_child=False):
        if not isinstance(payload, dict):
            raise SystemValidationError(
                "AI Ask configuration validation failed",
                [{"field": "body", "message": "Request body must be a JSON object"}],
            )
        payload, credential = self._split_credential(payload, "baseUrl")
        try:
            patch = AiAskLlmConfigUpdate.model_validate(payload)
        except ValidationError as error:
            details = [
                {
                    "field": ".".join(str(part) for part in issue.get("loc", ())) or "body",
                    "message": str(issue.get("msg") or "invalid value"),
                }
                for issue in error.errors()
            ]
            raise SystemValidationError(
                "AI Ask configuration validation failed",
                details or None,
            ) from None

        supplied_fields = patch.model_fields_set
        if not supplied_fields and credential is ai_credentials.UNCHANGED:
            raise SystemValidationError(
                "AI Ask configuration validation failed",
                [{"field": "body", "message": "At least one configuration field is required"}],
            )

        llm_patch = patch.model_dump(by_alias=True, exclude={"daily_limit"}, exclude_unset=True, exclude_none=True)
        with operation_log_service.audit(
            module_name="系统配置",
            operation_type=OPERATION_TYPE_UPDATE,
            operation_object=AI_LLM_DAILY_LIMIT_CODE,
            operation_desc="更新 AI 问答配置与每日上限",
            transaction=transaction,
        ) as audit:
            daily_llm_quota_service.lock_configuration()
            # Read after locking the shared row so concurrent partial updates compose.
            before_settings = self._read_ai_llm_settings().preferences.model_dump(by_alias=True, exclude_unset=True)
            merged_settings_dict = before_settings
            if llm_patch or credential is not ai_credentials.UNCHANGED:
                try:
                    validated_settings = AiAskLlmStoredConfig.model_validate(before_settings | llm_patch)
                except ValidationError as error:
                    details = [
                        {
                            "field": ".".join(str(part) for part in issue.get("loc", ())) or "body",
                            "message": str(issue.get("msg") or "invalid value"),
                        }
                        for issue in error.errors()
                    ]
                    raise SystemValidationError(
                        "AI Ask configuration validation failed",
                        details or None,
                    ) from None
                available = self._effective_credential(
                    "llm", before_settings.get("baseUrl", ""), validated_settings.base_url, credential,
                )
                if ai_credentials.exposed_in(available, validated_settings.base_url, validated_settings.model):
                    raise SystemValidationError("请勿将密钥填入地址或模型名称。")
                # Only the migration CLI can fill a missing child before key
                # rotation. Recheck the locked row and never change credentials.
                child_backfill = (
                    backfill_missing_child
                    and supplied_fields == {"indicator_development_enabled"}
                    and "indicatorDevelopmentEnabled" not in before_settings
                    and credential is ai_credentials.UNCHANGED
                )
                if validated_settings.enabled and not available and not child_backfill:
                    raise SystemValidationError(
                        "请先保存 API Key 再启用 AI 问答。移除密钥前请关闭 AI 问答。",
                        [{"field": "enabled", "message": "A saved API key is required for AI Q&A"}],
                    )
                ai_credentials.write(self._core, "llm", validated_settings.base_url, credential)
                merged_settings_dict = validated_settings.model_dump(by_alias=True, exclude_unset=True)
            try:
                before_limit = daily_llm_quota_service.get_daily_limit()
            except DailyLLMQuotaUnavailable:
                raise SystemDataSourceError("Daily LLM quota storage is unavailable") from None
            effective_limit = (
                patch.daily_limit
                if ("daily_limit" in supplied_fields and patch.daily_limit is not None)
                else before_limit
            )
            update_values: dict[str, object] = {
                "item_value": str(effective_limit),
                "updated_by": self._default_operator,
                "updated_at": func.current_timestamp(),
            }
            if llm_patch:
                update_values["ext_json"] = json.dumps(merged_settings_dict, ensure_ascii=False)
            changed = self._core.execute(
                update(code_item)
                .where(
                    code_item.c.category_code == AI_LLM_QUOTA_CATEGORY_CODE,
                    code_item.c.item_code == AI_LLM_DAILY_LIMIT_CODE,
                    code_item.c.is_active == "N",
                )
                .values(**update_values)
            )
            if changed != 1:
                raise SystemDataSourceError("Daily LLM quota configuration is unavailable")
            audit.before = {
                "dailyLimit": before_limit,
                **before_settings,
            }
            audit.after = {
                "dailyLimit": effective_limit,
                **merged_settings_dict,
            }
            if credential is not ai_credentials.UNCHANGED:
                audit.after["keyAction"] = "replace" if credential else "remove"
        common_code_service.invalidate([AI_LLM_QUOTA_CATEGORY_CODE])
        return self.get_ai_llm_daily_quota(transaction=transaction)

    def get_rag_search_config(self):
        return self._rag_search_config_row()[0]

    def _rag_search_config_row(self):
        """Read the validated configuration and its exact stored representation together."""
        rows = self._core_fetch(
            select(
                code_item.c.item_id,
                code_item.c.ext_json,
                code_item.c.is_active.label("item_active"),
                code_category.c.is_active.label("category_active"),
            )
            .select_from(
                code_item.join(
                    code_category,
                    code_category.c.category_code == code_item.c.category_code,
                )
            )
            .where(
                code_item.c.category_code == "RAG_SEARCH_CONFIG",
                code_item.c.item_code == "DEFAULT",
            )
        )
        if not rows:
            return DEFAULT_RAG_SEARCH_CONFIG.model_dump(by_alias=True), None, None
        if len(rows) != 1:
            raise SystemDataSourceError("RAG configuration storage is ambiguous")
        row = rows[0]
        if (
            str(row.get("item_active") or "N").upper() != "N"
            or str(row.get("category_active") or "N").upper() != "N"
        ):
            return DEFAULT_RAG_SEARCH_CONFIG.model_dump(by_alias=True), None, None
        try:
            raw = row.get("ext_json")
            payload = raw if isinstance(raw, dict) else json.loads(str(raw or "{}"))
            return RagSearchConfig.model_validate(payload).model_dump(by_alias=True), row.get("item_id"), raw
        except (TypeError, ValueError):
            raise SystemDataSourceError("Stored RAG configuration is invalid") from None

    def get_rag_search_config_public(self):
        """Return browser-safe config; never include the server-side token."""
        config = self.get_rag_search_config()
        retrieval_mode = resolve_retrieval_mode(config)
        # Never expose unvalidated legacy URLs from Local or retired Hybrid.
        try:
            address = RagSearchConfig(serviceUrl=config.get("serviceUrl", "")).service_url
        except ValidationError:
            address = ""
        payload = {
            **config,
            "retrievalMode": retrieval_mode,
            "serviceUrl": address if retrieval_mode == "external" or config.get("retrievalMode") != "hybrid" else "",
            "legacyHybrid": config.get("retrievalMode") == "hybrid",
            "requireIndexProof": config.get("retrievalMode") == "hybrid" or config.get("requireIndexProof", False),
            "tokenConfigured": bool(ai_credentials.lookup("rag", address)),
        }
        return RagSearchConfigView.model_validate(payload).model_dump(by_alias=True)

    @actor_aware
    def update_rag_search_config(self, payload, *, transaction=None, check_migration=None):
        if isinstance(payload, dict) and any(
            payload.get(key) == "hybrid" for key in ("retrievalMode", "retrieval_mode")
        ):
            raise SystemValidationError("Hybrid 已退役。请升级管理客户端并选择 Local 或 External。")
        payload, credential = self._split_credential(payload, "serviceUrl")
        try:
            config = RagSearchConfigUpdate.model_validate(payload)
        except ValidationError as error:
            errors = error.errors()
            details = [
                {
                    "field": ".".join(str(part) for part in issue.get("loc", ())) or "body",
                    "message": str(issue.get("msg") or "invalid value"),
                }
                for issue in errors
            ]
            raise SystemValidationError("RAG configuration validation failed", details or None) from None
        before, item_id, raw = self._rag_search_config_row()
        if item_id is None:
            raise SystemDataSourceError("RAG configuration storage is unavailable")
        supplied_fields = config.model_fields_set
        effective_enabled = (
            config.enabled if "enabled" in supplied_fields else bool(before.get("enabled"))
        )
        explicit_mode = "retrieval_mode" in supplied_fields
        stored_mode = config.retrieval_mode if explicit_mode else before.get("retrievalMode")
        # A partial update from an older client must keep the exact retired
        # mode. Dropping it would infer an unverified External route.
        legacy = before.get("retrievalMode") == "hybrid"
        pinned = legacy or before.get("requireIndexProof", False)
        if pinned and "require_index_proof" in supplied_fields and not config.require_index_proof:
            raise SystemValidationError("不能通过管理接口取消已有的运行索引核验要求。")
        effective_mode = stored_mode or ("external" if effective_enabled else "local")
        effective_service_url = (
            config.service_url if "service_url" in supplied_fields
            else str(before.get("serviceUrl") or "")
        )
        if "service_url" in supplied_fields:
            try:
                effective_service_url = RagSearchConfig(serviceUrl=effective_service_url).service_url
            except ValidationError:
                raise SystemValidationError("请填写无凭据、无路径的有效 RAG 服务地址。") from None
        token = self._effective_credential("rag", before.get("serviceUrl", ""), effective_service_url, credential)
        if ai_credentials.exposed_in(token, effective_service_url):
            raise SystemValidationError("请勿将认证 Token 填入服务地址。")
        if effective_enabled and effective_mode in {"external", "hybrid"}:
            try:
                RagSearchConfig.model_validate({
                    "enabled": True,
                    "retrievalMode": "external",
                    "serviceUrl": effective_service_url,
                })
            except ValidationError:
                raise SystemValidationError("启用 External 检索前必须配置有效的 RAG Service URL") from None
            if not token:
                raise SystemValidationError(
                    "请先保存 RAG Token 再启用 External 检索。移除前请关闭外部服务。"
                )

        after = config.model_dump(by_alias=True)
        after["serviceUrl"] = effective_service_url
        aliases = {
            "enabled": "enabled",
            "retrieval_mode": "retrievalMode",
            "service_url": "serviceUrl",
            "strategy": "strategy",
            "top_k": "topK",
            "timeout_ms": "timeoutMs",
        }
        for field, alias in aliases.items():
            if field in supplied_fields:
                continue
            if alias == "retrievalMode" and before.get(alias) is None:
                after.pop(alias, None)
            else:
                after[alias] = before.get(alias, after.get(alias))
        if explicit_mode or stored_mode is not None:
            after["retrievalMode"] = stored_mode
        else:
            after.pop("retrievalMode", None)
        if before.get("requireIndexProof") or (legacy and explicit_mode):
            after["requireIndexProof"] = True
        try:
            proposed = RagSearchConfig.model_validate(after)
        except ValidationError:
            raise SystemValidationError("所选检索模式的外部服务配置无效") from None
        if legacy and explicit_mode and effective_enabled and effective_mode == "external":
            # Verify the proposed endpoint with the current administrator's scope.
            # The conditional write below still protects against a concurrent edit.
            reason = "index_review_required"
            if check_migration:
                reason = (check_migration(proposed) if credential is ai_credentials.UNCHANGED
                          else check_migration(proposed, token))
            if reason is not None:
                raise SystemValidationError(
                    "未能核验旧 Hybrid 配置的外部索引。请管理员检查服务、授权和索引，或主动选择 Local。",
                    [{"field": "retrievalMode", "message": reason}],
                )
        safe_fields = ("enabled", "strategy", "topK", "timeoutMs")
        with operation_log_service.audit(
            module_name="系统配置",
            operation_type=OPERATION_TYPE_UPDATE,
            operation_object="RAG_SEARCH_CONFIG/DEFAULT",
            operation_desc="更新 RAG 相关资产推荐配置",
            transaction=transaction,
        ) as audit:
            # Never replace a newer proof requirement with stale settings,
            # including during a partial update from an older client.
            changed = self._core_execute([
                update(code_item)
                .where(
                    code_item.c.item_id == item_id,
                    code_item.c.category_code == "RAG_SEARCH_CONFIG",
                    code_item.c.item_code == "DEFAULT",
                    code_item.c.is_active == "N",
                    code_item.c.ext_json == raw,
                    select(code_category.c.category_id).where(
                        code_category.c.category_code == "RAG_SEARCH_CONFIG",
                        code_category.c.is_active == "N",
                    ).exists(),
                )
                .values(
                    ext_json=json.dumps(after, ensure_ascii=False, separators=(",", ":")),
                    updated_by=self._default_operator,
                    updated_at=func.current_timestamp(),
                )
            ])
            if changed != 1:
                raise RagConfigConflictError("检索配置已变化，请刷新页面后重新确认。")
            # The conditional write owns the parent row now. A key-only
            # change may have happened concurrently without changing ext_json.
            if credential is ai_credentials.UNCHANGED and token != ai_credentials.lookup("rag", effective_service_url):
                raise RagConfigConflictError("检索凭据已变化，请刷新页面后重新确认。")
            ai_credentials.write(self._core, "rag", effective_service_url, credential)
            audit.before = {
                **{key: before[key] for key in safe_fields},
                "retrievalMode": before.get("retrievalMode") or resolve_retrieval_mode(before),
                "requireIndexProof": pinned,
                "serviceUrlConfigured": bool(before.get("serviceUrl")),
            }
            audit.after = {
                **{key: after[key] for key in safe_fields},
                "retrievalMode": effective_mode,
                "requireIndexProof": effective_mode == "hybrid" or after.get("requireIndexProof", False),
                "serviceUrlConfigured": bool(after.get("serviceUrl")),
            }
            if credential is not ai_credentials.UNCHANGED:
                audit.after["keyAction"] = "replace" if credential else "remove"
        common_code_service.invalidate(["RAG_SEARCH_CONFIG"])
        return self.get_rag_search_config_public()

    @actor_aware
    def create_param_dict(self, payload):
        with resolve_write_conflicts(), operation_log_service.audit(
            module_name="参数字典",
            operation_type=OPERATION_TYPE_CREATE,
            operation_object="",
            operation_desc="新增参数字典",
        ) as audit:
            result = self._create_param_dict(payload)
            audit.operation_object = f"{result['categoryCode']}/{result['code']}"
            audit.after = result
        common_code_service.invalidate([result["categoryCode"]])
        return result

    def _ensure_item_available(self, item, *, exclude=None):
        statement = select(code_item.c.item_id).where(
            code_item.c.category_code == item["categoryCode"],
            code_item.c.item_code == item["code"],
        )
        if exclude is not None:
            statement = statement.where(code_item.c.item_id != exclude)
        if self._core_fetch(statement.limit(1)):
            raise ParamDictAlreadyExistsError(f"Parameter already exists: {item['categoryCode']}/{item['code']}")

    def _param_item(self, item_id, category_code):
        _, statement = self._param_dict_rows(category_code=category_code, portal_only=True)
        rows = self._core_fetch(statement.order_by(None).where(code_item.c.item_id == item_id))
        if not rows:
            raise ParamDictNotFoundError(f"Parameter not found: {item_id}")
        return self._param_dict_payload(rows[0])

    def _create_param_dict(self, payload):
        item = self._normalize_param_payload(payload)
        self._ensure_portal_category(item["categoryCode"], initialize=True)
        self._ensure_item_available(item)
        next_id = self._core_next(code_item, code_item.c.item_id)
        self._write_parameter(
            insert(code_item).values(
                item_id=next_id,
                category_code=item["categoryCode"],
                item_code=item["code"],
                item_name=item["name"],
                item_value=item["value"],
                item_desc=item["desc"],
                display_order=999,
                is_active="Y" if item["status"] == "enabled" else "N",
                created_by=self._default_operator,
                updated_by=self._default_operator,
            ),
            recheck=lambda: self._ensure_item_available(item),
        )
        return self._param_item(next_id, item["categoryCode"])

    @actor_aware
    def update_param_dict(self, dict_id: str, payload):
        with resolve_write_conflicts(), operation_log_service.audit(
            module_name="参数字典",
            operation_type=OPERATION_TYPE_UPDATE,
            operation_object=str(dict_id),
            operation_desc="编辑参数字典",
        ) as audit:
            after, before, operation_object = self._update_param_dict(dict_id, payload)
            audit.operation_object = operation_object
            audit.before = before
            audit.after = after
        common_code_service.invalidate([before["categoryCode"], after["categoryCode"]])
        return after

    def _get_writable_param_dict(self, dict_id):
        item_id = self._parse_item_id(dict_id)
        # Lock the identity before reading the audit snapshot. Do not fetch any
        # parameter contents until the owning group has passed the write checks.
        identity = select(code_item.c.category_code).where(code_item.c.item_id == item_id)
        rows = self._core_fetch(self._core.for_update(identity))
        if not rows:
            raise ParamDictNotFoundError(f"Parameter not found: {dict_id}")
        category_code = rows[0]["category_code"]
        self._ensure_portal_category(category_code)
        return item_id, self._param_item(item_id, category_code)

    def _update_param_dict(self, dict_id: str, payload):
        item = self._normalize_param_payload(payload)
        item_id, before = self._get_writable_param_dict(dict_id)
        if item["categoryCode"] != before["categoryCode"]:
            self._ensure_portal_category(item["categoryCode"])
        self._ensure_item_available(item, exclude=item_id)
        self._write_parameter(
            update(code_item)
            .where(code_item.c.item_id == item_id, code_item.c.category_code == before["categoryCode"])
            .values(
                category_code=item["categoryCode"],
                item_code=item["code"],
                item_name=item["name"],
                item_value=item["value"],
                item_desc=item["desc"],
                is_active="Y" if item["status"] == "enabled" else "N",
                updated_by=self._default_operator,
                updated_at=func.current_timestamp(),
            ),
            recheck=lambda: self._ensure_item_available(item, exclude=item_id),
        )
        after = self._param_item(item_id, item["categoryCode"])
        return after, before, f"{item['categoryCode']}/{item['code']}"

    @actor_aware
    def update_param_dict_status(self, dict_id: str, status: str):
        operation_type = OPERATION_TYPE_ENABLE if str(status).strip().lower() == "enabled" else OPERATION_TYPE_DISABLE
        with resolve_write_conflicts(), operation_log_service.audit(
            module_name="参数字典",
            operation_type=operation_type,
            operation_object=str(dict_id),
            operation_desc=f"{operation_type}参数字典",
        ) as audit:
            item_id, before = self._get_writable_param_dict(dict_id)
            after = self._update_param_dict_status(item_id, before["categoryCode"], status)
            audit.operation_object = f"{after['categoryCode']}/{after['code']}"
            audit.before = before
            audit.after = after
        common_code_service.invalidate([after["categoryCode"]])
        return after

    def _update_param_dict_status(self, item_id: int, category_code: str, status: str):
        normalized = str(status or "").strip().lower()
        if normalized not in DICT_STATUSES:
            raise SystemValidationError("Parameter validation failed", [{"field": "status", "message": "status is invalid"}])
        self._write_parameter(
            update(code_item)
            .where(code_item.c.item_id == item_id, code_item.c.category_code == category_code)
            .values(
                is_active="Y" if normalized == "enabled" else "N",
                updated_by=self._default_operator,
                updated_at=func.current_timestamp(),
            )
        )
        return self._param_item(item_id, category_code)

    @actor_aware
    def delete_param_dict(self, dict_id: str):
        with resolve_write_conflicts(), operation_log_service.audit(
            module_name="参数字典",
            operation_type=OPERATION_TYPE_DELETE,
            operation_object=str(dict_id),
            operation_desc="删除参数字典",
        ) as audit:
            item_id, before = self._get_writable_param_dict(dict_id)
            deleted = self._write_parameter(delete(code_item).where(
                code_item.c.item_id == item_id, code_item.c.category_code == before["categoryCode"]
            ))
            if deleted == 0:
                raise ParamDictNotFoundError(f"Parameter not found: {dict_id}")
            audit.operation_object = before["code"]
            audit.before = before
        common_code_service.invalidate([before["categoryCode"]])

    @actor_aware
    def update_param_category_status(self, category_code: str, status: str):
        operation_type = OPERATION_TYPE_ENABLE if str(status).strip().lower() == "enabled" else OPERATION_TYPE_DISABLE
        with resolve_write_conflicts(), operation_log_service.audit(
            module_name="参数字典",
            operation_type=operation_type,
            operation_object=category_code,
            operation_desc=f"{operation_type}参数分类",
        ) as audit:
            before, after = self._update_param_category_status(category_code, status)
            audit.before = before
            audit.after = after
        common_code_service.invalidate([after["code"]])
        return after

    def _parse_menu_id(self, menu_id: str):
        value = str(menu_id or "").strip()
        if not value.isdigit():
            raise MenuNotFoundError(f"Menu not found: {menu_id}")
        # pi-lens-ignore: unchecked-throwing-call-python
        return int(value)

    def _normalize_menu_payload(self, payload: dict, *, require_order: bool = True):
        if not isinstance(payload, dict):
            raise SystemValidationError("Menu validation failed", [{"field": "body", "message": "Request body must be a JSON object"}])
        details = []
        code = str(payload.get("code") or "").strip()
        name = str(payload.get("name") or "").strip()
        icon = str(payload.get("icon") or "").strip() or "grid"
        path = str(payload.get("path") or "").strip()
        desc = str(payload.get("desc") or "").strip()
        status = str(payload.get("status") or "").strip().lower()
        nav_placement = str(payload.get("navPlacement") or "more").strip().lower()
        admin_only = bool(payload.get("adminOnly"))

        if not code:
            details.append({"field": "code", "message": "code is required"})
        elif not MENU_CODE_RE.fullmatch(code):
            details.append({"field": "code", "message": "code format is invalid"})
        if not name:
            details.append({"field": "name", "message": "name is required"})
        if status not in MENU_STATUSES:
            details.append({"field": "status", "message": "status is invalid"})
        if nav_placement not in MENU_NAV_PLACEMENTS:
            details.append({"field": "navPlacement", "message": "navPlacement is invalid"})

        order = payload.get("order")
        normalized_order = None
        if order is not None and str(order).strip() != "":
            try:
                normalized_order = int(order)
                if normalized_order < 0:
                    raise ValueError
            except (TypeError, ValueError):
                details.append({"field": "order", "message": "order must be a non-negative integer"})
        elif require_order:
            normalized_order = None

        if details:
            raise SystemValidationError("Menu validation failed", details)

        return {
            "code": code,
            "name": name,
            "icon": icon,
            "path": path,
            "order": normalized_order,
            "navPlacement": nav_placement,
            "adminOnly": admin_only,
            "status": status,
            "desc": desc,
        }

    @staticmethod
    def _menu_payload(row):
        return {
            "id": str(row["menu_id"]),
            "code": row["menu_code"],
            "name": row["menu_name"],
            "icon": SystemManagementService._normalize_menu_icon(row.get("menu_code"), row.get("menu_icon")),
            "path": row.get("menu_path") or "",
            # pi-lens-ignore: unchecked-throwing-call-python
            "order": int(row.get("display_order") or 0),
            "navPlacement": str(row.get("nav_placement") or "more").lower(),
            "adminOnly": str(row.get("admin_only") or "").upper() == "Y",
            "status": "enabled" if str(row.get("is_active") or "").upper() == "Y" else "disabled",
            "desc": row.get("menu_desc") or "",
            "updatedAt": str(row.get("updated_at") or ""),
        }

    def get_menus(self):
        rows = self._core_fetch(
            select(
                menu_table.c.menu_id,
                menu_table.c.menu_code,
                menu_table.c.menu_name,
                menu_table.c.menu_icon,
                menu_table.c.menu_path,
                menu_table.c.display_order,
                menu_table.c.nav_placement,
                menu_table.c.admin_only,
                menu_table.c.is_active,
                menu_table.c.menu_desc,
                menu_table.c.updated_at,
            ).order_by(menu_table.c.display_order, menu_table.c.menu_id)
        )
        return [self._menu_payload(row) for row in rows]

    def get_menus_page(self, *, keyword: str = "", page: int = 1, page_size: int = 20):
        clauses = []
        search = self._contains_query(
            (menu_table.c.menu_code, menu_table.c.menu_name, menu_table.c.menu_path, menu_table.c.menu_desc),
            keyword,
        )
        if search is not None:
            clauses.append(search)
        total_rows = self._core_fetch(
            select(func.count().label("count")).select_from(menu_table).where(*clauses)
        )
        total = int(total_rows[0].get("count") or 0) if total_rows else 0
        rows = self._core_fetch(
            select(
                menu_table.c.menu_id,
                menu_table.c.menu_code,
                menu_table.c.menu_name,
                menu_table.c.menu_icon,
                menu_table.c.menu_path,
                menu_table.c.display_order,
                menu_table.c.nav_placement,
                menu_table.c.admin_only,
                menu_table.c.is_active,
                menu_table.c.menu_desc,
                menu_table.c.updated_at,
            )
            .where(*clauses)
            .order_by(menu_table.c.display_order, menu_table.c.menu_id)
            .limit(page_size)
            .offset((page - 1) * page_size)
        )
        return self._page_envelope([self._menu_payload(row) for row in rows], total, page, page_size)

    def get_enabled_menu_codes(self):
        return {
            str(item.get("code") or "").strip()
            for item in self.get_menus()
            if str(item.get("status") or "").strip().lower() == "enabled"
        }

    def is_menu_enabled(self, menu_code: str):
        code = str(menu_code or "").strip()
        return bool(code) and code in self.get_enabled_menu_codes()

    @staticmethod
    def _normalize_menu_icon(menu_code, menu_icon):
        icon = str(menu_icon or "").strip() or "grid"
        if str(menu_code or "").strip() == "push" and icon == "push":
            return "upload"
        return icon

    def _get_menu(self, menu_id: int):
        return next((item for item in self.get_menus() if item["id"] == str(menu_id)), None)

    @actor_aware
    def create_menu(self, payload):
        with operation_log_service.audit(
            module_name="菜单管理",
            operation_type=OPERATION_TYPE_CREATE,
            operation_object=str((payload or {}).get("code") or "") if isinstance(payload, dict) else "",
            operation_desc="新增菜单",
        ) as audit:
            result = self._create_menu(payload)
            audit.operation_object = (result or {}).get("code") or audit.operation_object
            audit.after = result
            return result

    def _create_menu(self, payload):
        menu = self._normalize_menu_payload(payload)
        duplicate = self._core_fetch(
            select(menu_table.c.menu_id).where(menu_table.c.menu_code == menu["code"])
        )
        if duplicate:
            raise MenuAlreadyExistsError(f"Menu already exists: {menu['code']}")
        order = menu["order"]
        if order is None:
            rows = self._core_fetch(
                select((func.coalesce(func.max(menu_table.c.display_order), 0) + 10).label("next_order"))
            )
            # pi-lens-ignore: unchecked-throwing-call-python
            order = int(rows[0]["next_order"])
        next_id = self._core.next_pk(menu_table, menu_table.c.menu_id)
        self._core_execute([
            insert(menu_table).values(
                menu_id=next_id,
                menu_code=menu["code"],
                menu_name=menu["name"],
                menu_icon=menu["icon"],
                menu_path=menu["path"],
                # pi-lens-ignore: unchecked-throwing-call-python
                display_order=int(order),
                nav_placement=menu["navPlacement"],
                admin_only="Y" if menu["adminOnly"] else "N",
                is_active="Y" if menu["status"] == "enabled" else "N",
                menu_desc=menu["desc"],
                created_by=self._default_operator,
                updated_by=self._default_operator,
            )
        ])
        return self._get_menu(next_id)

    @actor_aware
    def update_menu(self, menu_id: str, payload):
        with operation_log_service.audit(
            module_name="菜单管理",
            operation_type=OPERATION_TYPE_UPDATE,
            operation_object=str(menu_id),
            operation_desc="编辑菜单",
        ) as audit:
            after, before = self._update_menu(menu_id, payload)
            audit.operation_object = (after or {}).get("code") or str(menu_id)
            audit.before = before
            audit.after = after
            return after

    def _update_menu(self, menu_id: str, payload):
        menu = self._normalize_menu_payload(payload, require_order=False)
        item_id = self._parse_menu_id(menu_id)
        before = self._get_menu(item_id)
        if not before:
            raise MenuNotFoundError(f"Menu not found: {menu_id}")
        duplicate = self._core_fetch(
            select(menu_table.c.menu_id).where(
                menu_table.c.menu_code == menu["code"],
                menu_table.c.menu_id != item_id,
            )
        )
        if duplicate:
            raise MenuAlreadyExistsError(f"Menu already exists: {menu['code']}")
        order = before["order"] if menu["order"] is None else menu["order"]
        self._core_execute([
            update(menu_table)
            .where(menu_table.c.menu_id == item_id)
            .values(
                menu_code=menu["code"],
                menu_name=menu["name"],
                menu_icon=menu["icon"],
                menu_path=menu["path"],
                # pi-lens-ignore: unchecked-throwing-call-python
                display_order=int(order),
                nav_placement=menu["navPlacement"],
                admin_only="Y" if menu["adminOnly"] else "N",
                is_active="Y" if menu["status"] == "enabled" else "N",
                menu_desc=menu["desc"],
                updated_by=self._default_operator,
                updated_at=func.current_timestamp(),
            )
        ])
        return self._get_menu(item_id), before

    @actor_aware
    def update_menu_status(self, menu_id: str, status: str):
        operation_type = OPERATION_TYPE_ENABLE if str(status).strip().lower() == "enabled" else OPERATION_TYPE_DISABLE
        with operation_log_service.audit(
            module_name="菜单管理",
            operation_type=operation_type,
            operation_object=str(menu_id),
            operation_desc=f"{operation_type}菜单",
        ) as audit:
            before = self._get_menu(self._parse_menu_id(menu_id))
            after = self._update_menu_status(menu_id, status)
            audit.operation_object = (after or {}).get("code") or str(menu_id)
            audit.before = before
            audit.after = after
            return after

    def _update_menu_status(self, menu_id: str, status: str):
        normalized = str(status or "").strip().lower()
        if normalized not in MENU_STATUSES:
            raise SystemValidationError("Menu validation failed", [{"field": "status", "message": "status is invalid"}])
        item_id = self._parse_menu_id(menu_id)
        if not self._get_menu(item_id):
            raise MenuNotFoundError(f"Menu not found: {menu_id}")
        self._core_execute([
            update(menu_table)
            .where(menu_table.c.menu_id == item_id)
            .values(
                is_active="Y" if normalized == "enabled" else "N",
                updated_by=self._default_operator,
                updated_at=func.current_timestamp(),
            )
        ])
        return self._get_menu(item_id)

    @actor_aware
    def move_menu(self, menu_id: str, direction: str):
        normalized = str(direction or "").strip().lower()
        if normalized not in {"up", "down"}:
            raise SystemValidationError("Menu validation failed", [{"field": "direction", "message": "direction is invalid"}])
        item_id = self._parse_menu_id(menu_id)
        menus = self.get_menus()
        index = next((i for i, item in enumerate(menus) if item["id"] == str(item_id)), -1)
        if index < 0:
            raise MenuNotFoundError(f"Menu not found: {menu_id}")
        target = index - 1 if normalized == "up" else index + 1
        if target < 0 or target >= len(menus):
            return menus
        current = menus[index]
        neighbor = menus[target]
        with operation_log_service.audit(
            module_name="菜单管理",
            operation_type=OPERATION_TYPE_UPDATE,
            operation_object=current["code"],
            operation_desc=f"{'上移' if normalized == 'up' else '下移'}菜单",
        ) as audit:
            audit.before = current
            self._core_execute([
                update(menu_table)
                # pi-lens-ignore: unchecked-throwing-call-python
                .where(menu_table.c.menu_id == int(current["id"]))
                .values(
                    # pi-lens-ignore: unchecked-throwing-call-python
                    display_order=int(neighbor["order"]),
                    updated_by=self._default_operator,
                    updated_at=func.current_timestamp(),
                ),
                update(menu_table)
                # pi-lens-ignore: unchecked-throwing-call-python
                .where(menu_table.c.menu_id == int(neighbor["id"]))
                .values(
                    # pi-lens-ignore: unchecked-throwing-call-python
                    display_order=int(current["order"]),
                    updated_by=self._default_operator,
                    updated_at=func.current_timestamp(),
                ),
            ])
            result = self.get_menus()
            audit.after = self._get_menu(item_id)
            return result

    @actor_aware
    def delete_menu(self, menu_id: str):
        with operation_log_service.audit(
            module_name="菜单管理",
            operation_type=OPERATION_TYPE_DELETE,
            operation_object=str(menu_id),
            operation_desc="删除菜单",
        ) as audit:
            before = self._delete_menu(menu_id)
            audit.operation_object = (before or {}).get("code") or str(menu_id)
            audit.before = before

    def _delete_menu(self, menu_id: str):
        item_id = self._parse_menu_id(menu_id)
        before = self._get_menu(item_id)
        if not before:
            raise MenuNotFoundError(f"Menu not found: {menu_id}")
        self._core_execute([delete(menu_table).where(menu_table.c.menu_id == item_id)])
        return before

    def _update_param_category_status(self, category_code: str, status: str):
        normalized = str(status or "").strip().lower()
        if normalized not in DICT_STATUSES:
            raise SystemValidationError("Category validation failed", [{"field": "status", "message": "status is invalid"}])
        row = self._ensure_portal_category(category_code, lock=True)
        count = self._core_fetch(
            select(func.count().label("n"))
            .select_from(code_category.join(
                code_item, code_category.c.category_code == code_item.c.category_code,
            ))
            .where(code_category.c.category_id == row["category_id"])
        )[0]["n"]
        self._write_parameter(
            update(code_category)
            .where(code_category.c.category_id == row["category_id"])
            .values(
                is_active="Y" if normalized == "enabled" else "N",
                updated_by=self._default_operator,
                updated_at=func.current_timestamp(),
            )
        )
        current = self._core_fetch(headers((category_code,)).where(
            code_category.c.category_id == row["category_id"]
        ))
        if not current:
            raise ParamCategoryNotFoundError(f"Parameter category not found: {category_code}")
        # Only the category status was changed. Count the group once.
        return category_payload(row, count), category_payload(current[0], count)


system_management_service = SystemManagementService()
