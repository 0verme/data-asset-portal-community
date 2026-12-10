"""Workload-only read representation in the existing assets resource family."""

from __future__ import annotations

from fastapi import APIRouter, Depends, Request
from fastapi.responses import JSONResponse

from ...contracts.typed_indicator_snapshot import MEDIA_TYPE, SNAPSHOT_PREFIX
from ...services.catalog_snapshot_service import SnapshotError
from ..dependencies import require_authenticated

_NO_STORE = {"Cache-Control": "no-store", "Vary": "Authorization, X-DAP-Workload"}


def snapshot_error_response(code, status):
    return JSONResponse(
        status_code=status,
        content={"error": {"code": code, "message": "授权快照请求未完成。"}},
        headers=_NO_STORE,
    )


def typed_representation(request):
    accept = ",".join(request.headers.getlist("accept")).strip().lower()
    if accept == MEDIA_TYPE:
        return True
    alternatives = [part.strip().split(";") for part in accept.split(",")]
    for media, *params in alternatives:
        if media.strip() != "application/json":
            continue
        weights = [value.strip() for p in params for key, sep, value in [p.partition("=")]
                   if sep and key.strip() == "q"]
        try:
            if not weights or len(weights) == 1 and 0 < float(weights[0]) <= 1:
                return False
        except ValueError:
            pass
    if any(parts[0].strip().startswith("application/vnd.dap.typed-indicator") for parts in alternatives):
        raise SnapshotError("SNAPSHOT_UNSUPPORTED_VERSION")
    return False


def _register_catalog_snapshot_routes(app, service, *, typed_service=None):
    # Deliberately separate from the ordinary browser catalog dependency:
    # a workload grant is its own narrowly scoped proof, never a browser login.
    router = APIRouter(
        prefix="/api/assets/snapshots",
        tags=["asset-snapshots"],
        dependencies=[Depends(require_authenticated)] if service is None else [],
    )

    def read(request, catalog_id, scope_id, snapshot_id, *, manifest=False):
        try:
            if service is None:
                raise SnapshotError("SNAPSHOT_DISABLED")
            # Do not accept client-supplied forwarded headers as transport proof.
            if request.scope.get("scheme") != "https":
                raise SnapshotError("SNAPSHOT_FORBIDDEN")
            headers = request.headers.getlist("authorization")
            if len(headers) != 1:
                raise SnapshotError("SNAPSHOT_AUTH_REQUIRED")
            parts = headers[0].split(" ")
            if len(parts) != 2 or parts[0].lower() != "bearer":
                raise SnapshotError("SNAPSHOT_AUTH_REQUIRED")
            workloads = request.headers.getlist("x-dap-workload")
            if len(workloads) != 1:
                raise SnapshotError("SNAPSHOT_FORBIDDEN")
            query = request.query_params
            allowed = set() if manifest else {"cursor", "pageSize"}
            if set(query) - allowed or len(query.multi_items()) != len(query):
                raise SnapshotError("SNAPSHOT_INPUT_INVALID")
            credentials = {
                "catalog_id": catalog_id, "scope_id": scope_id,
                "snapshot_id": snapshot_id, "workload_id": workloads[0], "proof": parts[1],
            }
            typed = typed_representation(request)
            if typed:
                if typed_service is None:
                    raise SnapshotError("SNAPSHOT_UNSUPPORTED_VERSION")
                reader = typed_service
            else:
                if snapshot_id.startswith(SNAPSHOT_PREFIX):
                    raise SnapshotError("SNAPSHOT_UNSUPPORTED_VERSION")
                reader = service
            if manifest:
                payload = reader.confirm_manifest(**credentials)
            else:
                page_size = query.get("pageSize")
                if page_size is not None:
                    if not page_size.isascii() or not page_size.isdecimal() or len(page_size) > 3:
                        raise SnapshotError("SNAPSHOT_INPUT_INVALID")
                    page_size = int(page_size)
                    if not 1 <= page_size <= 200:
                        raise SnapshotError("SNAPSHOT_INPUT_INVALID")
                cursor = query.get("cursor")
                if cursor is not None and (len(cursor) != 64 or not cursor.isascii()):
                    raise SnapshotError("SNAPSHOT_CURSOR_INVALID")
                payload = reader.read_page(**credentials, cursor=cursor, page_size=page_size)
            if typed:
                return JSONResponse(content=payload, media_type=MEDIA_TYPE, headers={
                    **_NO_STORE, "Vary": _NO_STORE["Vary"] + ", Accept",
                })
            return JSONResponse(content=payload, headers=_NO_STORE)
        except SnapshotError as error:
            return snapshot_error_response(error.code, error.status)
        except Exception:
            return snapshot_error_response("SNAPSHOT_UNAVAILABLE", 503)

    @router.get("/{catalog_id}/{scope_id}/{snapshot_id}", response_model=None)
    def get_snapshot_page(catalog_id: str, scope_id: str, snapshot_id: str, request: Request):
        return read(request, catalog_id, scope_id, snapshot_id)

    @router.get("/{catalog_id}/{scope_id}/{snapshot_id}/manifest", response_model=None)
    def get_snapshot_manifest(catalog_id: str, scope_id: str, snapshot_id: str, request: Request):
        return read(request, catalog_id, scope_id, snapshot_id, manifest=True)

    app.include_router(router)
