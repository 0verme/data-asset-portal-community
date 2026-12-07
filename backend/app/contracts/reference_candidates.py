"""Pilot configuration and review input on the DAP governance boundary."""

from typing import Annotated, Literal

from pydantic import Field, StringConstraints, model_validator

from .reconciliation import Contract, Digest, Token

SchemaName = Annotated[str, StringConstraints(pattern=r"^[A-Z0-9_$#]{1,128}$")]
PhysicalPart = Annotated[str, StringConstraints(min_length=1, max_length=128)]
Classification = Literal["MANUAL_TABLE", "STATIC_REFERENCE", "EXTERNAL_INPUT", "OTHER"]


class PilotScope(Contract):
    environment: Token
    sqlProfile: Token
    scheduleProfile: Token
    sourceKey: Digest
    catalog: PhysicalPart | None
    database: PhysicalPart | None
    schemas: list[SchemaName] = Field(min_length=1, max_length=32)
    maxAgeHours: int = Field(ge=1, le=24 * 31)

    @model_validator(mode="after")
    def validate_scope(self):
        if self.sqlProfile == self.scheduleProfile or len(self.schemas) != len(set(self.schemas)):
            raise ValueError("需要两个独立的来源 profile 和互不重复的 schema")
        return self

    def matches(self, package):
        return (
            package.collector == "lakehouse-toolkit"
            and package.environment == self.environment
            and package.sql_source_profile == self.sqlProfile
            and package.schedule_source_profile == self.scheduleProfile
        )


class CandidateAction(Contract):
    action: Literal["confirm", "revoke"]
    expectedVersion: int = Field(ge=0, le=2147483647)
    reason: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=512)]
    classification: Classification | None = None
    evidenceRevision: Digest | None = None

    @model_validator(mode="after")
    def validate_action(self):
        if self.action == "confirm" and self.classification and self.evidenceRevision:
            return self
        if self.action == "revoke" and not (self.classification or self.evidenceRevision):
            return self
        raise ValueError("确认需要分类和证据版本，撤销需要当前决策版本")
