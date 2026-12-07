"""Transport documentation from the same models used to validate the two HTTP operations."""

from typing import Annotated, Literal

from pydantic import Field, model_validator

from .open_catalog import Lineage, Matches, MetricDefinition, Schema, Success, Wire
from .open_lineage import Alias, Direction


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
    requestId: str
    error: LineageErrorDetail


def describe_query(model):
    return {
        "parameters": [
            {"in": "query", "name": name, "required": False, "schema": field}
            for name, field in model.model_json_schema()["properties"].items()
        ]
    }
