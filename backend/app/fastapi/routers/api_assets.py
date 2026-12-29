"""API asset FastAPI adapter routes."""

# pyright: reportMissingImports=false
# pyright: reportAttributeAccessIssue=false

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Body, Depends, FastAPI, Query
from fastapi.responses import JSONResponse

from ...application import RequestContext
from ...contracts import (
    ApiAssetItem,
    ApiAssetListResponse,
    ApiAssetRequest,
    DataEnvelope,
    MessageDataResponse,
    validate_contract,
)
from ...services.api_asset_service import ApiAssetError
from ..readiness import readiness_filter
from ..dependencies import (
    get_authorization_service,
    get_request_context,
    require_permission,
    require_public_catalog_access,
)
from ..errors import _service_error_response
from ..public_catalog import profile_for_request, redact_public_api_asset


def _register_api_asset_routes(app: FastAPI, service: Any) -> None:
    router = APIRouter(
        prefix="/api/api-assets",
        tags=["api-asset-migration"],
        dependencies=[Depends(require_public_catalog_access)],
    )

    def get_service() -> Any:
        return service

    def error_response(error: ApiAssetError) -> JSONResponse:
        return _service_error_response(error, error.status)

    def request_payload(payload: ApiAssetRequest | None) -> dict[str, Any] | None:
        return None if payload is None else payload.model_dump(exclude_unset=True)

    def items_payload(payload: dict[str, Any] | None) -> list[Any] | None:
        return payload.get("items") if isinstance(payload, dict) else None

    @router.get("", response_model=None)
    def list_assets(
        keyword: str | None = Query(default=None),
        status: str | None = Query(default=None),
        method: str | None = Query(default=None),
        downstream_system_id: str | None = Query(
            default=None, alias="downstreamSystemId"
        ),
        readiness: dict = Depends(readiness_filter("apiAsset", "api_asset:read")),
        current_service: Any = Depends(get_service),
        context: Any = Depends(get_request_context),
        authorization: Any = Depends(get_authorization_service),
    ):
        try:
            data = {
                "items": current_service.get_assets(
                    keyword, status, method, downstream_system_id,
                    **readiness,
                )
            }
            profile = profile_for_request(context, authorization)
            data["items"] = [
                redact_public_api_asset(item, profile=profile)
                for item in data["items"]
            ]
        except ApiAssetError as error:
            return error_response(error)
        return JSONResponse(content=validate_contract(data, ApiAssetListResponse))

    @router.get("/page", response_model=None)
    def page_assets(
        keyword: str | None = Query(default=None),
        status: str | None = Query(default=None),
        method: str | None = Query(default=None),
        downstream_system_id: str | None = Query(
            default=None, alias="downstreamSystemId"
        ),
        page: str | None = Query(default=None),
        page_size: str | None = Query(default=None, alias="pageSize"),
        view: str | None = Query(default=None),
        include_system_facets: bool = Query(default=True, alias="includeSystemFacets"),
        readiness: dict = Depends(readiness_filter("apiAsset", "api_asset:read")),
        current_service: Any = Depends(get_service),
        context: Any = Depends(get_request_context),
        authorization: Any = Depends(get_authorization_service),
    ):
        try:
            data = current_service.get_assets_page(
                keyword=keyword,
                status=status,
                method=method,
                downstream_system_id=downstream_system_id,
                page=page,
                page_size=page_size,
                view=view,
                include_system_facets=include_system_facets,
                **readiness,
            )
            profile = profile_for_request(context, authorization)
            data["items"] = [
                redact_public_api_asset(item, profile=profile)
                for item in data["items"]
            ]
        except ApiAssetError as error:
            return error_response(error)
        return JSONResponse(content=validate_contract(data, ApiAssetListResponse))

    @router.get("/systems", response_model=None, name="systems")
    @router.get("/downstream-systems", response_model=None)
    def downstream_systems(
        keyword: str | None = Query(default=None),
        page: str | None = Query(default=None),
        page_size: str | None = Query(default=None, alias="pageSize"),
        used_only: bool = Query(default=False, alias="usedOnly"),
        selected_id: str | None = Query(default=None, alias="selectedId"),
        current_service: Any = Depends(get_service),
        context: Any = Depends(get_request_context),
        authorization: Any = Depends(get_authorization_service),
    ):
        profile = profile_for_request(context, authorization)
        try:
            if page is None and page_size is None and not used_only and selected_id is None:
                data = {"items": current_service.get_downstream_systems(keyword)}
            else:
                data = current_service.get_downstream_systems_page(
                    keyword=keyword, page=page, page_size=page_size, used_only=used_only,
                    selected_id=selected_id, profile=profile,
                )
        except ApiAssetError as error:
            return error_response(error)
        return JSONResponse(content=redact_public_api_asset(data, profile=profile))

    @router.get("/{api_code}", response_model=None)
    def detail(
        api_code: str,
        view: str | None = Query(default=None),
        current_service: Any = Depends(get_service),
        context: Any = Depends(get_request_context),
        authorization: Any = Depends(get_authorization_service),
    ):
        try:
            options = {"view": view} if view in ("reader", "editor") else {}
            data = {"data": current_service.get_asset(api_code, **options)}
            profile = profile_for_request(context, authorization)
            data["data"] = redact_public_api_asset(data["data"], profile=profile)
        except ApiAssetError as error:
            return error_response(error)
        return JSONResponse(content=validate_contract(data, DataEnvelope[ApiAssetItem]))

    @router.post("", response_model=None, status_code=201)
    def create(
        payload: ApiAssetRequest | None = Body(default=None),
        _context: RequestContext = Depends(require_permission("api_asset:write")),
        current_service: Any = Depends(get_service),
    ):
        try:
            data = {
                "message": "API asset created",
                "data": current_service.create(request_payload(payload)),
            }
        except ApiAssetError as error:
            return error_response(error)
        return JSONResponse(
            status_code=201,
            content=validate_contract(data, MessageDataResponse[ApiAssetItem]),
        )

    @router.put("/{api_code}", response_model=None)
    def update(
        api_code: str,
        payload: ApiAssetRequest | None = Body(default=None),
        _context: RequestContext = Depends(require_permission("api_asset:write")),
        current_service: Any = Depends(get_service),
    ):
        try:
            data = {
                "message": "API asset updated",
                "data": current_service.update(api_code, request_payload(payload)),
            }
        except ApiAssetError as error:
            return error_response(error)
        return JSONResponse(
            content=validate_contract(data, MessageDataResponse[ApiAssetItem])
        )

    @router.patch("/{api_code}/status", response_model=None)
    def status(
        api_code: str,
        payload: ApiAssetRequest | None = Body(default=None),
        _context: RequestContext = Depends(require_permission("api_asset:write")),
        current_service: Any = Depends(get_service),
    ):
        try:
            data = {
                "message": "API asset status updated",
                "data": current_service.update_status(
                    api_code, request_payload(payload)
                ),
            }
        except ApiAssetError as error:
            return error_response(error)
        return JSONResponse(
            content=validate_contract(data, MessageDataResponse[ApiAssetItem])
        )

    @router.delete("/{api_code}", response_model=None)
    def delete(
        api_code: str,
        _context: RequestContext = Depends(require_permission("api_asset:write")),
        current_service: Any = Depends(get_service),
    ):
        try:
            current_service.delete(api_code)
        except ApiAssetError as error:
            return error_response(error)
        return JSONResponse(content={"message": "API asset deleted"})

    for suffix, kind, message in (
        ("params", "params", "API params updated"),
        ("response-fields", "responseFields", "API response fields updated"),
        ("relations", "relations", "API relations updated"),
    ):

        @router.put(f"/{{api_code}}/{suffix}", response_model=None)
        def replace_rows(
            api_code: str,
            payload: dict[str, Any] | None = Body(default=None),
            _context: RequestContext = Depends(require_permission("api_asset:write")),
            current_service: Any = Depends(get_service),
            kind=kind,
            message=message,
        ):
            try:
                data = {
                    "message": message,
                    "data": current_service.replace_rows(
                        api_code, items_payload(payload), kind
                    ),
                }
            except ApiAssetError as error:
                return error_response(error)
            return JSONResponse(
                content=validate_contract(data, MessageDataResponse[ApiAssetItem])
            )

    app.include_router(router)
