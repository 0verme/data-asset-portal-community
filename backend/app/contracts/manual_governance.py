"""Inputs for versioned, explicit asset registrations."""

import re
from datetime import date
from typing import Annotated, Literal

from pydantic import BaseModel, BeforeValidator, ConfigDict, Field, StringConstraints

Note = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=1000)]
Label = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=160)]


_WIDE_KEY_PATTERN = r"^[1-9][0-9]{15,18}$"


def _browser_key(value: object) -> object:
    # Devices without lossless JSON numbers send a canonical decimal string
    # only outside Number.isSafeInteger. Keep strict integers for ordinary IDs.
    if isinstance(value, str) and re.fullmatch(_WIDE_KEY_PATTERN, value):
        key = int(value)
        if key >= 2**53:
            return key
    return value


# Existing URL parameters may address historical signed keys, including zero.
RegistrationId = Annotated[
    int, Field(ge=-(2**63), le=2**63 - 1, description="Signed integer from -9223372036854775808 to 9223372036854775807")
]
_PositiveKey = Annotated[
    int, Field(gt=0, le=2**63 - 1, strict=True, description="Positive integer up to 9223372036854775807")
]
_WideKey = Annotated[
    str, Field(pattern=_WIDE_KEY_PATTERN, description="Canonical decimal from 9007199254740992 to 9223372036854775807")
]
RegistrationKey = Annotated[
    _PositiveKey, BeforeValidator(_browser_key, json_schema_input_type=_PositiveKey | _WideKey)
]


class Input(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


GovernanceKind = Literal["STANDARD_REFERENCE", "BUSINESS_CODE", "HIERARCHY", "MAPPING", "OTHER_REFERENCE"]


class Governance(Input):
    governanceKind: GovernanceKind
    purpose: Note
    maintenanceSourceKind: Literal["WAREHOUSE_MANAGED", "EXTERNAL", "UPSTREAM", "UNKNOWN"]
    maintenanceRef: str = Field(default="", max_length=1000)
    maintainer: str = Field(min_length=1, max_length=128)
    status: Literal["enabled", "disabled"] = "enabled"
    reason: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=512)]


class Binding(Governance):
    assetId: RegistrationKey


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
