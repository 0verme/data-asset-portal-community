"""Aggregate-only lineage coverage ingestion and catalog reads."""

from fastapi import APIRouter, Depends, HTTPException

from ...contracts.lineage_coverage import CoveragePublication
from ...contracts.reconciliation import Digest, Token
from ...services import lineage_coverage as service
from ..dependencies import require_admin, require_permission
from .reconciliation import access

router = APIRouter(tags=["lineage-coverage"])


@router.post(
    "/api/metadata/coverage/ingestions",
    dependencies=[Depends(require_admin), Depends(require_permission("metadata:write"))],
)
def publish(body: CoveragePublication):
    return {"data": service.publish(body)}


@router.get("/api/lineage/coverage/current")
def current(
    environment: Token | None = None,
    source_profile: Token | None = None,
    batch: Digest | None = None,
    viewer=Depends(access),
):
    if (environment is None) != (source_profile is None):
        raise HTTPException(422, "Specify both environment and source_profile.")
    return {
        "data": service.current(
            viewer, environment=environment, source_profile=source_profile, expected=batch
        )
    }
