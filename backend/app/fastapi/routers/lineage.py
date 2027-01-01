"""Lineage FastAPI adapter routes."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, FastAPI, Query
from fastapi.responses import JSONResponse

from ...application import RequestContext
from ...authorization.permissions import ADMIN_ROLE
from ...settings import get_public_catalog_profile
from ...contracts.lineage_impact import ImpactKind, ImpactResponse
from ...services.lineage_impact import get_impact
from ...contracts import LineageResponse, validate_contract
from ...services.lineage import (
    LineageValidationError,
    get_bootstrap as get_lineage_bootstrap,
    get_initial_view as get_lineage_initial_view,
    get_subgraph as get_lineage_subgraph,
    search_nodes as search_lineage_nodes,
)
from ..dependencies import (
    get_authorization_service,
    get_request_context,
    require_public_catalog_access,
)
from ..errors import _service_error_response
from ..public_catalog import catalog_access_for_request, profile_for_request, redact_public_lineage
from demo.lineage_showcase import lineage_showcase


class _LineageServiceAdapter:
    """Expose the existing reader functions through the adapter seam."""

    @staticmethod
    def get_bootstrap():
        return get_lineage_bootstrap()

    @staticmethod
    def search_nodes(name):
        return search_lineage_nodes(name)

    @staticmethod
    def get_subgraph(root_id, direction, depth, max_nodes, view):
        return get_lineage_subgraph(root_id, direction, depth, max_nodes, view)

    @staticmethod
    def get_initial_view(root_id, direction, depth, max_nodes, view, use_showcase_default, *,
                         bootstrap_version=None, audience=None):
        return get_lineage_initial_view(
            root_id, direction, depth, max_nodes, view,
            showcase=lineage_showcase, use_showcase_default=use_showcase_default,
            bootstrap_version=bootstrap_version, audience=audience,
        )


lineage_service = _LineageServiceAdapter()

def _register_lineage_routes(app: FastAPI, service: Any) -> None:
    router = APIRouter(
        prefix="/api/lineage",
        tags=["lineage-migration"],
        dependencies=[Depends(require_public_catalog_access)],
    )

    def get_service() -> Any:
        return service

    def error_response(error: LineageValidationError) -> JSONResponse:
        return _service_error_response(error, getattr(error, "status_code", 422))

    @router.get("/bootstrap", response_model=None)
    def get_bootstrap(
        current_service: Any = Depends(get_service),
        context: RequestContext = Depends(get_request_context),
        authorization: Any = Depends(get_authorization_service),
    ):
        try:
            data = current_service.get_bootstrap()
        except LineageValidationError as error:
            return error_response(error)
        profile = profile_for_request(context, authorization)
        data = redact_public_lineage(data, profile=profile)
        return JSONResponse(content=validate_contract({"data": data}, LineageResponse))

    @router.get("/assets", response_model=None)
    def get_assets(
        name: str | None = Query(default=None),
        current_service: Any = Depends(get_service),
        context: RequestContext = Depends(get_request_context),
        authorization: Any = Depends(get_authorization_service),
    ):
        try:
            data = current_service.search_nodes(name)
            profile = profile_for_request(context, authorization)
            data = redact_public_lineage(data, profile=profile)
        except LineageValidationError as error:
            return error_response(error)
        return JSONResponse(content=validate_contract({"data": data}, LineageResponse))

    @router.get("/impact", response_model=ImpactResponse, response_model_exclude_unset=True)
    def get_downstream_impact(
        root_id: str = Query(alias="rootId", min_length=1, max_length=256),
        snapshot_id: str | None = Query(default=None, alias="snapshotId", max_length=128),
        depth: int = Query(default=3, ge=0, le=5),
        max_nodes: int = Query(default=100, alias="maxNodes", ge=1, le=300),
        asset_type: ImpactKind | None = Query(default=None, alias="assetType"),
        context: RequestContext = Depends(get_request_context),
        authorization: Any = Depends(get_authorization_service),
    ):
        auth = authorization.authenticate(context.identity)
        permissions = authorization.get_permissions(context.identity, authentication=auth)
        admin = bool(auth.allowed and auth.subject and auth.subject.role_code == ADMIN_ROLE)
        profile = "internal" if auth.allowed and auth.authenticated else profile_for_request(context, authorization)
        try:
            data = get_impact(root_id, snapshot_id, depth, max_nodes, permissions, admin, profile, asset_type)
        except LineageValidationError as error:
            return error_response(error)
        return {"data": redact_public_lineage(data, profile=profile)}

    @router.get("/subgraph", response_model=None)
    def get_subgraph(
        root_id: str | None = Query(default=None, alias="rootId"),
        direction: str | None = Query(default="both"),
        depth: str | None = Query(default=None),
        max_nodes: str | None = Query(default=None, alias="maxNodes"),
        view: str | None = Query(default="table"),
        current_service: Any = Depends(get_service),
        context: RequestContext = Depends(get_request_context),
        authorization: Any = Depends(get_authorization_service),
    ):
        try:
            data = current_service.get_subgraph(
                root_id, direction, depth, max_nodes, view
            )
            profile = profile_for_request(context, authorization)
            data = redact_public_lineage(data, profile=profile)
        except LineageValidationError as error:
            return error_response(error)
        return JSONResponse(content=validate_contract({"data": data}, LineageResponse))

    @router.get("/initial-view", response_model=None)
    def get_initial_view(
        root_id: str | None = Query(default=None, alias="rootId"),
        direction: str | None = Query(default=None),
        depth: str | None = Query(default=None),
        max_nodes: str | None = Query(default=None, alias="maxNodes"),
        view: str | None = Query(default=None),
        use_showcase_default: bool = Query(default=False, alias="useShowcaseDefault"),
        bootstrap_version: str | None = Query(default=None, alias="bootstrapVersion"),
        current_service: Any = Depends(get_service),
        context: RequestContext = Depends(get_request_context),
        authorization: Any = Depends(get_authorization_service),
    ):
        try:
            args = (root_id, direction, depth, max_nodes, view, use_showcase_default)
            if bootstrap_version is None:
                data = current_service.get_initial_view(*args)
                profile = profile_for_request(context, authorization)
            else:
                # The request's identity is a version hint, never authorization.
                # Resolve the actual projection after the read as for a full response.
                identity = context.identity
                audience = (
                    ("internal", identity.user, identity.role, identity.session_version)
                    if identity else (get_public_catalog_profile(), None, None, None)
                )
                data = current_service.get_initial_view(
                    *args, bootstrap_version=bootstrap_version, audience=audience,
                )
                profile, subject = catalog_access_for_request(context, authorization)
                if (profile, subject.username if subject else None, subject.role_code if subject else None) != audience[:3]:
                    # The signed identity no longer matches the current subject.
                    # Do not let an obsolete view reuse previously displayed data.
                    if data.get("bootstrapUnchanged"):
                        data = current_service.get_initial_view(*args)
                        profile = profile_for_request(context, authorization)
                    data.pop("bootstrapVersion", None)
            data = redact_public_lineage(data, profile=profile)
        except LineageValidationError as error:
            return error_response(error)
        return JSONResponse(content=validate_contract({"data": data}, LineageResponse))

    app.include_router(router)
