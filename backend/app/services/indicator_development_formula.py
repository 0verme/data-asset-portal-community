"""Conservative binding of registered formula parts. Formula text is never executed."""

from __future__ import annotations

import ast
import re

from ..contracts.indicator_development import (
    AssetMatch,
    Evidence,
    FormulaPart,
    FormulaReference,
    Registration,
    ZeroDenominatorPolicy,
)


def _binary_parts(formula: str):
    """One outer binary operator and two intact sides. Reject ambiguous SQL syntax."""
    if not re.fullmatch(r"[\w\s(),.+*/÷-]+", formula):
        return None
    depth = 0
    op = None
    for i, char in enumerate(formula):
        if char == "(":
            depth += 1
        elif char == ")":
            depth -= 1
            if depth < 0:
                return None
        elif not depth and char in "+-*/÷":
            if op is not None:
                return None
            op = i
    if depth or op is None:
        return None
    left, right = formula[:op].strip(), formula[op + 1 :].strip()
    if not left or not right:
        return None
    return formula[op], left, right


def verify_target_operator(target: AssetMatch, expression: str, operands, scopes, query: str) -> None:
    """Veto a conflicting operator only for two unambiguously bound registration codes."""
    parts = _binary_parts(expression)
    if not parts:
        return
    requested, left, right = parts
    if left not in operands or right not in operands or requested not in _TEXT_OPERATORS:
        return
    # Check the literal operation in the user's own words. A model plan alone
    # cannot establish that the user asked for a different operator.
    lhs = re.escape(operands[left].requirement)
    rhs = re.escape(operands[right].requirement)
    if not re.search(rf"{lhs}\s*(?:{_TEXT_OPERATORS[requested]}|{re.escape(requested)})\s*{rhs}", query):
        return
    codes = []
    for key in (left, right):
        operand = operands[key]
        scope = scopes.get(key)
        if not scope or scope.query_failed or not operand.match.search.detailsComplete:
            return
        rows = [candidate.registration for candidate in operand.match.candidates
                if operand.requirement in {candidate.registration.name, candidate.registration.citation.asset_id}]
        if len(rows) != 1:
            return
        code = rows[0].citation.asset_id
        if scope.verified_literal != code and (scope.coverage != "complete" or scope.truncated):
            return
        codes.append(code)
    for candidate in target.candidates:
        formula = candidate.registration.caliberFormula
        stored = _binary_parts(formula)
        if (stored and list(stored[1:]) == codes and stored[0].replace("÷", "/") != requested
                and candidate.advice.kind != "caliber_differs"):
            candidate.advice = candidate.advice.model_copy(update={
                "kind": "avoid_direct_reuse", "evidence": Evidence(field="caliberFormula", quote=formula),
            })


def is_derived_registration(row: Registration) -> bool:
    return row.aggregation in {"AVG", "RATIO"} or any(c in row.caliberFormula for c in "/÷") or bool(
        _binary_parts(row.caliberFormula)
    )


# Only an explicit relation inside one registered clause can ground a side.
_TEXT_OPERATORS = {
    "/": r"除以|÷|占",
    "÷": r"除以|÷|占",
    "+": r"加上|加",
    "-": r"减去|减",
    "*": r"乘以",
}


_IDENTIFIER = re.compile(r"[A-Za-z][A-Za-z0-9_]*(?:[.-][A-Za-z0-9_]+)*")


def identifier_tokens(text: str) -> set[str]:
    return set(_IDENTIFIER.findall(text))


def intact_excerpt_offset(side: str, operand: str, *, quote: str | None = None) -> int | None:
    """Find the first complete excerpt without splitting an identifier."""
    if quote is None:
        quote = side
    start = side.find(quote)
    if start < 0:
        return None
    # Neither the excerpt nor the operand within it may split a registered
    # identifier. Check offsets in the original text, before slicing the quote.
    end = start + len(quote)
    position = side.find(operand, start, end)
    if position < 0:
        return None
    inside = set()
    for token in _IDENTIFIER.finditer(side):
        if token.start() >= end:
            break
        if token.end() <= start:
            continue
        inside.update(range(max(start, token.start() + 1), min(end + 1, token.end())))
        if token.start() and side[token.start() - 1] in "0123456789_":
            inside.add(token.start())
    if start in inside or end in inside:
        return None
    while position >= 0:
        if position not in inside and position + len(operand) not in inside:
            return position
        position = side.find(operand, position + 1, end)
    return None


def contains_intact_excerpt(text: str, excerpt: str) -> bool:
    """An intact occurrence anywhere in the field suffices for registration advice."""
    # Search the full field so an earlier partial match cannot mask a later intact one.
    return bool(excerpt) and (intact_excerpt_offset(text, excerpt) is not None)


def bind_formula_reference(
    parent: Registration, *, operand: str, part: FormulaPart, fragment: str, quote: str, code: str | None = None,
) -> FormulaReference | None:
    parts = _binary_parts(parent.caliberFormula)
    if not parts or not quote or not operand:
        return None
    operator, left, right = parts
    names = ("numerator", "denominator") if operator in "/÷" else ("left", "right")
    if part not in names:
        return None
    index = names.index(part)
    if fragment != (left, right)[index] or left == right:
        return None
    # Require the operand label and quote on the same side of the same relation.
    # Never accept generic prose shared by both operands or a quote spanning both.
    clauses = re.finditer(r"[^，,。；;！？!?\n]+", parent.caliber)
    bindings = []
    relations = 0
    for clause in clauses:
        sides = re.split(_TEXT_OPERATORS[operator], clause.group())
        relations += len(sides) - 1
        if len(sides) != 2:
            continue
        side, other = sides[index], sides[1 - index]
        if operand in other or intact_excerpt_offset(side, operand, quote=quote) is None:
            continue
        if code and code != operand:
            # A short label cannot use a code elsewhere on the side, or an
            # excerpt mixing identifiers, to substantiate the requested pair.
            if code in identifier_tokens(other) or intact_excerpt_offset(side, code, quote=quote) is None:
                continue
            if identifier_tokens(quote) - identifier_tokens(operand) - {code}:
                continue
        bindings.append(clause.start() + clause.group().index(quote))
    if relations != 1 or len(bindings) != 1 or parent.caliber.count(quote) != 1:
        return None
    return FormulaReference(
        parent=parent,
        part=part,
        fragment=fragment,
        formulaOffset=(
            parent.caliberFormula.index(left) if index == 0 else parent.caliberFormula.rindex(right)
        ),
        evidence=Evidence(field="caliber", quote=quote),
        evidenceOffset=bindings[0],
    )


def registered_denominator(parent: Registration, operand: Registration) -> FormulaReference | None:
    """Locate a literal name-and-code binding, without inferring the numerator or reuse."""
    parts = _binary_parts(parent.caliberFormula)
    if not parts or parts[0] not in "/÷":
        return None
    label, code = re.escape(operand.name), re.escape(operand.citation.asset_id)
    # One affirmative registered ratio. A substring, example, negation,
    # question, alternative or mention on the other side cannot bind it.
    match = re.fullmatch(
        rf"按[^。；;！？!?\n]+(?:除以|÷)\s*({label}(?:（{code}）|\({code}\)))\s*(?:计算)?[。.]?",
        parent.caliber.strip(),
    )
    if not match or re.search(r"不|并非|而非|或|还是|是否|能否|例如|示例|假设|待确认", parent.caliber):
        return None
    return bind_formula_reference(
        parent, operand=operand.name, part="denominator", fragment=parts[2], quote=match[1],
    )


_ZERO = r"分母(?:为|等于)(?:0|零)时[，, ]*(?:返回|取)(?P<value>NULL|空值|0|零)"
_CLAUSE_BOUNDARY = r"[。；;！？!?，,]"


def _zero_rules(text: str, prefix: str = "") -> list[re.Match[str]]:
    # Match the whole condition and action before checking the trailing boundary.
    # Leave that boundary available as the start of the next independent clause.
    pattern = rf"(?:^|{_CLAUSE_BOUNDARY})\s*{prefix}(?P<rule>{_ZERO})\s*(?=$|{_CLAUSE_BOUNDARY})"
    return list(re.finditer(pattern, text, re.I))


def zero_policy(
    expression: str, target: AssetMatch, query: str, *, multi_branch: bool
) -> ZeroDenominatorPolicy:
    # The plan has already validated this arithmetic. A constant non-zero divisor
    # has no zero-denominator policy to settle.
    divisions = [
        n
        for n in ast.walk(ast.parse(expression, mode="eval"))
        if isinstance(n, ast.BinOp) and isinstance(n.op, ast.Div)
    ]
    if not any(not isinstance(n.right, ast.Constant) or n.right.value == 0 for n in divisions):
        return ZeroDenominatorPolicy(status="not_applicable")
    # A quoted, negated or branch-ambiguous request cannot establish a policy.
    # Match a whole affirmative clause, not just a convenient substring.
    scope = r"(?:两种公式均|各分支均|" + re.escape(expression) + r"\s*)" if multi_branch else ""
    user_rules = _zero_rules(query, scope + r"(?:我要求|要求|明确|新指标)?")
    user = user_rules[0] if len(user_rules) == 1 else None
    user_value = _value(user) if user else None
    status = "user_specified" if user else "pending"
    policy = ZeroDenominatorPolicy(status=status, userRequirement=user["rule"] if user else None)
    if len(target.candidates) != 1:
        return policy
    registration = target.candidates[0].registration
    text_rules = _zero_rules(registration.caliber)
    parts = _binary_parts(registration.caliberFormula)
    nullif = (
        parts
        and parts[0] in "/÷"
        and re.fullmatch(r"NULLIF\s*\(\s*(?:\w+|\w+\([^()]*\))\s*,\s*0\s*\)", parts[2], re.I)
    )
    if not text_rules and not nullif:
        return policy
    values = {_value(rule) for rule in text_rules}
    if nullif:
        values.add("NULL")
    if user:
        values.add(user_value)
    evidence = (
        Evidence(field="caliber", quote=text_rules[0]["rule"])
        if text_rules
        else Evidence(field="caliberFormula", quote=registration.caliberFormula)
    )
    return ZeroDenominatorPolicy(
        status="conflict" if len(values) > 1 else "registered",
        parent=registration.citation,
        registeredEvidence=evidence,
        userRequirement=policy.userRequirement,
    )


def _value(match: re.Match) -> str:
    return "ZERO" if match["value"] in {"0", "零"} else "NULL"
