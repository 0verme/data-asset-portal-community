"""Indicator FastAPI adapter routes."""

# pyright: reportMissingImports=false
# pyright: reportAttributeAccessIssue=false

from __future__ import annotations

import json
from decimal import Decimal
from typing import Any

from fastapi import APIRouter, Body, Depends, FastAPI, Query, Request
from fastapi.routing import APIRoute
from fastapi.responses import JSONResponse

from ...application import RequestContext
from ...contracts import (
    DataEnvelope,
    IndicatorDimensionListResponse,
    IndicatorItem,
    IndicatorListResponse,
    IndicatorRequest,
    MessageDataResponse,
    validate_contract,
)
from ...contracts.reference_options import IndicatorChoice, ReferencePage
from ...services.indicator_service import (
    IndicatorAlreadyExistsError,
    IndicatorDataSourceError,
    IndicatorNotFoundError,
    IndicatorValidationError,
)
from ..readiness import readiness_filter
from ..reference_options import indicator_query
from ..dependencies import (
    get_authorization_service,
    get_request_context,
    require_permission,
    require_public_catalog_access,
)
from ..public_catalog import profile_for_request, project_public_catalog_value
from ..errors import _service_error_response


class _IndicatorBody(Request):
    async def json(self) -> Any:
        # A fractional token can round to a valid, different table/field ID
        # before Pydantic sees it. Keep integers as ints, decimals exact.
        return json.loads(await self.body(), parse_float=Decimal)


class _IndicatorRoute(APIRoute):
    def get_route_handler(self):
        handler = super().get_route_handler()
        if self.body_field is None:
            return handler

        async def read_body(request: Request):
            return await handler(_IndicatorBody(request.scope, request.receive))

        return read_body


def _indicator_payload(payload: IndicatorRequest | None) -> dict[str, Any] | None:
    if payload is None:
        return None
    return payload.model_dump(by_alias=True, exclude_unset=True)


def _register_indicator_routes(app: FastAPI, service: Any) -> None:
    router = APIRouter(
        prefix="/api/indicators",
        route_class=_IndicatorRoute,
        tags=["indicator-pilot"],
        dependencies=[Depends(require_public_catalog_access)],
    )

    def get_service() -> Any:
        return service

    def project_for_request(value: Any, context: RequestContext, authorization: Any) -> Any:
        return project_public_catalog_value(
            value, profile=profile_for_request(context, authorization)
        )

    @router.get("", response_model=None)
    def get_indicators(
        keyword: str | None = Query(default=None),
        dimension: str | None = Query(default=None),
        dimension_unassigned: bool = Query(default=False, alias="dimensionUnassigned"),
        status: str | None = Query(default=None),
        page: str | None = Query(default=None),
        page_size: str | None = Query(default=None, alias="pageSize"),
        limit: str | None = Query(default=None),
        sort_key: str | None = Query(default=None, alias="sortKey"),
        sort_direction: str | None = Query(default=None, alias="sortDirection"),
        summary: bool = Query(default=False),
        include_dimensions: bool = Query(default=False, alias="includeDimensions"),
        readiness: dict = Depends(readiness_filter("indicator", "indicator:read")),
        current_service: Any = Depends(get_service),
        context: RequestContext = Depends(get_request_context),
        authorization: Any = Depends(get_authorization_service),
    ):
        profile = profile_for_request(context, authorization)
        try:
            if summary or include_dimensions or any(value is not None for value in (page, page_size, limit)):
                payload = current_service.get_indicator_page(
                    keyword=keyword, dimension=dimension,
                    dimension_unassigned=dimension_unassigned, status=status, page=page,
                    page_size=page_size if page_size is not None else limit,
                    sort_key=sort_key, sort_direction=sort_direction,
                    profile=profile,
                    summary=summary, include_dimensions=include_dimensions, **readiness,
                )
            else:
                payload = {"items": current_service.get_indicators(
                    keyword=keyword, dimension=dimension,
                    dimension_unassigned=dimension_unassigned, status=status,
                    profile=profile, **readiness,
                )}
        except IndicatorDataSourceError as error:
            return _service_error_response(error, 500)
        # The service has merged counts under visible labels. Names like
        # "owner" are dimension values, not keys identifying person fields.
        payload["items"] = project_public_catalog_value(payload["items"], profile=profile)
        if "dimensions" in payload:
            payload["dimensions"] = project_public_catalog_value(payload["dimensions"], profile=profile)
        return JSONResponse(content=validate_contract(payload, IndicatorListResponse))

    @router.get(
        "/dimensions",
        response_model=None,
        summary="查询指标维度目录",
        description=(
            "返回由指标数据自动发现的维度目录（code / label / count）。"
            "统计口径与 GET /api/indicators 完全一致（同样的删除标记、权限与筛选条件），"
            "因此各维度 count 之和等于未筛选的指标总数；label 来自参数字典与指标路径配置，"
            "未登记的维度码回退为码值本身，不会被静默过滤。"
        ),
    )
    def get_indicator_dimensions(
        current_service: Any = Depends(get_service),
        context: RequestContext = Depends(get_request_context),
        authorization: Any = Depends(get_authorization_service),
    ):
        try:
            items = current_service.get_dimension_catalog()
        except IndicatorDataSourceError as error:
            return _service_error_response(error, 500)
        return JSONResponse(
            content=validate_contract(
                {"items": project_for_request(items, context, authorization)}, IndicatorDimensionListResponse
            )
        )

    @router.get("/references/items", response_model=None)
    def get_indicator_references(
        query: dict = Depends(indicator_query),
        current_service: Any = Depends(get_service),
        context: RequestContext = Depends(get_request_context),
        authorization: Any = Depends(get_authorization_service),
    ):
        profile = profile_for_request(context, authorization)
        try:
            page = current_service.get_indicator_references(profile=profile, **query)
        except IndicatorDataSourceError as error:
            return _service_error_response(error, 503)
        payload = project_public_catalog_value(page, profile=profile)
        return JSONResponse(content=validate_contract(payload, ReferencePage[IndicatorChoice]))

    @router.get("/{indicator_id}/detail", response_model=None)
    @router.get("/{indicator_id}", response_model=None)
    def get_indicator_detail(
        indicator_id: str,
        current_service: Any = Depends(get_service),
        context: RequestContext = Depends(get_request_context),
        authorization: Any = Depends(get_authorization_service),
    ):
        try:
            data = current_service.get_indicator_detail(indicator_id)
        except IndicatorNotFoundError as error:
            return _service_error_response(error, 404)
        except IndicatorDataSourceError as error:
            return _service_error_response(error, 500)
        data = project_for_request(data, context, authorization)
        return JSONResponse(
            content=validate_contract({"data": data}, DataEnvelope[IndicatorItem])
        )

    @router.post("", response_model=None, status_code=201)
    def create_indicator(
        payload: IndicatorRequest | None = Body(default=None),
        _context: RequestContext = Depends(require_permission("indicator:write")),
        current_service: Any = Depends(get_service),
    ):
        try:
            data = current_service.create_indicator(_indicator_payload(payload))
        except IndicatorValidationError as error:
            return _service_error_response(error, 422)
        except IndicatorAlreadyExistsError as error:
            return _service_error_response(error, 409)
        except IndicatorDataSourceError as error:
            return _service_error_response(error, 500)
        return JSONResponse(
            status_code=201,
            content=validate_contract(
                {"message": "指标创建成功", "data": data},
                MessageDataResponse[IndicatorItem],
            ),
        )

    @router.put("/{indicator_id}", response_model=None)
    def update_indicator(
        indicator_id: str,
        payload: IndicatorRequest | None = Body(default=None),
        _context: RequestContext = Depends(require_permission("indicator:write")),
        current_service: Any = Depends(get_service),
    ):
        try:
            data = current_service.update_indicator(
                indicator_id,
                _indicator_payload(payload),
            )
        except IndicatorNotFoundError as error:
            return _service_error_response(error, 404)
        except IndicatorValidationError as error:
            return _service_error_response(error, 422)
        except IndicatorAlreadyExistsError as error:
            return _service_error_response(error, 409)
        except IndicatorDataSourceError as error:
            return _service_error_response(error, 500)
        return JSONResponse(
            content=validate_contract(
                {"message": "指标更新成功", "data": data},
                MessageDataResponse[IndicatorItem],
            )
        )

    @router.patch("/{indicator_id}/status", response_model=None)
    def patch_indicator_status(
        indicator_id: str,
        payload: IndicatorRequest | None = Body(default=None),
        _context: RequestContext = Depends(require_permission("indicator:write")),
        current_service: Any = Depends(get_service),
    ):
        body = _indicator_payload(payload) or {}
        try:
            data = current_service.patch_status(indicator_id, body.get("status"))
        except IndicatorNotFoundError as error:
            return _service_error_response(error, 404)
        except IndicatorValidationError as error:
            return _service_error_response(error, 422)
        except IndicatorDataSourceError as error:
            return _service_error_response(error, 500)
        return JSONResponse(
            content=validate_contract(
                {"message": "指标状态更新成功", "data": data},
                MessageDataResponse[IndicatorItem],
            )
        )

    @router.delete("/{indicator_id}", response_model=None)
    def delete_indicator(
        indicator_id: str,
        _context: RequestContext = Depends(require_permission("indicator:write")),
        current_service: Any = Depends(get_service),
    ):
        try:
            current_service.delete_indicator(indicator_id)
        except IndicatorNotFoundError as error:
            return _service_error_response(error, 404)
        except IndicatorDataSourceError as error:
            return _service_error_response(error, 500)
        return JSONResponse(content={"message": "指标删除成功"})

    app.include_router(router)
