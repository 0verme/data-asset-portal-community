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

from __future__ import annotations

# pyright: reportMissingImports=false

import logging
import secrets

from sqlalchemy import func, select, update
from werkzeug.security import check_password_hash, generate_password_hash

from ..application.identity import Identity
from ..db.base import DatabaseConnectionError, redact_sensitive_text
from ..db.facade import database_transaction, resolve_db_profile_name
from ..db.service import CoreAccess
from ..db.tables import admin_user
from ..settings import get_runtime_debug, get_runtime_environment
from .operation_log_service import OPERATION_TYPE_UPDATE

ADMIN_ROLE = "admin"
MAINTAINER_ROLE = "maintainer"
LOGGER = logging.getLogger(__name__)

_AUTH_FAILURE_MESSAGES = {
    "configuration": "认证数据库配置异常，请联系管理员。",
    "unavailable": "认证数据源暂不可用，请稍后重试。",
    "query": "认证数据源查询失败，请稍后重试。",
    "execution": "认证数据源写入失败，请稍后重试。",
}
_AUTH_FAILURE_CODES = {
    "configuration": "AUTH_CONFIGURATION_ERROR",
    # Keep the established data-source code for connection failures while
    # using distinct codes for configuration, query, and write failures.
    "unavailable": "AUTH_DATA_SOURCE_ERROR",
    "query": "AUTH_DATA_SOURCE_QUERY_ERROR",
    "execution": "AUTH_DATA_SOURCE_EXECUTION_ERROR",
}
_AUTH_FAILURE_HINTS = {
    "configuration": "检查数据库配置文件路径、ASSET_DB_PROFILE 及所选 Profile 的必填字段。",
    "unavailable": "检查 DAP 元数据库进程、网络连通性和所选 Profile。",
    "query": "检查认证表结构、迁移状态和数据库权限。",
    "execution": "检查认证表结构、数据库写权限和事务状态。",
}
_AUTH_FAILURE_CATEGORIES = frozenset(_AUTH_FAILURE_MESSAGES)


def _diagnostic_mode_enabled() -> bool:
    """Expose only business-level diagnostics outside production."""
    return get_runtime_debug() and get_runtime_environment() != "production"


def _exception_chain(error: Exception) -> list[Exception]:
    chain: list[Exception] = []
    current: Exception | None = error
    seen: set[int] = set()
    while current is not None and id(current) not in seen:
        seen.add(id(current))
        chain.append(current)
        cause = current.__cause__ or current.__context__
        current = cause if isinstance(cause, Exception) else None
    return chain


def _is_configuration_failure(error: Exception) -> bool:
    if isinstance(error, (FileNotFoundError, KeyError, ValueError)):
        return True
    if isinstance(error, RuntimeError) and not isinstance(error, DatabaseConnectionError):
        message = str(error).lower()
        return any(
            marker in message
            for marker in (
                "missing required database profile",
                "database profile not found",
                "requires database",
                "requires user",
                "requires password",
                "requires jdbc",
                "requires a positive",
                "requires a safe",
            )
        )
    return False


def _is_connection_failure(error: Exception) -> bool:
    if isinstance(error, (DatabaseConnectionError, ConnectionError, TimeoutError, BrokenPipeError)):
        return True
    if isinstance(error, OSError) and not isinstance(error, FileNotFoundError):
        return True

    error_name = type(error).__name__.lower()
    if error_name in {"interfaceerror", "disconnectionerror", "connectionexception"}:
        return True
    if error_name in {"operationalerror", "databaseerror"}:
        message = str(error).lower()
        return any(
            marker in message
            for marker in ("connect", "connection", "refused", "timeout", "server", "unavailable")
        )
    return False


def _classify_data_source_failure(error: Exception, operation: str) -> str:
    chain = _exception_chain(error)
    if any(_is_configuration_failure(item) for item in chain):
        return "configuration"
    if any(_is_connection_failure(item) for item in chain):
        return "unavailable"
    return "query" if operation == "query" else "execution"


def _root_cause(error: Exception) -> Exception:
    return _exception_chain(error)[-1]


class AuthError(Exception):
    code = "AUTH_ERROR"
    status_code = 400

    def __init__(self, message: str):
        super().__init__(message)
        self.message = message

    def to_dict(self):
        return {"code": self.code, "message": self.message}


class AuthValidationError(AuthError):
    code = "INVALID_CREDENTIALS"
    status_code = 401


class PasswordChangeError(AuthError):
    def __init__(self, code: str, message: str, *, status_code: int = 400):
        self.code = code
        self.status_code = status_code
        super().__init__(message)


def new_session_version(previous: int = 0) -> int:
    """Issue a fresh generation even when a deleted username and ID are reused."""
    version = secrets.randbelow(2_147_483_647) + 1
    while version == previous:
        version = secrets.randbelow(2_147_483_647) + 1
    return version


def _password_change_values(payload: object) -> tuple[str, str]:
    if not isinstance(payload, dict) or set(payload) != {"currentPassword", "newPassword"}:
        raise PasswordChangeError("INVALID_PASSWORD_CHANGE", "请仅提交当前密码和新密码。")
    current, new = payload["currentPassword"], payload["newPassword"]
    if not isinstance(current, str) or not current:
        raise PasswordChangeError("INVALID_PASSWORD_CHANGE", "请输入当前密码。")
    if not isinstance(new, str) or not 8 <= len(new) <= 128 or not new.strip():
        raise PasswordChangeError("INVALID_PASSWORD_CHANGE", "新密码须为 8 至 128 个字符，且不能全为空白。")
    try:
        current.encode("utf-8")
        new.encode("utf-8")
    except UnicodeEncodeError:
        raise PasswordChangeError("INVALID_PASSWORD_CHANGE", "密码包含无效字符。") from None
    if current == new:
        raise PasswordChangeError("PASSWORD_UNCHANGED", "新密码不能与当前密码相同。")
    return current, new


class AuthDataSourceError(AuthError):
    code = "AUTH_DATA_SOURCE_ERROR"
    status_code = 503

    def __init__(
        self,
        message: str,
        *,
        category: str = "unavailable",
        cause_type: str | None = None,
    ):
        normalized_category = category if category in _AUTH_FAILURE_CATEGORIES else "unavailable"
        self.category = normalized_category
        self.code = _AUTH_FAILURE_CODES[normalized_category]
        self.cause_type = cause_type or self.__class__.__name__
        # Messages crossing the HTTP boundary are always controlled copies;
        # callers must never be able to place SQL, DSNs, or credentials here.
        super().__init__(_AUTH_FAILURE_MESSAGES[normalized_category])

    def to_dict(self):
        payload = super().to_dict()
        if _diagnostic_mode_enabled():
            payload["details"] = {
                "category": self.category,
                "causeType": self.cause_type,
                "hint": _AUTH_FAILURE_HINTS[self.category],
            }
        return payload


class AuthConfigurationError(AuthDataSourceError):
    def __init__(self, message: str, *, cause_type: str | None = None):
        super().__init__(message, category="configuration", cause_type=cause_type)


class AuthDataSourceUnavailableError(AuthDataSourceError):
    def __init__(self, message: str, *, cause_type: str | None = None):
        super().__init__(message, category="unavailable", cause_type=cause_type)


class AuthQueryError(AuthDataSourceError):
    def __init__(self, message: str, *, cause_type: str | None = None):
        super().__init__(message, category="query", cause_type=cause_type)


class AuthExecutionError(AuthDataSourceError):
    def __init__(self, message: str, *, cause_type: str | None = None):
        super().__init__(message, category="execution", cause_type=cause_type)


class AuthService:
    def __init__(self):
        self._db = CoreAccess(
            profile_getter=self._profile,
            error_factory=AuthDataSourceError,
        )

    def _profile(self) -> str:
        return resolve_db_profile_name()

    @staticmethod
    def _map_data_source_error(error: Exception, operation: str) -> AuthDataSourceError:
        category = _classify_data_source_failure(error, operation)
        cause = _root_cause(error)
        cause_type = type(cause).__name__
        safe_reason = redact_sensitive_text(str(cause))
        LOGGER.error(
            "Authentication data source failure: operation=%s category=%s cause=%s reason=%s",
            operation,
            category,
            cause_type,
            safe_reason,
        )
        error_types = {
            "configuration": AuthConfigurationError,
            "unavailable": AuthDataSourceUnavailableError,
            "query": AuthQueryError,
            "execution": AuthExecutionError,
        }
        error_type = error_types[category]
        return error_type(
            _AUTH_FAILURE_MESSAGES[category],
            cause_type=cause_type,
        )

    def _fetch_rows(self, statement) -> list[dict]:
        try:
            # CoreAccess resolves once and passes that exact profile to the DB
            # facade; do not resolve separately for diagnostics and execution.
            return self._db.fetch_rows(statement)
        except Exception as error:
            raise self._map_data_source_error(error, "query") from error

    def _execute(self, statement) -> int:
        try:
            return self._db.execute(statement)
        except Exception as error:
            raise self._map_data_source_error(error, "execution") from error

    def _fetch_user(self, username: str) -> dict | None:
        statement = (
            select(
                admin_user.c.id,
                admin_user.c.username,
                admin_user.c.password_hash,
                admin_user.c.session_version,
                admin_user.c.display_name,
                admin_user.c.status,
                admin_user.c.role,
            )
            .where(admin_user.c.username == username)
            .limit(1)
        )
        rows = self._fetch_rows(statement)
        return rows[0] if rows else None

    def authenticate(self, username: str, password: str) -> dict:
        normalized_user = (username or "").strip()
        if not normalized_user:
            raise AuthValidationError("请输入账号。")
        if not password:
            raise AuthValidationError("请输入密码。")

        user = self._fetch_user(normalized_user)
        if not user or (user.get("status") or "").upper() != "ACTIVE":
            raise AuthValidationError("账号或密码不正确，请重试。")
        if not check_password_hash(user.get("password_hash") or "", password):
            raise AuthValidationError("账号或密码不正确，请重试。")

        # The provider may accept an equivalent spelling at login. Use the
        # account returned by the verified lookup for every subsequent audit.
        account = user["username"]
        self._execute(
            update(admin_user)
            .where(admin_user.c.username == account)
            .values(
                last_login_at=func.current_timestamp(),
                updated_at=func.current_timestamp(),
            )
        )

        return {
            # Preserve an unknown role as a constrained identity. The
            # authorization core resolves current role state and fails closed;
            # authentication must never silently upgrade it to admin.
            "role": str(user.get("role") or "").strip().lower(),
            "user": account,
            "name": user.get("display_name") or account,
            # Capture the version of the exact credential that was checked.
            # Re-reading after a concurrent password change could bless an old login.
            "_session_version": int(user.get("session_version", 0)),
        }

    def change_password(self, identity: Identity, payload: object, *, operation_logs) -> None:
        """Change only the caller's credentials; retire every previous cookie."""
        from .account_activity import record_password_notice

        if not identity.user or identity.session_version is None:
            raise AuthValidationError("请先登录。")
        if self._profile() == "public_demo":
            raise PasswordChangeError(
                "DEMO_PASSWORD_CHANGE_DISABLED", "公共演示环境不支持修改密码。", status_code=403,
            )
        current, new = _password_change_values(payload)
        row = self._fetch_user(identity.user)
        if (not row or (row["status"] or "").upper() != "ACTIVE" or row["username"] != identity.user
                or row["session_version"] != identity.session_version):
            raise AuthValidationError("当前登录已失效。")
        if not check_password_hash(row["password_hash"], current):
            raise PasswordChangeError("CURRENT_PASSWORD_INCORRECT", "当前密码不正确。", status_code=403)

        user_id = int(row["id"])
        version = new_session_version(identity.session_version)
        # Hash before the write transaction. Compare the checked row at update
        # time so concurrent changes and administrator resets cannot be lost.
        statement = (
            update(admin_user)
            .where(
                admin_user.c.id == user_id,
                admin_user.c.username == identity.user,
                admin_user.c.status == row["status"],
                admin_user.c.session_version == identity.session_version,
                admin_user.c.password_hash == row["password_hash"],
            )
            .values(password_hash=build_password_hash(new), session_version=version,
                    updated_at=func.current_timestamp())
        )
        try:
            with database_transaction() as transaction, operation_logs.audit(
                module_name="用户管理",
                operation_type=OPERATION_TYPE_UPDATE,
                operation_object=identity.user,
                operation_desc="自助修改密码",
                transaction=transaction,
            ):
                if self._db.execute(statement) != 1:
                    raise PasswordChangeError(
                        "PASSWORD_CHANGE_CONFLICT", "账号状态已变更，请重新登录。", status_code=409,
                    )
                record_password_notice(self._db, user_id)
        except PasswordChangeError:
            raise
        except Exception as error:
            # Driver exception strings may include bound hashes. Never log
            # the statement, its parameters or the original exception here.
            LOGGER.error("Password change rolled back: %s", type(error).__name__)
            raise AuthExecutionError("更新密码失败。", cause_type=type(error).__name__) from None


def build_password_hash(password: str) -> str:
    return generate_password_hash(password)


auth_service = AuthService()
