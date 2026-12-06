"""P1a wire contracts and reviewed grants. IDs are scoped to one catalog."""

from __future__ import annotations

from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

Id = Annotated[int, Field(gt=0, le=9007199254740991)]
Name = Annotated[str, Field(min_length=1, max_length=256)]
Label = Annotated[str, Field(min_length=1, max_length=64, pattern=r"^[a-zA-Z0-9_-]+$")]
Scope = Literal["catalog.search", "catalog.table.schema"]
Digest = Annotated[str, Field(pattern=r"^[0-9a-f]{64}$")]


class Wire(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)


class FieldGrant(Wire):
    fieldId: Id
    name: Name
    searchable: bool = False
    dataType: Annotated[str, Field(min_length=1, max_length=128)] | None = None


class TableGrant(Wire):
    assetId: Id
    name: Name
    searchable: bool = False
    domain: Annotated[str, Field(min_length=1, max_length=80)] | None = None
    qualifiedName: Annotated[str, Field(min_length=1, max_length=512)] | None = None
    fields: list[FieldGrant] = Field(max_length=512)


class Credential(Wire):
    keyId: Label
    digest: Digest
    issuedAt: int
    expiresAt: int
    scopes: list[Scope] = Field(min_length=1, max_length=2)

    @model_validator(mode="after")
    def bounded_lifetime(self):
        if not 0 < self.expiresAt - self.issuedAt <= 30 * 86400:
            raise ValueError("invalid credential lifetime")
        return self


class Account(Wire):
    subject: Label
    role: Label
    tables: list[TableGrant] = Field(max_length=128)
    tokens: list[Credential] = Field(max_length=8)

    @model_validator(mode="after")
    def distinct_grants(self):
        tables = {t.assetId for t in self.tables}
        fields = [f.fieldId for t in self.tables for f in t.fields]
        if len(tables) != len(self.tables) or len(set(fields)) != len(fields) or len(fields) > 512:
            raise ValueError("invalid grant set")
        return self


class Policy(Wire):
    epoch: Digest
    catalogId: Label
    revision: Id
    accounts: list[Account] = Field(max_length=32)

    @model_validator(mode="after")
    def distinct_accounts(self):
        subjects = {a.subject for a in self.accounts}
        tokens = [t for a in self.accounts for t in a.tokens]
        if (
            len(subjects) != len(self.accounts)
            or len({t.digest for t in tokens}) != len(tokens)
            or len({t.keyId for t in tokens}) != len(tokens)
        ):
            raise ValueError("duplicate machine identity")
        return self


class TableRef(Wire):
    catalogId: Label
    kind: Literal["table"] = "table"
    assetId: Id


class FieldRef(Wire):
    catalogId: Label
    kind: Literal["field"] = "field"
    assetId: Id
    fieldId: Id


class Hit(Wire):
    ref: TableRef
    label: Name
    matchKind: Literal["domain", "keyword", "keyword_and_domain"]
    evidenceKind: Literal["retrieval_match"] = "retrieval_match"


class Matches(Wire):
    items: list[Hit] = Field(max_length=20)
    truncated: bool
    coverage: Literal["complete_for_query", "top_k"]
    evidenceKind: Literal["retrieval_match"] = "retrieval_match"


class Column(Wire):
    ref: FieldRef
    name: Name
    dataType: str | None
    description: None = None


class Page(Wire):
    mode: Literal["live_keyset"] = "live_keyset"
    truncated: bool
    nextCursor: str | None


class Schema(Wire):
    ref: TableRef
    name: Name
    qualifiedName: str | None
    fields: list[Column] = Field(max_length=50)
    page: Page
    evidenceKind: Literal["catalog_record"] = "catalog_record"


class Success(Wire):
    ok: Literal[True] = True
    schemaVersion: Literal["1.0"] = "1.0"
    observedAt: str
    data: Matches | Schema
