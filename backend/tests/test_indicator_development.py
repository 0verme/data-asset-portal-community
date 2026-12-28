"""PR1 contract, frozen comparison replay and fault injection. No LLM calls."""

from __future__ import annotations

import json
import os
import tempfile
from contextlib import closing
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

from pydantic import ValidationError

from backend.app.application import Identity, RequestContext
from backend.app.authorization.core import AuthorizationService, AuthorizationSubject
from backend.app.contracts.ai_ask import AiAskRequest
from backend.app.contracts.indicator_development import (
    AssetMatch,
    DevelopmentPlan,
    FormulaBranch,
    IndicatorDevelopmentRequest,
    IndicatorDevelopmentResult,
)
from backend.app.services.indicator_development import (
    Comparison,
    DevelopmentReview,
    RoleLookup,
)
from backend.app.db.facade import clear_engine_cache, connect_with_profile
from backend.app.migrations.schema import initialize
from backend.app.services.indicator_service import IndicatorNotFoundError, IndicatorService
from demo.seed_sqlite import seed

FIXTURE = json.loads((Path(__file__).parent / "fixtures/indicator_development_final_gate.json").read_text())
EMPTY = RoleLookup("complete")


def review(query, labels, *, target=None, expressions=("a",), read=None, **access):
    operands = {k: {"label": v, "sourceQuote": v} if isinstance(v, str) else v for k, v in labels.items()}
    return DevelopmentReview(
        IndicatorDevelopmentRequest(intent="indicator_development", query=query),
        DevelopmentPlan(target=target or query, operands=operands, expressions=list(expressions)),
        context=access.get("context", RequestContext()),
        authorization=access.get("authorization", AuthorizationService()),
        read_detail=read or {}.__getitem__,
    )


def advice(proposal):
    return {
        proposal["id"]: {
            "kind": {"match": "evaluate_reuse", "conflict": "caliber_differs"}[proposal["relation"]],
            "evidence": {"field": proposal["field"], "quote": proposal["quote"]},
        }
    }


class IndicatorDevelopmentTests(unittest.TestCase):
    def setUp(self):
        profile = patch.dict(os.environ, {"PUBLIC_CATALOG_PROFILE": "strict"})
        profile.start()
        self.addCleanup(profile.stop)

    def test_independent_single_turn_contract(self):
        request = {"intent": "indicator_development", "query": "  test  "}
        self.assertEqual(IndicatorDevelopmentRequest(**request).query, "test")
        with self.assertRaises(ValidationError):
            AiAskRequest(**request)
        for extra in ({"history": []}, {"coverage": "complete"}, {"query": "  "}):
            with self.subTest(extra=extra), self.assertRaises(ValidationError):
                IndicatorDevelopmentRequest(**{**request, **extra})
        with self.assertRaises(ValidationError):
            Comparison.model_validate({"operands": {"a": {"candidate_ids": ["made-up"]}}})

    def test_only_complete_arithmetic_branches_with_grounded_labels(self):
        for expr in ("a / c", "a", "a(b)", "a**b", "1", "a//b", "a; b", "a/1e999+b"):
            with self.subTest(expr=expr), self.assertRaises(ValueError):
                review("甲乙", {"a": "甲", "b": "乙"}, expressions=[expr])
        for item in ("不可见", {"label": "FAKE401", "sourceQuote": "甲"}):
            with self.subTest(item=item), self.assertRaises(ValueError):
                review("甲", {"a": item})
        session = review("甲乙丙", {"a": "甲", "b": "乙", "c": "丙"}, expressions=["(c-a)/b"])
        result = session.publish(session.lookup(), Comparison())
        self.assertEqual(list(result.branches[0].operands), ["c", "a", "b"])
        branch = result.branches[0].model_dump()
        del branch["operands"]["a"]
        with self.assertRaises(ValidationError):
            FormulaBranch.model_validate(branch)
        with self.assertRaises(ValidationError):
            AssetMatch(
                status="NOT_FOUND", coverage="candidates_truncated", candidates=[], suggestion="evaluate_new"
            )

    def test_replay_demo_01_against_current_demo_registration(self):
        record = FIXTURE["demo01"]
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        database = Path(temp.name) / "demo.sqlite"
        config = database.with_suffix(".yaml")
        config.write_text(f"profiles:\n  pr1_demo:\n    type: sqlite\n    database: '{database}'\n")
        self.enterContext(
            patch.dict(os.environ, {"ASSET_DB_PROFILE": "pr1_demo", "ASSET_DB_CONFIG_PATH": str(config)})
        )
        self.addCleanup(clear_engine_cache)
        with closing(connect_with_profile("pr1_demo")) as connection:
            initialize(connection, {"type": "sqlite", "database": str(database)}, "sqlite")
        seed(database)
        catalog = IndicatorService()
        page = catalog.get_indicator_page(page=1, page_size=100)
        self.assertEqual(page["total"], len(page["items"]))
        registered = catalog.get_indicator_detail("ORD00003")
        items = record["proposal"]["items"]
        session = review(
            record["q"],
            {i["key"]: {"label": i["label"], "sourceQuote": i["spans"][0]} for i in items},
            target=record["plan"]["target"],
            expressions=["a/b"],
            read=catalog.get_indicator_detail,
        )
        lookup = session.lookup(
            "complete", {"a": RoleLookup("complete", ("ORD00003",)), "b": EMPTY}, {"a/b": EMPTY}
        )
        branch = session.publish(
            lookup, Comparison(operands={"a": {"advice": advice(items[0]["primary"])}})
        ).branches[0]
        candidate = branch.operands["a"].match.candidates[0]
        self.assertEqual(candidate.registration.citation.asset_id, record["gold"].split("|")[4])
        self.assertEqual(candidate.registration.caliber, registered["caliber"])
        self.assertEqual(candidate.advice.evidence.quote, items[0]["primary"]["quote"])
        self.assertEqual(branch.operands["b"].match.status, "NOT_FOUND")
        self.assertEqual(branch.zeroDenominator.status, "pending")

    def test_historical_v03_keeps_alternative_denominator_and_registered_target_first(self):
        record = FIXTURE["v03"]
        proposal = record["proposal"]
        first, second = proposal["branches"]
        labels = {i["key"]: {"label": i["label"], "sourceQuote": i["spans"][0]} for i in proposal["items"]}
        session = review(
            record["gold"]["q"],
            labels,
            target=proposal["targetName"],
            expressions=[second["expr"], first["expr"]],
            read=record["registrations"].__getitem__,
        )
        lookup = session.lookup(
            "complete",
            {
                k: RoleLookup("complete", (code,))
                for k, code in [("a", "LIB301"), ("b", "LIB302"), ("c", "LIB302")]
            },
            {"a/b": RoleLookup("complete", ("LIB303",)), "a/c": EMPTY},
        )
        roles = {i["key"]: {"advice": advice(i["primary"] or i["related"][0])} for i in proposal["items"]}
        result = session.publish(
            lookup, Comparison(operands=roles, targets={"a/b": {"advice": advice(first["target"])}})
        )
        daily, weekly = result.branches
        self.assertEqual(
            (daily.expression, list(daily.operands), daily.target.status), ("a/b", ["a", "b"], "REGISTERED")
        )
        self.assertEqual(daily.zeroDenominator.parent.asset_id, "LIB303")
        self.assertEqual(daily.zeroDenominator.status, "registered")
        self.assertEqual(
            (weekly.expression, list(weekly.operands), weekly.target.status), ("a/c", ["a", "c"], "NOT_FOUND")
        )
        self.assertEqual(weekly.operands["c"].match.candidates[0].advice.kind, "caliber_differs")
        self.assertEqual(weekly.zeroDenominator.status, "pending")
        self.assertEqual(
            IndicatorDevelopmentResult.model_validate_json(result.model_dump_json(by_alias=True)), result
        )

    def test_final_gate_positive_and_both_negations_retain_real_asset(self):
        for case, expected in zip(
            FIXTURE["boundary"][:3], ["evaluate_reuse", "caliber_differs", "caliber_differs"]
        ):
            with self.subTest(case=case["name"]):
                row, item = case["registration"], case["proposal"]["items"][0]
                session = review(case["q"], {"a": item["label"]}, read={row["id"]: row}.__getitem__)
                result = session.publish(
                    session.lookup("complete", {"a": RoleLookup("complete", (row["id"],))}),
                    Comparison(operands={"a": {"advice": advice(item["primary"])}}),
                )
                match = result.branches[0].operands["a"].match
                self.assertEqual(match.status, "REGISTERED")
                candidate = match.candidates[0]
                self.assertEqual(candidate.registration.citation.asset_id, row["id"])
                self.assertEqual(candidate.advice.kind, expected)
                if expected == "caliber_differs":
                    self.assertIn("北区", candidate.advice.requirement)
                    self.assertEqual(candidate.advice.evidence.quote, row["caliber"])

    def test_formula_reference_binds_the_whole_identifier_inside_the_quote(self):
        row = FIXTURE["boundary"][0]["registration"]
        for code, text, quote, expected in (
            ("N01", "笔数（N01）", "N01", True),
            ("N01", "笔数（N01）", "笔数（N01）", True),
            ("N01", "笔数（N010）", "N01", False),
            ("N01", "笔数（SN01）", "SN01", False),
            ("N01", "笔数（_N01）", "N01", False),
            ("N01", "笔数（9N01）", "N01", False),
            ("N01", "笔数（N01-OLD）", "N01", False),
            ("N01", "笔数（K.N01）", "N01", False),
            ("N01", "笔数（N01_B）", "笔数（N01_B）", False),
            ("N01", "笔数（N01）和备用笔数（N010）", "备用笔数（N010）", False),
            ("编码 N01", "笔数（编码 N01）", "编码 N01", True),
            ("编码 N01", "笔数（编码 N010）", "编码 N01", False),
            ("N01笔数", "SN01笔数", "N01笔数", False),
            ("N01", "N010和N01", "N010和N01", True),
            ("UV 和 UV", "SUV 和 UV 和 UV", "SUV 和 UV 和 UV", True),
            ("笔数", "笔数（N010）", "笔数（N01", False),
            ("笔数", "SN01笔数", "N01笔数", False),
            ("笔数", "笔数（N010）", "笔数", True),
            ("UV", "累计UV", "UV", True),
            ("UV", "累计UV_7D", "UV", False),
        ):
            with self.subTest(code=code, text=text, quote=quote):
                parent = {**row, "id": "R01", "name": "均价", "caliber": f"按实收额除以{text}计算。",
                          "caliberFormula": "SUM(paid) / COUNT(id)"}
                session = review(f"均价，实收额除以{code}。", {"a": "实收额", "b": code},
                                 target="均价", expressions=["a/b"], read={"R01": parent}.__getitem__)
                lookup = session.lookup(operands={"b": RoleLookup("complete", (), ("R01",))})
                proposal = Comparison(operands={"b": {"formula_reference": [{
                    "parent_id": "R01", "part": "denominator", "fragment": "COUNT(id)", "quote": quote,
                }]}})
                leaf = session.publish(lookup, proposal).branches[0].operands["b"]
                self.assertEqual(len(leaf.formula_reference), int(expected))
                if expected:
                    ref, = leaf.formula_reference
                    self.assertEqual((ref.evidence.quote, ref.evidenceOffset), (quote, parent["caliber"].index(quote)))

    def test_parent_evidence_respects_the_code_in_the_source_even_with_a_short_label(self):
        row = FIXTURE["boundary"][0]["registration"]
        source = "笔数（编码 N01）"
        for requirement, left, right, quote, expected in (
            (source, "金额（N010）", "笔数（N01）", "笔数（N01）", True),
            (source, "金额", "笔数（编号 N01）", "笔数（编号 N01）", True),
            (source, "金额", "笔数（N01）", "笔数", False),
            (source, "金额", "笔数（N01-OLD）", "笔数（N01-OLD）", False),
            (source, "金额", "笔数（_N01）", "笔数（_N01）", False),
            (source, "金额（N01）", "笔数（N01）", "笔数（N01）", False),
            (source, "金额", "笔数（N02）及备用量（N01）", "笔数（N02）及备用量（N01）", False),
            ("笔数（编码 N01 或编号 N02）", "金额", "笔数（N01）", "笔数（N01）", False),
            ("本月笔数", "金额", "笔数（N02）", "笔数", True),
        ):
            with self.subTest(requirement=requirement, left=left, right=right, quote=quote):
                parent = {**row, "id": "R01", "name": "均价", "caliber": f"按{left}除以{right}计算。",
                          "caliberFormula": "SUM(paid) / COUNT(id)"}
                session = review(
                    f"均价，金额除以{requirement}。",
                    {"a": "金额", "b": {"label": "笔数", "sourceQuote": requirement}},
                    target="均价", expressions=["a/b"], read={"R01": parent}.__getitem__,
                )
                lookup = session.lookup(operands={"b": RoleLookup("complete", (), ("R01",))})
                proposal = Comparison(operands={"b": {"formula_reference": [{
                    "parent_id": "R01", "part": "denominator", "fragment": "COUNT(id)", "quote": quote,
                }]}})
                leaf = session.publish(lookup, proposal).branches[0].operands["b"]
                self.assertEqual([r.evidence.quote for r in leaf.formula_reference], [quote] if expected else [])

    def test_code_label_does_not_let_an_excerpt_drop_the_explicit_operand_name(self):
        source = "结算笔数 (代码：N01)"
        parent = {**FIXTURE["boundary"][0]["registration"], "id": "R01", "name": "均价",
                  "caliber": "按金额除以结算笔数（N01）计算。", "caliberFormula": "SUM(paid) / COUNT(id)"}
        session = review(
            f"均价，金额除以{source}。", {"a": "金额", "b": {"label": "N01", "sourceQuote": source}},
            target="均价", expressions=["a/b"], read={"R01": parent}.__getitem__,
        )
        lookup = session.lookup(operands={"b": RoleLookup("complete", (), ("R01",))})
        proposal = Comparison(operands={"b": {"formula_reference": [
            {"parent_id": "R01", "part": "denominator", "fragment": "COUNT(id)", "quote": quote}
            for quote in ("N01", "笔数（N01）", "结算笔数（N01）")
        ]}})
        leaf = session.publish(lookup, proposal).branches[0].operands["b"]
        self.assertEqual([r.evidence.quote for r in leaf.formula_reference], ["结算笔数（N01）"])

    def test_final_gate_wrong_side_rejected_and_same_side_bound_with_offsets(self):
        case = FIXTURE["boundary"][3]
        row = case["registration"]
        item = case["proposal"]["items"][0]
        ref = item["formula_reference"][0]
        session = review(case["q"], {"a": item["label"]}, read={row["id"]: row}.__getitem__)
        # Include the model's mistaken parent-as-independent selection as well.
        lookup = session.lookup("complete", {"a": RoleLookup("complete", (row["id"],), (row["id"],))})
        for fragment, part, quote, accepted in (
            (ref["fragment"], ref["part"], ref["evidence"], False),
            (ref["fragment"], "denominator", item["label"], False),
            ("valid_frames", "numerator", item["label"], False),
            (ref["fragment"], "numerator", item["label"], True),
        ):
            with self.subTest(part=part, quote=quote, fragment=fragment):
                proposed = {"parent_id": row["id"], "fragment": fragment, "part": part, "quote": quote}
                leaf = (
                    session.publish(lookup, Comparison(operands={"a": {"formula_reference": [proposed]}}))
                    .branches[0]
                    .operands["a"]
                )
                self.assertEqual(leaf.match.status, "NOT_FOUND")
                self.assertEqual(len(leaf.formula_reference), int(accepted))
                if accepted:
                    binding = leaf.formula_reference[0]
                    self.assertEqual(binding.parent.citation.asset_id, row["id"])
                    self.assertTrue(row["caliberFormula"].startswith(fragment, binding.formulaOffset))
                    self.assertTrue(row["caliber"].startswith(quote, binding.evidenceOffset))

    def test_ratio_is_an_independent_operand_only_when_requested_as_such(self):
        row = FIXTURE["boundary"][3]["registration"]
        for source, expected in [("采集帧数", "UNKNOWN"), ("采样通过率", "REGISTERED")]:
            with self.subTest(source=source):
                session = review(
                    source, {"a": {"label": row["name"], "sourceQuote": source}}, read=lambda _: row
                )
                result = session.publish(
                    session.lookup("complete", {"a": RoleLookup("complete", (row["id"],))}), Comparison()
                )
                self.assertEqual(result.branches[0].operands["a"].match.status, expected)

    def test_both_demo_parent_operands_bind_without_an_independent_registration(self):
        row = next(
            r
            for r in json.loads(
                (Path(__file__).resolve().parents[2] / "demo/datasets/indicators.json").read_text()
            )
            if r["code"] == "FUL00002"
        )
        parent = {**row, "id": row["code"], "status": "enabled"}
        labels = {"a": "在承诺送达时间内完成签收或自提的包裹数", "b": "总签收包裹数"}
        session = review(
            "准时履约率，" + "除以".join(labels.values()),
            labels,
            target="准时履约率",
            expressions=["a/b"],
            read={parent["id"]: parent}.__getitem__,
        )
        lookup = session.lookup(
            "complete",
            {k: RoleLookup("complete", (), (parent["id"],)) for k in labels},
            {"a/b": RoleLookup("complete", (parent["id"],))},
        )
        roles = {}
        for key, part, fragment in [
            ("a", "numerator", "SUM(on_time_count)"),
            ("b", "denominator", "NULLIF(SUM(delivered_package_count), 0)"),
        ]:
            roles[key] = {
                "formula_reference": [
                    {"parent_id": parent["id"], "fragment": fragment, "part": part, "quote": labels[key]}
                ]
            }
        branch = session.publish(lookup, Comparison(operands=roles)).branches[0]
        self.assertEqual(branch.target.candidates[0].registration.name, "准时履约率")
        for key, leaf in branch.operands.items():
            self.assertEqual((leaf.match.status, leaf.match.candidates), ("NOT_FOUND", []))
            self.assertEqual(leaf.formula_reference[0].evidence.quote, labels[key])

    def test_negative_claim_needs_complete_directory_and_role(self):
        session = review("甲乙", {"a": "甲", "b": "乙"}, expressions=["a/b"])
        for reason in (
            "candidates_truncated",
            "retrieval_failed",
            "catalog_incomplete",
            "insufficient_evidence",
        ):
            for directory in ("complete", reason):
                with self.subTest(reason=reason, directory=directory):
                    lookup = session.lookup(directory, {"a": EMPTY, "b": RoleLookup(reason)}, {"a/b": EMPTY})
                    branch = session.publish(lookup, Comparison()).branches[0]
                    self.assertEqual(
                        branch.operands["a"].match.status,
                        "NOT_FOUND" if directory == "complete" else "UNKNOWN",
                    )
                    self.assertEqual(branch.operands["b"].match.status, "UNKNOWN")
                    self.assertIsNone(branch.operands["b"].match.suggestion)
        branch = session.publish(session.lookup("complete"), Comparison()).branches[0]
        self.assertEqual((branch.target.status, branch.operands["a"].match.status), ("UNKNOWN", "UNKNOWN"))

    def payment_count_proposal(self):
        count = {**FIXTURE["boundary"][0]["registration"], "id": "N01", "name": "笔数",
                 "caliber": "N01 按支付编号去重，不含作废订单。", "caliberFormula": "COUNT(payment_id)"}
        proposal = {"advice": {"N01": {
            "kind": "evaluate_reuse", "evidence": {"field": "caliber", "quote": count["caliber"]},
        }}}
        return count, proposal

    def test_reuse_advice_requires_an_intact_code_in_the_registered_excerpt(self):
        for caliber, quote, expected, keep in (
            ("与 N010 分开统计。", "N01", "confirm_conditions", False),
            ("与 N010 分开统计。", "与 N010 分开统计。", "confirm_conditions", True),
            ("与 N010 分开统计。N01 按支付编号去重。", "N01", "evaluate_reuse", True),
        ):
            with self.subTest(caliber=caliber, quote=quote):
                row, proposal = self.payment_count_proposal()
                row["caliber"] = caliber
                proposal["advice"]["N01"]["evidence"]["quote"] = quote
                session = review("单笔均价，实收额除以 N01", {"a": "实收额", "b": "N01"},
                                 target="单笔均价", expressions=("a/b",), read={"N01": row}.__getitem__)
                lookup = session.lookup("complete", {"b": RoleLookup("complete", ("N01",))})
                branch, = session.publish(lookup, Comparison(operands={"b": proposal})).branches
                candidate, = branch.operands["b"].match.candidates
                self.assertEqual(candidate.registration.citation.asset_id, "N01")
                self.assertEqual(candidate.advice.kind, expected)
                evidence = candidate.advice.evidence
                self.assertEqual(evidence.quote if evidence else None, quote if keep else None)

    def test_another_operands_code_cannot_establish_a_match_or_absence(self):
        count, proposal = self.payment_count_proposal()
        for excerpt in ("M01", "金额", "编号：M01", "N01-VOID", "金额（编码 N01.2）"):
            session = review(
                f"单笔均价，{excerpt} 除以 N01",
                {"a": {"label": "N01", "sourceQuote": excerpt}, "b": "N01"},
                target="单笔均价", expressions=("a/b",), read={"N01": count}.__getitem__,
            )
            valid = RoleLookup("complete", ("N01",))
            for scope in (valid, EMPTY, RoleLookup("candidates_truncated", ("N01",), truncated=True)):
                with self.subTest(excerpt=excerpt, scope=scope):
                    lookup = session.lookup("complete", {"a": scope, "b": valid})
                    advice = {"a": proposal} if scope.candidate_ids else {}
                    branch, = session.publish(lookup, Comparison(operands=advice)).branches
                    first, second = branch.operands["a"], branch.operands["b"]
                    self.assertEqual((first.match.status, first.match.candidates), ("UNKNOWN", []))
                    self.assertIsNone(first.match.suggestion)
                    self.assertEqual((first.label, first.requirement), (excerpt, excerpt))
                    self.assertEqual(first.match.search.truncated, scope.truncated)
                    self.assertEqual(first.match.search.role, scope.coverage)
                    self.assertEqual(second.match.status, "REGISTERED")
                    self.assertEqual(second.sourceOffset, len(f"单笔均价，{excerpt} 除以 "))
                    self.assertEqual(second.match.candidates[0].registration.citation.asset_id, "N01")

    def test_misplaced_code_cannot_hide_the_actual_operands_condition(self):
        count, proposal = self.payment_count_proposal()
        for subject, expected in (("N01", "caliber_differs"), ("M01", "evaluate_reuse")):
            with self.subTest(subject=subject):
                session = review(
                    f"单笔均价，M01 除以 N01。{subject}必须包含作废订单。",
                    {"a": {"label": "N01", "sourceQuote": "M01"}, "b": "N01"},
                    target="单笔均价", expressions=("a/b",), read={"N01": count}.__getitem__,
                )
                scope = RoleLookup("complete", ("N01",))
                lookup = session.lookup("complete", {"a": scope, "b": scope})
                branch, = session.publish(lookup, Comparison(operands={"b": proposal})).branches
                candidate, = branch.operands["b"].match.candidates
                self.assertEqual(candidate.advice.kind, expected)
                self.assertEqual(branch.operands["a"].match.status, "UNKNOWN")

    def test_code_like_name_and_sentence_period_preserve_only_the_requested_identity(self):
        base = {**FIXTURE["boundary"][0]["registration"], "caliberFormula": "COUNT(visitor_id)"}
        rows = {
            "M01": {**base, "id": "M01", "name": "UV_7D"},
            "UV_7D": {**base, "id": "UV_7D", "name": "其他登记"},
            "N01": {**base, "id": "N01", "name": "当天人数"},
        }
        for label, source, expected in (
            ("UV_7D", "UV_7D（编码 M01）", "M01"),
            ("UV_7D", "UV_7D（编码 N01）", None),
            ("N01", "编码 N01.", "N01"),
            ("N01", "N01.", "N01"),
            ("N01", "编码 N01.2.", None),
        ):
            with self.subTest(source=source):
                session = review(
                    f"对照{label}，核对{source}", {"a": {"label": label, "sourceQuote": source}},
                    target="对照", read=rows.__getitem__,
                )
                lookup = session.lookup("complete", {"a": RoleLookup("complete", tuple(rows))})
                leaf = session.publish(lookup, Comparison()).branches[0].operands["a"]
                self.assertEqual(leaf.match.status, "REGISTERED" if expected else "UNKNOWN")
                self.assertEqual([c.registration.citation.asset_id for c in leaf.match.candidates],
                                 [expected] if expected else [])
                self.assertEqual(leaf.label, label if expected else source)

    def test_out_of_role_and_fabricated_ids_never_cause_reads_or_echo(self):
        row = FIXTURE["boundary"][0]["registration"]
        read = Mock(return_value=row)
        session = review("甲乙", {"a": "甲", "b": "乙"}, expressions=["a/b"], read=read)
        lookup = session.lookup("complete", {"a": EMPTY, "b": RoleLookup("complete", (row["id"],))})
        proposal = {"kind": "evaluate_reuse", "evidence": {"field": "caliber", "quote": "hidden diagnostic"}}
        result = session.publish(
            lookup,
            Comparison(
                operands={
                    "a": {"advice": {"FAKE401": proposal, row["id"]: proposal}},
                    "b": {"advice": {row["id"]: proposal}},
                }
            ),
        )
        read.assert_called_once_with(row["id"])
        self.assertEqual(result.branches[0].operands["a"].match.status, "UNKNOWN")
        candidate = result.branches[0].operands["b"].match.candidates[0]
        self.assertEqual(candidate.advice.kind, "confirm_conditions")
        self.assertIsNone(candidate.advice.evidence)
        for secret in ("FAKE401", "hidden diagnostic"):
            self.assertNotIn(secret, result.model_dump_json())

    def test_partial_revocation_missing_mismatched_id_and_detail_timeout(self):
        valid = FIXTURE["boundary"][0]["registration"]
        results = []
        for missing in (
            IndicatorNotFoundError("secret"),
            PermissionError("secret"),
            TimeoutError("secret"),
            {"id": "swapped", "name": "secret"},
        ):

            def read(code):
                if code == valid["id"]:
                    return valid
                if isinstance(missing, Exception):
                    raise missing
                return missing

            session = review("甲乙", {"a": "甲", "b": "乙"}, expressions=["a/b"], read=read)
            mixed = RoleLookup("complete", (valid["id"], "HIDDEN_KEY"))
            lookup = session.lookup("complete", {"a": mixed, "b": RoleLookup("complete", ("HIDDEN_KEY",))})
            result = session.publish(lookup, Comparison())
            retained = result.branches[0].operands["a"].match
            self.assertEqual((retained.status, retained.coverage), ("REGISTERED", "verification_incomplete"))
            self.assertEqual(result.branches[0].operands["b"].match.status, "UNKNOWN")
            payload = result.model_dump(mode="json")
            del payload["branches"][0]["operands"]["a"]["match"]["candidates"][0]["registration"][
                "verifiedAt"
            ]
            results.append(json.dumps(payload))
        self.assertEqual(len(set(results)), 1)
        for secret in ("secret", "swapped", "HIDDEN_KEY"):
            self.assertNotIn(secret, results[0])

    def test_guest_denial_and_signed_principal_revoked_during_read(self):
        row = FIXTURE["boundary"][0]["registration"]
        scopes = {"a": RoleLookup("complete", (row["id"],))}
        with patch.dict(os.environ, {"PUBLIC_CATALOG_PROFILE": "disabled"}):
            read = Mock()
            guest = review("甲", {"a": "甲"}, read=read)
            lookup = guest.lookup("complete", scopes)
            denied = guest.publish(lookup, Comparison())
            read.assert_not_called()
        repository = Mock()
        repository.get_subject.return_value = AuthorizationSubject("user", "admin")
        repository.get_permissions.return_value = ()

        def revoke(code):
            repository.get_subject.return_value = None
            return row

        session = review(
            "甲",
            {"a": "甲"},
            read=revoke,
            context=RequestContext(identity=Identity("admin", "user")),
            authorization=AuthorizationService(repository),
        )
        with self.assertRaisesRegex(ValueError, "different development request"):
            session.publish(lookup, Comparison())
        self.assertEqual(
            session.publish(session.lookup("complete", scopes), Comparison()).model_dump_json(),
            denied.model_dump_json(),
        )
        self.assertNotIn(row["id"], denied.model_dump_json())

    def test_zero_rules_distinguish_new_target_registered_conflict_and_ambiguous_request(self):
        row = FIXTURE["boundary"][3]["registration"]
        for tail, target, expected in [
            ("", EMPTY, "pending"),
            ("，要求分母为零时返回0", EMPTY, "user_specified"),
            ("，不要求分母为零时返回0", EMPTY, "pending"),
            ("，要求分母为零时返回0", RoleLookup("complete", (row["id"],)), "conflict"),
        ]:
            session = review("甲乙" + tail, {"a": "甲", "b": "乙"}, expressions=["a/b"], read=lambda _: row)
            result = session.publish(
                session.lookup("complete", {}, {"a/b": target}),
                Comparison(),
            )
            self.assertEqual(result.branches[0].zeroDenominator.status, expected)
        session = review("甲", {"a": "甲"}, expressions=["a/5"])
        constant = session.publish(session.lookup(), Comparison())
        self.assertEqual(constant.branches[0].zeroDenominator.status, "not_applicable")

    def test_zero_policy_preserves_condition_action_commas_in_query_and_registration(self):
        chinese_zero = "分母为零时，返回0"
        ascii_zero = "分母为零时, 返回0"
        plain_zero = "分母为零时返回0"
        chinese_null = "分母为零时，返回NULL"
        ascii_null = "分母等于0时, 取空值"
        # The registered formula has no NULLIF fallback: each assertion exercises
        # the text parser, including the exact evidence returned to the client.
        cases = [
            ("仅限有效记录", None, "pending", None, None),
            ("未指定", chinese_null, "registered", None, chinese_null),
            (plain_zero, chinese_null, "conflict", plain_zero, chinese_null),
            (chinese_null, ascii_zero, "conflict", chinese_null, ascii_zero),
            (ascii_zero, chinese_zero, "registered", ascii_zero, chinese_zero),
            (
                "按日统计,我要求" + chinese_zero + "，剔除补录",
                "按日汇总，" + ascii_null + ",仅限有效记录",
                "conflict",
                chinese_zero,
                ascii_null,
            ),
            ("不要求" + chinese_zero, None, "pending", None, None),
            ("分母为零时，剔除补录，返回0", None, "pending", None, None),
        ]
        for rule in (chinese_zero, ascii_zero, plain_zero, chinese_null, ascii_null):
            cases.extend(
                [(rule, None, "user_specified", rule, None), ("按日统计", rule, "registered", None, rule)]
            )
        source = FIXTURE["boundary"][3]["registration"]
        for query, caliber, status, user_quote, registered_quote in cases:
            with self.subTest(query=query, caliber=caliber):
                row = {
                    **source,
                    "caliber": caliber,
                    "caliberFormula": "SUM(valid_frames) / SUM(total_frames)",
                }
                session = review(
                    "甲除以乙，" + query + "。",
                    {"a": "甲", "b": "乙"},
                    expressions=["a/b"],
                    read={row["id"]: row}.__getitem__,
                )
                target = EMPTY if caliber is None else RoleLookup("complete", (row["id"],))
                result = session.publish(session.lookup("complete", {}, {"a/b": target}), Comparison())
                zero = result.branches[0].zeroDenominator
                self.assertEqual(zero.status, status)
                self.assertEqual(zero.userRequirement, user_quote)
                self.assertEqual(
                    zero.registeredEvidence.quote if zero.registeredEvidence else None, registered_quote
                )

    def test_comma_policy_respects_formula_branch_scope(self):
        query = "甲、乙和丙按日统计，a/b 分母为零时, 返回0，排除空值"
        session = review(query, {"a": "甲", "b": "乙", "c": "丙"}, expressions=["a/b", "a/c"])
        first, second = session.publish(session.lookup(), Comparison()).branches
        self.assertEqual(first.zeroDenominator.status, "user_specified")
        self.assertEqual(first.zeroDenominator.userRequirement, "分母为零时, 返回0")
        self.assertEqual(second.zeroDenominator.status, "pending")

    def test_denominator_requires_both_pools_and_a_unique_explicit_binding(self):
        base = FIXTURE["boundary"][0]["registration"]
        parent = {**base, "id": "R01", "name": "单笔均价", "caliber": "按实收额除以笔数（N01）计算。",
                  "caliberFormula": "SUM(received) / NULLIF(COUNT(payment_id), 0)"}
        count = {**base, "id": "N01", "name": "笔数", "caliber": "当日收款笔数。", "caliberFormula": "COUNT(payment_id)"}
        rows = {"R01": parent, "N01": count, "N02": {**count, "id": "N02"}}
        read = Mock(side_effect=rows.__getitem__)
        query = "设计单笔均价，用实收额除以笔数。"

        def denominator(*, target_pool=("R01",), candidates=("N01",), parents=("R01",),
                        expressions=("a/b",), comparison=None, source="笔数"):
            session = review(
                query, {"a": "实收额", "b": {"label": "笔数", "sourceQuote": source}},
                target="单笔均价", expressions=expressions, read=read,
            )
            scope = RoleLookup("candidates_truncated", candidates, parents, truncated=True)
            lookup = session.lookup(operands={"b": scope}, target_pool=target_pool)
            return session.publish(lookup, comparison or Comparison()).branches[0].operands["b"]

        bound = denominator()
        self.assertEqual(bound.match.coverage, "candidates_truncated")
        self.assertEqual([r.evidence.quote for r in bound.formula_reference], ["笔数（N01）"])
        # Already proposed and verified on this side: display only once.
        proposal = Comparison(operands={"b": {"formula_reference": [{
            "parent_id": "R01", "part": "denominator", "quote": "笔数",
            "fragment": "NULLIF(COUNT(payment_id), 0)",
        }]}})
        self.assertEqual(len(denominator(comparison=proposal).formula_reference), 1)
        for options in (
            {"target_pool": ("UNRELATED",)}, {"parents": ()}, {"candidates": ()},
            {"candidates": ("N01", "N02")}, {"candidates": ("N02",)}, {"source": "除以笔数"},
            {"expressions": ("b/a",)}, {"expressions": ("a/(b+1)",)}, {"expressions": ("a*b",)},
        ):
            with self.subTest(options=options):
                self.assertFalse(denominator(**options).formula_reference)
        self.assertNotIn("UNRELATED", str(read.call_args_list))
        for text in (
            "按实收额除以笔数计算。", "按实收额除以订单笔数（N01）计算。",
            "按笔数（N01）除以实收额计算。", "按实收额除以笔数（N01）计算？",
            "按实收额（N01）除以笔数（N01）计算。",
            "按实收额除以笔数（N01）或者人数（N02）计算。", "不按实收额除以笔数（N01）计算。",
        ):
            with self.subTest(text=text):
                rows["R01"] = {**parent, "caliber": text}
                self.assertFalse(denominator().formula_reference)

    def test_denominator_identity_must_be_explicit_in_both_question_and_registration(self):
        base = FIXTURE["boundary"][0]["registration"]
        rows = {
            "R01": {**base, "id": "R01", "name": "均价", "caliber": "按实收额（N010）除以笔数（N01）计算。",
                    "caliberFormula": "SUM(received) / COUNT(payment_id)"},
            "N01": {**base, "id": "N01", "name": "笔数", "caliberFormula": "COUNT(payment_id)"},
        }
        for label, source, expected in (
            ("N01", "N01", True),
            ("笔数(编号:N01)", "笔数(编号:N01)", True),
            ("N01", "本月N01", False),
            ("本月笔数", "本月笔数", False),
            ("笔数（编码 N02）", "笔数（编码 N02）", False),
            ("金额（编码 N01）", "金额（编码 N01）", False),
        ):
            with self.subTest(label=label, source=source):
                session = review(
                    f"均价，实收额除以{source}。", {"a": "实收额", "b": {"label": label, "sourceQuote": source}},
                    target="均价", expressions=["a/b", "b/a", "a/(b+1)"], read=rows.__getitem__,
                )
                scope = RoleLookup("candidates_truncated", ("N01",), ("R01",), truncated=True)
                lookup = session.lookup(operands={"b": scope}, target_pool=("R01",))
                result = session.publish(lookup, Comparison())
                self.assertEqual(
                    [bool(b.operands["b"].formula_reference) for b in result.branches], [expected, False, False]
                )

    def test_scoped_exclusions_do_not_override_another_operand_or_the_target(self):
        base = FIXTURE["boundary"][0]["registration"]
        north = {**base, "id": "N01", "name": "北区订单数", "caliber": "北区订单数，覆盖北区，含补录"}
        south = {**base, "id": "S01", "name": "南区订单数", "caliber": "南区订单数，含北区补录"}
        target = {**base, "id": "T01", "name": "跨区比率", "caliber": "跨区比率，覆盖北区与南区，含补录"}
        for row in (north, south, target):
            row["caliber"] += "，不含作废订单。"
        rows = {r["id"]: r for r in (north, south, target)}

        def suggestion(row):
            return {
                "advice": {
                    row["id"]: {
                        "kind": "evaluate_reuse",
                        "evidence": {"field": "caliber", "quote": row["caliber"]},
                    }
                }
            }

        for scope, condition, first, second in [
            ("分母", "不含北区", "b", "a"),
            ("分子", "不含北区", "a", "b"),
            ("目标指标", "不含北区", "target", "target"),
            ("北区订单数", "不含补录", "a", "a"),
            ("分母：", "不含北区", "b", "a"),
            ("分母: ", "不含北区", "b", "a"),
            ("a/b 分子 ： ", "排除北区", "a", None),
            ("b/a 北区订单数:", "补录不计入", None, "a"),
            ("北区订单数：", "不含补录", "a", "a"),
            ("分母：", "不含北区？", None, None),
            ("分母: ", "是否排除北区", None, None),
            ("北区订单数：", "并非不含补录", None, None),
            ("a/b 分母：", "必须纳入作废订单", "b", None),
            ("北区订单数: ", "必须计入作废订单", "a", "a"),
            ("分子 ：", "必须包含作废订单？", None, None),
            ("a/b 分母", "不含北区", "b", None),
            ("a/b 分母", "必须排除北区", "b", None),
            ("b / a：分子", "不含北区", None, "b"),
            ("b/a 北区订单数", "不含补录", None, "a"),
            ("a/b 分母", "不含北区？", None, None),
            ("b/a 分子", "排除北区 ?", None, None),
            ("北区订单数", "不计入补录？", None, None),
            ("分母", "北区一概不算？", None, None),
            ("分母", "是否排除北区", None, None),
            ("分母", "并非不含北区", None, None),
            ("a/b 分母不含北区？b/a 分母", "不含北区", None, "a"),
            ("分子", "必须包含作废订单", "a", "b"),
            ("分母", "必须计入作废订单", "b", "a"),
            ("a/b 分母", "必须纳入作废订单", "b", None),
            ("b / a：目标指标", "必须包含作废订单", None, "target"),
            ("北区订单数", "必须包含作废订单", "a", "a"),
            ("北区订单数", "并非必须包含作废订单", None, None),
            ("分母", "必须包含作废订单明细", None, None),
            ("分母", "必须包含订单", None, None),
            ("分母", "是否必须包含作废订单", None, None),
            ("分母", "必须包含作废订单？", None, None),
            ("分子", "必须计入作废订单 ?", None, None),
            ("北区订单数", "必须纳入作废订单?", None, None),
            ("a/b 目标", "必须包含作废订单？", None, None),
            ("a/b 分母必须包含作废订单？b/a 分母", "必须包含作废订单", None, "a"),
        ]:
            with self.subTest(scope=scope, condition=condition):
                query = "跨区比率，北区订单数除以南区订单数，" + scope + condition
                session = review(
                    query,
                    {"a": north["name"], "b": south["name"]},
                    target=target["name"],
                    expressions=["a/b", "b/a"],
                    read=rows.__getitem__,
                )
                lookup = session.lookup(
                    "complete",
                    {"a": RoleLookup("complete", ("N01",)), "b": RoleLookup("complete", ("S01",))},
                    {e: RoleLookup("complete", ("T01",)) for e in session.plan.expressions},
                )
                results = session.publish(
                    lookup,
                    Comparison(
                        operands={"a": suggestion(north), "b": suggestion(south)},
                        targets={e: suggestion(target) for e in session.plan.expressions},
                    ),
                )
                for branch in results.branches:
                    expected = first if branch.expression == "a/b" else second
                    matches = {key: item.match for key, item in branch.operands.items()}
                    for key, match in {**matches, "target": branch.target}.items():
                        candidate = match.candidates[0]
                        if key == expected:
                            self.assertEqual(candidate.advice.kind, "caliber_differs")
                            self.assertIn(condition, candidate.advice.requirement)
                            self.assertEqual("caliber", candidate.advice.evidence.field)
                            self.assertEqual(candidate.registration.caliber, candidate.advice.evidence.quote)
                        else:
                            self.assertEqual(candidate.advice.kind, "evaluate_reuse")
                            self.assertEqual(candidate.advice.requirement, candidate.registration.name)

    def test_registered_suffix_exclusion_matches_the_requested_exclusion(self):
        row = FIXTURE["v03"]["registrations"]["LIB301"]
        label = "成功借出的册次"
        query = label + "，不含续借与预约"
        session = review(query, {"a": label}, read={row["id"]: row}.__getitem__)
        proposed = Comparison(
            operands={
                "a": {
                    "advice": {
                        row["id"]: {
                            "kind": "evaluate_reuse",
                            "evidence": {"field": "caliber", "quote": row["caliber"]},
                        }
                    }
                }
            }
        )
        leaf = (
            session.publish(session.lookup("complete", {"a": RoleLookup("complete", (row["id"],))}), proposed)
            .branches[0]
            .operands["a"]
        )
        self.assertEqual(leaf.match.candidates[0].advice.kind, "evaluate_reuse")
        self.assertIn("续借与预约不计入", leaf.match.candidates[0].advice.evidence.quote)
