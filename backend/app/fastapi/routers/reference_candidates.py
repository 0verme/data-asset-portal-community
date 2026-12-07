"""Private static-source review workspace."""

from typing import Annotated

from fastapi import APIRouter, Depends, Header, Query

from ...application.errors import PermissionDeniedError
from ...contracts.reconciliation import Digest
from ...contracts.reference_candidates import CandidateAction, PilotScope
from ...services import reference_candidates as service
from ..dependencies import get_authorization_service, require_admin, require_permission

router = APIRouter(
    prefix="/api/reference-candidates",
    tags=["reference-candidates"],
    dependencies=[Depends(require_admin), *(
        Depends(require_permission(p)) for p in ("code_table:read", "asset:read", "lineage:read")
    )],
)
Page = Annotated[int, Query(ge=1, le=50000)]
Size = Annotated[int, Query(ge=1, le=100)]


@router.put("/scope", dependencies=[Depends(require_permission("metadata:write"))])
def configure(body: PilotScope):
    return {"data": service.configure(body)}


@router.get("")
def candidates(page: Page = 1, size: Size = 25):
    return {"data": service.list_page(page, size)}


@router.get("/{key}")
def detail(key: Digest, page: Page = 1, size: Size = 25):
    return {"data": service.detail(key, page, size)}


@router.put("/{key}/decision", dependencies=[Depends(require_permission("code_table:write"))])
def change(key: Digest, body: CandidateAction,
           request_key: Annotated[str, Header(alias="Idempotency-Key", min_length=1, max_length=128)]):
    return {"data": service.change(key, body, request_key)}


def history_access(context=Depends(require_admin), auth=Depends(get_authorization_service)):
    identity = context.identity
    read_all = auth.authorize(identity, "operation_log:all:read").allowed
    if not (read_all or auth.authorize(identity, "operation_log:read").allowed):
        raise PermissionDeniedError("需要操作日志读取权限")
    return dict(user=identity.user, read_all=read_all)


@router.get("/{key}/history")
def history(key: Digest, page: Page = 1, size: Size = 25, access=Depends(history_access)):
    return {"data": service.history(key, page, size, **access)}


@router.get("/{key}/history/{version}/evidence")
def historical_evidence(key: Digest, version: int, page: Page = 1, size: Size = 25,
                        access=Depends(history_access)):
    return {"data": service.historical_evidence(key, version, page, size, **access)}
