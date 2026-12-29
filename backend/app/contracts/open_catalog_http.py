"""Transport documentation from the same models used to validate the two HTTP operations."""

from typing import Annotated, Literal

from pydantic import ConfigDict, Field, model_validator

from .open_catalog import Lineage, Matches, MetricDefinition, Schema, Success, Wire
from .open_health import HealthSummary, HealthIssues, HealthEvidence
from .open_lineage import Alias, Direction, Timestamp


class HealthSummaryResponse(Success):
    data: HealthSummary


class HealthIssuesResponse(Success):
    data: HealthIssues


class HealthEvidenceResponse(Success):
    data: HealthEvidence


class SearchQuery(Wire):
    q: Annotated[str, Field(min_length=1, max_length=80)] | None = None
    domain: Annotated[str, Field(min_length=1, max_length=80)] | None = None
    assetType: Literal["table"] = "table"
    limit: Annotated[int, Field(ge=1, le=20)] = 10

    @model_validator(mode="after")
    def has_filter(self):
        if not self.q and not self.domain:
            raise ValueError("one filter is required")
        return self


class FieldsQuery(Wire):
    cursor: Annotated[str, Field(min_length=1, max_length=512)] | None = None
    limit: Annotated[int, Field(ge=1, le=50)] = 25


class MetricQuery(Wire):
    cursor: Annotated[str, Field(min_length=1, max_length=512)] | None = None
    limit: Annotated[int, Field(ge=1, le=20)] = 10


class MetricResponse(Success):
    data: MetricDefinition


class LineageQuery(Wire):
    direction: Direction = "upstream"
    depth: Annotated[int, Field(ge=0, le=2)] = 1
    maxNodes: Annotated[int, Field(ge=1, le=25)] = 15
    snapshotId: Alias | None = None
    level: Literal["table", "field"] = "table"


class LineageResponse(Success):
    model_config = ConfigDict(json_schema_serialization_defaults_required=True)
    observedAt: Timestamp
    data: Lineage


class SearchResponse(Success):
    data: Matches


class SchemaResponse(Success):
    data: Schema


class ErrorDetail(Wire):
    code: Literal[
        "UNAUTHENTICATED",
        "SCOPE_DENIED",
        "NOT_FOUND",
        "CURSOR_STALE",
        "INVALID_ARGUMENT",
        "UNSUPPORTED_FILTER",
        "RATE_LIMITED",
        "BUDGET_EXCEEDED",
        "SOURCE_UNAVAILABLE",
    ]
    retryable: bool


class ErrorResponse(Wire):
    ok: Literal[False] = False
    requestId: str
    error: ErrorDetail


class LineageErrorDetail(Wire):
    code: Literal[
        "UNAUTHENTICATED", "SCOPE_DENIED", "NOT_FOUND", "SNAPSHOT_CHANGED",
        "AMBIGUOUS_BINDING", "INVALID_ARGUMENT", "UNSUPPORTED_LEVEL", "RATE_LIMITED",
        "BUDGET_EXCEEDED", "SOURCE_UNAVAILABLE",
    ]
    retryable: bool


class LineageErrorResponse(Wire):
    ok: Literal[False] = False
    requestId: Annotated[str, Field(min_length=1, max_length=64)]
    error: LineageErrorDetail


def describe_query(model):
    return {
        "parameters": [
            {"in": "query", "name": name, "required": False, "schema": field}
            for name, field in model.model_json_schema()["properties"].items()
        ]
    }


def describe_lineage():
    query = describe_query(LineageQuery)["parameters"]
    # Optional query parameters are omitted on the wire, not JSON null.
    for parameter in query:
        if parameter["name"] == "snapshotId":
            parameter["schema"] = parameter["schema"]["anyOf"][0]
    params = [{
        "in": "path", "name": "assetId", "required": True,
        "schema": {"type": "integer", "minimum": 1, "maximum": 9007199254740991},
    }, *query]
    return {"parameters": params, "x-required-scope": "catalog.lineage"}


def lineage_responses():
    headers = {"Cache-Control": {"required": True, "schema": {"const": "no-store"}}}
    statuses = {
        401: ("UNAUTHENTICATED",), 403: ("SCOPE_DENIED",), 404: ("NOT_FOUND",),
        409: ("SNAPSHOT_CHANGED", "AMBIGUOUS_BINDING"),
        422: ("INVALID_ARGUMENT", "UNSUPPORTED_LEVEL"), 429: ("RATE_LIMITED",),
        503: ("BUDGET_EXCEEDED", "SOURCE_UNAVAILABLE"),
    }
    responses = {200: {"headers": headers}}
    for status, codes in statuses.items():
        schema = LineageErrorResponse.model_json_schema()
        detail = schema.pop("$defs")["LineageErrorDetail"]
        detail["properties"]["code"]["enum"] = list(codes)
        detail["properties"]["retryable"] = {"const": status in (429, 503)}
        schema["properties"]["error"] = detail
        schema["required"] = ["ok", "requestId", "error"]
        extra_headers = {}
        if status == 401:
            extra_headers["WWW-Authenticate"] = {"required": True, "schema": {"const": "Bearer"}}
        if status == 429:
            extra_headers["Retry-After"] = {"required": True, "schema": {"const": "2"}}
        responses[status] = {
            "description": " / ".join(codes),
            "headers": {**headers, **extra_headers},
            "content": {"application/json": {"schema": schema}},
        }
    return responses
