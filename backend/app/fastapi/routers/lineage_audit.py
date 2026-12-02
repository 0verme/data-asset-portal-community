"""Read-only audit workbench and admin-only offline publication."""

from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Query

from ...contracts.lineage_audit import (
    Confidence,
    Digest,
    Disposition,
    IssueType,
    Program,
    Publication,
    TableKey,
    Token,
)
from ...services import lineage_audit as service
from ..dependencies import require_admin, require_permission
from .reconciliation import access

router = APIRouter(tags=["lineage-audit"])


@router.post(
    "/api/metadata/audit/ingestions",
    dependencies=[Depends(require_admin), Depends(require_permission("metadata:write"))],
)
def publish(body: Publication):
    return {"data": service.publish(body)}


@router.get("/api/lineage/audit/current")
def current(
    environment: Token | None = None, source_profile: Token | None = None, viewer=Depends(access)
):
    if bool(environment) != bool(source_profile):
        raise HTTPException(status_code=422, detail="Specify environment and source_profile together.")
    return {"data": service.overview(viewer, environment, source_profile)}


@router.get("/api/lineage/audit/issues")
def issues(
    batch: Digest,
    search: str = Query("", max_length=250),
    schema_filter: str = Query("", alias="schema", max_length=250),
    issue_type: IssueType | None = None,
    severity: Token | None = None,
    confidence: Confidence | None = None,
    disposition: Disposition | None = None,
    program: Program | None = None,
    target_table: TableKey | None = None,
    lifecycle: Literal["NOT_PROVIDED"] | None = None,
    page: int = Query(1, ge=1, le=50000),
    size: int = Query(25, ge=1, le=100),
    viewer=Depends(access),
):
    return {
        "data": service.list_rows(
            viewer,
            batch,
            search=search,
            schema=schema_filter,
            issue_type=issue_type,
            severity=severity,
            confidence=confidence,
            disposition=disposition,
            program=program,
            target_table=target_table,
            page=page,
            size=size,
        )
    }


@router.get("/api/lineage/audit/issues/{stable_key}")
def evidence(stable_key: Digest, batch: Digest, viewer=Depends(access)):
    return {"data": service.evidence(viewer, batch, stable_key)}
