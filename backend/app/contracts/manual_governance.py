"""Inputs for versioned, explicit asset registrations."""

from datetime import date
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, StringConstraints

Note = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=1000)]
Label = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=160)]


class Input(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class Governance(Input):
    governanceKind: Literal["STANDARD_REFERENCE", "BUSINESS_CODE", "HIERARCHY", "MAPPING", "OTHER_REFERENCE"]
    purpose: Note
    maintenanceSourceKind: Literal["WAREHOUSE_MANAGED", "EXTERNAL", "UPSTREAM", "UNKNOWN"]
    maintenanceRef: str = Field(default="", max_length=1000)
    maintainer: str = Field(min_length=1, max_length=128)
    status: Literal["enabled", "disabled"] = "enabled"
    reason: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=512)]


class Binding(Governance):
    assetId: int = Field(gt=0, strict=True)


class Unbind(Input):
    reason: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=512)]


class StandardEdition(Input):
    authority: Label
    standardCode: Label
    scheme: str = Field(min_length=1, max_length=48)
    edition: str = Field(min_length=1, max_length=96)
    evidenceRef: Note
    effectiveFrom: date | None = None
    reason: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=512)]
