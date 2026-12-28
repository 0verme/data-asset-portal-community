"""Indicator question roles and bounded, server-rendered evidence."""
from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Literal

from ..contracts.catalog_candidate import CandidateIdentity, ExactIndicatorMatches

Role = Literal["identity", "definition", "formula", "caliber", "source", "result_field", "inputs", "applicability"]

LABEL: dict[Role, str] = {
    "identity": "指标",
    "definition": "登记定义",
    "formula": "登记公式",
    "caliber": "统计口径",
    "source": "来源表",
    "result_field": "结果字段",
    "inputs": "参与计算的字段",
    "applicability": "所问业务限定条件的适用性",
}
_ROLES: dict[Role, str] = {
    "formula": r"(?:登记(?:的)?|聚合|计算)?公式|算式|(?:是)?(?:怎么|如何|怎样)(?:计算|算)(?:的)?|计算表达式|\bformula\b",
    "caliber": r"(?:业务|统计|计算|登记)?口径|统计范围|\b(?:caliber|business scope)\b",
    "definition": r"(?:业务|登记)(?:定义|含义)|定义|\bdefinition\b",
    "source": r"(?:登记(?:的)?)?(?:来源表|源表)|(?:从|来自|用|取自|查)?哪(?:一张|张|个)(?:数据)?表(?:出|取数)?|\b(?:registered\s+)?source table\b",
    "result_field": r"(?:登记(?:的)?)?结果字段(?:(?:是|对应|为)哪(?:一)?个字段)?",
    "inputs": r"(?:用)?哪(?:几|些|个|一个)个?字段|参与计算(?:的)?字段",
}
_ROLE_PATTERN = re.compile("|".join(f"(?P<{role}>{pattern})" for role, pattern in _ROLES.items()), re.I)
_LEAD = re.compile(
    r"^(?:请(?:问|说明|解释|列出|给出|查询|告诉我)|我想知道|what\s+is\s+(?:the\s+)?)\s*", re.I,
)
_TRAIL = re.compile(r"(?:(?:这个)?指标(?:的)?|的)\s*$")
_SPLIT = re.compile(r"[?？。；;，,、\s]+")
_FILLER = re.compile(
    r"(?:是(?:什么|哪(?:个|一列)|多少)?|什么|和|与|以及|及|请|再|给出|列出|说明|查询|"
    r"用|从|来自|出|吗|的|另外|可以|应该|能否|能|\s|[?？。；;，,、()（）「」『』:\x27\"“”‘’\`]|"
    r"\b(?:what|is|the|of|for|and|please|metric|indicator)\b)*", re.I,
)


@dataclass(frozen=True)
class IndicatorQuestion:
    subject: str
    roles: frozenset[Role]
    remainder: str = ""
    explicit: bool = False
    caliber_choice: tuple[str, str, str | None] | None = None

    def has_unproven_limit(self, verified_names: tuple[str, ...]) -> bool:
        rest = self.remainder
        for name in sorted(set(verified_names), key=len, reverse=True):
            if name:
                rest = _mention(name.casefold()).sub(" ", rest)
        return _FILLER.fullmatch(rest) is None


    def has_unproven_choice(self, caliber: str, definition: str) -> bool:
        if self.caliber_choice is None:
            return False
        left, right, population = self.caliber_choice
        # A choice asks for registered facts. Keep a gap if the catalog does
        # not mention both alternatives or explicitly qualify the population.
        bases = (left.strip().casefold(), right.strip().casefold())
        caliber, definition = caliber.casefold(), definition.casefold()
        if (not registered_choice_resolves(caliber, bases)
                or not all(option in caliber or option in definition for option in bases)):
            return True
        if population is None:
            return False
        condition = re.escape(population.replace("的", ""))
        assertion = r"(?:^|[，。；：,;:\s])(?:不包含|不包括|不计入|包含|包括|计入|不含|排除|剔除)(?:已)?"
        end_of_population = r"(?=\s*(?:$|[，。；,;]))"
        return not re.search(assertion + condition + end_of_population, caliber.replace("的", ""))


def registered_choice_resolves(caliber: str, alternatives) -> bool:
    # A choice needs a current, singular basis. Quoting two candidate
    # bases or a retired basis does not resolve it.
    retired = r"已废弃|已停用|不再适用|尚未登记|暂无口径"
    uncertainty = r"(?:口径|依据|适用性|是否)[^，。；,;]{0,32}(?:待定|待确认|未确定|未明确|没有定论)"
    if re.search(retired + "|" + uncertainty, caliber):
        return False
    pending = r"[（(]\s*(?:待定|待确认|暂定|待核实|未确认)\s*[）)]"
    if any(re.search(pending, sentence) and any(option in sentence for option in alternatives)
           for sentence in re.split(r"[。；;]", caliber)):
        return False
    uncertain = r"或|可以|可按|不排除"
    if any(re.search(uncertain, clause) and any(option in clause for option in alternatives)
           for clause in re.split(r"[，。；,;]", caliber)):
        return False
    affirmative = r"(?:^|[，。；：,;:\s])(?:按|采用|仅统计|汇总|计入|以)"
    context = r"(?:(?!而非|而不|或|不含|不计|排除|不用|非|没有)[^，。；,;]){0,32}"
    return sum(bool(re.search(affirmative + context + re.escape(option), caliber)) for option in alternatives) == 1


_READING_CHOICE = re.compile(
    r"^(?:的)?(?:这个)?(?:指标)?\s*按(.+?)还是(.+?)(?:汇总|计算|统计)(?:[?？,，](.+?)(?:算吗|计入吗|包括吗))?$"
)
_COMPARE_OR_TRACE = re.compile(
    r"对比|比较|差异|区别|追溯|溯源|血缘|报表.*指标|\b(?:lineage|compare|differences?)\b", re.I,
)


def _mention(name: str) -> re.Pattern:
    token = re.escape(name)
    if name.isascii():
        token = r"(?<![A-Za-z0-9_$.-])" + token + r"(?![A-Za-z0-9_$.-])"
    return re.compile(token, re.I)


def registered_indicator_question(
    query: str, subject: str, names: tuple[str, ...],
) -> IndicatorQuestion | None:
    rest = _LEAD.sub("", query.strip()).casefold()
    for name in sorted({subject, *names} - {""}, key=len, reverse=True):
        rest = _mention(name.casefold()).sub(" ", rest)
    rest = rest.strip(" '`\"“”‘’（）()「」『』？?。")
    if _COMPARE_OR_TRACE.search(rest):
        return None
    choice = _READING_CHOICE.fullmatch(rest)
    if choice:
        return IndicatorQuestion(subject, frozenset({"identity", "caliber"}), explicit=True,
                                 caliber_choice=choice.groups())
    roles = {"identity", *(match.lastgroup for match in _ROLE_PATTERN.finditer(rest))}
    if roles == {"identity"} and (
        re.match(r"^what\s+is\s+", query.strip(), re.I) or re.fullmatch(r"(?:这个指标)?是什么", rest)
    ):
        roles.add("definition")
    if roles == {"identity", "inputs"} and not re.search(r"指标|参与计算|用哪|\b(?:metric|indicator)\b", rest, re.I):
        return None
    remainder = _ROLE_PATTERN.sub(" ", rest)
    remainder = re.sub(r"^\s*(?:这个)?指标(?:的)?|^\s*的", "", remainder)
    if re.search(r"(?:从|来自).+(?:数据表|表出)", remainder, re.S):
        roles.add("source")
        remainder = re.sub(r"数据表|表出", "", remainder)
    if "definition" in roles and "inputs" in roles:
        roles.update(("formula", "caliber"))
    if re.search(r"字段|哪一?列|接口|报表|\b(?:field|column|table|API|report)s?\b", remainder, re.I):
        if not re.search(r"指标|\b(?:metric|indicator)\b", rest, re.I):
            return None
    if roles == {"identity"} and not _FILLER.fullmatch(remainder):
        return None
    # Input/source locators without a metric role still belong to table/field Ask.
    if not roles & {"definition", "formula", "caliber", "result_field"} and not _FILLER.fullmatch(remainder):
        if not re.match(r"\s*(?:指标|从|来自|取自)", rest) and not roles & {"source"}:
            return None
    return IndicatorQuestion(subject, frozenset(roles), remainder, True)


def indicator_probe_terms(query: str) -> tuple[str, ...]:
    """Generate a fixed number of exact, literal keys at question boundaries."""
    text = _LEAD.sub("", query.strip()).strip("？?。 ")
    quotes = " '\"“”‘’「」『』" + chr(96)
    if not text:
        return ()
    indicatives = list(_ROLE_PATTERN.finditer(text))
    starts = {0, *(m.end() for m in indicatives), *(m.end() for m in re.finditer(r"[（(「『“]|(?:^|[，,])(?:指标)?|的|\b(?:of|for)\s+", text))}
    ends = {len(text), *(m.start() for m in indicatives),
            *(m.start() for m in re.finditer(
                r"[（）()」』”，,；;？?]|是什么$|按(?=[^？?]{1,128}还是)|"
                r"按(?=[^，。；？！,;?!]{1,80}(?:统计|计算|汇总|分组)(?:时|的))|"
                r"(?:仅|只)统计(?=[^，。；？！,;?!]{1,80}时)", text,
            ))}
    # Keep standalone stable codes even when the prose contains many boundaries.
    terms = list(dict.fromkeys(re.findall(r"(?<![A-Za-z0-9_.$-])[A-Za-z][A-Za-z0-9_]{0,127}(?![A-Za-z0-9_.$-])", text)))
    literals = []
    for end in sorted(ends):
        for start in sorted(starts):
            if start >= end:
                break
            fragment = text[start:end].strip(quotes)
            bare = fragment.removesuffix("的").strip(quotes)
            for candidate in (fragment, bare, _TRAIL.sub("", fragment).strip(quotes), bare.strip("（）()")):
                if 2 <= len(candidate) <= 128 and candidate not in literals:
                    literals.append(candidate)
            if len(literals) >= 96:
                break
        if len(literals) >= 96:
            break
    return tuple(dict.fromkeys([*terms[:32], *literals[:96]]))


# The subject has already been identified from the original catalog spelling.
# These rules interpret only the qualifying clause, leaving every annotation
# in IndicatorQuestion.remainder for the applicability check.
_QualifierSubject = Literal["registered", "derived", "ambiguous"]
_TIME_UNIT = r"(?:纳秒|微秒|毫秒|秒(?:钟)?|分(?:钟)?|小时|天|ns|[μµu]s|ms|s|min|h|d)"
_COMPARISON = r"(?:不超过|不低于|超过|低于|高于|大于|小于|等于|至少|至多|[<>=≤≥]+)"
_UNIT_THRESHOLD = (
    rf"(?=(?:（\s*{_TIME_UNIT}\s*）|\(\s*{_TIME_UNIT}\s*\))"
    rf"\s*{_COMPARISON}\s*[+-]?[0-9])"
)
_DURATION = re.compile(r"(?:历时|(?:(?<!消)|(?<=取消))耗时|(?<![应使采适运利引启停])用时)" + _UNIT_THRESHOLD, re.I)
# A short measure label immediately after the population verb may abbreviate duration as 时.
_SHORT_DURATION = re.compile(r"^(?:仅|只)统计\s*[\u3400-\u9fff]{2,3}时" + _UNIT_THRESHOLD, re.I)
_POPULATION = re.compile(r"^(?:仅|只)统计\s*")
_GROUPING = re.compile(r"(?:按|逐)[^，。；？！,;?!]{1,80}(?:统计|计算|汇总|分组)时")
_SCOPE_END = re.compile(r"\s*时(?:\s*的)?\s*$")
_CONDITION_LEAD = r"不含|不计入|不包括|排除|剔除|仅限|限定|针对|只计入|在|按[^（）()]+(?:分组|统计)$"
_SCOPE_CONDITION = re.compile(rf"^(?:{_CONDITION_LEAD})")
_CONJUNCTION = re.compile(
    rf"(?P<alternative>或者|还是|或)|并且|且|并(?=\s*(?:{_CONDITION_LEAD}|统计|计算|求|给出))"
)
_GROUP_CONNECTOR = re.compile(r"\s*(?:并且|并|且|再)\s*$")
_UNIT_ANNOTATION = re.compile(
    rf"(?:单位\s*[:：]\s*)?(?:{_TIME_UNIT}|(?:十|百|千|万|亿)?"
    r"(?:个|件|笔|条|单|次|台|人|户|份|元|美元)|[%％‰]|百分比|百分点|元/件|cny|rmb|usd)",
    re.I,
)
_OUTPUT_QUANTITY = re.compile(
    r"(?:数量|计数|(?<![函参])数|率|占比|百分比|比例|比重|份额|金额|均值|"
    r"平均值|中位数|分位数|最大值|最小值|总额|总量|合计|同比|环比)$"
)
# An aggregate on the right of a comparison can be a threshold for the
# same metric. A separate population after 的 is still an output quantity.
_AGGREGATE_THRESHOLD = re.compile(rf"{_COMPARISON}\s*[^0-9的，。；？！,;?!]{{0,20}}{_OUTPUT_QUANTITY.pattern}")
_SCOPE_CLAUSE = re.compile(
    r"(?:在[^，。；？！,;?!]{1,80}(?:上|中|下|内|时|期间)|"
    r"按(?:(?!(?:统计|计算|汇总|分组)时(?:的|[「『“（(]))[^，。；？！,;?!]){1,80}(?:统计|计算|汇总|分组)(?:时)?|"
    r"(?:仅|只)统计(?:(?!时(?:的|[「『“（(]))[^，。；？！,;?!]){1,80}时|"
    r"(?:适用范围|适用条件|限定为|限定在|针对|仅限|只在)[^，。；？！,;?!]{1,80})(?:的)?|"
    r"(?:for|in|under)\s+[^，。；？！,;?!]{1,80}", re.I,
)


def _scope_notes(text: str) -> list[tuple[int, int]] | None:
    """Find outer balanced parentheses in a qualifier, preserving offsets."""
    closers = {"(": ")", "（": "）"}
    pending: list[str] = []
    notes = []
    start = 0
    for i, char in enumerate(text):
        if char in closers:
            if not pending:
                start = i
            pending.append(closers[char])
        elif char in ")）":
            if not pending or pending.pop() != char:
                return None
            if not pending:
                notes.append((start, i + 1))
    return None if pending else notes


def _population_subject(text: str, *, supplementary: bool) -> _QualifierSubject:
    """Separate the result named by a population clause from its modifiers."""
    text = text.rstrip()
    notes = _scope_notes(text)
    if notes is None:
        return "ambiguous"
    ambiguous = False
    for start, end in reversed(notes):
        if end != len(text):
            break
        annotation = text[start + 1:end - 1].strip()
        condition = _SCOPE_CONDITION.match(annotation) or (
            annotation.startswith(("已", "未", "非")) and not _OUTPUT_QUANTITY.search(annotation)
        )
        if not (_UNIT_ANNOTATION.fullmatch(annotation) or condition):
            ambiguous = True
        text = text[:start].rstrip()
    stem = text.lstrip()
    # After a conjunctive filter operator, the entire object belongs to that
    # filter, including possessives inside it. Alternatives remain outputs.
    condition = supplementary and _SCOPE_CONDITION.match(stem)
    if _OUTPUT_QUANTITY.search(stem) and not (condition or _AGGREGATE_THRESHOLD.search(stem)):
        return "derived"
    return "ambiguous" if ambiguous or not stem else "registered"


def _qualifier_subject(suffix: str) -> _QualifierSubject:
    # A unit before a numeric comparison belongs to the condition, so its
    # preceding 时 does not end the restriction.
    scoped_text = _SHORT_DURATION.sub(lambda match: match[0][:-1] + "\ue001", suffix)
    scoped_text = _DURATION.sub(lambda match: match[0][:-1] + "\ue001", scoped_text)
    measured = scoped_text != suffix
    population = _POPULATION.match(suffix)
    if population or measured:
        notes = _scope_notes(suffix)
        if notes is None:
            return "ambiguous"
        # Grouping and conjunctions have a separate role outside a scope note.
        outside_notes = list(suffix)
        for start, end in notes:
            outside_notes[start:end] = " " * (end - start)
        outside_notes = "".join(outside_notes)
        grouping = _GROUPING.search(outside_notes)
        clause = suffix[:grouping.start()] if grouping else _SCOPE_END.sub("", suffix)
        if grouping:
            clause, connected = _GROUP_CONNECTOR.subn("", clause)
            if measured and not connected:
                return "ambiguous"
        start = population.end() if population else 0
        subjects = set()
        supplementary = False
        for conjunction in _CONJUNCTION.finditer(outside_notes, start, len(clause)):
            subjects.add(_population_subject(clause[start:conjunction.start()], supplementary=supplementary))
            supplementary = conjunction.lastgroup != "alternative"
            start = conjunction.end()
        subjects.add(_population_subject(clause[start:], supplementary=supplementary))
        if "derived" in subjects:
            return "derived"
        if "ambiguous" in subjects:
            return "ambiguous"
    return "registered" if _SCOPE_CLAUSE.fullmatch(scoped_text) else "ambiguous"


def indicator_target(query: str, registrations: list[tuple[str, str]]) -> ExactIndicatorMatches | None:
    """Resolve literal mentions before any question roles can consume them."""
    folded_query = query.casefold()
    named = [(code, name) for code, name in registrations if name and _mention(name.casefold()).search(folded_query)]
    code_text = folded_query
    registered_codes = {code.casefold() for code, _ in registrations}
    for _, name in sorted(named, key=lambda row: -len(row[1])):
        # A code embedded in a longer registered name is part of that name.
        if name.casefold() not in registered_codes:
            code_text = _mention(name.casefold()).sub(" ", code_text)
    codes = [(code, name) for code, name in registrations if _mention(code).search(code_text)]
    if codes:
        if len({code.casefold() for code, _ in codes}) != 1:
            return None
        subject = codes[0][0]
        names = tuple(dict.fromkeys(name for _, name in codes if name))
        peers = codes
    else:
        if not named:
            return None
        subject = max((name for _, name in named), key=len)
        # A shorter name nested inside the registered name is not a second operand.
        remaining = _mention(subject.casefold()).sub(" ", folded_query)
        if any(_mention(name.casefold()).search(remaining) for _, name in named):
            return None
        names = ()
        peers = [(code, name) for code, name in named if name.casefold() == subject.casefold()]
    subject_query = query
    for name in names:
        code, title = re.escape(subject), re.escape(name)
        paired = rf"(?:{code}\s*[（(]\s*{title}\s*[）)]|{title}\s*[（(]\s*{code}\s*[）)])"
        subject_query = re.sub(paired, lambda _: subject, subject_query, flags=re.I)
    request = registered_indicator_question(query, subject, names)
    if request is None:
        return None
    # Mask the registered spelling for this boundary check as well. It can
    # contain a role word like "formula" or end in the asset type itself.
    marker = "\ue000"
    masked = _mention(subject.casefold()).sub(marker, subject_query.casefold())
    parsed = indicator_question(masked, check_other_intents=False)
    delimiters = " '`\"“”‘’「」『』（）()，,；;"
    before, _, after = parsed.subject.partition(marker) if parsed and marker in parsed.subject else ("", "", "")
    prefix = before.strip(delimiters)
    raw_suffix = masked.partition(marker)[2]
    limit_intro = r"(?:不含|不计入|排除|仅限|只|按|在|限定|针对)"
    parenthesized_limit = re.match(
        rf"^\s*(?:（\s*{limit_intro}[^（）]{{1,128}}）|\(\s*{limit_intro}[^()]{{1,128}}\))",
        raw_suffix,
    )
    suffix_without_limit = raw_suffix[parenthesized_limit.end():] if parenthesized_limit else raw_suffix
    after_subject = suffix_without_limit.lstrip(delimiters)
    following_role = _ROLE_PATTERN.search(after_subject)
    if following_role:
        suffix = after_subject[:following_role.start()].strip(delimiters)
        between_roles = after_subject[following_role.end():]
        later_role = _ROLE_PATTERN.search(between_roles)
        if not suffix and later_role and re.match(r"^[\u3400-\u9fff]", between_roles):
            continuation = re.split(r"[，。；？！,;?!]", between_roles[:later_role.start()])[-1]
            suffix = _LEAD.sub("", continuation.lstrip(delimiters).removeprefix("另外")).strip(delimiters)
    else:
        suffix = (suffix_without_limit.strip("？?。 " + delimiters) if parenthesized_limit
                  else after.strip(delimiters))
    suffix = re.sub(r"^(?:这个)?指标(?:的)?|^的", "", suffix)
    scope_subject = _qualifier_subject(suffix)
    if request.has_unproven_limit(()) and (
        (prefix and not _FILLER.fullmatch(prefix))
        or (suffix and scope_subject != "registered" and not _FILLER.fullmatch(suffix))
    ):
        # Do not let generic intent handling cite the shorter registration.
        return ExactIndicatorMatches(subject=subject, conflicting_subject=True)
    return ExactIndicatorMatches(tuple(code for code, _ in peers), subject=subject, names=names)


def named_indicator_choice(query: str) -> IndicatorQuestion | None:
    """An explicit type boundary supplies a literal, never the proposed answers."""
    text = _LEAD.sub("", query.strip())
    match = re.match(r"([^？?，,。；;、\s]{1,128}?)\s*(?:这个)?指标\s*(?=按)", text)
    if not match or re.search(r"报表|[日周月季年]报|接口|字段|哪张表|追溯|血缘", text):
        return None
    subject = match[1].strip("‘’“”「」'\"`")
    if not subject or "指标" in subject:
        return None
    request = registered_indicator_question(query, subject, ())
    return request if request and request.caliber_choice else None


def indicator_question(query: str, *, check_other_intents: bool = True) -> IndicatorQuestion | None:
    text = _LEAD.sub("", query.strip()).strip("？?。 ")
    if not text:
        return None
    # Existing comparison and registered report-to-indicator tracing have their own roles.
    if check_other_intents and _COMPARE_OR_TRACE.search(text):
        return None
    match = _ROLE_PATTERN.search(text)
    if match is None:
        return None
    subject_text = text[:match.start()]
    rest = text[match.start():]
    if not subject_text and match.lastgroup == "formula":
        subject_text = text[match.end():].split("？", 1)[0]
        if _SPLIT.search(subject_text.strip()):
            return None
        rest = match[0]
    # Keep long natural-language table searches in the existing table path.
    if match.lastgroup == "inputs" and "指标" not in subject_text:
        return None
    if match.lastgroup == "source" and not (
        "指标" in subject_text or re.match(r"来源表|源表|登记|从|来自|取自", match[0])
    ):
        return None
    if match.lastgroup in {"source", "result_field", "inputs"} and (
        not subject_text or _SPLIT.search(subject_text.strip())
        or re.search(r"应该|以及|和|与|想看|有哪些|哪个指标|查找|查看|按|请在", subject_text)
    ):
        return None
    if match.lastgroup == "source" and re.search(r"哪(?:个|条)指标", text):
        return None
    qualifier = re.match(r"((?:只|仅|限定|针对|按).+?)的(.+)$", subject_text.strip())
    if qualifier:
        subject_text = qualifier[2]
        rest += " " + qualifier[1]
    subject = _TRAIL.sub("", subject_text.strip()).removeprefix("指标").strip(" `'\"“”‘’")
    if not subject or len(subject) > 128 or re.search(r"[？?。；;，,、]", subject):
        return None
    if re.search(r"字段|报表|[日周月季年]报|统计周期|日期|接口|哪张表|[A-Za-z_][A-Za-z0-9_]*\.[A-Za-z_]", subject):
        return None
    roles = {"identity", *(role.lastgroup for role in _ROLE_PATTERN.finditer(rest))}
    if "definition" in roles and "inputs" in roles:
        roles.update(("formula", "caliber"))
    remainder = _ROLE_PATTERN.sub(" ", rest)
    # For named source follow-ups, leave the name in the remainder for authority checking.
    if re.search(r"(?:从|来自).+(?:数据表|表出)", remainder, re.S):
        roles.add("source")
        remainder = re.sub(r"数据表|表出", "", remainder)
    explicit = "指标" in subject_text or bool(roles & {"formula", "source", "result_field", "inputs"})
    return IndicatorQuestion(subject, frozenset(roles), remainder, explicit)


def asks_for_formula(query: str) -> bool:
    # Unknown phrasing may still request a formula. Keep legacy retrieval as a
    # source of leads, without treating a generic description as the formula.
    return bool(re.search(_ROLES["formula"] + r"|\bformula\b", query, re.I))


def literal_indicator_probe(query: str) -> str | None:
    literal = query.strip(" `'\"")
    if re.fullmatch(r"[A-Za-z_][A-Za-z0-9_$-]{0,127}|[\u3400-\u9fff]{2,32}", literal):
        return literal
    return None


@dataclass(frozen=True)
class IndicatorFact:
    role: Role
    identity: CandidateIdentity
    value: str


# Underscores inside identifiers do not delimit Markdown emphasis.
_INLINE_MARKUP = re.compile(r"[\\`*~\[<&\t\r\n]|(?<!\w)_|_(?!\w)")


def _code_span(value: str) -> str:
    # Only an equal-length run closes an inline span. Use the shortest
    # available one to leave room for the other facts.
    runs = set(re.findall(r"`+", value))
    fence = "`"
    while fence in runs:
        fence += "`"
    return f"{fence} {value} {fence}"


def inline_catalog_text(value: str) -> str:
    """Keep a single-line catalog value literal inside a Markdown list item."""
    if "  " in value or _INLINE_MARKUP.search(value):
        return _code_span(value)
    return value


@dataclass(frozen=True)
class IndicatorAnswer:
    required: frozenset[Role]
    facts: tuple[IndicatorFact, ...]

    def render(self, selected: set[CandidateIdentity], gap: str, budget: int) -> tuple[str, bool]:
        lines = []
        covered = set()
        for fact in self.facts:
            if fact.identity not in selected:
                continue
            value = fact.value
            # An unmatched marker in one fact (even the name) can consume
            # the delimiters of a later fact in the same Markdown paragraph.
            if (re.search(r"\s{2,}|[\t\r\n]", value)
                    and (fact.role == "formula" or _INLINE_MARKUP.search(value))):
                runs = set(re.findall(r"`+", value))
                fence = "`" * max(3, 1 + max(map(len, runs), default=0))
                line = f"{LABEL[fact.role]}：\n{fence}\n{value}\n{fence}"
            else:
                text = _code_span(value) if fact.role == "formula" else inline_catalog_text(value)
                line = f"{LABEL[fact.role]}：{text}"
            if len("\n".join([*lines, line])) + len(gap) + 96 <= budget:
                lines.append(line)
                covered.add(fact.role)
        missing = self.required - covered
        if missing:
            lines.append("尚未核实：" + "、".join(LABEL[role] for role in LABEL if role in missing) + "。")
        elif gap:
            lines.append(gap)
        return "\n".join(lines), not missing and not gap
