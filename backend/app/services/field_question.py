"""Resolve a locative field question against authorized parent and field metadata."""

from __future__ import annotations

import re
from collections.abc import Collection, Iterator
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


_TABLE_SUFFIX = re.compile(r"\s*(?:数据)?表$")
_TITLE_QUOTES = dict(zip("「『“‘\"'\x60", "」』”’\"'\x60"))


def is_quoted_title(text: str, start: int, end: int) -> bool:
    opener = text[:start].rstrip()[-1:]
    return _TITLE_QUOTES.get(opener) == text[end:].lstrip()[:1]


def _quote_end(text: str, start: int) -> int | None:
    opener = text[start:start + 1]
    closer = _TITLE_QUOTES.get(opener)
    if closer is None:
        return None
    depth = 1
    for position in range(start + 1, len(text)):
        if text[position] == closer:
            depth -= 1
            if depth == 0:
                return position + 1
        elif text[position] == opener:
            depth += 1
    return None


def quoted_titles(text: str, *, attached: Collection[int] = ()) -> Iterator[tuple[int, int, str]]:
    """Yield whole title spans, keeping nested punctuation inside the title."""
    start = 0
    while start < len(text):
        # Keep word apostrophes, including possessives, distinct from
        # single-quoted names attached directly to an explicit label.
        if (text[start] == "'" and start and text[start - 1].isascii() and text[start - 1].isalnum()
                and text[start + 1:start + 2].isalnum()):
            possessive = text[start + 1].casefold() == "s" and text[start + 2:start + 3].isspace()
            if start not in attached or possessive:
                start += 1
                continue
        end = _quote_end(text, start)
        if end is None:
            start += 1
        else:
            yield start, end, text[start + 1:end - 1].strip()
            start = end


def _unquote(text: str) -> tuple[str, bool]:
    if _quote_end(text, 0) == len(text):
        return text[1:-1].strip(), True
    return text, False


def _parent_label(parent: str) -> tuple[str, bool]:
    label, quoted = _unquote(_TABLE_SUFFIX.sub("", parent).strip())
    return (label, True) if quoted else (parent, False)


def _physical_parents(parent: str) -> tuple[tuple[str, str], ...]:
    label, quoted_title = _parent_label(parent)
    text = label if quoted_title else _TABLE_SUFFIX.sub("", label).strip()
    word = text if quoted_title else text.strip(_QUOTES)
    whole_backticks = quoted_title and _TABLE_SUFFIX.sub("", parent).strip().startswith("\x60")
    if re.fullmatch(_IDENTIFIER, word) and (not quoted_title or whole_backticks):
        return ((word, ""),)
    if whole_backticks:
        return ()
    paired = re.fullmatch(r"(.+?)\s*(?:（([^（）()]+)）|\(([^（）()]+)\))", text)
    if paired:
        left, right = paired[1].strip(), (paired[2] or paired[3]).strip()
        left_code, explicit_left = _unquote(left)
        right_code, explicit_right = _unquote(right)
        if not left_code or not right_code:
            return ()
        left_id = re.fullmatch(_IDENTIFIER, left_code)
        right_id = re.fullmatch(_IDENTIFIER, right_code)
        if quoted_title:
            if left_id and left == left_code and "_" in left_code and not right_id:
                return ((left_code, right_code),)
            return ()
        if left_id and left.startswith("\x60") and not right.startswith("\x60"):
            return ((left_code, right_code),)
        if right_id and right.startswith("\x60") and not left.startswith("\x60"):
            return ((right_code, left_code),)
        if left_id and (not right_id or (explicit_left and not explicit_right)):
            return ((left_code, right_code),)
        if right_id:
            suffix_pair = (right_code, left_code)
            if left_id and explicit_right == explicit_left:
                # Either ASCII component may be the physical identifier.
                return tuple(dict.fromkeys((suffix_pair, (left_code, right_code))))
            return (suffix_pair,)
    if not quoted_title:
        ending = re.fullmatch(rf"(.+?)\s+([\x60\"']?)({_IDENTIFIER})\2", text)
        if ending and (ending[2] or "_" in ending[3]):
            return ((ending[3], _unquote(ending[1].strip())[0]),)
    return ()


@dataclass(frozen=True)
class FieldQuestion:
    parent: str
    field: str

    @property
    def is_field_code(self) -> bool:
        return re.fullmatch(_IDENTIFIER, self.field) is not None

    @property
    def parent_probe(self) -> str:
        if physical := _physical_parents(self.parent):
            return physical[0][0]
        label, quoted_title = _parent_label(self.parent)
        if quoted_title:
            return label or self.parent
        return _TABLE_SUFFIX.sub("", _DAILY.sub("", label)).strip() or label

    @property
    def parent_probes(self) -> tuple[str, ...]:
        physical = _physical_parents(self.parent)
        if len(physical) > 1:
            # Both alternatives also serve as keyword probes for the literal title.
            return tuple(code for code, _ in physical)
        literal = self._literal_composite_title
        return (self.parent_probe, literal) if literal else (self.parent_probe,)

    @property
    def needs_complete_parent_probe(self) -> bool:
        _, quoted_title = _parent_label(self.parent)
        physical = _physical_parents(self.parent)
        return quoted_title or bool(physical and physical[0][1])

    @property
    def exact_parent_rules(self) -> tuple[tuple[str, str, int], ...]:
        physical = _physical_parents(self.parent)
        if physical and physical[0][1]:
            literal = self._literal_composite_title
            rules = tuple((code, title, 3) for code, title in physical)
            return (*rules, ("", literal, 3)) if literal else rules
        if physical:
            code = physical[0][0]
            if any(char == "_" or char.isdigit() for char in code) or chr(96) in self.parent:
                return ((code, "", 3),)
            return ((code, "", 3), ("", code, 2))
        label, quoted = _parent_label(self.parent)
        if not label:
            return ()
        if quoted:
            if _TABLE_SUFFIX.sub("", self.parent).strip().startswith("\x60"):
                return ((label, "", 3), ("", label, 2))
            return (("", label, 2),)
        return ((label, "", 2), ("", label, 2))

    @property
    def _literal_composite_title(self) -> str:
        # A bare appended code can also be part of a registered display name.
        physical = _physical_parents(self.parent)
        if not physical or not physical[0][1]:
            return ""
        code, label = physical[0]
        literal = _TABLE_SUFFIX.sub("", self.parent).strip()
        code_suffix = rf"(?:\s+{re.escape(code)}|\s*[（(]\s*{re.escape(code)}\s*[）)])"
        if re.fullmatch(re.escape(label) + code_suffix, literal, re.I):
            return literal
        if "_" not in code and re.fullmatch(rf"{re.escape(code)}\s*[（(]\s*{re.escape(label)}\s*[）)]",
                                           literal, re.I):
            return literal
        return ""

    def parent_match(self, name: str, title: str = "", description: str = "") -> int:
        name = " ".join(name.split()).casefold()
        title = " ".join(title.split()).casefold()
        label, quoted_title = _parent_label(self.parent)
        exact = max((strength for code, caption, strength in self.exact_parent_rules
                     if (not code or code.casefold() == name) and (not caption or caption.casefold() == title)),
                    default=0)
        if exact or quoted_title or _physical_parents(self.parent):
            return exact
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
        query_field = self.field
        if self.needs_complete_parent_probe:
            name, title, description, query_field = (
                " ".join(value.split()) for value in (name, title, description, query_field)
            )
        if not query_field.strip():
            return 0
        if query_field.casefold() == name.casefold():
            return 256
        literal = re.escape(query_field)
        if query_field.isascii():
            literal = r"(?<![A-Za-z0-9_$-])" + literal + r"(?![A-Za-z0-9_$-])"
        exclusions = r"不包括|不包含|不计入|排除"
        negation = rf"(?:{exclusions}|不是|不|非|未|无)\s*"
        exact_title = query_field.casefold() == title.casefold()
        metadata = f"{title} {description}"
        if any(re.search(negation + literal, item, re.I) for item in (title, description)):
            return 0
        english_negation = r"\b(?:not|no|without|excludes?|does not (?:include|measure|record|represent))\b"
        for sentence in (title, *re.split(r"(?<=[.!?])\s+|[。；;]", description)):
            for denial in re.finditer(rf"{english_negation}\s*{literal}", sentence, re.I):
                conditional_absence = (
                    exact_title and re.search(r"\b(?:if|when|unless|where)\b[^,，]*$",
                                              sentence[:denial.start()], re.I)
                    and re.search(r"\b(?:null|empty|blank|missing|unavailable)\b", sentence, re.I)
                )
                if not conditional_absence:
                    return 0
        english_exclusion = r"\b(?:without|does not (?:include|record)|(?<!not )(?<!n't )excludes?)\b"
        population_negation = rf"(?:{negation}|{english_exclusion}\s*)"
        for excluded in re.findall(rf"(?:{exclusions})\s*([\u3400-\u9fff]{{2,32}})", metadata):
            if excluded in query_field and not re.search(population_negation + re.escape(excluded), query_field, re.I):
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
        mismatches = set(negated_pair.findall(properties)) - set(negated_pair.findall(query_field))
        if mismatches & recall_tokens(query_field):
            return 0
        if exact_title:
            populations = re.findall(rf"(?:{exclusions}|不含)([\u3400-\u9fff]{{2,32}}?)(?:的|[）)]|$)", query_field)
            inclusion = r"(?<!不)(?:包括|包含|计入)(?:全部|所有|已)?"
            boundary = r"(?=\s*(?:$|[，。；、,;]))"
            if any(re.search(inclusion + re.escape(population) + boundary, description) for population in populations):
                return 0
            # A display label alone cannot prove a business-population restriction.
            return 128 if populations else 256
        if re.search(literal, description, re.I):
            return 128
        if re.search(r"不含|不计|不包括|非|未|无|排除", query_field):
            return 0
        tail = re.search(r"[\u3400-\u9fff]{2}$", query_field)
        if tail is None or tail[0] not in f"{title} {description}":
            return 0
        # A descriptive locator needs more than one overlapping Chinese pair.
        # The ties are preserved and handled as ambiguity by the caller.
        subject = recall_tokens(query_field)
        overlap = subject & recall_tokens(f"{title} {description}")
        return len(overlap) if len(overlap) >= 2 else 0


def field_question(query: str) -> FieldQuestion | None:
    text = query.strip()
    match = _LOCATIVE.fullmatch(text) or _REVERSE_LOCATIVE.fullmatch(text)
    if match is None:
        return None
    parent = " ".join(match["parent"].split())
    field = match["field"].strip().strip(_QUOTES).strip()
    return FieldQuestion(parent, field) if parent else None
