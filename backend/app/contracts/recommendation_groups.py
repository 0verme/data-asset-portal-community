"""Homepage presentation settings shared by the API and reviewed demo baseline."""

from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, RootModel, model_validator

RECOMMENDATION_GROUP_CATEGORY = "HOME_RECOMMENDATION_GROUPS"
RECOMMENDATION_GROUP_ITEM = "DEFAULT"

RecommendationType = Literal["ai_example", "indicator_development", "hot_keyword"]


class RecommendationGroup(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    itemType: RecommendationType
    sortOrder: Annotated[int, Field(ge=0, le=99999)]
    visible: bool


class RecommendationGroups(RootModel[list[RecommendationGroup]]):
    @model_validator(mode="after")
    def check_complete(self):
        if len(self.root) != 3 or {group.itemType for group in self.root} != {
            "ai_example", "indicator_development", "hot_keyword",
        }:
            raise ValueError("Supply each of the three homepage recommendation types exactly once")
        if len({group.sortOrder for group in self.root}) != 3:
            raise ValueError("Homepage recommendation group sort orders must be unique")
        return self

    def ordered(self) -> list[dict]:
        return [group.model_dump() for group in sorted(self.root, key=lambda group: group.sortOrder)]


def default_recommendation_groups() -> list[dict]:
    return [
        {"itemType": "ai_example", "sortOrder": 10, "visible": True},
        {"itemType": "indicator_development", "sortOrder": 20, "visible": True},
        {"itemType": "hot_keyword", "sortOrder": 30, "visible": True},
    ]
