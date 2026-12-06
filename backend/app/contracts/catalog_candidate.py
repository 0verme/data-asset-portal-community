"""Identity shared by DAP's projected candidates, independent of transport."""
from dataclasses import dataclass
from typing import Literal, Protocol

CatalogAssetType = Literal["table", "field", "indicator", "report", "api"]
RetrievalSource = Literal["local", "external"]
CandidateIdentity = tuple[CatalogAssetType, int | str, int | None]


class CatalogCandidate(Protocol):
    @property
    def asset_type(self) -> CatalogAssetType: ...
    @property
    def asset_id(self) -> int | str: ...
    @property
    def field_id(self) -> int | None: ...


def candidate_identity(candidate: CatalogCandidate) -> CandidateIdentity:
    # For fields asset_id is the parent, not a second independently inferred ID.
    return candidate.asset_type, candidate.asset_id, candidate.field_id


@dataclass(frozen=True)
class IndicatorRegistration:
    """Current projected facts. Bindings still require authoritative target reads."""

    definition: str = ""
    formula: str = ""
    caliber: str = ""
    source_table: int | None = None
    result_field: int | None = None


@dataclass(frozen=True)
class ExactIndicatorMatches:
    """One bounded, exact catalog lookup in the caller's projection."""

    codes: tuple[str, ...] = ()
    unavailable: bool = False
    subject: str = ""
    names: tuple[str, ...] = ()
    conflicting_subject: bool = False
