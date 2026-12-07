"""Transport documentation from the same models used to validate the two HTTP operations."""

from typing import Annotated, Literal

from pydantic import Field, model_validator

from .open_catalog import Matches, MetricDefinition, Schema, Success, Wire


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


def describe_query(model):
    return {
        "parameters": [
            {"in": "query", "name": name, "required": False, "schema": field}
            for name, field in model.model_json_schema()["properties"].items()
        ]
    }
