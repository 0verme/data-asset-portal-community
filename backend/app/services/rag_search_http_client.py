"""HTTP client for the dap-rag-lab HTTP Search Service v1 contract.

This module deliberately has no imports from dap-rag-lab and performs no local
model/index loading. Retrieval strategy is selected by the RAG service.
"""

from __future__ import annotations

import json
import threading
from typing import Any, Callable

import httpx
from pydantic import ValidationError

from ..contracts.rag_search import (
    RagHttpSearchRequest,
    RagHttpSearchResponse,
    RagSearchConfig,
)

MAX_HTTP_RESPONSE_BYTES = 1_000_000


class RagHttpClientError(RuntimeError):
    """Safe, stable adapter failure without raw URL/body/credential details."""

    def __init__(self, reason_code: str) -> None:
        self.reason_code = reason_code
        super().__init__(reason_code)


class RagSearchHttpClient:
    """Bounded, authenticated HTTP-only client for the RAG Search Service."""

    def __init__(
        self,
        *,
        client: httpx.Client | None = None,
        max_concurrent_requests: int = 4,
    ) -> None:
        self._client = client or httpx.Client(
            follow_redirects=False,
            trust_env=False,
        )
        self._capacity = threading.BoundedSemaphore(max_concurrent_requests)

    @staticmethod
    def _endpoint(config: RagSearchConfig, path: str) -> str:
        return f"{config.service_url.rstrip('/')}{path}"

    @staticmethod
    def _headers(token: str) -> dict[str, str]:
        return {
            "Accept": "application/json",
            "Authorization": f"Bearer {token}",
        }

    @staticmethod
    def _raise_for_status(status_code: int, content: bytes) -> None:
        if 200 <= status_code < 300:
            return
        code = None
        try:
            body = json.loads(content)
            error = body.get("error") if isinstance(body, dict) else None
            code = error.get("code") if isinstance(error, dict) else None
        except (UnicodeDecodeError, json.JSONDecodeError, TypeError):
            pass
        if code == "SEARCH_TIMEOUT" or status_code in (408, 504):
            raise RagHttpClientError("timeout")
        if code == "UNAUTHORIZED" or status_code in (401, 403):
            raise RagHttpClientError("service_unauthorized")
        if code == "INDEX_NOT_READY":
            raise RagHttpClientError("index_not_ready")
        if code == "MODEL_MISMATCH":
            raise RagHttpClientError("model_mismatch")
        if code == "SERVICE_BUSY":
            raise RagHttpClientError("busy")
        if code == "INVALID_REQUEST":
            raise RagHttpClientError("invalid_response")
        if status_code >= 500:
            raise RagHttpClientError("service_unavailable")
        raise RagHttpClientError("invalid_response")

    @staticmethod
    def _decode_json(content: bytes) -> dict[str, Any]:
        try:
            body = json.loads(content)
        except (UnicodeDecodeError, json.JSONDecodeError, TypeError):
            raise RagHttpClientError("invalid_response") from None
        if not isinstance(body, dict):
            raise RagHttpClientError("invalid_response")
        return body

    def _request(
        self,
        method: str,
        url: str,
        *,
        token: str,
        timeout_ms: int,
        json_body: dict[str, Any] | None = None,
        cancel_event: threading.Event | None = None,
        expected_generation: str | None = None,
        on_request_start: Callable[[], None] | None = None,
    ) -> bytes:
        if not token:
            raise RagHttpClientError("service_unavailable")
        if not self._capacity.acquire(blocking=False):
            raise RagHttpClientError("busy")
        response: httpx.Response | None = None
        active_responses: list[httpx.Response] = []
        response_lock = threading.Lock()
        cancel_watch_stop = threading.Event()
        cancel_watcher: threading.Thread | None = None

        def close_response_on_cancel() -> None:
            if cancel_event is None:
                return
            while not cancel_watch_stop.wait(0.025):
                if cancel_event.is_set():
                    with response_lock:
                        active = active_responses[0] if active_responses else None
                    if active is not None:
                        try:
                            active.close()
                        except Exception:
                            pass
                    return

        try:
            if cancel_event is not None:
                cancel_watcher = threading.Thread(
                    target=close_response_on_cancel,
                    name="dap-rag-request-cancel",
                    daemon=True,
                )
                cancel_watcher.start()
            try:
                if cancel_event is not None and cancel_event.is_set():
                    raise RagHttpClientError("cancelled")
                headers = self._headers(token)
                if expected_generation is not None:
                    headers["If-Index-Generation"] = expected_generation
                request = self._client.build_request(
                    method,
                    url,
                    headers=headers,
                    json=json_body,
                    timeout=max(0.001, timeout_ms / 1000),
                )
                if on_request_start is not None:
                    on_request_start()
                response = self._client.send(
                    request,
                    stream=True,
                    follow_redirects=False,
                )
                with response_lock:
                    active_responses.append(response)
                if cancel_event is not None and cancel_event.is_set():
                    raise RagHttpClientError("cancelled")
                chunks = bytearray()
                for chunk in response.iter_bytes():
                    if cancel_event is not None and cancel_event.is_set():
                        raise RagHttpClientError("cancelled")
                    if len(chunks) + len(chunk) > MAX_HTTP_RESPONSE_BYTES:
                        raise RagHttpClientError("invalid_response")
                    chunks.extend(chunk)
                if cancel_event is not None and cancel_event.is_set():
                    raise RagHttpClientError("cancelled")
            except httpx.TimeoutException:
                if cancel_event is not None and cancel_event.is_set():
                    raise RagHttpClientError("cancelled") from None
                raise RagHttpClientError("timeout") from None
            except httpx.HTTPError:
                if cancel_event is not None and cancel_event.is_set():
                    raise RagHttpClientError("cancelled") from None
                raise RagHttpClientError("service_unavailable") from None
            content = bytes(chunks)
            if response.status_code == 409 and expected_generation is not None:
                raise RagHttpClientError("index_generation_conflict")
            if response.status_code == 404 and method == "GET" and url.endswith("/api/v1/index-status"):
                raise RagHttpClientError("index_source_unverified")
            self._raise_for_status(response.status_code, content)
            return content
        finally:
            cancel_watch_stop.set()
            if cancel_watcher is not None:
                cancel_watcher.join()
            if response is not None:
                response.close()
            self._capacity.release()

    def search(
        self,
        config: RagSearchConfig,
        *,
        token: str,
        query: str,
        cancel_event: threading.Event | None = None,
        expected_generation: str | None = None,
        on_request_start: Callable[[], None] | None = None,
    ) -> RagHttpSearchResponse:
        try:
            request = RagHttpSearchRequest(
                query=query,
                topK=config.top_k,
            )
        except ValidationError:
            raise RagHttpClientError("invalid_response") from None
        content = self._request(
            "POST",
            self._endpoint(config, "/api/v1/search"),
            token=token,
            timeout_ms=config.timeout_ms,
            expected_generation=expected_generation,
            json_body=request.model_dump(by_alias=True),
            cancel_event=cancel_event,
            on_request_start=on_request_start,
        )
        body = self._decode_json(content)
        if expected_generation is not None and body.get("indexGeneration") != expected_generation:
            raise RagHttpClientError("index_generation_conflict")
        try:
            return RagHttpSearchResponse.model_validate(body)
        except ValidationError:
            raise RagHttpClientError("invalid_response") from None

    def index_status(self, config: RagSearchConfig, *, token: str, cancel_event=None) -> dict:
        return self._decode_json(self._request(
            "GET", self._endpoint(config, "/api/v1/index-status"), token=token,
            timeout_ms=config.timeout_ms, cancel_event=cancel_event,
        ))

    def diagnostics(
        self,
        config: RagSearchConfig,
        *,
        token: str,
    ) -> dict[str, Any]:
        try:
            self._request(
                "GET",
                self._endpoint(config, "/healthz"),
                token=token,
                timeout_ms=config.timeout_ms,
            )
        except RagHttpClientError as error:
            return {
                "status": "unavailable",
                "reasonCode": error.reason_code,
                "health": "unavailable",
                "ready": False,
            }
        try:
            self._request(
                "GET",
                self._endpoint(config, "/readyz"),
                token=token,
                timeout_ms=config.timeout_ms,
            )
        except RagHttpClientError as error:
            return {
                "status": "unavailable",
                "reasonCode": error.reason_code,
                "health": "ok",
                "ready": False,
            }
        return {
            "status": "ready",
            "reasonCode": None,
            "health": "ok",
            "ready": True,
        }

    def close(self) -> None:
        self._client.close()
