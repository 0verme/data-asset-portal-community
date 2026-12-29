"""Data asset FastAPI adapter routes."""

# pyright: reportMissingImports=false
# pyright: reportAttributeAccessIssue=false

from __future__ import annotations

from typing import Any, Literal

from fastapi import APIRouter, Body, Depends, FastAPI, HTTPException, Query
from fastapi.responses import JSONResponse

from ...application import RequestContext
from ...contracts import (
    AssetField,
    AssetItem,
    AssetPageResponse,
    AssetTableRequest,
    DataEnvelope,
    ItemsResponse,
    MessageDataResponse,
    validate_contract,
)
from ...contracts.reference_options import (
    CatalogColumns, CatalogSummary, FieldChoice, LineageColumn, ReferencePage, RegisteredColumn, TableChoice,
)
from ...services.assets_service import (
    AssetAlreadyExistsError,
    AssetAmbiguousError,
    AssetDataSourceError,
    AssetNotFoundError,
    AssetValidationError,
)
from ...authorization.permissions import ADMIN_ROLE
from ...services.reconciliation import Access
from ..readiness import readiness_filter
from ..reference_options import asset_query, page_parameters, ReferenceId
from ..dependencies import (
    get_authorization_service,
    get_request_context,
    require_permission,
    require_public_catalog_access,
)
from ..public_catalog import profile_for_request, project_public_catalog_value
from ..errors import _service_error_response


def _risk_viewer(context: RequestContext, authorization: Any) -> Access | None:
    try:
        auth = authorization.authenticate(context.identity)
        if not (auth.allowed and auth.authenticated and auth.subject and auth.reason == "authenticated"):
            return None
        permissions = authorization.get_permissions(context.identity, authentication=auth)
        return Access(frozenset(permissions), auth.subject.role_code == ADMIN_ROLE, "internal")
    except Exception:
        return None


def _asset_payload(payload: AssetTableRequest | None) -> dict[str, Any] | None:
    if payload is None:
        return None
    return payload.model_dump(by_alias=True, exclude_unset=True)


def _preserve_asset_field_counts(source: Any, projected: Any) -> Any:
    """Keep asset column counts while preserving the shared public redactions."""
    if isinstance(source, dict) and isinstance(projected, dict):
        result = dict(projected)
        if "fieldCount" in source:
            # This is the number of catalog field rows, not a business row count.
            result["fieldCount"] = source["fieldCount"]
        for key in ("data", "items"):
            if key in source and key in result:
                result[key] = _preserve_asset_field_counts(source[key], result[key])
        return result
    if isinstance(source, list) and isinstance(projected, list):
        return [
            _preserve_asset_field_counts(original, public)
            for original, public in zip(source, projected)
        ]
    return projected


def _register_asset_routes(app: FastAPI, service: Any, *, snapshot_service: Any = None) -> None:
    from .catalog_snapshots import _register_catalog_snapshot_routes

    _register_catalog_snapshot_routes(app, snapshot_service)
    router = APIRouter(
        prefix="/api/assets",
        tags=["assets-migration"],
        dependencies=[Depends(require_public_catalog_access)],
    )

    def get_service() -> Any:
        return service

    def project_for_request(value: Any, context: RequestContext, authorization: Any) -> Any:
        profile = profile_for_request(context, authorization)
        if profile != "internal" and isinstance(value, dict) and "assetRisks" in value:
            value = {**value, "assetRisks": []}
        projected = project_public_catalog_value(
            value, profile=profile
        )
        return _preserve_asset_field_counts(value, projected)

    @router.get("/references/tables", response_model=None)
    def get_table_references(
        query: dict = Depends(asset_query),
        current_service: Any = Depends(get_service),
        context: RequestContext = Depends(get_request_context),
        authorization: Any = Depends(get_authorization_service),
    ):
        profile = profile_for_request(context, authorization)
        try:
            page = current_service.get_table_references(profile=profile, **query)
        except AssetDataSourceError as error:
            return _service_error_response(error, 503)
        payload = project_public_catalog_value(page, profile=profile)
        return JSONResponse(content=validate_contract(payload, ReferencePage[TableChoice]))

    @router.get("/references/fields", response_model=None)
    def get_field_references(
        asset_id: ReferenceId | None = Query(None, alias="assetId"),
        query: dict = Depends(asset_query),
        current_service: Any = Depends(get_service),
        context: RequestContext = Depends(get_request_context),
        authorization: Any = Depends(get_authorization_service),
    ):
        if (asset_id is None) == (query["ids"] is None):
            raise HTTPException(422, "Specify either assetId or selected field IDs.")
        profile = profile_for_request(context, authorization)
        try:
            page = current_service.get_field_references(asset_id=asset_id, profile=profile, **query)
        except AssetDataSourceError as error:
            return _service_error_response(error, 503)
        payload = project_public_catalog_value(page, profile=profile)
        return JSONResponse(content=validate_contract(payload, ReferencePage[FieldChoice]))

    @router.get("/tables", response_model=None)
    def get_asset_tables(
        layer: str | None = Query(default=None),
        domain: str | None = Query(default=None),
        keyword: str | None = Query(default=None),
        schema: str | None = Query(default=None),
        owner: str | None = Query(default=None),
        page: str | None = Query(default=None),
        page_size: str | None = Query(default=None, alias="pageSize"),
        order_by: str | None = Query(default=None, alias="orderBy"),
        summary: str | None = Query(default=None),
        readiness: dict = Depends(readiness_filter("data-warehouse", "asset:read")),
        current_service: Any = Depends(get_service),
        context: RequestContext = Depends(get_request_context),
        authorization: Any = Depends(get_authorization_service),
    ):
        try:
            if str(summary or "").strip().lower() in {"1", "true", "yes"}:
                payload = current_service.get_asset_table_page(
                    layer=layer,
                    domain=domain,
                    keyword=keyword,
                    schema=schema,
                    owner=owner,
                    page=page,
                    page_size=page_size,
                    order_by=order_by,
                    **readiness,
                )
            else:
                payload = {
                    "items": current_service.get_asset_tables(
                        layer=layer,
                        domain=domain,
                        keyword=keyword,
                        schema=schema,
                        owner=owner,
                        page=page,
                        page_size=page_size,
                        order_by=order_by,
                        **readiness,
                    )
                }
        except AssetDataSourceError as error:
            return _service_error_response(error, 500)
        payload = project_for_request(payload, context, authorization)
        response_model = (
            AssetPageResponse if "page" in payload else ItemsResponse[AssetItem]
        )
        return JSONResponse(content=validate_contract(payload, response_model))

    def field_catalog(current_service, context, authorization, *, view="summary", **query):
        profile = profile_for_request(context, authorization)
        try:
            data = current_service.get_field_catalog(profile=profile, view=view, **query)
        except AssetNotFoundError as error:
            return _service_error_response(error, 404)
        except AssetAmbiguousError:
            return JSONResponse(status_code=409, content={
                "error": {"code": "ASSET_AMBIGUOUS", "message": "该表名匹配多个资产，请使用资产 ID。"},
            })
        except AssetValidationError as error:
            return _service_error_response(error, 422)
        except AssetDataSourceError as error:
            return _service_error_response(error, 503)
        model = {
            "summary": CatalogSummary,
            "lineage": CatalogColumns[LineageColumn],
            "manual": CatalogColumns[RegisteredColumn],
            "mapping": CatalogColumns[FieldChoice],
        }[view]
        payload = project_public_catalog_value(data, profile=profile)
        return JSONResponse(content=validate_contract(_preserve_asset_field_counts(data, payload), model))

    @router.get("/tables/{table_name}/catalog", response_model=None)
    def get_catalog_by_name(
        table_name: str,
        view: Literal["summary"] = Query("summary"),
        query: dict = Depends(page_parameters),
        current_service: Any = Depends(get_service),
        context: RequestContext = Depends(get_request_context),
        authorization: Any = Depends(get_authorization_service),
    ):
        if any(query.values()):
            raise HTTPException(422, "Use the asset ID for a page query.")
        return field_catalog(current_service, context, authorization, table_name=table_name, view=view)

    @router.get("/tables/{table_name}", response_model=None)
    def get_asset_detail(
        table_name: str,
        current_service: Any = Depends(get_service),
        context: RequestContext = Depends(get_request_context),
        authorization: Any = Depends(get_authorization_service),
    ):
        try:
            data = current_service.get_asset_detail(table_name, viewer=_risk_viewer(context, authorization))
        except AssetNotFoundError as error:
            return _service_error_response(error, 404)
        except AssetAmbiguousError as error:
            return _service_error_response(error, 409)
        except AssetDataSourceError as error:
            return _service_error_response(error, 500)
        data = project_for_request(data, context, authorization)
        return JSONResponse(
            content=validate_contract({"data": data}, DataEnvelope[AssetItem])
        )

    @router.get("/tables/{table_name}/fields", response_model=None)
    def get_asset_fields(
        table_name: str,
        current_service: Any = Depends(get_service),
        context: RequestContext = Depends(get_request_context),
        authorization: Any = Depends(get_authorization_service),
    ):
        try:
            items = current_service.get_asset_fields(table_name)
        except AssetNotFoundError as error:
            return _service_error_response(error, 404)
        except AssetAmbiguousError as error:
            return _service_error_response(error, 409)
        except AssetDataSourceError as error:
            return _service_error_response(error, 500)
        items = project_for_request(items, context, authorization)
        return JSONResponse(
            content=validate_contract({"items": items}, ItemsResponse[AssetField])
        )

    @router.get("/tables/{table_name}/ddl", response_model=None)
    def get_asset_ddl(
        table_name: str,
        current_service: Any = Depends(get_service),
        context: RequestContext = Depends(get_request_context),
        authorization: Any = Depends(get_authorization_service),
    ):
        try:
            data = current_service.get_asset_ddl(table_name)
        except AssetNotFoundError as error:
            return _service_error_response(error, 404)
        except AssetAmbiguousError as error:
            return _service_error_response(error, 409)
        except AssetDataSourceError as error:
            return _service_error_response(error, 500)
        data = project_for_request(data, context, authorization)
        return JSONResponse(
            content=validate_contract({"data": data}, DataEnvelope[object])
        )

    @router.get("/domains", response_model=None)
    def get_domains(
        layer: str | None = Query(default=None),
        current_service: Any = Depends(get_service),
        context: RequestContext = Depends(get_request_context),
        authorization: Any = Depends(get_authorization_service),
    ):
        try:
            items = current_service.get_domains(layer=layer)
        except AssetDataSourceError as error:
            return _service_error_response(error, 500)
        items = project_for_request(items, context, authorization)
        return JSONResponse(
            content=validate_contract({"items": items}, ItemsResponse[object])
        )

    @router.get("/layers", response_model=None)
    def get_layers(
        domain: str | None = Query(default=None),
        current_service: Any = Depends(get_service),
        context: RequestContext = Depends(get_request_context),
        authorization: Any = Depends(get_authorization_service),
    ):
        try:
            items = current_service.get_layers(domain=domain)
        except AssetDataSourceError as error:
            return _service_error_response(error, 500)
        items = project_for_request(items, context, authorization)
        return JSONResponse(
            content=validate_contract({"items": items}, ItemsResponse[object])
        )

    @router.post("/tables", response_model=None, status_code=201)
    def create_asset_table(
        payload: AssetTableRequest | None = Body(default=None),
        _context: RequestContext = Depends(require_permission("asset:write")),
        current_service: Any = Depends(get_service),
    ):
        try:
            data = current_service.create_asset_table(_asset_payload(payload))
        except AssetValidationError as error:
            return _service_error_response(error, 422)
        except AssetAlreadyExistsError as error:
            return _service_error_response(error, 409)
        except AssetDataSourceError as error:
            return _service_error_response(error, 500)
        return JSONResponse(
            status_code=201,
            content=validate_contract(
                {"message": "数据表创建成功", "data": data},
                MessageDataResponse[AssetItem],
            ),
        )

    @router.put("/tables/{table_name}", response_model=None)
    def update_asset_table(
        table_name: str,
        payload: AssetTableRequest | None = Body(default=None),
        _context: RequestContext = Depends(require_permission("asset:write")),
        current_service: Any = Depends(get_service),
    ):
        try:
            data = current_service.update_asset_table(
                table_name, _asset_payload(payload)
            )
        except AssetNotFoundError as error:
            return _service_error_response(error, 404)
        except AssetAmbiguousError as error:
            return _service_error_response(error, 409)
        except AssetValidationError as error:
            return _service_error_response(error, 422)
        except AssetAlreadyExistsError as error:
            return _service_error_response(error, 409)
        except AssetDataSourceError as error:
            return _service_error_response(error, 500)
        return JSONResponse(
            content=validate_contract(
                {"message": "数据表更新成功", "data": data},
                MessageDataResponse[AssetItem],
            )
        )

    @router.put("/tables/{table_name}/fields", response_model=None)
    def update_asset_fields(
        table_name: str,
        payload: AssetTableRequest | None = Body(default=None),
        _context: RequestContext = Depends(require_permission("asset:write")),
        current_service: Any = Depends(get_service),
    ):
        try:
            data = current_service.update_asset_fields(
                table_name, _asset_payload(payload)
            )
        except AssetNotFoundError as error:
            return _service_error_response(error, 404)
        except AssetAmbiguousError as error:
            return _service_error_response(error, 409)
        except AssetValidationError as error:
            return _service_error_response(error, 422)
        except AssetDataSourceError as error:
            return _service_error_response(error, 500)
        return JSONResponse(
            content=validate_contract(
                {"message": "字段列表更新成功", "data": data},
                MessageDataResponse[object],
            )
        )

    @router.delete("/tables/{table_name}", response_model=None)
    def delete_asset_table(
        table_name: str,
        _context: RequestContext = Depends(require_permission("asset:write")),
        current_service: Any = Depends(get_service),
    ):
        try:
            current_service.delete_asset_table(table_name)
        except AssetNotFoundError as error:
            return _service_error_response(error, 404)
        except AssetAmbiguousError as error:
            return _service_error_response(error, 409)
        except AssetDataSourceError as error:
            return _service_error_response(error, 500)
        return JSONResponse(content={"message": "数据表删除成功"})

    # Canonical identity routes. ``asset_id`` is the portal-internal stable
    # reference; the ``/tables/{table_name}`` routes above stay as an additive
    # compatibility surface. These must stay registered after the literal
    # ``/tables``, ``/domains`` and ``/layers`` routes so path matching keeps
    # literal segments first.
    @router.get("/{asset_id}", response_model=None)
    def get_asset_detail_by_id(
        asset_id: str,
        current_service: Any = Depends(get_service),
        context: RequestContext = Depends(get_request_context),
        authorization: Any = Depends(get_authorization_service),
    ):
        try:
            data = current_service.get_asset_detail_by_id(asset_id, viewer=_risk_viewer(context, authorization))
        except AssetNotFoundError as error:
            return _service_error_response(error, 404)
        except AssetDataSourceError as error:
            return _service_error_response(error, 500)
        data = project_for_request(data, context, authorization)
        return JSONResponse(
            content=validate_contract({"data": data}, DataEnvelope[AssetItem])
        )

    @router.get("/{asset_id}/catalog", response_model=None)
    def get_field_catalog(
        asset_id: ReferenceId,
        view: Literal["summary", "manual", "lineage", "mapping"] = Query("summary"),
        query: dict = Depends(page_parameters),
        current_service: Any = Depends(get_service),
        context: RequestContext = Depends(get_request_context),
        authorization: Any = Depends(get_authorization_service),
    ):
        if view == "summary" and any(query.values()):
            raise HTTPException(422, "Select a field view for a page query.")
        return field_catalog(current_service, context, authorization, view=view, asset_id=asset_id, **query)

    @router.get("/{asset_id}/fields", response_model=None)
    def get_asset_fields_by_id(
        asset_id: str,
        current_service: Any = Depends(get_service),
        context: RequestContext = Depends(get_request_context),
        authorization: Any = Depends(get_authorization_service),
    ):
        try:
            items = current_service.get_asset_fields_by_id(asset_id)
        except AssetNotFoundError as error:
            return _service_error_response(error, 404)
        except AssetDataSourceError as error:
            return _service_error_response(error, 500)
        items = project_for_request(items, context, authorization)
        return JSONResponse(
            content=validate_contract({"items": items}, ItemsResponse[AssetField])
        )

    @router.get("/{asset_id}/ddl", response_model=None)
    def get_asset_ddl_by_id(
        asset_id: str,
        current_service: Any = Depends(get_service),
        context: RequestContext = Depends(get_request_context),
        authorization: Any = Depends(get_authorization_service),
    ):
        try:
            data = current_service.get_asset_ddl_by_id(asset_id)
        except AssetNotFoundError as error:
            return _service_error_response(error, 404)
        except AssetDataSourceError as error:
            return _service_error_response(error, 500)
        data = project_for_request(data, context, authorization)
        return JSONResponse(
            content=validate_contract({"data": data}, DataEnvelope[object])
        )

    @router.put("/{asset_id}", response_model=None)
    def update_asset_table_by_id(
        asset_id: str,
        payload: AssetTableRequest | None = Body(default=None),
        _context: RequestContext = Depends(require_permission("asset:write")),
        current_service: Any = Depends(get_service),
    ):
        try:
            data = current_service.update_asset_table_by_id(
                asset_id, _asset_payload(payload)
            )
        except AssetNotFoundError as error:
            return _service_error_response(error, 404)
        except AssetValidationError as error:
            return _service_error_response(error, 422)
        except AssetAlreadyExistsError as error:
            return _service_error_response(error, 409)
        except AssetDataSourceError as error:
            return _service_error_response(error, 500)
        return JSONResponse(
            content=validate_contract(
                {"message": "数据表更新成功", "data": data},
                MessageDataResponse[AssetItem],
            )
        )

    @router.put("/{asset_id}/fields", response_model=None)
    def update_asset_fields_by_id(
        asset_id: str,
        payload: AssetTableRequest | None = Body(default=None),
        _context: RequestContext = Depends(require_permission("asset:write")),
        current_service: Any = Depends(get_service),
    ):
        try:
            data = current_service.update_asset_fields_by_id(
                asset_id, _asset_payload(payload)
            )
        except AssetNotFoundError as error:
            return _service_error_response(error, 404)
        except AssetValidationError as error:
            return _service_error_response(error, 422)
        except AssetDataSourceError as error:
            return _service_error_response(error, 500)
        return JSONResponse(
            content=validate_contract(
                {"message": "字段列表更新成功", "data": data},
                MessageDataResponse[object],
            )
        )

    @router.delete("/{asset_id}", response_model=None)
    def delete_asset_table_by_id(
        asset_id: str,
        _context: RequestContext = Depends(require_permission("asset:write")),
        current_service: Any = Depends(get_service),
    ):
        try:
            current_service.delete_asset_table_by_id(asset_id)
        except AssetNotFoundError as error:
            return _service_error_response(error, 404)
        except AssetDataSourceError as error:
            return _service_error_response(error, 500)
        return JSONResponse(content={"message": "数据表删除成功"})

    app.include_router(router)
