"""Pydantic models describing the current public API shapes.

These models intentionally accept extra fields. Existing clients rely on
legacy aliases and additive fields, so P2 documents the wire contract without
silently narrowing or redesigning it.
"""

# pyright: reportMissingImports=false
from __future__ import annotations

from typing import Annotated, Any, Generic, TypeVar

# pi-lens-ignore: reportMissingImports
from pydantic import (  # pyright: ignore[reportMissingImports]
    AliasChoices,
    BaseModel,
    ConfigDict,
    Field,
    ValidationInfo,
    WithJsonSchema,
    field_validator,
)

from ..utils.catalog_id import positive_catalog_id
from .recommendation_groups import RecommendationGroup


class ContractModel(BaseModel):
    model_config = ConfigDict(extra="allow", populate_by_name=True)


class ErrorModel(ContractModel):
    code: str
    message: str
    details: Any = None


class ErrorEnvelope(ContractModel):
    error: ErrorModel


T = TypeVar("T")


class ItemsResponse(ContractModel, Generic[T]):
    items: list[T]
    page: int | None = None
    pageSize: int | None = None
    total: int | None = None


class SearchHotKeyword(ContractModel):
    model_config = ConfigDict(extra="ignore", populate_by_name=True)

    id: int
    keyword: str
    category: str
    sortOrder: int


class SearchHotKeywordsResponse(ContractModel):
    model_config = ConfigDict(extra="ignore", populate_by_name=True)

    items: list[SearchHotKeyword]
    groups: list[RecommendationGroup] | None = None


class DataEnvelope(ContractModel, Generic[T]):
    data: T


class MessageDataResponse(ContractModel, Generic[T]):
    message: str
    data: T


class ReportRelatedTable(ContractModel):
    assetId: int | None = None
    tableName: str
    tableCn: str | None = None
    schemaName: str | None = None
    qualifiedName: str | None = None
    layer: str | None = None
    domain: str | None = None
    availability: str | None = None


class ReportRelatedIndicator(ContractModel):
    indicatorId: str
    indicatorName: str | None = None
    dimension: str | None = None
    path: str | None = None
    availability: str | None = None
    sources: list[dict[str, Any]] = Field(default_factory=list)
    sourceRelationsStatus: str = "unconfigured"
    sourceCount: int = 0
    sourceUnknownCount: int = 0


class ReportItem(ContractModel):
    code: str
    name: str
    alias: str = ""
    type: str = ""
    domain: str = ""
    freq: str = ""
    statPeriod: str = ""
    statCaliber: str = ""
    dataDelay: str = ""
    legacyFreq: str = ""
    legacyTimeCaliber: str = ""
    status: str = ""
    effectiveDate: str = ""
    expireDate: str = ""
    purpose: str = ""
    statObject: str = ""
    businessScopeTags: str = ""
    filterCondition: str = ""
    specialRule: str = ""
    ownerDept: str = ""
    ownerName: str = ""
    maintainerName: str = ""
    relatedTables: list[ReportRelatedTable] = Field(default_factory=list)
    relatedIndicators: list[ReportRelatedIndicator] = Field(default_factory=list)
    relatedTableCount: int = 0
    relatedIndicatorCount: int = 0
    relatedTablesStatus: str = "unconfigured"
    relatedIndicatorsStatus: str = "unconfigured"
    relatedTableUnknownCount: int = 0
    relatedIndicatorUnknownCount: int = 0
    remark: str | None = ""
    updatedBy: str = ""
    updatedAt: str = ""
    dateCaliber: str = ""
    dateCaliberOther: str = ""
    dataTimeliness: str = ""
    dataTimelinessCustom: str = ""
    statScope: str = ""
    timeCaliber: str = ""


class ReportRequest(ContractModel):
    code: str | None = None
    name: str | None = None
    alias: str | None = None
    type: str | None = None
    domain: str | None = None
    statPeriod: str | None = None
    statCaliber: str | None = None
    dataDelay: str | None = None
    status: str | None = None
    effectiveDate: str | None = None
    expireDate: str | None = None
    purpose: str | None = None
    statObject: str | None = None
    businessScopeTags: str | None = None
    filterCondition: str | None = None
    specialRule: str | None = None
    ownerDept: str | None = None
    ownerName: str | None = None
    maintainerName: str | None = None
    relatedTables: list[dict[str, Any]] | None = None
    relatedIndicators: list[dict[str, Any]] | None = None
    remark: str | None = None
    dateCaliber: str | None = None
    dateCaliberOther: str | None = None
    dataTimeliness: str | None = None
    dataTimelinessCustom: str | None = None
    statScope: str | None = None
    timeCaliber: str | None = None


class ReportListResponse(ItemsResponse[ReportItem]):
    pass


class IndicatorItem(ContractModel):
    id: str
    name: str
    meaning: str = ""
    resultTableName: str = ""
    resultFieldName: str = ""
    sourceAssetId: int | None = None
    sourceAssetName: str | None = None
    sourceAssetQualifiedName: str | None = None
    resultFieldId: int | None = None
    sources: list[dict[str, Any]] = Field(default_factory=list)
    sourceRelationsStatus: str = "unconfigured"
    sourceCount: int = 0
    sourceUnknownCount: int = 0
    aggregation: str | None = None
    semanticState: str = "candidate"
    dimension: str = ""
    caliber: str = ""
    caliberFormula: str = ""
    caliberSql: str = ""
    path: str = ""
    status: str = ""
    registrar: str = ""
    registeredAt: str = ""


class IndicatorPathTreeNode(ContractModel):
    label: str
    value: str
    pathLabel: str
    pathCode: str
    pathName: str
    dimensionCode: str
    pathLevel: int
    fullPath: str
    remark: str | None = None
    children: list["IndicatorPathTreeNode"] | None = None


class IndicatorRequest(ContractModel):
    id: str | None = None
    name: str | None = None
    meaning: str | None = None
    sourceAssetId: int | None = Field(
        default=None,
        validation_alias=AliasChoices("sourceAssetId", "source_asset_id"),
    )
    resultFieldId: int | None = Field(
        default=None,
        validation_alias=AliasChoices("resultFieldId", "result_field_id"),
    )
    aggregation: str | None = Field(
        default=None,
        validation_alias=AliasChoices(
            "aggregation", "aggregationCode", "aggregation_code"
        ),
    )
    sources: list[dict[str, Any]] | None = None
    caliberFormula: str | None = None
    caliberSql: str | None = None
    semanticState: str | None = Field(
        default=None,
        validation_alias=AliasChoices(
            "semanticState", "semantic_state", "certificationStatus"
        ),
    )
    resultTableName: str | None = Field(
        default=None,
        validation_alias=AliasChoices("resultTableName", "result_table_name"),
    )
    resultFieldName: str | None = Field(
        default=None,
        validation_alias=AliasChoices("resultFieldName", "result_field_name"),
    )
    dimension: str | None = None
    caliber: str | None = None
    path: str | None = None
    status: str | None = None
    registrar: str | None = None
    registeredAt: str | None = None

    @field_validator(
        "sourceAssetId", "resultFieldId", mode="before", json_schema_input_type=int | str | None,
    )
    @classmethod
    def validate_reference_id(cls, value):
        return None if value is None else positive_catalog_id(value)


class IndicatorListResponse(ItemsResponse[IndicatorItem]):
    pass


class IndicatorDimensionItem(ContractModel):
    """One row of the configured indicator dimension directory."""

    code: str
    label: str = ""
    count: int = 0


class IndicatorDimensionListResponse(ItemsResponse[IndicatorDimensionItem]):
    pass


class AssetField(ContractModel):
    fieldId: int | None = None
    assetId: int | None = None
    name: str
    cn: str
    description: str | None = None
    type: str
    nullable: bool
    pk: bool
    part: bool
    enum: str | None = None


class AssetItem(ContractModel):
    assetId: int | None = None
    name: str
    cn: str | None = None
    domain: str = ""
    layer: str = ""
    owner: str = ""
    grain: str = ""
    cycle: str = ""
    desc: str = ""
    schema_name: str = Field(default="", alias="schema")
    fieldCount: int | None = None
    fields: list[AssetField] = Field(default_factory=list)
    assetRisks: list[Any] = Field(default_factory=list)


class AssetTableRequest(ContractModel):
    name: str | None = None
    cn: str | None = None
    domain: str | None = None
    layer: str | None = None
    schema_name: str | None = Field(default=None, alias="schema")
    owner: str | None = None
    grain: str | None = None
    cycle: str | None = None
    desc: str | None = None
    fields: list[dict[str, Any]] | None = None


class AssetPageResponse(ItemsResponse[AssetItem]):
    pass


class MappingSourceOption(ContractModel):
    id: int
    sourceSystemId: int
    name: str
    systemCode: str | None


class SourceSystem(ContractModel):
    # ``id``/``sourceSystemId`` are programmatic identities only. The
    # frontend combines name and systemCode for the visible label.
    id: int | str | None = None
    sourceSystemId: int | str | None = None
    name: str
    systemName: str | None = None
    count: int = 0
    dataSourceId: int | str | None = None
    upstreamSystemId: int | str | None = None
    systemCode: str | None = None
    systemAbbr: str | None = None


class FieldMappingItem(ContractModel):
    fieldPk: int | None = None
    tablePk: int | str | None = None
    dataSourceId: int | str | None = None
    sourceSystemId: int | str | None = None
    upstreamSystemId: int | str | None = None
    systemName: str | None = None
    systemCode: str | None = None
    srcSystem: str | None = None
    systemAbbr: str | None = None
    srcTable: str
    srcTableCn: str | None = None
    srcField: str
    srcType: str | None = None
    srcComment: str | None = None
    targetLayer: str | None = None
    targetTable: str | None = None
    loadMode: str | None = None
    targetField: str | None = None
    mappingRule: str | None = None
    updatedAt: str | None = None


class FieldMappingTableItem(ContractModel):
    tablePk: int | str | None = None
    dataSourceId: int | str | None = None
    sourceSystemId: int | str | None = None
    upstreamSystemId: int | str | None = None
    systemName: str | None = None
    systemCode: str | None = None
    srcSystem: str | None = None
    systemAbbr: str | None = None
    srcTable: str
    srcTableCn: str | None = None
    targetLayer: str | None = None
    targetTable: str | None = None
    loadMode: str | None = None
    fieldCount: int = 0
    mappedCount: int = 0
    emptyCommentCount: int = 0
    emptyCommentRate: int = 0
    updatedAt: str | None = None


class MappingStats(ContractModel):
    sourceSystemCount: int = Field(ge=0)
    sourceTableCount: int = Field(ge=0)
    fieldCount: int = Field(ge=0)
    mappedFieldCount: int = Field(ge=0)
    unmappedFieldCount: int = Field(ge=0)
    configuredTableCount: int = Field(ge=0)
    incompleteTableCount: int = Field(ge=0)
    emptyCommentCount: int = Field(ge=0)
    emptyCommentRate: int = Field(ge=0, le=100)
    coverage: int | None = Field(ge=0, le=100)
    tableConfigCoverage: int | None = Field(ge=0, le=100)


class FieldMappingListResponse(ItemsResponse[FieldMappingItem]):
    pass


class FieldMappingTableListResponse(ItemsResponse[FieldMappingTableItem]):
    pass


class SourceSystemListResponse(ItemsResponse[SourceSystem]):
    pass


class RootItem(ContractModel):
    abbr: str
    en: str = ""
    cn: str
    cat: str
    desc: str = ""
    example: str = ""


class RootRequest(ContractModel):
    abbr: str | None = None
    en: str | None = None
    cn: str | None = None
    cat: str | None = None
    desc: str | None = None
    example: str | None = None
    items: list[dict[str, Any]] | None = None


class RootListResponse(ItemsResponse[RootItem]):
    pass


class RootCategory(ContractModel):
    name: str
    count: int = 0


class RootCategoryListResponse(ItemsResponse[RootCategory]):
    pass


class ManualCodeTableItem(ContractModel):
    id: str
    tableCode: str
    tableName: str
    style: str
    owner: str = ""
    status: str
    remark: str = ""
    createdBy: str = ""
    createdAt: str = ""
    updatedBy: str = ""
    updatedAt: str = ""


class ManualCodeTableRequest(ContractModel):
    tableCode: str | None = None
    tableName: str | None = None
    style: str | None = None
    owner: str | None = None
    status: str | None = None
    remark: str | None = None


class ManualCodeValueItem(ContractModel):
    id: str
    code: str
    label: str
    description: str = ""
    status: str
    updatedAt: str = ""


class ManualCodeValueStats(ContractModel):
    total: int = 0


class ManualCodeValuePageResponse(ContractModel):
    items: list[ManualCodeValueItem]
    total: int
    page: int
    pageSize: int
    stats: ManualCodeValueStats


class ManualCodeValueRequest(ContractModel):
    code: str | None = None
    label: str | None = None
    description: str | None = None
    status: str | None = None


class ManualCodeTableListResponse(ItemsResponse[ManualCodeTableItem]):
    pass


class ApiAssetItem(ContractModel):
    code: str
    name: str
    method: str = ""
    path: str = ""
    status: str = ""
    params: list[Any] = Field(default_factory=list)
    responseFields: list[Any] = Field(default_factory=list)
    relations: list[Any] = Field(default_factory=list)


class ApiAssetRequest(ContractModel):
    type: str | None = None
    code: str | None = None
    name: str | None = None
    method: str | None = None
    path: str | None = None
    version: str | None = None
    systemId: int | str | None = None
    status: str | None = None
    ownerDept: str | None = None
    ownerName: str | None = None
    maintainerName: str | None = None
    description: str | None = None
    remark: str | None = None
    items: list[dict[str, Any]] | None = None
    params: list[dict[str, Any]] | None = None
    responseFields: list[dict[str, Any]] | None = None
    relations: list[dict[str, Any]] | None = None


class ApiAssetListResponse(ItemsResponse[ApiAssetItem]):
    pass


class LineageResponse(ContractModel):
    """Envelope for the existing lineage bootstrap, search, and graph payloads."""

    data: Any


class SystemResponse(ContractModel):
    """Additive envelope for system-management and operation-log responses."""

    message: str | None = None
    data: Any = None
    items: list[Any] | None = None
    total: int | None = None
    page: int | None = None
    pageSize: int | None = None


UNLOAD_TIME_PATTERN = r"^(?:[01][0-9]|2[0-3]):[0-5][0-9]$"
UnloadTime = Annotated[str, Field(pattern=UNLOAD_TIME_PATTERN)]


class UnloadInterval(BaseModel):
    """One daily, half-open wall-clock interval. Null end means next midnight."""

    model_config = ConfigDict(extra="forbid", strict=True)

    minutes: int = Field(ge=1, le=9_007_199_254_740_991)
    startTime: UnloadTime
    endTime: UnloadTime | None = None

    def daily_count(self) -> int:
        def minute_of_day(value: str) -> int:
            return int(value[:2]) * 60 + int(value[3:])

        end = minute_of_day(self.endTime) if self.endTime else 24 * 60
        return 1 + (end - 1 - minute_of_day(self.startTime)) // self.minutes

    @field_validator("endTime")
    @classmethod
    def later_than_start(cls, end: str | None, info: ValidationInfo) -> str | None:
        start = info.data.get("startTime")
        if start is not None and end is not None and end <= start:
            raise ValueError("endTime must be later than startTime")
        return end


class UpstreamSystemItem(ContractModel):
    """Shared public/admin representation for an upstream system."""

    upstreamSystemId: int | str | None = None
    id: str | None = None
    abbr: str | None = None
    name: str | None = None
    dbType: str | None = None
    host: str | None = None
    db: str | None = None
    schema_name: str | None = Field(default=None, alias="schema")
    unloadTimes: list[str] = Field(default_factory=list)
    unloadInterval: UnloadInterval | None = None
    status: str | None = None
    owner: str | None = None
    dept: str | None = None
    desc: str | None = None


class UpstreamSystemRequest(ContractModel):
    """Create/update payload; service validation remains the business boundary."""

    id: str | None = None
    abbr: str | None = None
    name: str | None = None
    dbType: str | None = None
    host: str | None = None
    db: str | None = None
    schema_name: str | None = Field(default=None, alias="schema")
    unloadTimes: list[Any] | None = None
    # Publish the exact OpenAPI schema but defer validation to the service,
    # which returns field-specific errors and distinguishes omission from null.
    unloadInterval: Annotated[Any, WithJsonSchema(UnloadInterval.model_json_schema())] | None = None
    status: str | None = None
    owner: str | None = None
    dept: str | None = None
    desc: str | None = None


class UpstreamListResponse(ItemsResponse[UpstreamSystemItem]):
    pass


class UpstreamDataResponse(DataEnvelope[UpstreamSystemItem]):
    pass


class UpstreamMessageResponse(MessageDataResponse[UpstreamSystemItem]):
    pass


class UpstreamDeleteResponse(ContractModel):
    message: str
