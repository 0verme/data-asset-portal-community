"""Operation log FastAPI adapter routes."""

# pyright: reportMissingImports=false
# pyright: reportAttributeAccessIssue=false

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from fastapi import APIRouter, Depends, Query, Request
from fastapi.responses import JSONResponse

from ...application import RequestContext
from ...application.errors import (
    AuthenticationRequiredError,
    PermissionDeniedError,
)
from ...authorization.core import AuthorizationService
from ...contracts import SystemResponse, validate_contract
from ...services.operation_log_service import (
    OperationLogDataSourceError,
    OperationLogNotFoundError,
    OperationLogValidationError,
)
from ..dependencies import (
    _authentication_decision,
    get_authorization_service,
    get_request_context,
    require_authenticated,
)
from ..errors import _service_error_response


@dataclass(frozen=True, slots=True)
class OperationLogAccess:
    """Resolved operation-log read scope for the current authenticated caller."""

    context: RequestContext
    can_read_all: bool
    scoped_user_id: str | None


def _operation_log_error_response(error: Any) -> JSONResponse:
    if isinstance(error, OperationLogValidationError):
        status = 422
    elif isinstance(error, OperationLogNotFoundError):
        status = 404
    else:
        status = 500
    return _service_error_response(error, status)


# The module owns its router and handlers. The application factory supplies the
# service through ``app.state`` so production composition and test overrides use
# the same explicit seam without recreating the router per application instance.
router = APIRouter(
    prefix="/api/operation-logs",
    tags=["operation-log-migration"],
    dependencies=[Depends(require_authenticated)],
)


def get_operation_logs_service(request: Request) -> Any:
    """Resolve the explicitly composed operation-log service for this app."""
    return request.app.state.operation_log_service


def require_operation_log_access(
    request: Request,
    context: RequestContext = Depends(get_request_context),
    service: AuthorizationService = Depends(get_authorization_service),
) -> OperationLogAccess:
    """Authorize global or self-only operation-log read access."""
    authentication = _authentication_decision(request, context, service)
    all_decision = service.authorize(
        context.identity,
        "operation_log:all:read",
        authentication=authentication,
    )
    if all_decision.allowed:
        return OperationLogAccess(
            context=context,
            can_read_all=True,
            scoped_user_id=None,
        )

    own_decision = service.authorize(
        context.identity,
        "operation_log:read",
        authentication=authentication,
    )
    if not own_decision.allowed:
        if not own_decision.authenticated:
            raise AuthenticationRequiredError("请先登录。")
        raise PermissionDeniedError("无权限执行此操作。")

    username = (
        (own_decision.subject.username if own_decision.subject else None)
        or (context.identity.user if context.identity else None)
        or ""
    ).strip()
    if not username:
        raise PermissionDeniedError("无权限执行此操作。")
    return OperationLogAccess(
        context=context,
        can_read_all=False,
        scoped_user_id=username,
    )


@router.get("", response_model=None)
def get_operation_logs(
    keyword: str | None = Query(default=None),
    module: str | None = Query(default=None),
    operation_type: str | None = Query(default=None, alias="operationType"),
    result: str | None = Query(default=None),
    start_time: str | None = Query(default=None, alias="startTime"),
    end_time: str | None = Query(default=None, alias="endTime"),
    page: str | None = Query(default=None),
    page_size: str | None = Query(default=None, alias="pageSize"),
    summary: bool = Query(default=False),
    access: OperationLogAccess = Depends(require_operation_log_access),
    current_service: Any = Depends(get_operation_logs_service),
):
    filters = {
        "keyword": keyword,
        "module": module,
        "operationType": operation_type,
        "result": result,
        "startTime": start_time,
        "endTime": end_time,
        "page": page,
        "pageSize": page_size,
        "summary": summary,
    }
    try:
        payload = current_service.get_logs(
            filters,
            scoped_user_id=access.scoped_user_id,
        )
    except (OperationLogValidationError, OperationLogDataSourceError) as error:
        return _operation_log_error_response(error)
    return JSONResponse(content=validate_contract(payload, SystemResponse))


@router.get("/{log_id}", response_model=None)
def get_operation_log_detail(
    log_id: str,
    access: OperationLogAccess = Depends(require_operation_log_access),
    current_service: Any = Depends(get_operation_logs_service),
):
    try:
        data = current_service.get_log_detail(
            log_id,
            scoped_user_id=access.scoped_user_id,
        )
    except (OperationLogNotFoundError, OperationLogDataSourceError) as error:
        return _operation_log_error_response(error)
    return JSONResponse(content=validate_contract({"data": data}, SystemResponse))
