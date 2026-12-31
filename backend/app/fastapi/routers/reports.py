"""Report FastAPI adapter routes."""

# pyright: reportMissingImports=false
# pyright: reportAttributeAccessIssue=false

from __future__ import annotations

from typing import Any, Literal

from fastapi import APIRouter, Body, Depends, FastAPI, Query
from fastapi.responses import JSONResponse

from ...application import RequestContext
from ...contracts import (
    DataEnvelope,
    MessageDataResponse,
    ReportItem,
    ReportListResponse,
    ReportRequest,
    validate_contract,
)
from ...contracts.reference_options import ReferencePage
from ...services.report_service import (
    ReportAlreadyExistsError,
    ReportDataSourceError,
    ReportNotFoundError,
    ReportValidationError,
)
from ..readiness import readiness_filter
from ..reference_options import reference_page
from ..dependencies import (
    get_authorization_service,
    get_request_context,
    require_permission,
    require_public_catalog_access,
)
from ..errors import _service_error_response
from ..public_catalog import profile_for_request, redact_public_report


def _register_report_routes(app: FastAPI, service: Any) -> None:
    router = APIRouter(
        prefix="/api/reports",
        tags=["report-migration"],
        dependencies=[Depends(require_public_catalog_access)],
    )

    def get_service() -> Any:
        return service

    def report_payload(payload: ReportRequest | None) -> dict[str, Any] | None:
        if payload is None:
            return None
        return payload.model_dump(exclude_unset=True)

    def error_response(error: Any, status: int) -> JSONResponse:
        return _service_error_response(error, status)

    @router.get("", response_model=None)
    def get_reports(
        keyword: str | None = Query(default=None),
        report_type: str | None = Query(default=None, alias="type"),
        domain: str | None = Query(default=None),
        status: str | None = Query(default=None),
        owner_dept: str | None = Query(default=None, alias="ownerDept"),
        page: str | None = Query(default=None),
        page_size: str | None = Query(default=None, alias="pageSize"),
        limit: str | None = Query(default=None),
        sort_key: str | None = Query(default=None, alias="sortKey"),
        sort_direction: str | None = Query(default=None, alias="sortDirection"),
        summary: bool = Query(default=False),
        readiness: dict = Depends(readiness_filter("report", "report:read")),
        current_service: Any = Depends(get_service),
        context: Any = Depends(get_request_context),
        authorization: Any = Depends(get_authorization_service),
    ):
        profile = profile_for_request(context, authorization)
        try:
            if summary or any(value is not None for value in (page, page_size, limit)):
                payload = current_service.get_report_page(
                    keyword=keyword, report_type=report_type, domain=domain, status=status,
                    owner_dept=owner_dept, page=page,
                    page_size=page_size if page_size is not None else limit,
                    sort_key=sort_key, sort_direction=sort_direction, profile=profile,
                    summary=summary, **readiness,
                )
            else:
                payload = {"items": current_service.get_reports(
                    keyword=keyword, report_type=report_type, domain=domain, status=status, owner_dept=owner_dept,
                    profile=profile, **readiness,
                )}
        except ReportDataSourceError as error:
            return error_response(error, 500)
        # Facet keys are already projected values, not record field names.
        payload["items"] = redact_public_report(payload["items"], profile=profile)
        return JSONResponse(content=validate_contract(payload, ReportListResponse))

    @router.get("/options", response_model=None)
    def get_report_options(
        _context: RequestContext = Depends(require_permission("report:write")),
        current_service: Any = Depends(get_service),
    ):
        try:
            options = current_service.get_report_options()
        except ReportDataSourceError as error:
            return error_response(error, 503)
        return JSONResponse(content={"options": options})

    @router.get("/references/values", response_model=None)
    def get_report_reference_values(
        kind: Literal["people", "statCalibers", "dataDelays"],
        query: dict = Depends(reference_page),
        _context: RequestContext = Depends(require_permission("report:write")),
        current_service: Any = Depends(get_service),
    ):
        try:
            page = current_service.get_report_reference_values(kind, **query)
        except ReportDataSourceError as error:
            return error_response(error, 503)
        return JSONResponse(content=validate_contract(redact_public_report(page, profile="internal"), ReferencePage[str]))

    @router.get("/{report_code}/detail", response_model=None)
    @router.get("/{report_code}", response_model=None)
    def get_report_detail(
        report_code: str,
        current_service: Any = Depends(get_service),
        context: Any = Depends(get_request_context),
        authorization: Any = Depends(get_authorization_service),
    ):
        try:
            data = current_service.get_report_detail(report_code)
        except ReportNotFoundError as error:
            return error_response(error, 404)
        except ReportDataSourceError as error:
            return error_response(error, 500)
        profile = profile_for_request(context, authorization)
        data = redact_public_report(data, profile=profile)
        return JSONResponse(
            content=validate_contract({"data": data}, DataEnvelope[ReportItem])
        )

    @router.post("", response_model=None, status_code=201)
    def create_report(
        payload: ReportRequest | None = Body(default=None),
        _context: RequestContext = Depends(require_permission("report:write")),
        current_service: Any = Depends(get_service),
    ):
        try:
            data = current_service.create_report(report_payload(payload))
        except ReportValidationError as error:
            return error_response(error, 422)
        except ReportAlreadyExistsError as error:
            return error_response(error, 409)
        except ReportDataSourceError as error:
            return error_response(error, 500)
        return JSONResponse(
            status_code=201,
            content=validate_contract(
                {"message": "报表创建成功", "data": data},
                MessageDataResponse[ReportItem],
            ),
        )

    @router.put("/{report_code}", response_model=None)
    def update_report(
        report_code: str,
        exact_code: bool = Query(default=False, alias="exactCode"),
        payload: ReportRequest | None = Body(default=None),
        _context: RequestContext = Depends(require_permission("report:write")),
        current_service: Any = Depends(get_service),
    ):
        try:
            data = current_service.update_report(report_code, report_payload(payload), exact_code=exact_code)
        except ReportNotFoundError as error:
            return error_response(error, 404)
        except ReportValidationError as error:
            return error_response(error, 422)
        except ReportAlreadyExistsError as error:
            return error_response(error, 409)
        except ReportDataSourceError as error:
            return error_response(error, 500)
        return JSONResponse(
            content=validate_contract(
                {"message": "报表更新成功", "data": data},
                MessageDataResponse[ReportItem],
            )
        )

    @router.delete("/{report_code}", response_model=None)
    def delete_report(
        report_code: str,
        exact_code: bool = Query(default=False, alias="exactCode"),
        _context: RequestContext = Depends(require_permission("report:write")),
        current_service: Any = Depends(get_service),
    ):
        try:
            current_service.delete_report(report_code, exact_code=exact_code)
        except ReportNotFoundError as error:
            return error_response(error, 404)
        except ReportDataSourceError as error:
            return error_response(error, 500)
        return JSONResponse(content={"message": "报表删除成功"})

    app.include_router(router)
