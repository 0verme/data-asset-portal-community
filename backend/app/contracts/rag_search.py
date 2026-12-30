"""DAP-side HTTP contracts for optional RAG related-asset recommendations.

The outbound request and response models mirror dap-rag-lab HTTP Search Service
v1. DAP remains isolated from ``dap-rag-lab`` implementation packages and only
trusts DAP's current catalog when building browser-visible recommendations.
"""

from __future__ import annotations

import ipaddress
from typing import Annotated, Literal
from urllib.parse import urlsplit

from pydantic import ConfigDict, Field, PrivateAttr, ValidationInfo, field_validator, model_validator

from .models import ContractModel
from .catalog_candidate import CatalogAssetType, IndicatorRegistration, RetrievalSource, ExactIndicatorMatches

RagRecommendationStatus = Literal["disabled", "available", "degraded", "unavailable"]
RagRecommendationReason = Literal[
    "disabled",
    "empty_query",
    "timeout",
    "visibility_unavailable",
    "service_unavailable",
    "service_unauthorized",
    "service_auth_not_configured",
    "index_not_ready",
    "index_generation_conflict",
    "index_review_required",
    "index_source_unverified",
    "scope_policy_mismatch",
    "index_content_stale",
    "index_coverage_incomplete",
    "model_mismatch",
    "invalid_response",
    "busy",
    "partial_search_failure",
    "results_truncated",
    "candidate_not_found",
]
RagSearchStrategy = Literal["keyword", "vector", "hybrid", "auto"]
RetrievalMode = Literal["local", "external"]
RemoteStableId = Annotated[int, Field(strict=True, gt=0)] | Annotated[str, Field(strict=True, min_length=1, max_length=128)]
RemoteLabel = Annotated[str, Field(max_length=128)]
RemoteEvidenceTerm = Annotated[str, Field(max_length=256)]
RagHttpSearchMode = Literal["keyword", "vector", "hybrid", "auto"]


class _RagContractModel(ContractModel):
    model_config = ConfigDict(extra="forbid", populate_by_name=True)


class RagSearchConfig(_RagContractModel):
    """Non-secret administrator configuration persisted by DAP.

    A missing retrieval mode is intentionally preserved for legacy-mode
    inference; it is not eagerly defaulted in stored configuration.
    """

    enabled: bool = False
    # Decode old rows under their original URL validation before resolving
    # the effective Ask mode. Only the stored model accepts this retired value.
    retrieval_mode: RetrievalMode | Literal["hybrid"] | None = Field(default=None, alias="retrievalMode")
    require_index_proof: bool = Field(default=False, alias="requireIndexProof", strict=True, exclude_if=lambda v: not v)
    service_url: str = Field(default="", alias="serviceUrl", max_length=2048)
    strategy: RagSearchStrategy = "auto"
    top_k: int = Field(default=5, alias="topK", ge=1, le=20)
    timeout_ms: int = Field(default=2000, alias="timeoutMs", ge=250, le=10000)

    @property
    def index_proof_required(self) -> bool:
        """An old Hybrid row cannot opt out by omitting the newer stored flag."""
        return self.retrieval_mode == "hybrid" or self.require_index_proof

    @property
    def typed_external_enabled(self) -> bool:
        """The legacy table/field transition must not activate a new asset channel."""
        return self.enabled and self.retrieval_mode in (None, "external")

    @field_validator("service_url")
    @classmethod
    def validate_service_url(cls, value: str, info: ValidationInfo) -> str:
        value = value.strip()
        if not value or info.data.get("retrieval_mode") == "local":
            # Preserve an unused legacy URL in Local mode without making Local
            # depend on the External endpoint's syntax or availability.
            return value
        try:
            parsed = urlsplit(value)
            hostname = parsed.hostname
            # Accessing .port validates malformed/out-of-range port values.
            _ = parsed.port
        except ValueError as error:
            raise ValueError("serviceUrl 格式无效") from error
        if (
            parsed.scheme not in {"http", "https"}
            or not hostname
            or parsed.username is not None
            or parsed.password is not None
            or parsed.query
            or parsed.fragment
            or parsed.path not in {"", "/"}
        ):
            raise ValueError("serviceUrl 必须是无凭据、无路径的 HTTP(S) 服务根地址")
        if parsed.scheme == "http":
            normalized_host = hostname.strip("[]").lower()
            try:
                is_loopback = ipaddress.ip_address(normalized_host).is_loopback
            except ValueError:
                is_loopback = normalized_host == "localhost"
            if not is_loopback:
                raise ValueError("跨服务器 RAG Service 必须使用 HTTPS")
        return value.rstrip("/")

    @model_validator(mode="after")
    def validate_enabled_service(self) -> RagSearchConfig:
        if self.enabled and self.retrieval_mode in {None, "external", "hybrid"} and not self.service_url:
            raise ValueError("启用 External 检索前必须配置 RAG Service URL")
        return self


class RagSearchConfigView(_RagContractModel):
    """Browser-safe configuration; the service token is never serialized."""

    enabled: bool = False
    retrieval_mode: RetrievalMode = Field(default="local", alias="retrievalMode")
    legacy_hybrid: bool = Field(default=False, alias="legacyHybrid", exclude_if=lambda v: not v)
    require_index_proof: bool = Field(default=False, alias="requireIndexProof", exclude_if=lambda v: not v)
    service_url: str = Field(default="", alias="serviceUrl")
    strategy: RagSearchStrategy = "auto"
    top_k: int = Field(default=5, alias="topK", ge=1, le=20)
    timeout_ms: int = Field(default=2000, alias="timeoutMs", ge=250, le=10000)
    token_configured: bool = Field(default=False, alias="tokenConfigured")
    credential_editable: bool = Field(default=True, alias="credentialEditable")


class RagHttpSearchRequest(_RagContractModel):
    """HTTP Search Service v1 request; the service selects retrieval mode."""

    query: str = Field(min_length=1, max_length=500)
    top_k: int = Field(alias="topK", ge=1, le=20)


class RagHttpSearchEvidence(_RagContractModel):
    """Structured v1 evidence; accepted for internal processing only."""

    channel: RemoteLabel
    rank: int = Field(gt=0)
    raw_score: float = Field(alias="rawScore", allow_inf_nan=False)
    matched_terms: list[RemoteEvidenceTerm] = Field(alias="matchedTerms", max_length=32)


class RagHttpSearchRetrieval(_RagContractModel):
    """Bounded retrieval diagnostics returned by the v1 service."""

    requested_mode: RagHttpSearchMode = Field(alias="requestedMode")
    effective_mode: RagHttpSearchMode = Field(alias="effectiveMode")
    channels_used: list[RemoteLabel] = Field(alias="channelsUsed", max_length=8)
    degradation_reason: str | None = Field(default=None, alias="degradationReason", max_length=128)
    route_reason: str | None = Field(default=None, alias="routeReason", max_length=128)


class RagHttpSearchHit(_RagContractModel):
    """Bounded v1 hit; authority/display metadata is never trusted."""

    entity_type: Literal["table", "field"] = Field(alias="entityType")
    asset_id: RemoteStableId = Field(alias="assetId")
    field_id: RemoteStableId | None = Field(default=None, alias="fieldId")
    name: str = Field(max_length=256)
    retrieval_channels: list[RemoteLabel] = Field(alias="retrievalChannels", max_length=8)
    score: float = Field(allow_inf_nan=False)
    evidence: list[RagHttpSearchEvidence] = Field(max_length=8)

    @model_validator(mode="after")
    def validate_stable_identity(self) -> RagHttpSearchHit:
        if self.entity_type == "field" and self.field_id is None:
            raise ValueError("field result requires fieldId")
        if self.entity_type == "table" and self.field_id is not None:
            raise ValueError("table result must not include fieldId")
        return self


class RagHttpSearchResponse(_RagContractModel):
    """HTTP Search Service v1 response with bounded retrieval metadata."""

    status: Literal["ok"]
    index_generation: str = Field(alias="indexGeneration", min_length=1, max_length=256)
    retrieval: RagHttpSearchRetrieval
    results: list[RagHttpSearchHit] = Field(max_length=20)


class RagRelatedTable(_RagContractModel):
    asset_id: int = Field(alias="assetId", gt=0)
    name: str = Field(max_length=256)
    display_name: str = Field(default="", alias="displayName", max_length=256)
    description: str = Field(default="", max_length=2000)
    domain: str = Field(default="", max_length=256)
    layer: str = Field(default="", max_length=32)


class RagRecommendation(_RagContractModel):
    """One typed, bounded asset identity rebuilt from authoritative DAP data."""

    # Internal proof from the projected detail; never accepted from or sent on the wire.
    _registered_caliber: str = PrivateAttr(default="")
    _indicator_registration: IndicatorRegistration | None = PrivateAttr(default=None)
    _detail_clipped: bool = PrivateAttr(default=False)

    asset_id: RemoteStableId = Field(alias="assetId")
    field_id: int | None = Field(default=None, alias="fieldId", gt=0)
    asset_type: CatalogAssetType = Field(alias="assetType")
    name: str = Field(max_length=256)
    display_name: str = Field(default="", alias="displayName", max_length=256)
    description: str = Field(default="", max_length=2000)
    domain: str = Field(default="", max_length=256)
    layer: str = Field(default="", max_length=32)
    related_table: RagRelatedTable | None = Field(default=None, alias="relatedTable")
    retrieval_source: RetrievalSource = Field(default="external", alias="retrievalSource")
    match_evidence: list[RemoteEvidenceTerm] = Field(default_factory=list, alias="matchEvidence", max_length=8)
    evidence: list[str] = Field(default_factory=list, max_length=4)

    @model_validator(mode="after")
    def validate_identity(self) -> RagRecommendation:
        if self.asset_type in {"table", "field"}:
            if isinstance(self.asset_id, bool) or not isinstance(self.asset_id, int):
                raise ValueError("表/字段候选必须使用数字 assetId")
            if self.asset_type == "field":
                if self.field_id is None or self.related_table is None:
                    raise ValueError("字段推荐必须提供 fieldId 和 relatedTable")
                if self.related_table.asset_id != self.asset_id:
                    raise ValueError("relatedTable.assetId 必须与字段父表 assetId 一致")
            elif self.field_id is not None or self.related_table is not None:
                raise ValueError("表推荐不得包含 fieldId 或 relatedTable")
        else:
            if not isinstance(self.asset_id, str) or self.field_id is not None or self.related_table is not None:
                raise ValueError("报表/指标/API 候选必须使用类型化字符串 ID")
        return self


class RagRecommendationsResponse(_RagContractModel):
    """DAP's public optional response; no retrieval score or remote metadata."""

    # Untrusted lookup hints per verified v1 identity. Never part of the public payload.
    _search_terms: dict[tuple[str, int, int | None], set[str]] = PrivateAttr(default_factory=dict)
    _exact_indicators: ExactIndicatorMatches | None = PrivateAttr(default=None)
    _exact_parent_ids: frozenset[int] | None = PrivateAttr(default=None)
    _exact_scoped_fields: tuple[int, frozenset[int]] | None = PrivateAttr(default=None)
    # Complete set of names from the current DAP projection, including field parents.
    # None means that a negative identifier check is not available.
    _catalog_identifiers: frozenset[str] | None = PrivateAttr(default=None)

    query: str = Field(max_length=500)
    status: RagRecommendationStatus
    recommendations: list[RagRecommendation] = Field(default_factory=list, max_length=20)
    count: int = Field(ge=0, le=20)
    elapsed_ms: float = Field(default=0, alias="elapsedMs", ge=0)
    reason_code: RagRecommendationReason | None = Field(default=None, alias="reasonCode")
    results_truncated: bool = Field(default=False, alias="resultsTruncated")

    @model_validator(mode="after")
    def validate_response_state(self) -> RagRecommendationsResponse:
        if self.count != len(self.recommendations):
            raise ValueError("count 必须等于 recommendations 返回数量")
        if self.status in ("disabled", "unavailable") and self.recommendations:
            raise ValueError("disabled/unavailable 状态不得包含推荐结果")
        if self.status == "disabled" and self.reason_code != "disabled":
            raise ValueError("disabled 状态必须使用 disabled reasonCode")
        if self.status == "degraded" and self.reason_code is None:
            raise ValueError("degraded 状态必须说明安全原因码")
        return self


DEFAULT_RAG_SEARCH_CONFIG = RagSearchConfig()


def resolve_retrieval_mode(config: RagSearchConfig | dict) -> RetrievalMode:
    """Select the requested route. Only a verified question can use migrated External."""
    parsed = config if isinstance(config, RagSearchConfig) else RagSearchConfig.model_validate(config)
    if parsed.retrieval_mode in ("local", "external"):
        return parsed.retrieval_mode
    return "external" if parsed.enabled else "local"


class RagSearchConfigUpdate(_RagContractModel):
    """Non-secret configuration. Credential updates are handled separately."""

    enabled: bool = False
    retrieval_mode: RetrievalMode | None = Field(default=None, alias="retrievalMode")
    # A restored baseline may require proof. Updates cannot drop an existing fence.
    require_index_proof: bool = Field(default=False, alias="requireIndexProof", strict=True, exclude_if=lambda v: not v)

    @model_validator(mode="before")
    @classmethod
    def reject_null_explicit_retrieval_mode(cls, value):
        if isinstance(value, dict) and any(
            key in value and value[key] is None for key in ("retrievalMode", "retrieval_mode")
        ):
            raise ValueError("retrievalMode must be local or external when supplied")
        return value
    service_url: str = Field(default="", alias="serviceUrl", max_length=2048)
    strategy: RagSearchStrategy = "auto"
    top_k: int = Field(default=5, alias="topK", ge=1, le=20)
    timeout_ms: int = Field(default=2000, alias="timeoutMs", ge=250, le=10000)

    @model_validator(mode="before")
    @classmethod
    def reject_secrets_in_browser_payload(cls, value):
        if isinstance(value, dict) and any(
            key in value for key in ("token", "serviceToken", "authToken", "authorization")
        ):
            raise ValueError("请使用配置页的专用凭据字段更新 RAG Token。")
        return value

    @model_validator(mode="after")
    def validate_config(self) -> RagSearchConfigUpdate:
        # Validate URL syntax here; enabled-mode requirements depend on the
        # stored legacy configuration and are enforced by the update service.
        payload = self.model_dump(by_alias=True)
        payload["enabled"] = False
        RagSearchConfig.model_validate(payload)
        if self.enabled and self.retrieval_mode == "external" and not self.service_url:
            raise ValueError("启用 External 检索前必须配置 RAG Service URL")
        return self
