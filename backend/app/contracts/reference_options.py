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


class CatalogIdentity(BaseModel):
    model_config = ConfigDict(extra="forbid")
    assetId: int
    name: str
    schema_name: str | None = Field(default=None, alias="schema")


class CatalogSummary(CatalogIdentity):
    fieldCount: int = Field(ge=0)


class LineageColumn(FieldChoice):
    type: str
    description: str | None


class RegisteredColumn(FieldChoice):
    type: str
    nullable: bool
    pk: bool
    part: bool


class CatalogColumns(CatalogIdentity, ReferencePage[T], Generic[T]):
    pass
