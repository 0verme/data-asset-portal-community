"""Authenticated registration operations, registered ahead of the legacy /{table_id} routes."""

import re
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Header, Query
from fastapi.responses import JSONResponse

from ...contracts.manual_governance import Binding, Governance, RegistrationId, StandardEdition, Unbind
from ...services.manual_governance import GovernanceError, ManualGovernanceService
from ..dependencies import (
    get_authorization_service,
    require_authenticated,
    require_catalog_export,
    require_permission,
)


from .manual_code_tables import manual_csv_response


RequestKey = Annotated[str | None, Header(alias="Idempotency-Key", min_length=1, max_length=128)]


def _version(if_match: str = Header(alias="If-Match")):
    match = re.fullmatch(r'"([0-9]{1,18})"', if_match)
    if not match:
        raise GovernanceError(422, "INVALID_VERSION", "If-Match 需要带引号的登记版本")
    return int(match[1])


def register_governance_routes(app):
    router = APIRouter(
        prefix="/api/manual-code-tables/registrations",
        tags=["manual-governance"],
        dependencies=[
            Depends(require_authenticated),
            Depends(require_permission("code_table:read")),
            Depends(require_permission("asset:read")),
        ],
    )
    write = [Depends(require_permission("code_table:write"))]
    service = ManualGovernanceService()

    @app.exception_handler(GovernanceError)
    async def governance_error(_request, error):
        return JSONResponse(
            status_code=error.status, content={"error": {"code": error.code, "message": str(error)}}
        )

    @router.get("")
    def registrations(
        q: str = "",
        governanceKind: str = "",
        status: str = "",
        bindingState: Literal["", "BOUND", "UNBOUND", "UNAVAILABLE"] = "",
        page: int = Query(1, ge=1),
        pageSize: int = Query(20, ge=1, le=100),
    ):
        return service.registrations(
            keyword=q, kind=governanceKind, state=bindingState, status=status, page=page, page_size=pageSize
        )

    @router.get("/page")
    def workspace_page(
        keyword: str = "",
        style: str = "",
        status: str = "",
        page: int = Query(1, ge=1),
        pageSize: int = Query(20, ge=1, le=100),
    ):
        return service.workspace_page(
            keyword=keyword, style=style, status=status, page=page, page_size=pageSize
        )

    @router.get("/export", dependencies=[Depends(require_catalog_export("code_table:read"))])
    def export(keyword: str = "", style: str = "", status: str = ""):
        return manual_csv_response(
            [
                "登记 ID",
                "表编码",
                "登记名称",
                "资产 ID",
                "物理表名",
                "绑定状态",
                "治理分类",
                "维护负责人",
                "治理状态",
                "用途",
            ],
            service.export_rows(keyword, style, status),
            "manual-code-registrations.csv",
        )

    @router.get("/assets")
    def choices(q: str = "", page: int = Query(1, ge=1), pageSize: int = Query(20, ge=1, le=100)):
        return service.choices(q, page, pageSize)

    @router.get("/{table_id}")
    def detail(table_id: RegistrationId):
        return {"data": service.detail(table_id)}

    @router.get("/{table_id}/history")
    def history(
        table_id: RegistrationId,
        page: int = Query(1, ge=1),
        pageSize: int = Query(20, ge=1, le=100),
        context=Depends(require_authenticated),
        auth=Depends(get_authorization_service),
    ):
        identity = context.identity
        read_all = auth.authorize(identity, "operation_log:all:read").allowed
        user = identity.user if auth.authorize(identity, "operation_log:read").allowed else None
        return service.history(table_id, page, pageSize, read_all=read_all, user=user)

    @router.get("/{table_id}/standards")
    def standards(
        table_id: RegistrationId,
        page: int | None = Query(None, ge=1),
        pageSize: int | None = Query(None, ge=1, le=100),
        status: Literal["active", "retired"] | None = None,
        summary: bool = False,
    ):
        if page is None and pageSize is None and status is None and not summary:
            return {"items": service.standards(table_id)}
        return service.standard_page(table_id, page, pageSize, status=status, summary=summary)

    @router.post("", dependencies=write, status_code=201)
    def register(body: Binding, key: RequestKey = None):
        return {"data": service.change("register", body, request_key=key)}

    @router.post("/{table_id}/bind", dependencies=write)
    def bind(table_id: RegistrationId, body: Binding, version: int = Depends(_version), key: RequestKey = None):
        return {"data": service.change("bind", body, table_id, version, request_key=key)}

    @router.post("/{table_id}/unbind", dependencies=write)
    def unbind(table_id: RegistrationId, body: Unbind, version: int = Depends(_version), key: RequestKey = None):
        return {"data": service.change("unbind", body, table_id, version, request_key=key)}

    @router.patch("/{table_id}", dependencies=write)
    def update(table_id: RegistrationId, body: Governance, version: int = Depends(_version), key: RequestKey = None):
        return {"data": service.change("update", body, table_id, version, request_key=key)}

    @router.post("/{table_id}/standards", dependencies=write)
    def add_standard(
        table_id: RegistrationId, body: StandardEdition, version: int = Depends(_version), key: RequestKey = None
    ):
        return {"data": service.change("standards", body, table_id, version, request_key=key)}

    @router.post("/{table_id}/standards/{edition_id}/retire", dependencies=write)
    def retire_standard(
        table_id: RegistrationId, edition_id: RegistrationId, body: Unbind, version: int = Depends(_version), key: RequestKey = None
    ):
        return {
            "data": service.change("retire", body, table_id, version, request_key=key, edition_id=edition_id)
        }

    app.include_router(router)
