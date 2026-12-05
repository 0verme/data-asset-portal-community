"""FastAPI-native common infrastructure routes."""

# pyright: reportMissingImports=false
# pyright: reportAttributeAccessIssue=false

from __future__ import annotations

import logging
from collections.abc import Callable
from typing import Any

from fastapi import (  # pyright: ignore[reportAttributeAccessIssue]
    APIRouter,
    Depends,
    FastAPI,
    Query,
    Response,
)
from fastapi.responses import JSONResponse  # pyright: ignore[reportMissingImports]

from ...application import RequestContext
from ...build_info import ProductVersion, load_product_version
from ...core.capabilities import capabilities_public_payload
from ...services.search_provider import SCOPE_ALL, SearchDataSourceError
from ...migrations.search_hot_keyword_seed import DEVELOPMENT_CATEGORY
from ...services.indicator_development_execution import development_access
from ...services.search_hot_keyword_service import SearchHotKeywordDataSourceError
from ...contracts.models import SearchHotKeywordsResponse
from ...contracts.rag_search import RagRecommendationsResponse
from ..dependencies import (
    get_authorization_service,
    get_request_context,
    require_public_catalog_access,
)
from ..errors import _service_error_response
from ..public_catalog import profile_for_request, project_public_catalog_value
from ...settings import get_public_catalog_config

LOGGER = logging.getLogger(__name__)


def _register_infrastructure_routes(
    app: FastAPI,
    capabilities: dict[str, Any],
    portal_service: Any,
    search_provider: Any,
    search_hot_keyword_service: Any,
    rag_recommendation_service: Any | None = None,
    *,
    ai_ask_enabled: Callable[[], bool],
) -> None:
    version_router = APIRouter(prefix="/api/version", tags=["version"])
    version = load_product_version()

    @version_router.get("")
    def get_version() -> ProductVersion:
        return version

    # ``/api/capabilities`` is a compatibility endpoint for the open
    # repository-module contract. It does not perform dependency readiness,
    # menu, RBAC, profile, license, or route-registration gating.
    capabilities_router = APIRouter(
        prefix="/api/capabilities", tags=["capabilities-native"]
    )

    @capabilities_router.get("", response_model=None)
    def get_capabilities():
        return JSONResponse(
            content=capabilities_public_payload(capabilities)
        )

    public_catalog_router = APIRouter(
        prefix="/api/public-catalog",
        tags=["public-catalog-native"],
    )

    @public_catalog_router.get("/config", response_model=None)
    def get_public_catalog_configuration():
        return JSONResponse(content=get_public_catalog_config())

    portal_router = APIRouter(
        prefix="/api/portal",
        tags=["portal-native"],
        dependencies=[Depends(require_public_catalog_access)],
    )

    @portal_router.get("/stats", response_model=None)
    def get_portal_stats(
        context: RequestContext = Depends(get_request_context),
        authorization: Any = Depends(get_authorization_service),
    ):
        try:
            items = portal_service.get_stats()
        except Exception:
            LOGGER.exception("portal stats unavailable")
            return JSONResponse(status_code=503, content={"error": {
                "code": "PORTAL_STATS_UNAVAILABLE",
                "message": "统计暂时不可用，请稍后重试。",
            }})
        profile = profile_for_request(context, authorization)
        return JSONResponse(
            content=project_public_catalog_value({"items": items}, profile=profile)
        )

    @portal_router.get("/readiness", response_model=None)
    def get_portal_readiness(
        module: str | None = Query(default=None, max_length=64),
        context: RequestContext = Depends(get_request_context),
        authorization: Any = Depends(get_authorization_service),
    ):
        normalized_module = str(module or "").strip() or None
        try:
            result = portal_service.get_readiness(normalized_module)
        except ValueError as error:
            return JSONResponse(
                status_code=422,
                content={
                    "error": {
                        "code": "VALIDATION_FAILED",
                        "message": str(error),
                        "details": [{"field": "module", "message": str(error)}],
                    }
                },
            )
        except Exception:
            LOGGER.exception("portal readiness unavailable")
            return JSONResponse(
                status_code=503,
                content={
                    "error": {
                        "code": "PORTAL_READINESS_UNAVAILABLE",
                        "message": "模块就绪度统计暂时不可用，请稍后重试。",
                    }
                },
            )
        profile = profile_for_request(context, authorization)
        payload = {"data": result} if normalized_module else {"items": result}
        return JSONResponse(
            content=project_public_catalog_value(payload, profile=profile)
        )

    search_router = APIRouter(
        prefix="/api/search",
        tags=["search-native"],
        dependencies=[Depends(require_public_catalog_access)],
    )

    @search_router.get(
        "/hot-keywords", response_model=SearchHotKeywordsResponse, response_model_exclude_unset=True,
    )
    def get_search_hot_keywords(
        response: Response,
        include_development: bool = Query(default=False, alias="includeDevelopment"),
        include_groups: bool = Query(default=False, alias="includeGroups"),
        context: RequestContext = Depends(get_request_context),
        authorization: Any = Depends(get_authorization_service),
    ):
        try:
            items = search_hot_keyword_service.get_hot_keywords()
            groups = search_hot_keyword_service.get_groups() if include_groups else None
        except SearchHotKeywordDataSourceError as error:
            return _service_error_response(error, 500)
        # Legacy clients treat every non-AI-example category as a search term.
        if not include_development or development_access(context, authorization, ask_enabled=ai_ask_enabled) is None:
            items = [row for row in items if row["category"] != DEVELOPMENT_CATEGORY]
        response.headers["Cache-Control"] = "private, no-store"
        profile = profile_for_request(context, authorization)
        payload = {"items": items}
        if groups is not None:
            payload["groups"] = groups
        return project_public_catalog_value(payload, profile=profile)

    @search_router.get("/recommendations", response_model=RagRecommendationsResponse)
    def get_rag_recommendations(
        query: str = Query(default="", alias="q", max_length=500),
        context: RequestContext = Depends(get_request_context),
        authorization: Any = Depends(get_authorization_service),
    ):
        # This route shares the ordinary search router's public-catalog gate.
        # The adapter receives the same per-request profile as deterministic search.
        if rag_recommendation_service is None:
            return RagRecommendationsResponse(
                query=query.strip(),
                status="disabled",
                recommendations=[],
                count=0,
                elapsedMs=0,
                reasonCode="disabled",
            )
        profile = profile_for_request(context, authorization)
        return rag_recommendation_service.recommend(query.strip(), profile=profile)

    @search_router.get("", response_model=None)
    def unified_search(
        query: str = Query(default="", alias="q"),
        scope: str | None = Query(default=None),
        search_type: str | None = Query(default=None, alias="type"),
        module: str | None = Query(default=None),
        limit: str = Query(default="5"),
        context: RequestContext = Depends(get_request_context),
        authorization: Any = Depends(get_authorization_service),
    ):
        effective_scope = scope or search_type or module or SCOPE_ALL
        profile = profile_for_request(context, authorization)
        try:
            result = search_provider.search(
                query,
                scope=effective_scope,
                limit=limit,
                profile=profile,
            )
        except SearchDataSourceError as error:
            return _service_error_response(error, 500)
        return JSONResponse(content=project_public_catalog_value(result, profile=profile))

    app.include_router(public_catalog_router)
    app.include_router(version_router)
    app.include_router(capabilities_router)
    app.include_router(portal_router)
    app.include_router(search_router)
