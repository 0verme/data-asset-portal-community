"""Field mapping FastAPI adapter routes."""

# pyright: reportMissingImports=false
# pyright: reportAttributeAccessIssue=false

from __future__ import annotations

import csv
import tempfile
from contextlib import ExitStack
from typing import Any

from fastapi import APIRouter, Body, Depends, FastAPI, Query
from fastapi.responses import JSONResponse, Response, StreamingResponse

from ...application import RequestContext
from ...contracts import (
    DataEnvelope,
    FieldMappingImportRequest,
    FieldMappingImportResponse,
    FieldMappingListResponse,
    FieldMappingTableListResponse,
    ItemsResponse,
    MappingSourceOption,
    MappingStats,
    SourceSystemListResponse,
    validate_contract,
)
from ...services.field_mapping_service import FieldMappingDataSourceError
from ...services.portal_service import PortalService
from ..dependencies import (
    catalog_export_profile,
    check_catalog_export,
    get_authorization_service,
    get_request_context,
    require_catalog_export,
    require_permission,
    require_public_catalog_access,
)
from ..public_catalog import profile_for_request, project_public_catalog_value
from ..errors import _service_error_response


CSV_EXPORT_PERMISSION = "field_mapping:read"
CSV_EXPORT_SPOOL_MAX_MEMORY = 1024 * 1024
CSV_EXPORT_CHUNK_SIZE = 64 * 1024
LOAD_MODE_LABELS = {
    "full": "全量",
    "incr": "增量",
    "incr_zip": "增量拉链",
    "full_zip": "全量拉链",
}


def _load_mode_export_label(value: Any) -> str:
    raw_value = str(value or "")
    if not raw_value.strip():
        return "未设置"
    return LOAD_MODE_LABELS.get(raw_value, f"未知（{raw_value}）")


def _write_export(spool, columns, batches, contract, profile):
    spool.write("\ufeff")
    writer = csv.writer(spool, lineterminator="\r\n")
    writer.writerow([label for label, _key in columns])
    for batch in batches:
        data = project_public_catalog_value({"items": batch}, profile=profile)
        validate_contract(data, contract)
        for item in data.get("items", []):
            name = str(item.get("systemName") or item.get("srcSystem") or "").strip()
            code = str(item.get("systemCode") or item.get("systemAbbr") or "").strip()
            item_values = {
                **item,
                "srcSystem": f"{name} · {code}" if name and code else name or code,
            }
            item_values["loadMode"] = _load_mode_export_label(
                item_values.get("loadMode")
            )
            cells = []
            for _label, key in columns:
                value = item_values.get(key, "")
                text = "" if value is None else str(value)
                if text.lstrip(" \t\r\n").startswith(("=", "+", "-", "@")):
                    text = "'" + text
                cells.append(text)
            writer.writerow(cells)


class _CsvDownload(StreamingResponse):
    """Own the file even if the client disconnects before the first read."""

    def __init__(self, spool, view: str):
        self._spool = spool
        super().__init__(
            iter(lambda: spool.read(CSV_EXPORT_CHUNK_SIZE), ""),
            media_type="text/csv; charset=utf-8",
            headers={"Content-Disposition": f'attachment; filename="field-mappings-{view}.csv"'},
        )

    async def __call__(self, scope, receive, send):
        try:
            await super().__call__(scope, receive, send)
        finally:
            self._spool.close()


def _register_field_mapping_routes(app: FastAPI, service: Any) -> None:
    router = APIRouter(
        prefix="/api/field-mappings",
        tags=["field-mapping-migration"],
        dependencies=[Depends(require_public_catalog_access)],
    )

    def get_service() -> Any:
        return service

    def project_for_request(value: Any, context: RequestContext, authorization: Any) -> Any:
        return project_public_catalog_value(
            value, profile=profile_for_request(context, authorization)
        )

    def project_mapping_stats_for_request(value: Any, profile: Any) -> Any:
        projected = project_public_catalog_value(value, profile=profile)
        # Owner-approved endpoint-scoped contract: keep fieldCount globally hidden,
        # but return this aggregate on the existing field-mapping stats endpoint.
        if (
            isinstance(value, dict)
            and "fieldCount" in value
            and isinstance(projected, dict)
        ):
            projected["fieldCount"] = value["fieldCount"]
        return projected

    def build_params(
        keyword: str | None,
        data_source_id: str | None,
        upstream_system_id: str | None,
        source_system_id: str | None,
        source_system_id_snake: str | None,
        src_system: str | None,
        src_table: str | None,
        src_field: str | None,
        empty_comment: str | None,
        target_table: str | None,
        target_field: str | None,
        table_pk: str | None,
        page: str | None,
        page_size: str | None,
        sort_key: str | None,
        sort_direction: str | None,
    ) -> dict[str, str | None]:
        return {
            "keyword": keyword,
            # sourceSystemId is the canonical primary-key filter. Keep the
            # legacy aliases separate so dataSourceId is never mistaken for
            # an upstream_system primary key.
            "sourceSystemId": (source_system_id or "").strip() or source_system_id_snake,
            "upstreamSystemId": upstream_system_id,
            "dataSourceId": data_source_id,
            "srcSystem": src_system,
            "srcTable": src_table,
            "srcField": src_field,
            "emptyComment": empty_comment,
            "targetTable": target_table,
            "targetField": target_field,
            "tablePk": table_pk,
            "page": page,
            "pageSize": page_size,
            "sortKey": sort_key,
            "sortDirection": sort_direction,
        }

    def mapping_query_parameters(
        keyword: str | None = Query(default=None),
        data_source_id: str | None = Query(default=None, alias="dataSourceId"),
        upstream_system_id: str | None = Query(default=None, alias="upstreamSystemId"),
        source_system_id: str | None = Query(default=None, alias="sourceSystemId"),
        source_system_pk: str | None = Query(default=None, alias="sourceSystemPk"),
        source_system_id_snake: str | None = Query(
            default=None, alias="source_system_id"
        ),
        src_system: str | None = Query(default=None, alias="srcSystem"),
        src_table: str | None = Query(default=None, alias="srcTable"),
        src_field: str | None = Query(default=None, alias="srcField"),
        empty_comment: str | None = Query(default=None, alias="emptyComment"),
        target_table: str | None = Query(default=None, alias="targetTable"),
        target_field: str | None = Query(default=None, alias="targetField"),
        table_pk: str | None = Query(default=None, alias="tablePk"),
        page: str | None = Query(default=None),
        page_size: str | None = Query(default=None, alias="pageSize"),
        sort_key: str | None = Query(default=None, alias="sortKey"),
        sort_direction: str | None = Query(default=None, alias="sortDirection"),
    ) -> dict[str, str | None]:
        params = build_params(
            keyword,
            data_source_id,
            upstream_system_id,
            source_system_id,
            source_system_id_snake,
            src_system,
            src_table,
            src_field,
            empty_comment,
            target_table,
            target_field,
            table_pk,
            page,
            page_size,
            sort_key,
            sort_direction,
        )
        if source_system_pk is not None:
            params["sourceSystemPk"] = source_system_pk
        return params

    @router.post("/import", response_model=None)
    def import_field_mappings(
        payload: FieldMappingImportRequest = Body(...),
        _context: RequestContext = Depends(require_permission("field_mapping:write")),
        current_service: Any = Depends(get_service),
    ):
        try:
            data = current_service.import_mappings(payload)
        except FieldMappingDataSourceError as error:
            return _service_error_response(error, 500)
        return JSONResponse(content=validate_contract(data, FieldMappingImportResponse))

    @router.get("/source-systems", response_model=None)
    def get_source_systems(
        view: str | None = Query(default=None),
        keyword: str | None = Query(default=None),
        page: str | None = Query(default=None),
        page_size: str | None = Query(default=None, alias="pageSize"),
        source_id: str | None = Query(default=None, alias="sourceSystemId"),
        source_pk: str | None = Query(default=None, alias="sourceSystemPk"),
        source_id_snake: str | None = Query(default=None, alias="source_system_id"),
        upstream_id: str | None = Query(default=None, alias="upstreamSystemId"),
        current_service: Any = Depends(get_service),
        context: RequestContext = Depends(get_request_context),
        authorization: Any = Depends(get_authorization_service),
    ):
        try:
            if view == "options":
                profile = profile_for_request(context, authorization)
                params = {
                    "keyword": keyword, "page": page, "pageSize": page_size,
                    "sourceSystemPk": source_pk, "sourceSystemId": source_id, "source_system_id": source_id_snake,
                    "upstreamSystemId": upstream_id,
                }
                result = current_service.get_source_options(params, profile=profile)
                payload = project_public_catalog_value(result, profile=profile)
                return JSONResponse(content=validate_contract(payload, ItemsResponse[MappingSourceOption]))
            items = current_service.get_source_systems()
        except FieldMappingDataSourceError as error:
            return _service_error_response(error, 500)
        items = project_for_request(items, context, authorization)
        return JSONResponse(
            content=validate_contract({"items": items}, SourceSystemListResponse)
        )

    @router.get("/stats", response_model=None)
    def get_mapping_stats(
        include_readiness: str | None = Query(default=None, alias="includeReadiness"),
        params: dict[str, str | None] = Depends(mapping_query_parameters),
        current_service: Any = Depends(get_service),
        context: RequestContext = Depends(get_request_context),
        authorization: Any = Depends(get_authorization_service),
    ):
        try:
            data = current_service.get_stats(params)
        except FieldMappingDataSourceError as error:
            return _service_error_response(error, 500)
        profile = profile_for_request(context, authorization)
        payload = {"data": project_mapping_stats_for_request(data, profile)}
        if include_readiness == "1" and not any(
            (value or "").strip() for key, value in params.items()
            if key not in {"page", "pageSize", "sortKey", "sortDirection"}
        ):
            # Same predicate and snapshot as global readiness. Filtered counts
            # and the rounded integer coverage must never feed the sidebar.
            readiness = PortalService.readiness_from_counts(
                "mapping", data["mappedFieldCount"], data["fieldCount"], 0,
            )
            payload["readiness"] = project_public_catalog_value(readiness, profile=profile)
        return JSONResponse(content=validate_contract(payload, DataEnvelope[MappingStats]))

    @router.get("/export", response_model=None)
    def export_field_mappings(
        view: str = Query(default="field"),
        params: dict[str, str | None] = Depends(mapping_query_parameters),
        current_service: Any = Depends(get_service),
        authorization: Any = Depends(get_authorization_service),
        context: RequestContext = Depends(require_catalog_export(CSV_EXPORT_PERMISSION)),
    ):
        if view not in {"field", "table"}:
            return JSONResponse(
                status_code=400,
                content={"error": {"code": "invalid_export_view", "message": "view must be field or table"}},
            )
        export_params = {
            key: value
            for key, value in params.items()
            if key not in {"page", "pageSize", "limit"}
        }
        export = (
            current_service.iter_field_mapping_export_batches
            if view == "field"
            else current_service.iter_table_mapping_export_batches
        )
        contract = FieldMappingListResponse if view == "field" else FieldMappingTableListResponse

        field_columns = (
            ("源系统", "srcSystem"),
            ("源系统表", "srcTable"),
            ("源字段", "srcField"),
            ("字段类型", "srcType"),
            ("字段注释", "srcComment"),
            ("目标层", "targetLayer"),
            ("目标表", "targetTable"),
            ("入仓方式", "loadMode"),
            ("目标字段", "targetField"),
            ("映射规则", "mappingRule"),
        )
        table_columns = (
            ("源系统", "srcSystem"),
            ("源系统表", "srcTable"),
            ("表中文名", "srcTableCn"),
            ("目标层", "targetLayer"),
            ("目标表", "targetTable"),
            ("入仓方式", "loadMode"),
            ("已映射", "mappedCount"),
            ("空注释率", "emptyCommentRate"),
        )
        columns = field_columns if view == "field" else table_columns
        profile = catalog_export_profile(context)
        try:
            with ExitStack() as pending:
                spool = pending.enter_context(tempfile.SpooledTemporaryFile(
                    max_size=CSV_EXPORT_SPOOL_MAX_MEMORY,
                    mode="w+",
                    encoding="utf-8",
                    newline="",
                ))
                batches = export(export_params)
                try:
                    _write_export(spool, columns, batches, contract, profile)
                finally:
                    close = getattr(batches, "close", None)
                    if callable(close):
                        close()

                # No interleaved reads on an unbuffered cursor. Recheck after
                # release, before even the CSV header can leave the server.
                spool.seek(0)
                check_catalog_export(
                    context, authorization, CSV_EXPORT_PERMISSION, expected_profile=profile
                )
                response = _CsvDownload(spool, view)
                pending.pop_all()  # The response now owns the file.
                return response
        except FieldMappingDataSourceError as error:
            return _service_error_response(error, 500)

    @router.get("/fields", response_model=None)
    def get_field_mappings(
        limit: str | None = Query(default=None),
        params: dict[str, str | None] = Depends(mapping_query_parameters),
        current_service: Any = Depends(get_service),
        context: RequestContext = Depends(get_request_context),
        authorization: Any = Depends(get_authorization_service),
    ):
        try:
            if not params.get("pageSize") and limit is not None:
                params = {**params, "pageSize": limit}
            data = current_service.get_field_mappings(params)
        except FieldMappingDataSourceError as error:
            return _service_error_response(error, 500)
        data = project_for_request(data, context, authorization)
        return JSONResponse(content=validate_contract(data, FieldMappingListResponse))

    @router.get("/tables", response_model=None)
    def get_table_mappings(
        params: dict[str, str | None] = Depends(mapping_query_parameters),
        current_service: Any = Depends(get_service),
        context: RequestContext = Depends(get_request_context),
        authorization: Any = Depends(get_authorization_service),
    ):
        try:
            data = current_service.get_table_mappings(params)
        except FieldMappingDataSourceError as error:
            return _service_error_response(error, 500)
        data = project_for_request(data, context, authorization)
        return JSONResponse(
            content=validate_contract(data, FieldMappingTableListResponse)
        )

    app.include_router(router)
