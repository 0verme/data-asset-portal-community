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
_IDENTIFIER = r"[A-Za-z_][A-Za-z0-9_$-]*"
_QUOTES = "\x60'\"“”‘’「」『』"


def _physical_parent(parent: str) -> tuple[str, str] | None:
    text = re.sub(r"\s*(?:数据)?表$", "", parent).strip()
    quoted_title = text.startswith(("「", "『", "“", "'", '"')) and text[-1:] in _QUOTES
    if quoted_title:
        text = text[1:-1]
    word = text.strip().strip(_QUOTES)
    if re.fullmatch(_IDENTIFIER, word):
        return word, ""
    leading = re.fullmatch(rf"[\x60\"']?({_IDENTIFIER})[\x60\"']?\s*[（(]([^（）()]+)[）)]", text)
    if leading:
        return leading[1], leading[2].strip().strip(_QUOTES)
    if quoted_title:
        return None
    ending = re.fullmatch(rf"(.+?)[\s（(]+[\x60\"']?({_IDENTIFIER})[\x60\"'）)]*", text)
    if ending:
        delimited_code = re.search(rf"[（(`\"']\s*{re.escape(ending[2])}\s*[`\"'）)]*$", text)
        if delimited_code or "_" in ending[2]:
            return ending[2], ending[1].strip().strip(_QUOTES)
    return None


@dataclass(frozen=True)
class FieldQuestion:
    parent: str
    field: str

    @property
    def is_field_code(self) -> bool:
        return re.fullmatch(_IDENTIFIER, self.field) is not None

    @property
    def parent_probe(self) -> str:
        if physical := _physical_parent(self.parent):
            return physical[0]
        label = self.parent.strip(_QUOTES)
        return re.sub(r"(?:数据)?表$", "", _DAILY.sub("", label)).strip() or label

    @property
    def parent_probes(self) -> tuple[str, ...]:
        literal = self._literal_composite_title
        return (self.parent_probe, literal) if literal else (self.parent_probe,)

    @property
    def _literal_composite_title(self) -> str:
        # A bare appended code can also be part of a registered display name.
        physical = _physical_parent(self.parent)
        if not physical or not physical[1]:
            return ""
        code, label = physical
        literal = re.sub(r"\s*(?:数据)?表$", "", self.parent).strip()
        code_suffix = rf"(?:\s+{re.escape(code)}|\s*[（(]\s*{re.escape(code)}\s*[）)])"
        if re.fullmatch(re.escape(label) + code_suffix, literal, re.I):
            return literal
        return ""

    def parent_match(self, name: str, title: str = "", description: str = "") -> int:
        if physical := _physical_parent(self.parent):
            code, label = physical
            if label:
                if code.casefold() == name.casefold() and label.casefold() == title.casefold():
                    return 3
                if self._literal_composite_title.casefold() == title.casefold() and title:
                    return 3
                return 0
            if code.casefold() == name.casefold():
                return 3
            if any(char == "_" or char.isdigit() for char in code) or chr(96) in self.parent:
                return 0
            return 2 if code.casefold() == title.casefold() else 0
        label = self.parent.strip(_QUOTES)
        if label.casefold() in {name.casefold(), title.casefold()}:
            return 2
        subject = self.parent_probe
        if (label.endswith("表") and not _DAILY.match(label)
                and subject.casefold() == title.casefold()):
            return 1
        # A daily modifier may be registered separately from the table's subject.
        if (_DAILY.match(label) and len(subject) >= 2
                and re.search(re.escape(subject) + r"(?![A-Za-z0-9_.$-])", title, re.I)
                and (title.endswith(("日表", "日报", "日汇总")) or
                     re.search(r"每日|当日|逐日|日粒度", description))):
            return 1
        return 0

    def field_match(self, name: str, title: str = "", description: str = "") -> int:
        if self.field.casefold() == name.casefold():
            return 256
        literal = re.escape(self.field)
        if self.field.isascii():
            literal = r"(?<![A-Za-z0-9_$-])" + literal + r"(?![A-Za-z0-9_$-])"
        exclusions = r"不包括|不包含|不计入|排除"
        negation = rf"(?:{exclusions}|不是|不|非|未|无)\s*"
        exact_title = self.field.casefold() == title.casefold()
        metadata = f"{title} {description}"
        if re.search(negation + literal, metadata, re.I):
            return 0
        for excluded in re.findall(rf"(?:{exclusions})\s*([\u3400-\u9fff]{{2,32}})", metadata):
            if excluded in self.field and not re.search(negation + re.escape(excluded), self.field):
                return 0
        property_negation = r"不(?!包括|包含|计入)|非|未|无"
        negated_pair = re.compile(rf"(?:{property_negation})\s*([\u3400-\u9fff]{{2}})")
        # An absence/default clause does not contradict an exact catalog title.
        descriptions = re.split(r"[，。；,;]", description) if exact_title else [metadata]
        properties = " ".join(clause for clause in descriptions if not (
            exact_title and re.fullmatch(
                r"\s*(?:非|无|未)[^且并或与和]{1,24}?(?:时|情况下)?(?:记为|为|返回|留空|置为)"
                r"\s*(?:空|零|NULL|0)?\s*", clause, re.I,
            )
        ))
        mismatches = set(negated_pair.findall(properties)) - set(negated_pair.findall(self.field))
        if mismatches & recall_tokens(self.field):
            return 0
        if exact_title:
            populations = re.findall(rf"(?:{exclusions}|不含)([\u3400-\u9fff]{{2,32}}?)(?:的|[）)]|$)", self.field)
            inclusion = r"(?<!不)(?:包括|包含|计入)(?:全部|所有|已)?"
            boundary = r"(?=\s*(?:$|[，。；、,;]))"
            if any(re.search(inclusion + re.escape(population) + boundary, description) for population in populations):
                return 0
            # A display label alone cannot prove a business-population restriction.
            return 128 if populations else 256
        if re.search(literal, description, re.I):
            return 128
        if re.search(r"不含|不计|不包括|非|未|无|排除", self.field):
            return 0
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
    parent = match["parent"].strip()
    field = match["field"].strip().strip(_QUOTES)
    return FieldQuestion(parent, field) if parent and field else None
