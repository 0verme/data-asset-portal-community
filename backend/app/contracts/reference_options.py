"""Wire projections for the editor pickers, deliberately separate from full assets."""
from typing import Generic, TypeVar

from pydantic import BaseModel, ConfigDict, Field

T = TypeVar("T")


class TableChoice(BaseModel):
    model_config = ConfigDict(extra="forbid")
    assetId: int
    tableName: str
    tableCn: str
    schemaName: str | None = None
    qualifiedName: str | None = None
    domain: str
    layer: str


class FieldChoice(BaseModel):
    model_config = ConfigDict(extra="forbid")
    assetId: int
    fieldId: int
    name: str
    cn: str


class IndicatorChoice(BaseModel):
    model_config = ConfigDict(extra="forbid")
    indicatorId: str
    indicatorName: str
    dimension: str
    path: str


class ReferencePage(BaseModel, Generic[T]):
    model_config = ConfigDict(extra="forbid")
    items: list[T]
    page: int = Field(ge=1)
    pageSize: int = Field(ge=1)
    total: int = Field(ge=0)
