"""Private self-service endpoints. No request accepts a target account."""

from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Query, Request, Response
from pydantic import BaseModel, ConfigDict, Field, StrictBool, field_validator

from ...services.account_activity import AccountActivity
from ..dependencies import (
    _authentication_decision, get_authorization_service, require_authenticated, verify_account_header,
)


class Asset(BaseModel):
    model_config = ConfigDict(extra="forbid")
    kind: Literal["dwm", "report", "indicator", "apiAsset"]
    key: str = Field(min_length=1, max_length=256, pattern=r"^[^\x00]+$")


class Favorite(Asset):
    saved: StrictBool


class Receipt(BaseModel):
    model_config = ConfigDict(extra="forbid")
    id: str = Field(min_length=1, max_length=64, pattern=r"^[a-zA-Z0-9_-]+$")
    version: int = Field(strict=True, ge=1, le=2147483647)


class AllRead(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    all: Literal[True]

    @field_validator("all", mode="before")
    @classmethod
    def explicit_confirmation(cls, value):
        if value is not True:
            raise ValueError("Expected true")
        return value


def account(
    request: Request,
    response: Response,
    context=Depends(require_authenticated),
    auth=Depends(get_authorization_service),
):
    response.headers["Cache-Control"] = "no-store"
    decision = _authentication_decision(request, context, auth)
    username = decision.subject.username
    verify_account_header(request, username)
    return AccountActivity(username, context.identity.session_version,
                           auth.get_permissions(context.identity, authentication=decision))


Current = Annotated[AccountActivity, Depends(account)]
router = APIRouter(prefix="/api/account", tags=["account"])


@router.get("/library")
def read_library(service: Current):
    return service.library()


@router.post("/library/visit")
def record_visit(service: Current, body: Asset):
    return service.change("recent", body.kind, body.key)


@router.post("/library/favorite")
def set_favorite(service: Current, body: Favorite):
    return service.change("saved", body.kind, body.key, body.saved)


@router.delete("/library/recent")
def clear_recent(service: Current):
    return service.clear_recent()


@router.get("/notifications")
def notifications(service: Current, page: int = Query(1, ge=1, le=1_000_000),
                  pageSize: int = Query(20, ge=1, le=100), unreadOnly: bool = False):
    return service.notifications(page, pageSize, unreadOnly)


@router.post("/notifications/read")
def read_notifications(service: Current, body: Receipt | AllRead):
    if isinstance(body, Receipt):
        return service.mark_read(body.id, body.version)
    return service.mark_read(None, None)
