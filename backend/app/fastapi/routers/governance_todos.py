"""Signed-session endpoints for the manual governance workspace."""

from typing import Annotated

from fastapi import APIRouter, Depends, Query, Request, Response

from ...application.errors import PermissionDeniedError
from ...contracts.governance_todos import (
    AssetSearch, Page, ReportQuery, Search, TodoAction, TodoBatch, TodoCreate, TodoEdit, TodoId, TodoQuery,
)
from ...services.health_reports import HealthReports
from ...services.governance_todos import DELETE, GovernanceTodos
from ..dependencies import (
    _authentication_decision, get_authorization_service, require_authenticated, require_permission,
)
from .manual_code_tables import manual_csv_response


def workspace(
    request: Request,
    response: Response,
    context=Depends(require_permission("governance_todo:read")),
    auth=Depends(get_authorization_service),
):
    response.headers["Cache-Control"] = "no-store"
    decision = _authentication_decision(request, context, auth)
    grants = auth.get_permissions(context.identity, authentication=decision)
    if "governance_todo:read" not in grants:
        raise PermissionDeniedError("无权查看治理待办")
    return GovernanceTodos(decision.subject.username, grants)


Workspace = Annotated[GovernanceTodos, Depends(workspace)]
router = APIRouter(prefix="/api/governance-todos", tags=["governance-todos"])
write = Depends(require_permission("governance_todo:write"))


@router.get("")
def list_todos(service: Workspace, query: Annotated[TodoQuery, Query()]):
    return service.page(query)


@router.get("/assets")
def choose_assets(service: Workspace, query: Annotated[AssetSearch, Query()]):
    return service.catalog.choices(query)


@router.get("/assignees")
def choose_assignees(service: Workspace, query: Annotated[Search, Query()]):
    return service.assignee_page(query)


@router.get("/export", dependencies=[Depends(require_permission("governance_todo:export:read"))])
def export_todos(service: Workspace, query: Annotated[TodoQuery, Query()]):
    response = manual_csv_response(
        ["ID", "标题", "描述", "优先级", "负责人", "截止日期", "处理备注", "整改说明", "状态",
         "来源", "创建人", "创建时间", "更新人", "更新时间", "已删除", "已逾期", "关联资产"],
        service.export_rows(query), "governance-todos.csv",
    )
    response.headers["Cache-Control"] = "no-store"
    return response


@router.post("/batch", dependencies=[write, Depends(require_permission("governance_todo:batch:write"))])
def batch_todos(service: Workspace, body: TodoBatch):
    return service.batch(body)


@router.post("", status_code=201, dependencies=[write])
def create_todo(service: Workspace, body: TodoCreate):
    return {"data": service.save(body)}


@router.get("/reports", dependencies=[Depends(require_permission("metadata:read"))])
def list_health_reports(service: Workspace, query: Annotated[ReportQuery, Query()]):
    return HealthReports(service).page(query)


@router.get("/reports/{report_id}", dependencies=[Depends(require_permission("metadata:read"))])
def read_health_report(service: Workspace, report_id: TodoId):
    return {"data": HealthReports(service).detail(report_id)}


@router.get("/{todo_id}")
def get_todo(service: Workspace, todo_id: TodoId):
    return {"data": service.detail(todo_id)}


@router.get("/{todo_id}/history")
def get_history(service: Workspace, todo_id: TodoId, query: Annotated[Page, Query()]):
    return service.history(todo_id, query)


@router.put("/{todo_id}", dependencies=[write])
def edit_todo(service: Workspace, todo_id: TodoId, body: TodoEdit):
    return {"data": service.save(body, todo_id)}


@router.post("/{todo_id}/actions")
def act_on_todo(
    service: Workspace, todo_id: TodoId, body: TodoAction, request: Request,
    context=Depends(require_authenticated), auth=Depends(get_authorization_service),
):
    permission = DELETE if body.action in {"delete", "restore"} else "governance_todo:write"
    if not auth.authorize(context.identity, permission,
                          authentication=_authentication_decision(request, context, auth)).allowed:
        raise PermissionDeniedError("无权执行此操作")
    return {"data": service.save(body, todo_id)}
