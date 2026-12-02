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

import ipaddress
import os
from dataclasses import dataclass, field
from pathlib import Path
from typing import Literal
from urllib.parse import urlsplit

ROOT_DIR = Path(__file__).resolve().parents[2]
BACKEND_DIR = ROOT_DIR / "backend"
LOGS_DIR = ROOT_DIR / "logs"

_ENV_FILES = (
    ROOT_DIR / ".env",
    ROOT_DIR / ".env.local",
    BACKEND_DIR / ".env",
    BACKEND_DIR / ".env.local",
)

_TRUE_VALUES = {"1", "true", "yes", "on"}
_PUBLIC_CATALOG_PROFILES = frozenset({"internal", "strict", "disabled"})
PublicCatalogProfile = Literal["internal", "strict", "disabled"]

DEFAULT_DB_CONNECT_TIMEOUT_SECONDS = 30
DEFAULT_DB_STATEMENT_TIMEOUT_MS = 120000
_PROCESS_DB_TIMEOUT_OVERRIDES: dict[str, int] = {}


def parse_bool(value: str | None) -> bool:
    """Return true only for explicitly supported, case-insensitive values."""
    return isinstance(value, str) and value.strip().lower() in _TRUE_VALUES


def parse_comma_separated_values(value: str | None) -> list[str]:
    """Return trimmed non-empty values without applying wildcard matching."""
    if not value:
        return []
    return [item.strip() for item in value.split(",") if item.strip()]


def get_int_env(
    name: str, default: int, *, minimum: int | None = None, maximum: int | None = None
) -> int:
    """Read a bounded integer setting, using *default* for blank or invalid input."""
    try:
        value = int(str(os.getenv(name, "")).strip())
    except (TypeError, ValueError):
        return default
    if (minimum is not None and value < minimum) or (
        maximum is not None and value > maximum
    ):
        return default
    return value


def get_float_env(name: str, default: float, *, minimum: float | None = None) -> float:
    """Read a bounded float setting, using *default* for blank or invalid input."""
    try:
        value = float(str(os.getenv(name, "")).strip())
    except (TypeError, ValueError):
        return default
    return default if minimum is not None and value < minimum else value


def get_string_env(name: str, default: str = "") -> str:
    return os.getenv(name, default).strip() or default


PAGE_SIZE_MAX = 200


def get_page_size_limits(default_size: int) -> tuple[int, int]:
    """Return the service default page size clamped to the global safe maximum."""
    default = max(1, min(int(default_size), PAGE_SIZE_MAX))
    return default, PAGE_SIZE_MAX


def get_default_operator() -> str:
    """Return the fixed name for an explicitly declared system actor.

    This setting is not a universal mutation operator. HTTP request identity
    and caller-supplied actors are resolved by ``application.actor`` first.
    """
    return "system"


def get_auth_session_days() -> int:
    return get_int_env("AUTH_SESSION_DAYS", 14, minimum=1)


def get_session_secret() -> str:
    """Return the required application signed-session secret."""
    secret_key = os.getenv("APP_SECRET_KEY")
    if not secret_key or not secret_key.strip():
        raise RuntimeError(
            "APP_SECRET_KEY must be set to a non-empty secret value before starting the application."
        )
    return secret_key


def get_hybrid_index_source() -> tuple[str, str]:
    """Deployment identities registered on the dedicated snapshot listener."""
    return (os.getenv("DAP_SNAPSHOT_CATALOG_ID", "").strip(),
            os.getenv("DAP_SNAPSHOT_WORKLOAD_ID", "").strip())


def get_rag_search_service_token() -> str:
    """Return a bounded printable server token from deployment Secret storage."""
    token = (os.getenv("RAG_SEARCH_SERVICE_TOKEN") or "").strip()
    if len(token) > 4096 or any(not ("!" <= character <= "~") for character in token):
        return ""
    return token


def get_ai_llm_api_key() -> str:
    """Return a bounded printable LLM API key from deployment Secret storage."""
    api_key = (os.getenv("AI_LLM_API_KEY") or "").strip()
    if len(api_key) > 4096 or any(not ("!" <= character <= "~") for character in api_key):
        return ""
    return api_key


def get_ai_ask_max_concurrency() -> int:
    return get_int_env("AI_ASK_MAX_CONCURRENCY", 2, minimum=1, maximum=16)


def get_ai_ask_max_queue() -> int:
    return get_int_env("AI_ASK_MAX_QUEUE", 4, minimum=0, maximum=128)


def get_ai_ask_queue_wait_ms() -> int:
    return get_int_env("AI_ASK_QUEUE_WAIT_MS", 5000, minimum=0, maximum=10000)


def get_ai_ask_worker_timeout_seconds() -> int:
    return get_int_env("AI_ASK_WORKER_TIMEOUT_SECONDS", 115, minimum=1, maximum=600)


def get_ai_ask_db_timeout_seconds() -> int:
    return get_int_env("AI_ASK_DB_TIMEOUT_SECONDS", 10, minimum=1, maximum=60)


@dataclass(frozen=True)
class AIAskLLMConfig:
    """Server-only OpenAI-compatible endpoint configuration."""

    enabled: bool
    base_url: str
    model: str
    api_key: str = field(repr=False)
    timeout_ms: int
    max_tokens: int
    max_concurrency: int
    disable_thinking: bool = False
    indicator_development_enabled: bool = False

    @property
    def configured(self) -> bool:
        return bool(self.base_url and self.model and self.api_key)


def _validated_ai_llm_base_url(value: str) -> str:
    raw = value.strip()
    if not raw or len(raw) > 2048 or any(ord(character) < 32 for character in raw):
        return ""
    try:
        parsed = urlsplit(raw)
        hostname = parsed.hostname
        _ = parsed.port
    except ValueError:
        return ""
    path = parsed.path.rstrip("/")
    if (
        parsed.scheme not in {"http", "https"}
        or not hostname
        or parsed.username is not None
        or parsed.password is not None
        or parsed.query
        or parsed.fragment
        or "\\" in path
        or any(part in {".", ".."} for part in path.split("/"))
    ):
        return ""
    if parsed.scheme == "http":
        normalized_host = hostname.strip("[]").lower()
        try:
            is_loopback = ipaddress.ip_address(normalized_host).is_loopback
        except ValueError:
            is_loopback = normalized_host == "localhost"
        if not is_loopback:
            return ""
    return f"{parsed.scheme}://{parsed.netloc}{path}"


def get_indicator_development_default() -> bool:
    return parse_bool(get_string_env("AI_INDICATOR_DEVELOPMENT_ENABLED"))


def ai_llm_force_disabled() -> bool:
    """Unknown explicit values deny dispatch, including an explicitly empty value."""
    value = os.getenv("AI_LLM_FORCE_DISABLED")
    return value is not None and value.strip().lower() not in {"0", "false", "no", "off"}


def get_ai_llm_max_concurrency() -> int | None:
    value = get_string_env("AI_LLM_MAX_CONCURRENCY")
    if not value:
        return 2
    try:
        parsed = int(value)
    except ValueError:
        return None
    return parsed if 1 <= parsed <= 16 else None


def get_ai_llm_config() -> AIAskLLMConfig | None:
    """Read LLM settings from deployment configuration without exposing them.

    A missing, malformed, or out-of-range value fails closed. The API returns
    only the enabled boolean; URL, model, and secret never leave the backend.
    """
    base_url = _validated_ai_llm_base_url(os.getenv("AI_LLM_BASE_URL", ""))
    model = (os.getenv("AI_LLM_MODEL") or "").strip()
    api_key = (os.getenv("AI_LLM_API_KEY") or "").strip()
    if (
        not base_url
        or not model
        or len(model) > 128
        or any(ord(character) < 32 for character in model)
        or not api_key
        or len(api_key) > 4096
        or any(not ("!" <= character <= "~") for character in api_key)
    ):
        return None

    raw_limits = (
        ("AI_LLM_TIMEOUT_MS", 30000, 250, 60000),
        ("AI_LLM_MAX_TOKENS", 3072, 64, 4096),
    )
    limits: list[int] = []
    for name, default, minimum, maximum in raw_limits:
        raw = os.getenv(name)
        if raw is None or not raw.strip():
            limits.append(default)
            continue
        try:
            parsed_value = int(raw.strip())
        except ValueError:
            return None
        if parsed_value < minimum or parsed_value > maximum:
            return None
        limits.append(parsed_value)

    concurrency = get_ai_llm_max_concurrency()
    if concurrency is None:
        return None
    return AIAskLLMConfig(
        enabled=parse_bool(os.getenv("AI_ASK_ENABLED")),
        base_url=base_url,
        model=model,
        api_key=api_key,
        timeout_ms=limits[0],
        max_tokens=limits[1],
        max_concurrency=concurrency,
        disable_thinking=parse_bool(os.getenv("AI_LLM_DISABLE_THINKING")),
    )


def get_public_catalog_profile() -> PublicCatalogProfile:
    """Return the validated anonymous catalog exposure profile.

    Invalid values fail startup/request configuration loudly instead of silently
    broadening the anonymous data surface.
    """
    profile = get_string_env("PUBLIC_CATALOG_PROFILE", "internal").lower()
    if profile not in _PUBLIC_CATALOG_PROFILES:
        allowed = ", ".join(sorted(_PUBLIC_CATALOG_PROFILES))
        raise RuntimeError(
            f"PUBLIC_CATALOG_PROFILE must be one of: {allowed}."
        )
    return profile  # type: ignore[return-value]


def get_public_catalog_export_enabled() -> bool:
    """Return whether anonymous bulk export is explicitly enabled."""
    return parse_bool(os.getenv("PUBLIC_CATALOG_EXPORT_ENABLED"))


def get_public_catalog_config() -> dict[str, object]:
    """Return the non-secret public catalog behavior needed by the UI."""
    return {
        "profile": get_public_catalog_profile(),
        "exportEnabled": get_public_catalog_export_enabled(),
    }


def get_runtime_environment() -> str:
    """Return the normalized application runtime environment."""
    return (os.getenv("APP_ENV", "production").strip() or "production").lower()


def get_openapi_docs_enabled() -> bool:
    """Enable HTTP OpenAPI docs only for an explicit development runtime."""
    return get_runtime_environment() == "development"


def get_session_cookie_config() -> dict[str, object]:
    """Return the native signed-session cookie security flags."""
    environment = get_runtime_environment()
    return {
        "SESSION_COOKIE_HTTPONLY": True,
        "SESSION_COOKIE_SAMESITE": "Lax",
        "SESSION_COOKIE_SECURE": environment != "development",
    }


def set_process_db_timeout_overrides(
    *,
    connect_timeout: int,
    socket_timeout: int,
    statement_timeout_ms: int,
) -> None:
    """Apply explicit in-process DB timeout overrides for an isolated worker."""
    _PROCESS_DB_TIMEOUT_OVERRIDES.update(
        {
            "connect_timeout": max(1, int(connect_timeout)),
            "socket_timeout": max(1, int(socket_timeout)),
            "statement_timeout_ms": max(1, int(statement_timeout_ms)),
        }
    )


def clear_process_db_timeout_overrides() -> None:
    """Reset any in-process DB timeout overrides."""
    _PROCESS_DB_TIMEOUT_OVERRIDES.clear()


def get_db_connect_timeout_seconds() -> int:
    return int(
        _PROCESS_DB_TIMEOUT_OVERRIDES.get(
            "connect_timeout", DEFAULT_DB_CONNECT_TIMEOUT_SECONDS
        )
    )


def get_db_statement_timeout_ms() -> int:
    return int(
        _PROCESS_DB_TIMEOUT_OVERRIDES.get(
            "statement_timeout_ms", DEFAULT_DB_STATEMENT_TIMEOUT_MS
        )
    )


def get_db_profile_overrides() -> dict[str, object]:
    """Return secret password and explicit worker timeout overrides for a DB profile.

    Connection structure (type, host, port, database, user, dsn, jdbc_url,
    timeouts) comes from ``database.yaml`` as the single source of truth.
    Only ``ASSET_DB_PASSWORD`` may be injected from environment secret storage.
    """
    overrides: dict[str, object] = dict(_PROCESS_DB_TIMEOUT_OVERRIDES)
    if (password := os.getenv("ASSET_DB_PASSWORD")) and password.strip():
        overrides["password"] = password.strip()
    return overrides


def get_runtime_debug() -> bool:
    return parse_bool(os.getenv("APP_DEBUG"))


def get_trust_proxy_headers() -> bool:
    """Return whether the app trusts client-supplied proxy/forwarded headers.

    Security default is ``False``. Reverse-proxy deployments (Nginx) that want
    accurate client IPs in audit logs must explicitly opt in, so that a client
    cannot forge ``X-Forwarded-For`` on a direct connection.
    """
    return parse_bool(os.getenv("ASSET_TRUST_PROXY_HEADERS"))


def get_runtime_config() -> dict[str, object]:
    """Build the small, security-sensitive runtime configuration surface."""
    environment = get_runtime_environment()
    if environment == "production" and get_runtime_debug():
        raise RuntimeError(
            "APP_DEBUG must be disabled in production; debug tooling must never run there."
        )

    max_content_length = (
        get_int_env("APP_MAX_CONTENT_LENGTH_MB", 128, minimum=1, maximum=512)
        * 1024
        * 1024
    )
    return {
        "SECRET_KEY": get_session_secret(),
        **get_session_cookie_config(),
        "CORS_ORIGINS": parse_comma_separated_values(os.getenv("APP_CORS_ORIGINS")),
        "MAX_CONTENT_LENGTH": max_content_length,
        "SECURITY_HEADERS": {
            "X-Content-Type-Options": "nosniff",
            "X-Frame-Options": "SAMEORIGIN",
            "Referrer-Policy": "strict-origin-when-cross-origin",
        },
    }


def load_runtime_env(*, overwrite: bool = False):
    """Load repository env files, preserving process-owned values by default.

    Later files in ``_ENV_FILES`` override earlier files (so ``backend/.env.local``
    overrides ``backend/.env`` and root ``.env*``), while explicit process
    environment variables take precedence unless ``overwrite=True`` is requested.
    """
    file_values: dict[str, str] = {}
    for env_file in _ENV_FILES:
        if not env_file.exists():
            continue

        for raw_line in env_file.read_text(encoding="utf-8").splitlines():
            line = raw_line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue

            key, value = line.split("=", 1)
            key = key.strip()
            if not key:
                continue

            value = value.strip()
            if len(value) >= 2 and value[0] == value[-1] and value[0] in {'"', "'"}:
                value = value[1:-1]

            file_values[key] = value

    for key, value in file_values.items():
        if overwrite or key not in os.environ:
            os.environ[key] = value
