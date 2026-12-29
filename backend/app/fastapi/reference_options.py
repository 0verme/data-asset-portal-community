"""Shared query validation for paged candidates and explicit selection lookups."""
from typing import Annotated

from fastapi import Depends, HTTPException, Query
from pydantic import Field

from ..services.reference_options import MAX_REFERENCE_IDS


ReferenceId = Annotated[int, Field(gt=0, le=2**63 - 1)]
IndicatorId = Annotated[str, Field(min_length=1, max_length=64)]


def page_parameters(
    keyword: str = Query("", max_length=1000),
    page: int | None = Query(None, ge=1, le=2**31 - 1),
    page_size: int | None = Query(None, alias="pageSize", ge=1),
):
    return {"keyword": keyword, "page": page, "page_size": page_size}


def reference_page(params: dict = Depends(page_parameters)):
    return {**params, "keyword": params["keyword"].strip()}


def _selection(query, ids):
    if ids is not None and (not ids or any(query.values())):
        raise HTTPException(422, "Use either a page query or selected IDs.")
    return {**query, "ids": ids}


def asset_query(
    ids: list[ReferenceId] | None = Query(None, max_length=MAX_REFERENCE_IDS),
    query: dict = Depends(reference_page),
):
    return _selection(query, ids)


def indicator_query(
    ids: list[IndicatorId] | None = Query(None, max_length=MAX_REFERENCE_IDS),
    query: dict = Depends(reference_page),
):
    if ids is not None:
        ids = [item.strip() for item in ids]
        if not all(ids):
            raise HTTPException(422, "Expected non-empty indicator IDs.")
    return _selection(query, ids)
