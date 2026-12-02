"""Bound reconciliation reads to a single publication and catalog projection."""

from typing import Literal

from fastapi import APIRouter, Depends, Query

from ...application import RequestContext
from ...authorization.permissions import ADMIN_ROLE
from ...contracts.reconciliation import Digest, Publication, TableKey, Token
from ...services import reconciliation as service
from ..dependencies import (
    get_authorization_service,
    get_request_context,
    require_admin,
    require_permission,
    require_public_catalog_access,
)
from ..public_catalog import profile_for_request

router = APIRouter(tags=["lineage-reconciliation"])
Status = Literal[
    "DIFFERENCES", "ALL", "NORMAL", "MATCH", "SQL_ONLY", "SCHEDULE_ONLY", "SUPPRESSED", "SELF_REFERENCE"
]


def access(
    context: RequestContext = Depends(get_request_context),
    authorization=Depends(get_authorization_service),
    _catalog=Depends(require_public_catalog_access),
):
    auth = authorization.authenticate(context.identity)
    permissions = authorization.get_permissions(context.identity, authentication=auth)
    admin = bool(
        auth.authenticated and auth.allowed and auth.subject and auth.subject.role_code == ADMIN_ROLE
    )
    return service.Access(frozenset(permissions), admin, profile_for_request(context, authorization))


@router.post(
    "/api/metadata/reconciliation/ingestions",
    dependencies=[Depends(require_admin), Depends(require_permission("metadata:write"))],
)
def publish(body: Publication):
    return {"data": service.publish(body)}


@router.get("/api/lineage/reconciliation/current")
def current(environment: Token | None = None, sql_profile: Token | None = None, viewer=Depends(access)):
    return {"data": service.overview(viewer, environment, sql_profile)}


@router.get("/api/lineage/reconciliation/rows")
def rows(
    batch: Digest,
    target_search: str = Query("", max_length=250),
    source_search: str = Query("", max_length=250),
    schema_filter: str = Query("", alias="schema", max_length=250),
    target_table: TableKey | None = None,
    status: Status = "DIFFERENCES",
    page: int = Query(1, ge=1, le=50000),
    size: int = Query(25, ge=1, le=100),
    viewer=Depends(access),
):
    return {
        "data": service.list_rows(
            viewer,
            batch,
            target_search=target_search,
            source_search=source_search,
            schema=schema_filter,
            target_table=target_table,
            status=status,
            page=page,
            size=size,
        )
    }


@router.get("/api/lineage/reconciliation/overlay")
def overlay(
    batch: Digest,
    target_table: TableKey,
    source_search: str = Query("", max_length=250),
    schema_filter: str = Query("", alias="schema", max_length=250),
    status: Status = "NORMAL",
    size: int = Query(25, ge=1, le=50),
    viewer=Depends(access),
):
    return {
        "data": service.list_rows(
            viewer,
            batch,
            target_table=target_table,
            source_search=source_search,
            schema=schema_filter,
            status=status,
            size=size,
        )
    }


@router.get("/api/lineage/reconciliation/relations/{relation_id}")
def evidence(relation_id: Digest, batch: Digest, viewer=Depends(access)):
    return {"data": service.evidence(viewer, batch, relation_id)}
