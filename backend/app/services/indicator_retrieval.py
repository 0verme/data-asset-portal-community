"""Shared, request-scoped indicator composition for the two signed stream consumers."""

from __future__ import annotations

import os
from contextlib import closing
from dataclasses import dataclass
from pathlib import Path
from typing import Literal

from pydantic import Field

from ..application.identity import Identity
from ..contracts.rag_search import RagSearchConfig, resolve_retrieval_mode
from ..contracts.typed_indicator_search import Publication, decode_wire
from ..contracts.typed_indicator_snapshot import Wire
from ..db.facade import get_db_profile, resolve_db_profile_name
from ..security.machine_policy import private_dir, private_fd, private_read
from ..settings import get_indicator_search_dir
from .ai_credentials import matches_rag_token
from .rag_search_http_client import RagHttpClientError, RagSearchHttpClient
from .typed_indicator_search import TypedIndicatorSearch
from . import indicator_admission as control

Purpose = Literal["ask", "development"]
_MESSAGES = {
    "not_configured": "尚未配置指标检索服务或发布回执。",
    "unauthorized": "当前身份或用途未获指标检索授权。",
    "unsupported": "当前数据源或服务不支持指标检索。",
    "unavailable": "指标检索服务暂不可用，请稍后重试。",
    "stale": "指标索引已失效，需要核验并重新发布。",
    "empty": "指标检索成功，未返回候选，无法据此判断资产是否存在。",
    "insufficient_evidence": "未核实唯一且满足要求的指标登记，请补充编码或口径。",
    "partial": "指标候选覆盖不完整，仅使用已核验的登记。",
    "available": "已收到指标候选并核验登记。",
}


class IndicatorUnavailable(Exception):
    def __init__(self, state):
        self.state = state
        super().__init__(_MESSAGES[state])


def discovery_state(result, *, sufficient=True):
    if result.reason_code in {"missing", "disabled", "service_auth_not_configured"}:
        return "not_configured"
    if result.reason_code in {"forbidden", "unauthorized", "service_unauthorized"}:
        return "unauthorized"
    if result.reason_code in {"stale", "generation_conflict"}:
        return "stale"
    if result.status == "unsupported":
        return "unsupported"
    if result.status == "unavailable":
        return "unavailable"
    if result.status == "partial" or (result.status == "truncated" and not result.candidates):
        return "partial"
    if not result.candidates:
        return "empty"
    if not sufficient:
        return "insufficient_evidence"
    return "partial" if result.status == "truncated" else "available"


def report_discovery(events, state):
    events.complete("indicator-evidence", _MESSAGES[state], {"status": state})


class _Approval(Wire):
    """Private operator input. There are no corresponding browser parameters."""

    profile: str = Field(min_length=1, max_length=128)
    serviceUrl: str = Field(min_length=1, max_length=2048)
    purposes: list[Purpose] = Field(min_length=1, max_length=2)
    publication: Publication

    def retains(self, previous: _Approval) -> bool:
        return (set(previous.purposes).issubset(self.purposes)
                and previous.model_copy(update={"purposes": self.purposes}) == self)


class _ReceiptFence:
    """An observation survives process exit. Each new publication has a different key."""

    def __init__(self, directory, raw, generation):
        self.directory = directory
        self.raw = raw
        self.marker = directory / ("retired-" + generation)
        self.retired = False

    @classmethod
    def read(cls, directory):
        """Observe withdrawals even between isolated processes, including a missing file."""
        import fcntl

        # Keep only the last control file (no tokens). Serialize the observation,
        # never the request, remote call or DAP metadata reads.
        fd = private_fd(directory / "last-approval.json", os.O_RDWR | os.O_CREAT)
        with os.fdopen(fd, "r+b") as state:
            fcntl.flock(state, fcntl.LOCK_EX)
            prior = state.read(32769)
            old = _Approval.model_validate(decode_wire(prior)) if prior else None
            try:
                raw = private_read(directory / "approval.json", 32768)
                current = _Approval.model_validate(decode_wire(raw))
            except Exception:
                if old:
                    cls(directory, prior, old.publication.indexGeneration).set()
                raise
            if prior != raw:
                if old and not current.retains(old):
                    cls(directory, prior, old.publication.indexGeneration).set()
                state.seek(0)
                state.write(raw)
                state.truncate()
                state.flush()
                os.fsync(fd)
            return current, cls(directory, raw, current.publication.indexGeneration)

    def is_set(self):
        if self.retired:
            return True
        try:
            self.marker.lstat()
        except FileNotFoundError:
            try:
                raw = private_read(self.directory / "approval.json", 32768)
                if raw == self.raw:
                    return False
                current = _Approval.model_validate(decode_wire(raw))
                if current.retains(_Approval.model_validate(decode_wire(self.raw))):
                    return False
            except Exception:
                pass
            self.set()
        self.retired = True
        return True

    def set(self):
        self.retired = True
        try:
            fd = private_fd(self.marker, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
        except FileExistsError:
            return
        os.close(fd)
        directory = os.open(self.directory, os.O_RDONLY)
        try:
            os.fsync(directory)
        finally:
            os.close(directory)


class _RequestHTTP:
    """Do not pickle connections or retain them across isolated questions."""

    @staticmethod
    def search_indicators(*args, **kwargs):
        with closing(RagSearchHttpClient()) as client:
            return client.search_indicators(*args, **kwargs)


def _config():
    from .system_management_service import system_management_service

    return RagSearchConfig.model_validate(system_management_service.get_rag_search_config())


def _token(directory):
    token = private_read(directory / "service.token", 4098).decode("ascii").strip()
    if (not 1 <= len(token) <= 4096 or matches_rag_token(token)
            or any(not "!" <= char <= "~" for char in token)):
        return ""
    return token


@dataclass(frozen=True)
class IndicatorChannel:
    """Only the permitted use crosses spawn. Every worker reads the current approval."""

    purpose: Purpose

    def external(self):
        try:
            return resolve_retrieval_mode(_config()) == "external"
        except Exception:
            return True  # A failed mode read may never authorize a Local fallback.

    def for_subject(self, profile, subject):
        if (profile != "internal" or not subject or not subject.user_enabled
                or not subject.role_enabled or not subject.role_code):
            raise IndicatorUnavailable("unauthorized")
        try:
            return self._open(Identity(user=subject.username, role=subject.role_code))
        except IndicatorUnavailable:
            raise
        except FileNotFoundError:
            raise IndicatorUnavailable("not_configured") from None
        except Exception:
            raise IndicatorUnavailable("unavailable") from None

    def _open(self, identity):
        profile = resolve_db_profile_name()
        db = get_db_profile(profile)
        if db["type"] != "sqlite" or db["database"] == ":memory:":
            raise IndicatorUnavailable("unsupported")
        location = get_indicator_search_dir()
        if not location or not db.get("metric_identity_dir"):
            raise IndicatorUnavailable("not_configured")
        directory = Path(location)
        if not directory.is_absolute() or directory.resolve(strict=True) != directory:
            raise IndicatorUnavailable("unavailable")
        private_dir(directory)
        if not os.access(directory, os.W_OK):
            raise IndicatorUnavailable("unavailable")
        if control.managed(directory):
            return _admitted(directory, identity, self.purpose)
        approval, fence = _ReceiptFence.read(directory)
        receipt = approval.publication
        binding = receipt.binding
        if (self.purpose not in approval.purposes or approval.profile != profile
                or identity.user != binding.workloadId):
            raise IndicatorUnavailable("unauthorized")
        if not _token(directory):
            raise IndicatorUnavailable("not_configured")

        def approved_config():
            config = _config()
            if not config.typed_external_enabled:
                raise RagHttpClientError("disabled")
            if config.service_url.rstrip("/") != approval.serviceUrl.rstrip("/"):
                fence.set()
                raise RagHttpClientError("stale")
            return config

        try:
            approved_config()
        except RagHttpClientError as error:
            raise IndicatorUnavailable("unauthorized" if error.reason_code == "stale" else "not_configured") from None
        if fence.is_set():
            raise IndicatorUnavailable("stale")
        authority = TypedIndicatorSearch(
            profile=profile, catalog_id=binding.catalogId, workload_id=binding.workloadId,
            policy_file=directory / "projection.json", publication=receipt.wire(),
            config_getter=approved_config, token_getter=lambda: _token(directory),
            http_client=_RequestHTTP(), fence=fence,
        )
        failure = authority.check_enrollment(identity)
        if failure:
            raise IndicatorUnavailable(discovery_state(failure))
        return authority

    def capability(self, profile, subject):
        """A local preflight never asserts that the peer is online or a query will hit."""
        try:
            self.for_subject(profile, subject)
        except IndicatorUnavailable as error:
            return error.state
        return "configured"


def signed_channel(factory):
    return factory.external() if isinstance(factory, IndicatorChannel) else factory is not None


def indicator_authority(factory, profile, subject):
    if isinstance(factory, IndicatorChannel):
        return factory.for_subject(profile, subject)
    # Existing explicitly injected factories own their own reviewed enrollment.
    result = factory()
    if result is None:
        raise IndicatorUnavailable("not_configured")
    return result


def _admitted(directory, identity, purpose):
    try:
        part, revision, receipt = control.authorized(identity, purpose)
    except control.Denied:
        raise IndicatorUnavailable("unauthorized") from None
    except control.Stale:
        raise IndicatorUnavailable("stale") from None
    token = _token(directory)
    if not token:
        raise IndicatorUnavailable("not_configured")

    def config():
        value = _config()
        if not value.typed_external_enabled or value.service_url.rstrip("/") != part.url:
            raise RagHttpClientError("stale")
        return value

    with closing(RagSearchHttpClient()) as client:
        client.probe_indicators(config(), token=token, generation=receipt.indexGeneration)

    class AdmittedHTTP:
        @staticmethod
        def search_indicators(*args, **kwargs):
            def issue(body):
                return control.ticket(identity, purpose, receipt.indexGeneration, body)
            return _RequestHTTP.search_indicators(*args, admission=issue, **kwargs)

    class AdmittedSearch(TypedIndicatorSearch):
        def enrolled_for(self, caller):
            return caller is not None and caller.user == identity.user and caller.role == identity.role

        def check_enrollment(self, caller):
            from .typed_indicator_search import IndicatorDiscovery
            try:
                self._observe(caller, receipt, None)
            except Exception:
                return IndicatorDiscovery("unavailable", "forbidden")
            return None

        def _observe(self, caller, publication, cancel_event):
            self._check_fence(cancel_event)
            self._checked_db_profile()
            if not self.enrolled_for(caller) or publication != receipt:
                raise RagHttpClientError("forbidden")
            live, current_revision, current_receipt = control.authorized(caller, purpose)
            if current_revision != revision or current_receipt != receipt:
                raise RagHttpClientError("stale")
            self._check_fence(cancel_event)
            return live.observations

    authority = AdmittedSearch(
        profile=part.review["profile"], catalog_id=part.policy.catalogId, workload_id=part.policy.workloadId,
        policy_file=directory / "projection.json", publication=receipt.wire(), config_getter=config,
        token_getter=lambda: _token(directory), http_client=AdmittedHTTP(),
    )
    if authority.check_enrollment(identity):
        raise IndicatorUnavailable("unavailable")
    return authority
