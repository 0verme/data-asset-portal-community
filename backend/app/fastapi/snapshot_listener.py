"""Dedicated, single-process mTLS listener for the existing catalog snapshot resources."""

from __future__ import annotations

import argparse
import hashlib
import re
import secrets
import ssl
import time
from pathlib import Path

import uvicorn
from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse
from uvicorn.protocols.http.h11_impl import H11Protocol

from ..application import Identity
from ..authorization.core import AuthorizationService
from ..authorization.repository import DatabaseAuthorizationRepository
from ..contracts.catalog_snapshot import SnapshotGrant
from ..contracts.typed_indicator_snapshot import Grant, MAX_PAGE_SIZE, MEDIA_TYPE
from ..db.catalog_capture import catalog_read_transaction
from ..db.facade import get_db_profile, resolve_db_profile_name
from ..services.assets_service import AssetsService
from ..services.catalog_snapshot_service import CatalogSnapshotService, SnapshotError, WorkloadAuthority
from ..services.typed_indicator_projection import TypedIndicatorProjection
from ..services.typed_indicator_snapshot_service import TypedIndicatorSnapshotService
from ..contracts.typed_business import KINDS
from .business_listener import register_business
from . import indicator_listener
from ..services import indicator_admission
from ..settings import get_indicator_search_dir
from .routers.catalog_snapshots import (
    _register_catalog_snapshot_routes, snapshot_error_response, typed_representation,
)

_PEER = "dap.snapshot.verified_peer"
_INSTANCE = "X-DAP-Snapshot-Instance"


class SnapshotTLSProtocol(H11Protocol):
    """Carry the verified TLS peer from this connection into Uvicorn's request state."""

    def connection_made(self, transport):
        super().connection_made(transport)
        tls = transport.get_extra_info("ssl_object")
        if tls is None or tls.context.verify_mode != ssl.CERT_REQUIRED:
            transport.close()
            return
        fingerprint = hashlib.sha256(tls.getpeercert(binary_form=True)).digest()
        expires = ssl.cert_time_to_seconds(tls.getpeercert()["notAfter"])
        # Uvicorn copies app_state per request. Never mutate the shared server state.
        self.app_state = {**self.app_state, _PEER: (fingerprint, expires)}


class WorkloadChannel:
    def __init__(self, app, *, fingerprint, workload_id, query_pin=None, build_pin=None, enrollment=None):
        self.enrollment = enrollment
        self.query_pin = query_pin
        self.build_pin = build_pin
        self.app = app
        self.fingerprint = fingerprint
        self.workload_id = workload_id
        self.instance = secrets.token_hex(16)

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            return await self.app(scope, receive, send)
        request = Request(scope)
        peer = scope.get("state", {}).get(_PEER)
        query_peer = (peer and self.query_pin is not None and peer[0] == self.query_pin
                      and scope["method"] == "POST" and scope["path"] in (
                          indicator_listener.CHALLENGE, indicator_listener.VERIFY,
                      ))
        # Pin each build credential to exactly one export family. Use the
        # same content negotiation as the reader, including ambiguous Accept.
        expected = self.fingerprint
        if self.build_pin is not None and not query_peer:
            try:
                typed = typed_representation(request)
            except SnapshotError:
                return await snapshot_error_response("SNAPSHOT_UNSUPPORTED_VERSION", 406)(scope, receive, send)
            if scope["path"] in (indicator_listener.PUBLISH, indicator_listener.VERIFY) or typed:
                expected = self.build_pin
        if (scope.get("scheme") != "https" or not peer or (peer[0] != expected and not query_peer)
                or time.time() >= peer[1]):
            response = snapshot_error_response("SNAPSHOT_AUTH_REQUIRED", 401)
            return await response(scope, receive, send)
        if self.enrollment and (expected == self.build_pin or query_peer or
                                (self.build_pin is None and "x-dap-indicator-protocol" in request.headers)):
            try:
                active = indicator_listener.read_review(indicator_admission.directory()) == self.enrollment
            except Exception:
                active = False
            if not active:
                return await snapshot_error_response("SNAPSHOT_FORBIDDEN", 403)(scope, receive, send)
        headers = request.headers
        if ("cookie" in headers or "origin" in headers
                or headers.getlist("x-dap-workload") not in ([], [self.workload_id])):
            response = snapshot_error_response("SNAPSHOT_FORBIDDEN", 403)
            return await response(scope, receive, send)

        async def protected_send(message):
            if message["type"] == "http.response.start":
                values = [(k, v) for k, v in message["headers"] if k.lower() != b"cache-control"]
                values.extend([(b"cache-control", b"no-store"),
                               (_INSTANCE.lower().encode(), self.instance.encode())])
                message = {**message, "headers": values}
            await send(message)

        if _INSTANCE in headers and headers.getlist(_INSTANCE) != [self.instance]:
            response = snapshot_error_response("SNAPSHOT_INSTANCE_MISMATCH", 409)
            return await response(scope, receive, protected_send)
        await self.app(scope, receive, protected_send)


def create_snapshot_app(*, catalog_id, workload_id, fingerprint, projection, page_size, ttl_seconds,
                        typed_policy=None, business_directory=None, business_type=None):
    if (projection not in {"workload", "public"} or not 1 <= page_size <= 200
            or not 1 <= ttl_seconds <= 300 or len(fingerprint) != 32
            or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_-]{0,63}", workload_id)):
        raise ValueError("Invalid snapshot listener configuration")
    profile = resolve_db_profile_name()
    config = get_db_profile(profile)
    if business_type is not None and (business_directory is None or business_type not in KINDS):
        raise SnapshotError("CAPTURE_UNSUPPORTED")
    if business_directory is not None:
        if (typed_policy is not None or projection != "workload" or config["type"] != "sqlite"
                or not config.get("metric_identity_dir")):
            raise SnapshotError("CAPTURE_UNSUPPORTED")
        app = FastAPI(openapi_url=None, docs_url=None, redoc_url=None, redirect_slashes=False)
        app.add_middleware(WorkloadChannel, workload_id=workload_id, fingerprint=fingerprint)
        register_business(app, business_directory, Identity(role="", user=workload_id),
                          profile, catalog_id, ttl_seconds, business_type or "report")
        return app
    if config["type"] == "postgres" and typed_policy is None:
        try:
            with catalog_read_transaction(profile, timeout_seconds=10, config=config):
                pass  # Require a trusted live instance before accepting any mTLS requests.
        except Exception:
            raise SnapshotError("CAPTURE_UNSUPPORTED") from None
    elif config["type"] != "sqlite" or config["database"] == ":memory:":
        raise SnapshotError("CAPTURE_UNSUPPORTED")
    elif not Path(config["database"]).expanduser().is_file():
        raise ValueError("Snapshot listener requires an existing SQLite catalog")
    assets = AssetsService()
    authorization = AuthorizationService(DatabaseAuthorizationRepository(lambda: profile))
    workload = WorkloadAuthority() if typed_policy is not None else None
    service = CatalogSnapshotService(
        assets, authorization, catalog_id=catalog_id, workload_authority=workload,
    )
    typed_service = None
    if typed_policy is not None:
        typed_service = TypedIndicatorSnapshotService(
            assets, authorization, config=config, workload_id=workload_id,
            workload_authority=workload,
            projection=TypedIndicatorProjection(
                config, catalog_id=catalog_id, policy_file=typed_policy, workload_authority=workload,
            ),
        )
    # The certificate is registered to the DAP account of the same name. Its role
    # and permissions are always resolved by DatabaseAuthorizationRepository.
    issuer = Identity(role="", user=workload_id)
    subject = issuer if projection == "workload" else None
    app = FastAPI(openapi_url=None, docs_url=None, redoc_url=None, redirect_slashes=False)
    pin = build_pin = enrollment = None
    if typed_service and get_indicator_search_dir() and indicator_admission.managed(indicator_admission.directory()):
        pin, build_pin, enrollment = indicator_listener.install(app, typed_service, typed_policy, fingerprint)
        typed_service.managed = True
    app.add_middleware(WorkloadChannel, workload_id=workload_id, fingerprint=fingerprint,
                       query_pin=pin, build_pin=build_pin, enrollment=enrollment)
    _register_catalog_snapshot_routes(app, service, typed_service=typed_service)

    @app.post("/api/assets/snapshots/grants")
    def issue(request: Request):
        if (request.scope["query_string"] or "transfer-encoding" in request.headers
                or request.headers.get("content-length", "0") != "0" or "authorization" in request.headers):
            return snapshot_error_response("SNAPSHOT_INPUT_INVALID", 422)
        try:
            typed = typed_representation(request)
            protocol = request.headers.getlist("x-dap-indicator-protocol")
            if protocol != ([indicator_admission.PROTOCOL] if typed and pin else []):
                raise SnapshotError("SNAPSHOT_UNSUPPORTED_VERSION")
            if typed and typed_service is None:
                raise SnapshotError("SNAPSHOT_UNSUPPORTED_VERSION")
            exporter = typed_service if typed else service
            if typed and pin:
                revision = indicator_admission.current(published=False)[2]
            lease = exporter.issue(issuer=issuer, identity=issuer if typed else subject, workload_id=workload_id,
                                   page_size=min(page_size, MAX_PAGE_SIZE) if typed else page_size,
                                   ttl_seconds=ttl_seconds)
            if typed:
                if pin:
                    indicator_admission.bind_export(lease, revision)
                payload = Grant(binding=lease.binding, expiresAt=lease.expires_at, proof=lease.proof)
                return JSONResponse(payload.wire(), status_code=201, media_type=MEDIA_TYPE,
                                    headers={"Vary": "Accept, X-DAP-Indicator-Protocol",
                                             **({"X-DAP-Indicator-Protocol": indicator_admission.PROTOCOL} if pin else {})})
            payload = SnapshotGrant(binding=lease.binding, expiresAt=lease.expires_at, proof=lease.proof)
            return JSONResponse(payload.wire(), status_code=201)
        except indicator_admission.Denied:
            return snapshot_error_response("SNAPSHOT_FORBIDDEN", 403)
        except SnapshotError as error:
            return snapshot_error_response(error.code, error.status)
        except Exception:
            # Validation and encoding errors may contain their inputs.
            return snapshot_error_response("SNAPSHOT_UNAVAILABLE", 503)

    return app


def run_snapshot_listener():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=15443)
    parser.add_argument("--server-cert", type=Path, required=True)
    parser.add_argument("--server-key", type=Path, required=True)
    parser.add_argument("--client-ca", type=Path, required=True)
    parser.add_argument("--workload-cert", type=Path, required=True)
    parser.add_argument("--workload-id", required=True)
    parser.add_argument("--catalog-id", required=True)
    parser.add_argument("--projection", choices=("public", "workload"), required=True)
    parser.add_argument("--page-size", type=int, default=100)
    parser.add_argument("--ttl-seconds", type=int, default=300)
    parser.add_argument("--typed-indicator-policy", type=Path,
                        help="Private reviewed typed indicator export registration; default disabled")
    parser.add_argument("--business-directory", type=Path,
                        help="Use only approved business projection routes on this listener")
    parser.add_argument("--business-type", choices=KINDS, help="One explicit business partition per listener")
    options = parser.parse_args()
    try:
        der = ssl.PEM_cert_to_DER_cert(options.workload_cert.read_text(encoding="ascii"))
        app = create_snapshot_app(
            catalog_id=options.catalog_id, workload_id=options.workload_id,
            fingerprint=hashlib.sha256(der).digest(), projection=options.projection,
            page_size=options.page_size, ttl_seconds=options.ttl_seconds, typed_policy=options.typed_indicator_policy,
            business_directory=options.business_directory, business_type=options.business_type,
        )
    except SnapshotError as error:
        parser.exit(2, f"{error.code}\n")
    except (ValueError, OSError, KeyError, RuntimeError):
        parser.exit(2, "Invalid snapshot listener configuration\n")
    # This process owns every lease. No forwarding, auto-reload, worker manager,
    # browser middleware, or access/trace logging on this listener.
    uvicorn.run(app, host=options.host, port=options.port, workers=1, http=SnapshotTLSProtocol,
                ws="none", proxy_headers=False, access_log=False, log_level="warning",
                ssl_certfile=str(options.server_cert), ssl_keyfile=str(options.server_key),
                ssl_ca_certs=str(options.client_ca), ssl_cert_reqs=ssl.CERT_REQUIRED)
