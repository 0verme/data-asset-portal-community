"""Resolve a locative field question against authorized parent and field metadata."""

from __future__ import annotations

import re
from dataclasses import dataclass

from .indicator_development_search import recall_tokens

_LOCATIVE = re.compile(
    r"^(?:请问\s*)?(?:请在|在)?\s*(?P<parent>[^，。；,;?？]{1,128}?)\s*(?:里|内|中)[，,]?\s*"
    r"(?:哪(?:一)?个字段|哪(?:一)?列)\s*(?:表示|代表|对应|记录|存储|用于记录|用于表示|是)\s*(?P<field>[^，。；,;?？]{1,128})[？?。]?$"
)
_REVERSE_LOCATIVE = re.compile(
    r"^(?:请问\s*)?(?:请在|在)?\s*(?P<parent>[^，。；,;?？]{1,128}?)\s*(?:里|内|中)[，,]?\s*"
    r"(?P<field>[^，。；,;?？]{1,128}?)(?:对应|是|用)(?:哪(?:一)?个字段|哪(?:一)?列)[？?。]?$"
)
_DAILY = re.compile(r"^(?:每|逐|当)日\s*")


@dataclass(frozen=True)
class FieldQuestion:
    parent: str
    field: str

    @property
    def parent_probe(self) -> str:
        if physical := re.fullmatch(r"([A-Za-z_][A-Za-z0-9_$-]*)\s*(?:数据)?表", self.parent):
            return physical[1]
        return _DAILY.sub("", self.parent)

    def parent_match(self, name: str, title: str = "", description: str = "") -> int:
        if self.parent.casefold() in {name.casefold(), title.casefold()}:
            return 2
        if self.parent_probe.isascii() and self.parent_probe.casefold() == name.casefold():
            return 2
        # A daily modifier may be registered separately from the table's subject.
        subject = self.parent_probe
        if (subject != self.parent and len(subject) >= 2 and subject in title
                and (title.endswith(("日表", "日报", "日汇总")) or
                     re.search(r"每日|当日|逐日|日粒度", description))):
            return 1
        return 0

    def field_match(self, name: str, title: str = "", description: str = "") -> int:
        if self.field.casefold() in {name.casefold(), title.casefold()}:
            return 256
        if self.field.casefold() in description.casefold():
            return 128
        tail = re.search(r"[\u3400-\u9fff]{2}$", self.field)
        if tail is None or tail[0] not in f"{title} {description}":
            return 0
        # A descriptive locator needs more than one overlapping Chinese pair.
        # The ties are preserved and handled as ambiguity by the caller.
        subject = recall_tokens(self.field)
        overlap = subject & recall_tokens(f"{title} {description}")
        return len(overlap) if len(overlap) >= 2 else 0


def field_question(query: str) -> FieldQuestion | None:
    text = query.strip()
    match = _LOCATIVE.fullmatch(text) or _REVERSE_LOCATIVE.fullmatch(text)
    if match is None:
        return None
    parent = match["parent"].strip().strip("\x60'\"“”‘’")
    field = match["field"].strip().strip("\x60'\"“”‘’")
    return FieldQuestion(parent, field) if parent and field else None
