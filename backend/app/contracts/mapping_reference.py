from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator


class MappingReferenceInput(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    tableId: int = Field(gt=0, strict=True)
    registrationVersion: int = Field(gt=0, strict=True)
    assetId: int = Field(gt=0, strict=True)
    fieldId: int | None = Field(default=None, gt=0, strict=True)
    standardVersionId: int | None = Field(default=None, gt=0, strict=True)
    sourceRole: Literal["AUX_LOOKUP", "PRIMARY_INPUT", "ADDITIONAL_INPUT"]
    joinCondition: str = Field(default="", max_length=8192)
    processingNote: str = Field(min_length=1, max_length=16384)
    mappingRevision: str = Field(pattern=r"^[a-f0-9]{64}$")

    @field_validator("joinCondition", "processingNote")
    @classmethod
    def bound_utf8(cls, value, info):
        limit = 8192 if info.field_name == "joinCondition" else 16384
        if len(value.encode("utf-8")) > limit:
            raise ValueError(f"UTF-8 text exceeds {limit} bytes")
        return value
