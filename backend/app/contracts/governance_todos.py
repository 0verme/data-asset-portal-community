"""Manual governance only. Sources, actors, states and timestamps are server owned."""

from datetime import date
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

AssetType = Literal["table", "indicator", "report", "api"]
Priority = Literal["low", "medium", "high", "urgent"]
Status = Literal["pending", "in_progress", "review", "completed", "ignored"]
Version = Annotated[int, Field(strict=True, gt=0, le=2147483646)]
Username = Annotated[str, Field(min_length=1, max_length=64)]
Reason = Annotated[str, Field(max_length=1000)]
Note = Annotated[str, Field(max_length=2000)]
Text = Annotated[str, Field(max_length=4000)]
TodoId = Annotated[str, Field(pattern=r"^[a-z0-9-]{1,36}$")]


class Input(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    @field_validator("*", mode="before")
    @classmethod
    def reject_nul(cls, value):
        if isinstance(value, str) and "\x00" in value:
            raise ValueError("Invalid text")
        return value


class AssetRef(Input):
    assetType: AssetType
    assetId: str = Field(min_length=1, max_length=64)


class TodoCreate(Input):
    title: str = Field(min_length=1, max_length=200)
    description: Text = ""
    priority: Priority = "medium"
    assignee: Username | None = None
    dueDate: str | None = Field(default=None, pattern=r"^\d{4}-\d{2}-\d{2}$")
    note: Note = ""
    resolution: Text = ""
    assets: list[AssetRef] = Field(default_factory=list, max_length=30)
    reason: Reason = ""

    @field_validator("dueDate")
    @classmethod
    def calendar_date(cls, value):
        return date.fromisoformat(value).isoformat() if value else None


class TodoEdit(TodoCreate):
    version: Version
    # PUT is a complete replacement. Omitted inputs may not erase existing work.
    description: Text
    priority: Priority
    assignee: Username | None
    dueDate: str | None = Field(pattern=r"^\d{4}-\d{2}-\d{2}$")
    note: Note
    resolution: Text
    assets: list[AssetRef] = Field(max_length=30)


class TodoAction(Input):
    version: Version
    action: Literal["start", "submit", "return", "complete", "ignore", "reopen", "delete", "restore"]
    reason: Reason = ""
    note: Note | None = None
    resolution: Text | None = None

    @model_validator(mode="after")
    def check_action(self):
        if self.action in {"return", "ignore", "reopen", "delete"} and not self.reason:
            raise ValueError("请填写处理原因")
        if self.action in {"delete", "restore"} and (self.note is not None or self.resolution is not None):
            raise ValueError("删除和恢复不能修改处理记录")
        return self


class Target(Input):
    id: TodoId
    version: Version


class TodoBatch(Input):
    items: list[Target] = Field(min_length=1, max_length=100)
    priority: Priority | None = None
    assignee: Username | None = None
    reason: Reason = ""

    @model_validator(mode="after")
    def check_targets(self):
        if len({item.id for item in self.items}) != len(self.items):
            raise ValueError("重复的待办")
        if not self.priority and "assignee" not in self.model_fields_set:
            raise ValueError("请选择负责人或优先级")
        return self


class Page(Input):
    page: int = Field(default=1, ge=1, le=100000)
    pageSize: int = Field(default=20, ge=1, le=100)


class Search(Page):
    q: str = Field(default="", max_length=200)


class ReportQuery(Search):
    todoId: TodoId | None = None
    bindingId: TodoId | None = None


class AssetSearch(Search):
    assetType: AssetType


class TodoQuery(Search):
    view: Literal["all", "mine", "overdue", "review", "completed", "deleted"] = "all"
    status: Status | Literal[""] = ""
    priority: Priority | Literal[""] = ""
    assetType: AssetType | Literal[""] = ""
    assignee: str = Field(default="", max_length=64)
    unassigned: bool = False
    sort: Literal["updatedAt", "createdAt", "dueDate", "priority", "title"] = "updatedAt"
    order: Literal["asc", "desc"] = "desc"
