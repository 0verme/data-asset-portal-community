"""Selection, registered edges and downstream regression, without any network model."""
import asyncio
import json
import random
import sqlite3
import unittest
from contextlib import closing
from pathlib import Path
from unittest.mock import Mock, patch

from fastapi.testclient import TestClient

from backend.app.application import Identity
from backend.app.contracts.ai_ask import AiAskCandidate
from backend.app.contracts.catalog_candidate import IndicatorRegistration
from backend.app.contracts.rag_search import RagRecommendation, RagRecommendationsResponse
from backend.app.db.facade import get_db_profile
from backend.app.fastapi_app import create_fastapi_app
from backend.app.services.ai_ask_service import AIAskService, assets_service, local_retrieval_provider, report_service
from backend.app.services.answer_evidence import AnswerScope, RegisteredEdges, answer_scope, identity, select_evidence
from backend.app.services.field_question import field_question
from backend.app.services.indicator_answer import indicator_probe_terms
from backend.app.services.retrieval_provider import LocalSearchProvider, ModeAwareRetrievalProvider
from backend.tests.recorded_local_handoff import recorded_local_inputs
from scripts.retail_eval.answer_replay import DUAL, RecordedSelector, replay_answers, semantic_checks
from scripts.retail_eval.fixtures import sqlite_catalog
from scripts.retail_eval.scoring import parse_sse


def claim(key="e1", role="direct", **extra):
    return {"candidateKey": key, "relevance": role, **extra}


def output(*claims):
    return json.dumps({"questionType": "general", "claims": list(claims)})


class EvidenceTests(unittest.TestCase):
    def setUp(self):
        rng = random.Random(704)
        self.parent, self.left, self.right, self.other = rng.sample(range(200, 99000), 4)
        self.report, self.metric = (prefix + str(rng.randrange(900000)) for prefix in ("OBS_", "SENSOR_"))
        def candidate(kind, code, **kwargs):
            return AiAskCandidate(assetType=kind, assetId=code, matchReason="授权观测目录", **kwargs)
        self.r = candidate("report", self.report, name=self.report, displayName="设备校准月报")
        self.m = candidate("indicator", self.metric, name=self.metric, displayName="标定温度")
        self.t = candidate("table", self.parent, tableName="SENSOR_LOG")
        self.a = candidate("field", self.parent, fieldId=self.left, tableName="SENSOR_LOG", fieldName="dry_temp")
        self.b = candidate("field", self.parent, fieldId=self.right, tableName="SENSOR_LOG", fieldName="wet_temp")
        self.homonym = self.a.model_copy(update={"asset_id": self.other, "field_id": self.right+1,
                                                  "table_name": "DEVICE_RAW"})
        self.nodes = [self.r, self.m, self.t, self.a, self.b, self.homonym]
        self.query = f"从 {self.report} 的 {self.metric} 追溯来源表和结果字段。"

    def test_unnamed_business_objects_are_not_bound_by_position(self):
        for kind, label in (("api", "接口"), ("report", "报表")):
            options = [AiAskCandidate(assetId=name, name=name, assetType=kind, displayName=title,
                                      matchReason="共享关键词")
                       for name, title in (("CAL_1", "设备汇总"), ("CAL_2", "设备校准"))]
            for nodes in (options, options[::-1]):
                with self.subTest(kind=kind, first=nodes[0].name):
                    query = f"查询设备该用哪个{label}？"
                    self.assertFalse(answer_scope(query, nodes, RegisteredEdges()).allowed)
                    self.assertEqual([options[1]], answer_scope(f"CAL_2 {label}在哪里？", nodes,
                                                               RegisteredEdges()).required)

    def test_named_parent_cannot_be_dropped_when_only_a_different_field_is_visible(self):
        field = self.a.model_copy(update={"table_name": "sensors", "field_name": "reading",
                                          "name": "reading", "field_description": "测量值"})
        for parent in ("unlisted", "calibration", "samples"):
            with self.subTest(parent=parent):
                q = f"{parent} 表的 reading 字段是什么意思？"
                self.assertFalse(answer_scope(q, [field], RegisteredEdges()).allowed)
                self.assertFalse(answer_scope(q, [field, self.t], RegisteredEdges()).allowed)
        valid = answer_scope("sensors 表的 reading 字段是什么意思？", [field], RegisteredEdges())
        self.assertEqual([field], valid.required)

    def test_field_quantity_is_distinct_from_a_registered_label_or_field_list(self):
        column = self.a.model_copy(update={"display_name": "字段总数", "field_display_name": "字段总数"})
        for query in ("字段总数", "字段总数的含义", "字段总数在哪里？", "SENSOR_LOG 中哪个字段表示字段总数？",
                      "请说明 SENSOR_LOG 的字段总数的业务定义。", "请确认字段总数在哪张表？",
                      "SENSOR_LOG 有哪几个字段？", "SENSOR_LOG 包含哪几列？"):
            with self.subTest(query=query):
                scope = answer_scope(query, [self.t, column], RegisteredEdges())
                self.assertTrue(scope.allowed)
        for query in ("字段总数是什么意思？", "解释 SENSOR_LOG 的字段总数", "字段总数在哪个表中？"):
            with self.subTest(query=query):
                scope = answer_scope(query, [self.t, column], RegisteredEdges())
                self.assertIn(column, scope.allowed)
                self.assertFalse(scope.gap)
        for query in ("SENSOR_LOG 的字段总数是多少？", "SENSOR_LOG 的字段总数", "SENSOR_LOG.dry_temp 所在表有几列？",
                      "请确认 SENSOR_LOG 的字段总数。", "请告诉我 SENSOR_LOG 的字段总数。",
                      "按原有口径确认 SENSOR_LOG 的字段总数。", "按定义确认 SENSOR_LOG 的字段总数。",
                      "字段总数在哪里？请确认 SENSOR_LOG 的字段总数。",
                      "请解释 SENSOR_LOG 的字段总数是多少？", "字段总数是什么意思，整表有几个字段？",
                      "SENSOR_LOG 的字段总数（含隐藏字段）", "字段总数在哪张表，该表有几列？",
                      "字段总数所在的表有几列？", "SENSOR_LOG 有哪几个字段，一共有几列？"):
            with self.subTest(query=query):
                scope = answer_scope(query, [self.t, column], RegisteredEdges())
                self.assertFalse(scope.allowed)
                self.assertIn("字段总数", scope.gap)
        for label in ("字段", "总数", "数量"):
            other = self.a.model_copy(update={"display_name": label})
            self.assertFalse(answer_scope("SENSOR_LOG 的字段总数", [other], RegisteredEdges()).allowed)

    def test_projected_registration_result_and_parent_are_all_required(self):
        report = {"code": self.report, "relatedIndicators": [{"indicatorId": self.metric, "availability": "available"}]}
        source = {"availability": "available", "assetId": self.parent, "fieldId": self.left}
        metric = {"id": self.metric, "sources": [source], "sourceAssetId": self.parent, "resultFieldId": self.left}
        for fault in ("none", "wrong_report", "wrong_source", "wrong_result", "hidden_field", "missing_detail"):
            with self.subTest(fault=fault):
                details = {"report": report, "indicator": metric}
                nodes = self.nodes
                if fault == "wrong_report":
                    details["report"] = dict(report, relatedIndicators=[{"indicatorId": "OTHER", "availability": "available"}])
                if fault == "wrong_source":
                    details["indicator"] = dict(metric, sources=[dict(source, assetId=self.other)])
                if fault == "wrong_result":
                    details["indicator"] = dict(metric, resultFieldId=self.right)
                if fault == "hidden_field":
                    details["indicator"] = dict(metric, sources=[dict(source, availability="unknown")])
                if fault == "missing_detail":
                    nodes = [c for c in nodes if c is not self.a]
                provider = LocalSearchProvider(Mock(), Mock(), detail_loaders={
                    "report": lambda _: details["report"], "indicator": lambda _: details["indicator"]})
                edges = RegisteredEdges()
                ids = {(c.asset_type, c.asset_id, c.field_id) for c in nodes}
                for c in (self.m, self.r):
                    provider.verify_candidate_detail(c.asset_type, c.asset_id, profile="strict", edges=edges,
                                                     verified_targets=ids)
                scope = answer_scope(self.query, nodes, edges)
                if fault == "none":
                    self.assertEqual([self.r, self.m, self.t, self.a], scope.required)
                    self.assertIn("SENSOR_LOG.dry_temp", scope.relation)
                    self.assertNotIn("wet_temp", scope.relation)
                else:
                    self.assertTrue(scope.gap)
                    self.assertEqual([], scope.allowed)

    def test_registered_path_must_cover_named_table_and_field(self):
        edges = RegisteredEdges(
            report_indicators={(self.report, self.metric)},
            source_tables={(self.metric, self.parent)},
            result_fields={(self.metric, self.parent, self.left)},
        )
        result = self.a.model_copy(update={"display_name": "干球温度", "table_display_name": "设备观测记录"})
        peer = self.b.model_copy(update={"display_name": "未标定温度"})
        other = self.homonym.model_copy(update={"table_display_name": "原始记录"})
        # Both parents come from verified fields. The metric's name is only
        # a suffix of the conflicting field name.
        candidates = [self.r, self.m, result, peer, other]
        prefix = f"从 {self.report} 的 {self.metric} 追溯"
        for target in ("来源表「原始记录」和结果字段", "来源表和结果字段未标定温度",
                       "来源表和结果字段 dry_temp 及未标定温度", "来源表 SENSOR_LOG 和原始记录"):
            with self.subTest(target=target):
                scope = answer_scope(prefix + target, candidates, edges)
                self.assertEqual("trace", scope.intent)
                self.assertTrue(scope.gap)
                self.assertFalse(scope.allowed or scope.required or scope.relation)

        # The request for a source table or result field does not name
        # every column whose title is part of those role words.
        for label in ("来源", "来源表", "表", "字段", "结果"):
            column = peer.model_copy(update={"display_name": label})
            for query in (self.query, "请问" + self.query, prefix + "来源表「设备观测记录」和结果字段"):
                with self.subTest(label=label, query=query):
                    scope = answer_scope(query, [self.r, self.m, result, column], edges)
                    self.assertIn(result, scope.required)
                    self.assertNotIn(column, scope.allowed)
            with self.subTest(quoted=label):
                named = prefix + f"来源表和结果字段「 {label} 」"
                self.assertFalse(answer_scope(named, [self.r, self.m, result, column], edges).allowed)

        # A role can span several words. Quotes still name the whole title.
        for label, roles in (("source table", "source table and result field"),
                             ("Result Field", "source table and result field"),
                             ("来源表和结果字段", "来源表和结果字段")):
            with self.subTest(phrase=label):
                column = peer.model_copy(update={"display_name": label})
                nodes = [self.r, self.m, result, column]
                query = f"{prefix} {roles}"
                self.assertIn(result, answer_scope(query, nodes, edges).required)
                self.assertFalse(answer_scope(f'{query} "{label}"', nodes, edges).allowed)

        # A shorter title inside the requested parent is not a second target.
        short = other.model_copy(update={"table_display_name": "观测记录"})
        query = prefix + "来源表「设备观测记录」和结果字段干球温度"
        scope = answer_scope(query, [*candidates[:-1], short], edges)
        self.assertEqual([identity(c) for c in (self.r, self.m, self.t, self.a)],
                         [identity(c) for c in scope.required])
        self.assertFalse(scope.gap)
        self.assertIn("SENSOR_LOG.dry_temp", scope.relation)

        # A title cannot promote one of several registered paths.
        edges.source_tables.add((self.metric, self.other))
        edges.result_fields.add((self.metric, self.other, other.field_id))
        self.assertFalse(answer_scope(query, candidates, edges).allowed)

    def test_trace_displays_registered_identifiers_literally(self):
        report, metric = f"_{self.report}_", f"_{self.metric}_"
        r = self.r.model_copy(update={"name": report, "asset_id": report})
        m = self.m.model_copy(update={"name": metric, "asset_id": metric})
        field = self.a.model_copy(update={
            "table_name": "_SENSOR_LOG_", "field_name": "__temperature__", "name": "__temperature__",
        })
        other = self.b.model_copy(update={
            "table_name": field.table_name, "field_name": "temperature", "name": "temperature",
        })
        edges = RegisteredEdges(
            report_indicators={(report, metric)}, source_tables={(metric, self.parent)},
            result_fields={(metric, self.parent, self.left)},
        )
        query = f"从 {report} 的 {metric} 追溯来源表和结果字段。"
        scope = answer_scope(query, [r, m, field, other], edges)
        self.assertEqual([identity(c) for c in scope.required], [identity(c) for c in (r, m, self.t, field)])
        self.assertIn(f"报表 ` {report} ` 登记使用指标 ` {metric} `", scope.relation)
        self.assertIn(f"指标 ` {metric} ` 的登记来源表为 ` _SENSOR_LOG_ `", scope.relation)
        self.assertIn("绑定的结果字段为 ` _SENSOR_LOG_.__temperature__ `", scope.relation)

    def test_qualified_trace_preserves_the_registered_table_boundary(self):
        edges = RegisteredEdges(
            report_indicators={(self.report, self.metric)},
            source_tables={(self.metric, self.parent)},
            result_fields={(self.metric, self.parent, self.left)},
        )
        field = self.a.model_copy(update={"table_display_name": "站点.观测", "display_name": "干球温度"})
        prefix = f"从 {self.report} 的 {self.metric} 追溯来源表和结果字段"
        for target in ("「站点.观测.干球温度」", "「站点.观测」.「干球温度」"):
            self.assertTrue(answer_scope(prefix + target, [self.r, self.m, field], edges).relation)
        split = answer_scope(prefix + "「站点」.「观测.干球温度」", [self.r, self.m, field], edges)
        self.assertFalse(split.allowed)

        for table_name in ("字段映射表", "本地字段记录", "Field mappings", "Result column map"):
            column = field.model_copy(update={"table_display_name": table_name})
            candidates = [self.r, self.m, column]
            qualified = f'从 {self.report} 的 {self.metric} 追溯 {table_name}.'
            self.assertTrue(answer_scope(qualified + '"干球温度"', candidates, edges).relation)
            self.assertFalse(answer_scope(qualified + '"气压"', candidates, edges).allowed)
            for target in (f'{table_name}."干球温度"', f'「dry_temp」与{table_name} . 「干球温度」'):
                with self.subTest(target=target):
                    self.assertTrue(answer_scope(prefix + " " + target, candidates, edges).relation)
                    for suffix in (" 与「气压」", "，来源表「旧站点」", "，结果字段「湿度」"):
                        self.assertFalse(answer_scope(prefix + " " + target + suffix, candidates, edges).allowed)
            self.assertFalse(answer_scope(prefix + f' {table_name}."气压"', candidates, edges).allowed)

        longer = field.model_copy(update={"table_display_name": "字段映射表"})
        for verb in ("追溯", "追溯到", "溯源", "请帮忙追溯", "请协助溯源"):
            direct = f'从 {self.report} 的 {self.metric} {verb}字段映射表.'
            with self.subTest(verb=verb):
                self.assertTrue(answer_scope(direct + '"干球温度"', [self.r, self.m, longer], edges).relation)
                self.assertFalse(answer_scope(direct + '"气压"', [self.r, self.m, longer], edges).allowed)
        for prefix_part in ("旧.", "旧-", "旧$", "旧_", "旧", "X"):
            query = f'从 {self.report} 的 {self.metric} 追溯 {prefix_part}字段映射表."干球温度"'
            with self.subTest(parent=prefix_part):
                self.assertFalse(answer_scope(query, [self.r, self.m, longer], edges).allowed)

        shared = [self.r, self.m, field.model_copy(update={"table_display_name": "干球温度"})]
        for suffix in ('"Brief" is preferred.', '「简短」是期望的格式。', '「dry_temp」'):
            with self.subTest(sentence=suffix):
                self.assertTrue(answer_scope(prefix + '「干球温度」. ' + suffix, shared, edges).relation)
        for sep in (".", ". ", " . "):
            with self.subTest(separator=sep):
                self.assertFalse(answer_scope(prefix + '「干球温度」' + sep + '「气压」。', shared, edges).allowed)

        # A display name equal to a role must not hide an actual role.
        same = field.model_copy(update={"table_display_name": "结果字段"})
        query = f"从 {self.report} 的 {self.metric} 追溯来源表「SENSOR_LOG」和结果字段「气压」"
        self.assertFalse(answer_scope(query, [self.r, self.m, same], edges).allowed)

    def test_trace_checks_complete_quoted_titles_against_the_requested_role(self):
        edges = RegisteredEdges(
            report_indicators={(self.report, self.metric)},
            source_tables={(self.metric, self.parent)},
            result_fields={(self.metric, self.parent, self.left)},
        )
        result = self.a.model_copy(update={"display_name": "干球温度", "table_display_name": "设备观测记录"})
        prefix = f"从 {self.report} 的 {self.metric} 追溯"
        # The unrelated field need not be returned or even exist for its
        # requested title to be unsupported by the registered result.
        for candidates in ([self.r, self.m, result], [self.r, self.m, result, self.b]):
            for request in (
                "来源表「历史样本」和结果字段",
                "来源表和结果字段「未校准干球温度」",
                "来源表和结果字段「设备观测记录」",
                "来源表『干球温度』和结果字段『设备观测记录』",
                "来源表和结果字段：‘干球’",
                "来源表和结果字段 dry_temp 与「气压」",
                "来源表和结果字段「干球温度」、「气压」",
                ' source table and result field "source table"',
                "来源表和结果字段`OTHER.dry_temp`",
                '来源表和结果字段 SENSOR_LOG."历史温度"',
                '来源表和结果字段 SENSOR_LOG . "气压"',
                '来源表和结果字段 历史样本."干球温度"',
                '来源表和结果字段 设备观测记录."气压"',
                '来源表和结果字段 "设备观测记录".干球温度差',
                "来源表和结果字段「设备观测记录」.dry_temp日均值",
                "来源表和结果字段「设备观测记录」.dry_temp_2的登记关系",
                "来源表和结果字段「设备观测记录」.dry_temp的登记关系，来源表「旧记录」",
                "来源表和结果字段「设备观测记录」.dry_temp和「气压」",
                '来源表"SENSOR_LOG"."气压"和结果字段',
                '来源表和结果字段 "SENSOR_LOG"."历史温度"',
                '来源表和结果字段 「历史样本」.「干球温度」',
                '来源表和结果字段 「历史样本」. 「干球温度」',
                '来源表和结果字段 「设备观测记录」. 「气压」',
                '来源表和结果字段 「干球温度」.「气压」',
                '来源表和结果字段 「气压」. "Brief" is the preferred style.',
                '来源表和结果字段 「设备观测记录」.「气压」',
                '来源表和结果字段 SENSOR_LOG.dry_temp 与「气压」',
                '来源表和结果字段 SENSOR_LOG.干球温度 与「气压」',
                '来源表和结果字段 设备观测记录.DRY_TEMP、dry_temp 与「气压」',
                '来源表和结果字段「干球温度」、sensor_log.干球温度 与「气压」',
                ' source table and result field sensor_log.干球温度 and "pressure"',
                ' source table and result field "dry_temp" and "pressure"',
                " the station's source table and result field 'pressure'",
                " source table and result field'气压'",
                " source table and result field'Air pressure'",
                " source table'旧记录' and result field'dry_temp'",
                " source table's result field'pressure'",
                " the station's result field'dry_temp' and 'pressure'",
            ):
                with self.subTest(request=request, size=len(candidates)):
                    scope = answer_scope(prefix + request, candidates, edges)
                    self.assertEqual(scope.intent, "trace")
                    self.assertTrue(scope.gap)
                    self.assertFalse(scope.allowed or scope.required or scope.relation)

        for request in (
            "来源表「 设备观测记录 」和结果字段“干球温度”",
            "来源表和结果字段`sensor_log.DRY_TEMP`",
            '来源表和结果字段 "SENSOR_LOG"."dry_temp"',
            "来源表和结果字段 `SENSOR_LOG`.dry_temp",
            '来源表和结果字段 SENSOR_LOG."dry_temp"',
            '来源表和结果字段 SENSOR_LOG."干球温度"',
            '来源表和结果字段 「设备观测记录」.「干球温度」',
            '来源表和结果字段 "设备观测记录".DRY_TEMP',
            '来源表和结果字段 "设备观测记录".干球温度',
            "来源表和结果字段「设备观测记录」.dry_temp的登记关系",
            "来源表和结果字段「设备观测记录」.干球温度的登记关系",
            "来源表和结果字段「SENSOR_LOG」.DRY_TEMP在报表中的来源",
            '来源表和结果字段 「设备观测记录」 . 「干球温度」',
            '来源表和结果字段 「sensor_log.干球温度」',
            '来源表和结果字段 SENSOR_LOG.干球温度 与「dry_temp」',
            '来源表和结果字段「干球温度」、设备观测记录.DRY_TEMP 与「干球温度」',
            "来源表和结果字段「干球温度」和「dry_temp」",
            ' source table "sensor_log" and result field "dry_temp".',
            " source table's result field'dry_temp'",
            " source table'设备观测记录' and result field'干球温度'",
            " the station's source table and result field's details. Use 'brief' format.",
            '来源表和结果字段「干球温度」.',
            '来源表和结果字段「干球温度」. "Brief" is the preferred style.',
            '来源表和结果字段「干球温度」与「dry_temp」. “简短”是期望的格式。',
            '来源表和结果字段「设备观测记录.干球温度」. "Brief" is preferred.',
            '来源表和结果字段「设备观测记录」. 「干球温度」',
            '结果字段和来源表「设备观测记录」. "Brief" is preferred.',
            '结果字段和来源表设备观测记录. "Brief" is preferred.',
            ' source table and result field "dry_temp". "Brief" is preferred.',
            ' result field and source table SENSOR_LOG. "Brief" is preferred.',
            "来源表和结果字段。请用‘简洁’格式回答。",
            ' source table and result field. "Brief" is the preferred style.',
        ):
            with self.subTest(request=request):
                scope = answer_scope(prefix + request, [self.r, self.m, result], edges)
                self.assertEqual([identity(c) for c in (self.r, self.m, self.t, self.a)],
                                 [identity(c) for c in scope.required])
                self.assertTrue(scope.relation)
                self.assertFalse(scope.gap)

    def test_comparison_targets_and_unqualified_homonyms(self):
        query = "在 SENSOR_LOG 中对比 dry_temp 和 wet_temp 字段"
        edges = RegisteredEdges()
        self.assertEqual([self.a, self.b], answer_scope(query, self.nodes, edges).required)
        missing = answer_scope(query, [self.t, self.a, self.homonym], edges)
        self.assertTrue(missing.gap)
        self.assertEqual([self.a], missing.allowed)
        self.assertFalse(answer_scope(query.replace("SENSOR_LOG", "MISSING_TABLE"), self.nodes, edges).allowed)
        self.assertEqual([self.a, self.homonym], answer_scope("dry_temp", self.nodes, edges).required)

    def test_qualified_location_and_intent_words_in_identifiers(self):
        for question in ("SENSOR_LOG.dry_temp", "解释 SENSOR_LOG.dry_temp 的含义"):
            scope = answer_scope(question, self.nodes, RegisteredEdges())
            self.assertEqual([self.a], scope.allowed)
            self.assertEqual([self.a], scope.required)
        self.assertFalse(answer_scope("MISSING_TABLE.dry_temp", self.nodes, RegisteredEdges()).allowed)
        for code in ("lineage_id", "compare_flag"):
            column = self.a.model_copy(update={"name": code, "field_name": code})
            scope = answer_scope(code, [column, self.m, self.t], RegisteredEdges())
            self.assertEqual([column], scope.required)
            self.assertFalse(scope.gap)

    def test_unverified_identifiers_never_fall_back_to_related_catalog_entries(self):
        decoy = self.r.model_copy(update={"description": "归档 OBS_404", "match_reason": "OBS_404"})
        for query, listing in (
            ("obs_404 的校准周期是什么？", False),
            ("列出 OBS_404 的观测资料", True),
            ("请介绍 OBS_404 和 SENSOR_LOG", False),
            ("OBS_404 报表记录哪些内容？", False),
            ("解释 SENSOR_LOG 报表的含义", False),
            ("解释 SENSOR_LOG.dry_temp 和 OBS_404", False),
            ("DEVICE_RAW 的 wet_temp 字段是什么意思？", False),
            ("请介绍 DEVICE_RAW 数据表和 wet_temp 字段", False),
            ("列出 DEVICE_RAW.wet_temp 的资料", True),
        ):
            with self.subTest(query=query):
                scope = answer_scope(query, [decoy, self.t, self.a, self.b, self.homonym],
                                     RegisteredEdges(), is_list=listing)
                self.assertFalse(scope.allowed)
                self.assertTrue(scope.gap)

    def test_named_evidence_respects_type_parent_and_literal_display_name(self):
        api = AiAskCandidate(assetType="api", assetId="READ_37", name="READ_37",
                             displayName="读取观测值（v2）", matchReason="授权观测目录")
        nodes = [api, self.r, self.a, self.b, self.homonym]
        for query, expected in (
            (f"{self.report.lower()} 的校准周期是什么？", self.r),
            ("读取观测值（v2）接口有什么用途？", api),
            ("介绍 read_37", api),
            ("解释 SENSOR_LOG 中的 dry_temp", self.a),
            ("介绍 SENSOR_LOG", self.t),
        ):
            with self.subTest(query=query):
                scope = answer_scope(query, nodes, RegisteredEdges())
                self.assertEqual([identity(expected)], list(map(identity, scope.required)))
                self.assertEqual(scope.required, scope.allowed)
                self.assertFalse(scope.gap)
        scope = answer_scope("列出 SENSOR_LOG 中的字段", nodes, RegisteredEdges(), is_list=True)
        self.assertEqual([self.a, self.b], scope.allowed)
        self.assertFalse(scope.required)
        self.assertEqual("list", scope.intent)
        missing = answer_scope("列出 SENSOR_LOG 中的字段", [self.t, self.homonym], RegisteredEdges(), is_list=True)
        self.assertFalse(missing.allowed)
        qualified = answer_scope("列出 SENSOR_LOG.dry_temp 的资料", nodes, RegisteredEdges(), is_list=True)
        self.assertEqual([self.a], qualified.allowed)
        self.assertEqual("list", qualified.intent)

    def test_coded_and_display_named_targets_survive_together(self):
        raw = AiAskCandidate(assetType="table", assetId=self.other, tableName="DEVICE_RAW",
                             tableDisplayName="原始设备记录", matchReason="授权观测目录")
        wet = self.b.model_copy(update={"display_name": "湿球温度"})
        for subjects, targets in (("SENSOR_LOG 和原始设备记录", [self.t, raw]),
                                  ("湿球温度以及 DEVICE_RAW 的资料", [wet, raw]),
                                  ("DEVICE_RAW 和 wet_temp 的资料", [wet, raw]),
                                  ("SENSOR_LOG 和湿球温度", [self.t, wet]),
                                  ("SENSOR_LOG.dry_temp 和 SENSOR_LOG", [self.a, self.t]),
                                  ("SENSOR_LOG 中的 dry_temp 和湿球温度", [self.a, wet]),
                                  ("SENSOR_LOG.dry_temp 和湿球温度的资料", [self.a, wet]),
                                  (f"SENSOR_LOG.dry_temp 和 {self.report}", [self.a, self.r])):
            for listing in (False, True):
                with self.subTest(subjects=subjects, listing=listing):
                    query = ("请列出" if listing else "请介绍") + subjects
                    nodes = [*targets, self.homonym, self.m]
                    scope = answer_scope(query, nodes, RegisteredEdges(), is_list=listing)
                    self.assertEqual(targets, scope.allowed)
                    self.assertEqual([] if listing else targets, scope.required)
                    self.assertFalse(scope.gap)
                    self.assertFalse(answer_scope(query + " 和 OBS_404", nodes, RegisteredEdges(),
                                                  is_list=listing).allowed)

    def test_quoted_column_respects_the_named_table_and_rejects_ambiguity(self):
        query = "请解释 SENSOR_LOG 数据表和 dry_temp、字段「湿球温度」的含义"
        wet = self.b.model_copy(update={"display_name": "湿球温度"})
        other = self.homonym.model_copy(update={"display_name": "湿球温度"})
        short = self.a.model_copy(update={
            "field_id": self.left + 2, "name": "temp", "field_name": "temp", "display_name": "温度",
        })
        nodes = [self.t, self.a, other, short, wet]
        scope = answer_scope(query, nodes, RegisteredEdges())
        self.assertEqual([self.t, self.a, wet], scope.allowed)
        self.assertFalse(scope.gap)
        repeated = answer_scope(query + "（wet_temp）", nodes, RegisteredEdges())
        self.assertEqual(scope.allowed, repeated.allowed)
        meaning = self.b.model_copy(update={"display_name": "含义"})
        code = answer_scope("请解释 SENSOR_LOG 数据表和字段「dry_temp」的含义",
                            [self.t, self.a, meaning], RegisteredEdges())
        self.assertEqual([self.t, self.a], code.allowed)
        parent = self.t.model_copy(update={"display_name": "观测值", "table_display_name": "观测值"})
        shared = self.b.model_copy(update={"display_name": "观测值"})
        table = answer_scope("请解释数据表「观测值」和字段 dry_temp 的含义",
                             [parent, self.a, shared], RegisteredEdges())
        self.assertEqual([parent, self.a], table.allowed)
        duplicate = short.model_copy(update={"display_name": "湿球温度"})
        ambiguous = answer_scope(query, [*nodes, duplicate], RegisteredEdges())
        self.assertFalse(ambiguous.allowed)
        self.assertIn("同名", ambiguous.gap)

    def test_physical_code_qualifies_its_own_quoted_column_title(self):
        dry, wet = [c.model_copy(update={"display_name": "温度"}) for c in (self.a, self.b)]

        def explain(fields):
            return answer_scope(f"请解释数据表 SENSOR_LOG 及其字段 {fields} 的含义",
                                [self.t, dry, wet], RegisteredEdges())

        self.assertEqual([self.t, dry], explain("dry_temp（「温度」）").allowed)
        self.assertEqual([self.t, wet], explain("「温度」(wet_temp)").allowed)
        self.assertFalse(explain("dry_temp 和「温度」").allowed)
        self.assertFalse(answer_scope("请解释数据表 SENSOR_LOG 及其字段 dry_temp（「湿球温度」）",
                                      [self.t, dry, wet.model_copy(update={"display_name": "湿球温度"})],
                                      RegisteredEdges()).allowed)

    def test_field_lists_scope_each_parent_independently_of_other_named_assets(self):
        wet = self.b.model_copy(update={"display_name": "湿球温度"})
        nodes = [self.t, self.a, wet, self.r, self.m, self.homonym]
        for query, expected in (
            (f"列出 SENSOR_LOG 中的字段和 {self.report} 报表", [self.a, wet, self.r]),
            ("列出 DEVICE_RAW.dry_temp 和 SENSOR_LOG 中的字段", [self.a, wet, self.homonym]),
            ("列出 SENSOR_LOG.dry_temp 和 DEVICE_RAW.dry_temp", [self.a, self.homonym]),
            ("列出 SENSOR_LOG.dry_temp 和 SENSOR_LOG 中的所有字段", [self.a, wet]),
            ("所有字段包括 SENSOR_LOG 中的 dry_temp", [self.a, wet]),
            ("列出 SENSOR_LOG.dry_temp、湿球温度以及 DEVICE_RAW 中的字段", [self.a, wet, self.homonym]),
            ("列出湿球温度和 DEVICE_RAW 中的字段", [wet, self.homonym]),
            (f"列出 DEVICE_RAW.wet_temp 和 {self.report}", []),
        ):
            with self.subTest(query=query):
                scope = answer_scope(query, nodes, RegisteredEdges(), is_list=True)
                self.assertCountEqual(expected, scope.allowed)
                self.assertFalse(scope.required)
                self.assertEqual(not expected, bool(scope.gap))

        # The full path and independent field must also survive outside list mode.
        question = "请介绍 SENSOR_LOG.dry_temp、湿球温度以及 DEVICE_RAW"
        scope = answer_scope(question, nodes, RegisteredEdges())
        self.assertEqual({identity(self.a), identity(wet), ("table", self.other, None)},
                         {identity(c) for c in scope.required})

    def test_parent_constraints_are_local_to_each_named_target(self):
        raw = AiAskCandidate(assetType="table", assetId=self.other, tableName="DEVICE_RAW",
                             tableDisplayName="原始记录", matchReason="授权观测目录")
        wet = self.b.model_copy(update={"display_name": "湿度与温度"})
        for other_fields in ([], [self.homonym]):
            nodes = [self.t, self.a, wet, raw, *other_fields]
            for query, listing, expected in (
                ("解释 SENSOR_LOG.dry_temp 和 DEVICE_RAW 中的 wet_temp", False, []),
                ("列出 SENSOR_LOG.wet_temp 以及 DEVICE_RAW 中的 wet_temp", True, []),
                ("介绍 DEVICE_RAW 中的湿度与温度", False, []),
                ("列出 SENSOR_LOG 中的字段和 DEVICE_RAW 的资料", True, [self.a, wet, raw]),
                ("列出原始记录的资料与 SENSOR_LOG 中的字段", True, [self.a, wet, raw]),
                ("List fields in SENSOR_LOG and details for DEVICE_RAW", True, [self.a, wet, raw]),
                ("介绍 SENSOR_LOG.dry_temp 和 DEVICE_RAW 以及湿度与温度", False, [self.a, raw, wet]),
            ):
                with self.subTest(query=query, peer=bool(other_fields)):
                    scope = answer_scope(query, nodes, RegisteredEdges(), is_list=listing)
                    self.assertCountEqual(expected, scope.allowed)
                    self.assertCountEqual([] if listing else expected, scope.required)
                    self.assertEqual(not expected, bool(scope.gap))
        titled = raw.model_copy(update={"display_name": "字段记录与备注"})
        scope = answer_scope("列出 SENSOR_LOG 中的字段和字段记录与备注", [self.a, wet, titled],
                             RegisteredEdges(), is_list=True)
        self.assertCountEqual([self.a, wet, titled], scope.allowed)

    def test_consecutive_table_names_share_a_field_list(self):
        raw = AiAskCandidate(assetType="table", assetId=self.other, tableName="DEVICE_RAW",
                             tableDisplayName="原始记录", matchReason="授权观测目录")
        nodes = [self.t, raw, self.a, self.b, self.homonym]
        for query in ("列出 SENSOR_LOG 和 DEVICE_RAW 的所有字段", "列出原始记录、SENSOR_LOG 的字段",
                      "List fields in DEVICE_RAW and SENSOR_LOG"):
            with self.subTest(query=query):
                scope = answer_scope(query, nodes, RegisteredEdges(), is_list=True)
                self.assertCountEqual([self.a, self.b, self.homonym], scope.allowed)
                self.assertFalse(scope.required)
                self.assertFalse(scope.gap)
                self.assertFalse(answer_scope(query, nodes[:-1], RegisteredEdges(), is_list=True).allowed)
        # An independent field immediately before a named table is not another table.
        scope = answer_scope("列出 wet_temp 和 DEVICE_RAW 的字段", nodes, RegisteredEdges(), is_list=True)
        self.assertCountEqual([self.b, self.homonym], scope.allowed)

    def test_coded_question_does_not_require_unresolved_display_name_homonyms(self):
        first = self.t.model_copy(update={"display_name": "观测记录"})
        second = first.model_copy(update={"asset_id": self.other, "name": "SECOND_LOG",
                                          "table_name": "SECOND_LOG"})
        dry = self.a.model_copy(update={"display_name": "干球温度"})
        peer = self.homonym.model_copy(update={"display_name": "干球温度"})
        for query, nodes in (
            (f"介绍 {self.report} 和观测记录", [self.r, first, second]),
            ("介绍 SENSOR_LOG.wet_temp 和干球温度", [self.b, dry, peer]),
        ):
            with self.subTest(query=query):
                scope = answer_scope(query, nodes, RegisteredEdges())
                self.assertFalse(scope.allowed)
                self.assertIn("同名", scope.gap)
        explicit = answer_scope("介绍 SENSOR_LOG.wet_temp 和 SENSOR_LOG 中的干球温度",
                                [self.b, dry, peer], RegisteredEdges())
        self.assertCountEqual([self.b, dry], explicit.required)

    def test_derived_parents_share_the_selection_budget_with_fields(self):
        columns = [AiAskCandidate(assetType="field", assetId=i + 1, fieldId=100 + i,
                                  tableName=f"T_{i}", fieldName=f"f_{i}", matchReason="授权观测目录")
                   for i in range(11)]
        names = [name for c in columns for name in (f"{c.table_name}.{c.name}", c.table_name)]
        for size in (19, 20, 21, 22):
            for listing in (False, True):
                with self.subTest(size=size, listing=listing):
                    query = ("列出" if listing else "介绍") + " 和 ".join(names[:size])
                    scope = answer_scope(query, columns, RegisteredEdges(), is_list=listing)
                    provider = Mock()
                    provider.complete_json.return_value = output(*(claim(f"e{i+1}") for i in range(min(size, 20))))
                    _, selected, error = select_evidence(provider, query, "all", scope)
                    self.assertIsNone(error)
                    if size > 20 and not listing:
                        self.assertFalse(scope.allowed or scope.required or selected)
                        self.assertIn("上限", scope.gap)
                        provider.complete_json.assert_not_called()
                    else:
                        provider.complete_json.assert_called_once()
                        self.assertEqual(min(size, 20), len(scope.allowed))
                        self.assertEqual([] if listing else scope.allowed, scope.required)
                        self.assertEqual(scope.allowed, [c for c, _ in selected])

    def test_qualified_comparison_keeps_each_requested_parent(self):
        sibling = self.b.model_copy(update={"asset_id": self.other, "field_id": self.left+2, "table_name": "DEVICE_RAW"})
        scope = answer_scope("比较 SENSOR_LOG.dry_temp 与 DEVICE_RAW.wet_temp",
                             [*self.nodes, sibling], RegisteredEdges())
        self.assertFalse(scope.gap)
        self.assertEqual([self.a, sibling], scope.required)
        wrong_binding = answer_scope("比较 SENSOR_LOG.dry_temp 与 DEVICE_RAW.wet_temp",
                                     self.nodes, RegisteredEdges())
        self.assertTrue(wrong_binding.gap)
        self.assertEqual([self.a], wrong_binding.allowed)

    def test_parent_reuse_requires_matching_visible_fields_and_registered_metric_links(self):
        edges = RegisteredEdges(source_tables={(self.metric, self.parent)})
        question = "标定温度怎么算？口径是什么，从哪张表出？"
        field = self.a.model_copy(update={"field_display_name": "标定温度", "display_name": "标定温度"})
        parent_only = answer_scope(question, [field, self.b], RegisteredEdges())
        self.assertEqual([("table", self.parent, None)], [identity(c) for c in parent_only.allowed])
        self.assertIn("未核实该指标的业务口径或计算公式", parent_only.gap)
        self.m._indicator_registration = IndicatorRegistration(caliber="按标定读数汇总", source_table=self.parent)
        missing_formula = answer_scope(question, [self.m, field], edges)
        self.assertEqual([("indicator", self.metric, None), ("table", self.parent, None)],
                         [identity(c) for c in missing_formula.required])
        self.assertIn("登记公式", missing_formula.gap)
        self.m._indicator_registration = IndicatorRegistration(
            formula="SUM(dry_temp)", caliber="按标定读数汇总", source_table=self.parent,
        )
        self.assertFalse(answer_scope(question, [self.m, field], edges).gap)
        self.assertTrue(answer_scope(question, [self.m, field], RegisteredEdges()).gap)
        self.assertEqual([self.m], answer_scope(question, [self.m, self.homonym], edges).allowed)
        self.assertFalse(answer_scope(question.replace("哪张表", "HIDDEN_TABLE 数据表"),
                                      [self.m, field], edges).allowed)
        duplicate = self.m.model_copy(update={"asset_id": self.metric + "_OTHER"})
        self.assertFalse(answer_scope(question, [self.m, duplicate, field], edges).allowed)

    def test_registered_name_is_protected_before_intent_parsing(self):
        for name in ("公式审计指标", "对比温度指标", "Calibration Formula指标"):
            with self.subTest(name=name):
                metric = self.m.model_copy(update={"display_name": name})
                metric._indicator_registration = IndicatorRegistration(formula="SUM(dry_temp)")
                scope = answer_scope(f"请给出{name}的计算公式", [metric], RegisteredEdges())
                self.assertEqual([metric], scope.required)
                self.assertFalse(scope.gap)
                self.assertEqual({"identity", "formula"}, scope.indicator_answer.required)
                duplicate = metric.model_copy(update={"asset_id": self.metric + "_OTHER"})
                unresolved = answer_scope(f"{name}的计算公式", [metric, duplicate], RegisteredEdges())
                self.assertFalse(unresolved.allowed)
                self.assertIn("补充指标编码", unresolved.gap)
                identified = answer_scope(
                    f"{name}（{self.metric}）的计算公式", [metric, duplicate], RegisteredEdges()
                )
                self.assertEqual([metric], identified.required)
                self.assertFalse(identified.gap)
                code_first = answer_scope(
                    f"{self.metric}（{name}）的计算公式", [metric, duplicate], RegisteredEdges()
                )
                self.assertEqual([metric], code_first.required)
                self.assertFalse(code_first.gap)
                for query in (f"{name}增长率的计算公式是什么？", f"「{name}」增长率用哪张表？"):
                    self.assertFalse(answer_scope(query, [metric], RegisteredEdges()).allowed)
                qualified = answer_scope(f"请给出「{name}」的计算公式，仅限离线设备。", [metric], RegisteredEdges())
                self.assertEqual([metric], qualified.required)
                self.assertIn("适用性", qualified.gap)
                for separation in ("", "，"):
                    scoped = answer_scope(f"请给出（{name}）{separation}在离线设备上的计算公式",
                                          [metric], RegisteredEdges())
                    self.assertEqual([metric], scoped.required)
                    self.assertIn("适用性", scoped.gap)

    def test_measurement_annotation_does_not_end_indicator_scope(self):
        metric = self.m.model_copy(update={"name": "DELIVERY_LATENCY", "asset_id": "DELIVERY_LATENCY"})
        metric._indicator_registration = IndicatorRegistration(formula="AVG(delivery_seconds)")
        for qualifier in ("配送耗时（分钟）超过30", "响应时(毫秒) >= 250", "响应耗时(毫秒) >= 250",
                          "读写时（毫秒）低于250", "配送用时（分钟）超过30",
                          "订单取消耗时（秒）超过5", "配送耗时（分钟）超过30的订单并按月汇总",
                          "执行耗时（毫秒）超过30的函数", "执行耗时（毫秒）超过30且未传入参数",
                          "调用耗时（毫秒）超过30且耗时高于历史均值"):
            qualified_population = qualifier if qualifier.endswith(("汇总", "函数", "参数", "均值")) else f"{qualifier}的订单"
            query = f"DELIVERY_LATENCY仅统计{qualified_population}时的公式是什么？"
            with self.subTest(qualifier=qualifier):
                scope = answer_scope(query, [metric], RegisteredEdges())
                self.assertEqual([metric], scope.required)
                self.assertIn("适用性", scope.gap)
        for scope_clause in ("仅统计有效订单时（同比增长率）按月统计时",
                             "仅统计有效订单时（同比增长率）超过30%的月份占比按年统计时",
                             "按月统计时（分钟）超过30的月份占比按年统计时",
                             "仅统计生产应用时（分钟）超过30的月份占比按年统计时",
                             "仅统计生产消耗时（分钟）超过30的月份占比按年统计时",
                             "仅统计配送耗时（分钟）超过30的月份占比逐年统计时",
                             "仅统计配送用时（分钟）超过30的订单数时",
                             "仅统计配送耗时（分钟）超过30的订单占比并按月汇总时",
                             "仅统计订单取消耗时（秒）超过5的订单百分比时",
                             "仅统计响应耗时（毫秒）超过30的设备数时",
                             "仅统计配送耗时（分钟）超过30且已签收的订单数时",
                             "仅统计调用耗时（毫秒）超过30的调用关系数时",
                             "仅统计响应时(毫秒) >= 250的订单数时"):
            derived = f"DELIVERY_LATENCY{scope_clause}的公式是什么？"
            self.assertFalse(answer_scope(derived, [metric], RegisteredEdges()).allowed)

    def test_parent_display_title_and_code_pairs_keep_distinct_identities(self):
        for title, queries, quoted in (
            ("结算（r4）", ("结算（r4）",), "「结算（r4）」表"),
            ("Settlement（r4）", ("Settlement（r4）",), "「Settlement（r4）」"),
            ("结算（ r4 ）", ("结算（ r4 ）",), "「结算（ r4 ）」"),
        ):
            literal = self.t.model_copy(update={"display_name": title, "table_display_name": title})
            alternate = self.homonym.model_copy(update={
                "table_name": "r4", "table_display_name": title.split("（")[0],
            })
            nodes = [literal, self.a, alternate]
            with self.subTest(title=title):
                scope = answer_scope(f"在{quoted}中，哪个字段表示 dry_temp？", nodes, RegisteredEdges())
                self.assertEqual([self.a], scope.required)
                for parent in queries:
                    question = f"在{parent}中，哪个字段表示 dry_temp？"
                    expected_probe = "Settlement" if title.startswith("Settlement") else parent
                    self.assertEqual(("r4", expected_probe), field_question(question).parent_probes)
                    scope = answer_scope(question, nodes, RegisteredEdges())
                    self.assertFalse(scope.allowed)
                    self.assertIn("多个目录对象", scope.gap)
                explicit = f"在`r4`（{title.split('（')[0]}）中，哪个字段表示 dry_temp？"
                self.assertEqual([alternate], answer_scope(explicit, nodes, RegisteredEdges()).required)

    def test_ascii_code_first_and_empty_quoted_parents(self):
        display = self.t.model_copy(update={"display_name": "Orders", "table_display_name": "Orders"})
        reverse = self.homonym.model_copy(update={"table_name": "Orders", "table_display_name": "SENSOR_LOG"})
        query = "在SENSOR_LOG（Orders）中，哪个字段表示 dry_temp？"
        self.assertEqual([self.a], answer_scope(query, [display, self.a], RegisteredEdges()).required)
        self.assertFalse(answer_scope(query, [display, self.a, reverse], RegisteredEdges()).allowed)
        for delimiter in ('"', "'", "\x60"):
            parent = f"{delimiter}SENSOR_LOG{delimiter}（Orders）"
            question = f"在{parent}中，哪个字段表示 dry_temp？"
            self.assertEqual([self.a], answer_scope(question, [display, self.a, reverse], RegisteredEdges()).required)
        right_code = "在「Orders」（`SENSOR_LOG`）中，哪个字段表示 dry_temp？"
        self.assertEqual([self.a], answer_scope(right_code, [display, self.a, reverse], RegisteredEdges()).required)
        inner_quotes = display.model_copy(update={"display_name": '"Orders"（Archive）'})
        code_pair = reverse.model_copy(update={"table_display_name": "Archive"})
        quoted = '在「"Orders"（Archive）」中，哪个字段表示 dry_temp？'
        self.assertEqual([self.a], answer_scope(quoted, [inner_quotes, self.a, code_pair], RegisteredEdges()).required)
        nested_title = display.model_copy(update={"display_name": "校准「临时」归档"})
        self.assertEqual([self.a], answer_scope("在「校准「临时」归档」中，哪个字段表示 dry_temp？",
                                               [nested_title, self.a], RegisteredEdges()).required)
        literal_quote = display.model_copy(update={"table_name": "SENSOR_LOG", "display_name": '"Orders"'})
        quoted_pair = '在「"Orders"」（`SENSOR_LOG`）中，哪个字段表示 dry_temp？'
        self.assertEqual([self.a], answer_scope(quoted_pair, [literal_quote, self.a, reverse],
                                               RegisteredEdges()).required)
        quoted_title = "在「Orders」中，哪个字段表示 dry_temp？"
        self.assertEqual([self.a], answer_scope(quoted_title, [display, self.a, reverse], RegisteredEdges()).required)
        named = display.model_copy(update={"display_name": "校准日表", "table_display_name": "校准日表"})
        self.assertEqual([self.a], answer_scope("在`校准日表`中，哪个字段表示 dry_temp？",
                                               [named, self.a], RegisteredEdges()).required)
        bracketed = named.model_copy(update={"display_name": "Orders（归档）"})
        legacy_pair = reverse.model_copy(update={"table_display_name": "归档"})
        for parent in ("`Orders（归档）`表", "「Orders（归档）」"):
            self.assertEqual([self.a], answer_scope(f"在{parent}中，哪个字段表示 dry_temp？",
                                                   [bracketed, self.a, legacy_pair], RegisteredEdges()).required)
        ambiguous = answer_scope("在Orders（归档）中，哪个字段表示 dry_temp？",
                                 [bracketed, self.a, legacy_pair], RegisteredEdges())
        self.assertFalse(ambiguous.allowed)
        self.assertIn("多个目录对象", ambiguous.gap)
        separated = "在`Orders` `SENSOR_LOG`中，哪个字段表示 dry_temp？"
        self.assertEqual([self.a], answer_scope(separated, [display, self.a, reverse], RegisteredEdges()).required)
        unnamed = self.t.model_copy(update={"display_name": "", "table_display_name": ""})
        for title in ("「」表", "「   」", "``"):
            query = f"在{title}中，哪个字段表示 dry_temp？"
            self.assertFalse(answer_scope(query, [unnamed, self.a], RegisteredEdges()).allowed)

    def test_local_stream_checks_both_parent_probes_before_field_selection(self):
        title = "Settlement（ r4 ）"
        quoted = f"在「{title}」表中，哪个字段表示 dry_temp？"
        ambiguous = f"在{title}中，哪个字段表示 dry_temp？"
        plan = {"queryType": "natural_language", "keyConcepts": ["校准温度"],
                "queries": ["校准温度"], "supplementalQuery": None}
        with sqlite_catalog(), patch.dict("os.environ", {"PUBLIC_CATALOG_PROFILE": "strict"}):
            with closing(sqlite3.connect(get_db_profile("retail_eval")["database"])) as conn, conn:
                conn.executemany(
                    "INSERT INTO p_asset_table (asset_id, table_name, table_cn_name) VALUES (?, ?, ?)",
                    [(self.parent, "CALIBRATION_LOG", title), (self.other, "r4", "Settlement")],
                )
                conn.executemany(
                    "INSERT INTO p_asset_field (asset_id, field_name, field_cn_name, field_desc)"
                    " VALUES (?, 'dry_temp', '校准温度', '温度读数')",
                    [(self.parent,), (self.other,)],
                )
            mode = ModeAwareRetrievalProvider(local_retrieval_provider, None, lambda: {"retrievalMode": "local"})
            selector = RecordedSelector({quoted: plan, ambiguous: plan})
            service = AIAskService(mode, selector, assets_service, report_service)
            with TestClient(create_fastapi_app(ai_ask_service_instance=service)) as client:
                for question in (quoted, ambiguous):
                    with self.subTest(query=question):
                        response = client.post("/api/ai/ask/stream", json={"query": question, "topK": 5})
                        frames = list(parse_sse(response.content))
                        self.assertEqual(["answer", "done"], [event for event, _ in frames[-2:]])
                        answer = frames[-2][1]["data"]["response"]
                        if question == quoted:
                            self.assertEqual([self.parent], [ref["assetId"] for ref in answer["citations"]])
                        else:
                            self.assertEqual("insufficient_evidence", answer["status"])
                            self.assertIn("多个目录对象", answer["answer"])
                            self.assertFalse(answer["citations"])

            # External top-K can supply one field but cannot prove the alternate
            # directory parent does not exist.
            with closing(sqlite3.connect(get_db_profile("retail_eval")["database"])) as conn:
                field_id = conn.execute("SELECT field_id FROM p_asset_field WHERE asset_id=?", (self.parent,)).fetchone()[0]
            recommendation = RagRecommendation(
                assetType="field", assetId=self.parent, fieldId=field_id, name="dry_temp",
                relatedTable={"assetId": self.parent, "name": "CALIBRATION_LOG", "displayName": title},
            )
            external = Mock()
            external.recommend.side_effect = lambda query, **_: RagRecommendationsResponse(
                query=query, status="available", count=1, recommendations=[recommendation],
            )
            config = {"retrievalMode": "external", "enabled": True, "serviceUrl": "https://example.invalid"}
            remote = AIAskService(ModeAwareRetrievalProvider(local_retrieval_provider, external, lambda: config),
                                  selector, assets_service, report_service)
            with TestClient(create_fastapi_app(ai_ask_service_instance=remote)) as client:
                response = client.post("/api/ai/ask/stream", json={"query": ambiguous, "topK": 5})
            answer = list(parse_sse(response.content))[-2][1]["data"]["response"]
            self.assertEqual("insufficient_evidence", answer["status"])
            self.assertFalse(answer["citations"])

    def test_truncated_parent_probe_cannot_hide_an_alternate_parent(self):
        question = "在Settlement（ r4 ）中，哪个字段表示 dry_temp？"
        duplicate_title = "在`Settlement（ r4 ）`表中，哪个字段表示 dry_temp？"
        plan = {"queryType": "natural_language", "keyConcepts": ["校准温度"],
                "queries": ["校准温度"], "supplementalQuery": None}
        with sqlite_catalog(), patch.dict("os.environ", {"PUBLIC_CATALOG_PROFILE": "strict"}):
            with closing(sqlite3.connect(get_db_profile("retail_eval")["database"])) as conn, conn:
                tables = [(81000, "zzz_calibration", "Settlement（ r4 ）"), (162, "r4", "Settlement")]
                tables += [(200 + i, f"settlement_batch_r4_{i}", "历次校准记录") for i in range(9)]
                conn.executemany("INSERT INTO p_asset_table (asset_id, table_name, table_cn_name) VALUES (?, ?, ?)", tables)
                conn.executemany(
                    "INSERT INTO p_asset_field (asset_id, field_name, field_cn_name, field_desc)"
                    " VALUES (?, 'dry_temp', '校准温度', '温度读数')",
                    [(asset_id,) for asset_id, _, _ in tables],
                )
            provider = ModeAwareRetrievalProvider(local_retrieval_provider, None, lambda: {"retrievalMode": "local"})
            service = AIAskService(provider, RecordedSelector({question: plan, duplicate_title: plan}),
                                   assets_service, report_service)
            with TestClient(create_fastapi_app(ai_ask_service_instance=service)) as client:
                response = client.post("/api/ai/ask/stream", json={"query": question, "topK": 5})
                frames = list(parse_sse(response.content))
                self.assertEqual(["answer", "done"], [event for event, _ in frames[-2:]])
                answer = frames[-2][1]["data"]["response"]
                self.assertEqual("insufficient_evidence", answer["status"])
                self.assertIn("精确标识", answer["answer"])
                self.assertFalse(answer["citations"])
                for title, query in (("Settlement（ r4 ）", duplicate_title),
                                     ("Settlement", "在「Settlement」中，哪个字段表示 dry_temp？")):
                    with closing(sqlite3.connect(get_db_profile("retail_eval")["database"])) as conn, conn:
                        conn.execute("UPDATE p_asset_table SET table_cn_name=? WHERE asset_id IN (162,81000)", (title,))
                    response = client.post("/api/ai/ask/stream", json={"query": query, "topK": 1})
                    answer = list(parse_sse(response.content))[-2][1]["data"]["response"]
                    self.assertEqual("insufficient_evidence", answer["status"])
                    self.assertFalse(answer["citations"])

    def test_parent_uniqueness_is_independent_of_keyword_top_k_and_group_truncation(self):
        cases = (
            ("在「核审结算」中，哪个字段表示 dry_temp？", "nuclear", "核审结算",
             "other", "无关资产", "核审结算", True),
            ("在结算（STRASSE）中，哪个字段表示 dry_temp？", "strasse_records", "结算（STRASSE）",
             "Straße", "结算", "STRASSE", False),
            ("在「Orders」（`SENSOR_LOG`）中，哪个字段表示 dry_temp？", "SENSOR_LOG", "Orders",
             "SENSOR_LOG", "Orders", "SENSOR_LOG", False),
        )
        for query, name, title, other_name, other_title, noise, must_answer in cases:
            with (self.subTest(query=query), sqlite_catalog(),
                  patch.dict("os.environ", {"PUBLIC_CATALOG_PROFILE": "strict"})):
                with closing(sqlite3.connect(get_db_profile("retail_eval")["database"])) as conn, conn:
                    conn.executemany(
                        "INSERT INTO p_asset_table (asset_id, table_name, table_cn_name, schema_name) VALUES (?,?,?,?)",
                        [(self.parent, name, title, "dwp"), (self.other, other_name, other_title, "archive")],
                    )
                    ids = [self.parent] if must_answer else [self.parent, self.other]
                    conn.executemany("INSERT INTO p_asset_field (asset_id, field_name, field_cn_name) "
                                     "VALUES (?, 'dry_temp', '校准温度')", [(asset_id,) for asset_id in ids])
                    conn.executemany(
                        """INSERT INTO p_indicator_item
                           (indicator_pk, indicator_id, indicator_name, dimension_code,
                            status_code, registrar_name, registered_date)
                           VALUES (?, ?, ?, 'ops', 'enabled', '测试', '2025-01-01')""",
                        [(9000 + i, f"NOISE_{i}", f"{noise}旁证{i}") for i in range(3)],
                    )
                mode = ModeAwareRetrievalProvider(local_retrieval_provider, None, lambda: {"retrievalMode": "local"})
                plan = {"queryType": "natural_language", "keyConcepts": [], "queries": ["dry_temp"],
                        "supplementalQuery": None}
                service = AIAskService(mode, RecordedSelector({query: plan}), assets_service, report_service)
                with TestClient(create_fastapi_app(ai_ask_service_instance=service)) as client:
                    response = client.post("/api/ai/ask/stream", json={"query": query, "topK": 1})
                frames = list(parse_sse(response.content))
                self.assertEqual(["answer", "done"], [event for event, _ in frames[-2:]])
                answer = frames[-2][1]["data"]["response"]
                if must_answer:
                    self.assertEqual([self.parent], [ref["assetId"] for ref in answer["citations"]])
                else:
                    self.assertEqual("insufficient_evidence", answer["status"])
                    self.assertFalse(answer["citations"])

    def test_parent_coverage_uses_the_authorized_display_projection(self):
        query = "在「归档 [已隐藏]」中，哪个字段表示 dry_temp？"
        plan = {"queryType": "natural_language", "keyConcepts": [], "queries": ["dry_temp"],
                "supplementalQuery": None}
        with sqlite_catalog(), patch.dict("os.environ", {"PUBLIC_CATALOG_PROFILE": "strict"}):
            with closing(sqlite3.connect(get_db_profile("retail_eval")["database"])) as conn, conn:
                conn.execute("INSERT INTO p_asset_table (asset_id, table_name, table_cn_name) VALUES (?,?,?)",
                             (self.parent, "Q_LOG", "归档 host=example"))
                conn.execute("INSERT INTO p_asset_field (asset_id, field_name) VALUES (?, 'dry_temp')",
                             (self.parent,))
            mode = ModeAwareRetrievalProvider(local_retrieval_provider, None, lambda: {"retrievalMode": "local"})
            service = AIAskService(mode, RecordedSelector({query: plan}), assets_service, report_service)
            with TestClient(create_fastapi_app(ai_ask_service_instance=service)) as client:
                response = client.post("/api/ai/ask/stream", json={"query": query, "topK": 1})
                answer = list(parse_sse(response.content))[-2][1]["data"]["response"]
                self.assertEqual([self.parent], [citation["assetId"] for citation in answer["citations"]])
                self.assertNotIn("host=example", answer["answer"])
                with closing(sqlite3.connect(get_db_profile("retail_eval")["database"])) as conn, conn:
                    conn.execute("INSERT INTO p_asset_table (asset_id, table_name, table_cn_name) VALUES (?,?,?)",
                                 (self.other, "B_LOG", "归档 [已隐藏]"))
                response = client.post("/api/ai/ask/stream", json={"query": query, "topK": 1})
                answer = list(parse_sse(response.content))[-2][1]["data"]["response"]
                self.assertEqual("insufficient_evidence", answer["status"])
                self.assertFalse(answer["citations"])

    def test_parent_pair_and_scoped_field_completeness_survive_keyword_limits(self):
        qualified = "在「Data Orders」（`AUDIT_TABLE`）中，哪个字段表示 dry_temp？"
        crowded_field = "在「Data Orders」（`AUDIT_TABLE`）中，哪个字段表示 标定温度？"
        exact_unicode = "在`Straße`中，哪个字段表示 road_tag？"
        with sqlite_catalog(), patch.dict("os.environ", {"PUBLIC_CATALOG_PROFILE": "strict"}):
            with closing(sqlite3.connect(get_db_profile("retail_eval")["database"])) as conn, conn:
                tables = [(self.parent, "AUDIT_TABLE", "Data   Orders"), (self.other, "Straße", "道路备案"),
                          (99012, "ROADS", "Straße")]
                tables += [(99020 + n, f"ALT_{n}", "Data Orders") for n in range(21)]
                conn.executemany("INSERT INTO p_asset_table (asset_id, table_name, table_cn_name) VALUES (?,?,?)",
                                 tables)
                fields = [(self.parent, "dry_temp", "标定温度"), (self.other, "road_tag", ""), (99012, "road_tag", "")]
                fields += [(self.parent, f"z_{n}", "标定温度") for n in range(21)]
                conn.executemany("INSERT INTO p_asset_field (asset_id, field_name, field_cn_name) VALUES (?,?,?)",
                                 fields)
            mode = ModeAwareRetrievalProvider(local_retrieval_provider, None, lambda: {"retrievalMode": "local"})
            plans = {query: {"queryType": "natural_language", "keyConcepts": [], "queries": [field],
                             "supplementalQuery": None}
                     for query, field in ((qualified, "dry_temp"), (crowded_field, "标定温度"),
                                          (exact_unicode, "road_tag"))}
            service = AIAskService(mode, RecordedSelector(plans), assets_service, report_service)
            with TestClient(create_fastapi_app(ai_ask_service_instance=service)) as client:
                for query, expected in ((qualified, [self.parent]), (crowded_field, []), (exact_unicode, [self.other])):
                    with self.subTest(query=query):
                        response = client.post("/api/ai/ask/stream", json={"query": query, "topK": 1})
                        frames = list(parse_sse(response.content))
                        self.assertEqual(["answer", "done"], [event for event, _ in frames[-2:]])
                        answer = frames[-2][1]["data"]["response"]
                        self.assertEqual(expected, [citation["assetId"] for citation in answer["citations"]])
                        if not expected:
                            self.assertEqual("insufficient_evidence", answer["status"])

    def test_complete_field_read_stays_bound_to_its_parent_probe(self):
        cases = (
            ("Audit (AD_LOG)", "strasse", [("strasse", "", "")] +
             [(f"z_{i}", "Straße", "") for i in range(21)], False, False),
            ("「Audit」", "标定温度（不含离线设备）",
             [("a", "", "标定温度（不含离线设备）"), ("b", "温度读数", "标定温度（不含离线设备）")], False, False),
            ("「Audit」", "Kühlung", [("a", "温度读数", "Kühlung")], True, False),
            ("「Audit」", "latency", [("a", "响应耗时", "Request latency (ms)")], True, True),
            ("「Audit」", "latency", [("queue_depth", "队列深度", "Queue depth, not latency.")], False, False),
            ("「Audit」", "latency", [("lat_ms", "Latency", "NULL if no latency sample is available")], True, False),
            ("「Audit」", "latency", [("queue_depth", "Latency", "No latency is recorded; this field stores queue depth")],
             False, False),
            ("「Audit」", "latency", [("queue_depth", "Latency",
                                     "NULL if no latency sample is available. This field does not measure latency.")],
             False, False),
            ("「Audit」", "Net sales (excludes 退款订单)",
             [("net_sales", "Net sales (excludes 退款订单)", "排除退款订单")], True, False),
            ("「Audit」", "Net sales (does not exclude 退款订单)",
             [("net_sales", "Net sales (does not exclude 退款订单)", "排除退款订单")], False, False),
            ("「Audit」", "order number", [("order_no", "Order No", "Order number as printed on the invoice")],
             True, False),
            ("「Audit」", "「   」", [("audit_event", "Audit event", ""), ("audit_id", "Audit ID", "")],
             False, False),
            ("「Audit」", "Oil  Temp", [("a", "Oil  Temp", "")], True, False),
            ("「Audit」", "dry_temp", [("dry_temp", "标定温度", "")] +
             [(f"z_{i}", "其他字段", "") for i in range(21)], True, True),
        )
        for parent, field, fields, answered, portable in cases:
            query = f"在{parent}中，哪个字段表示 {field}？"
            with (self.subTest(query=query), sqlite_catalog(),
                  patch.dict("os.environ", {"PUBLIC_CATALOG_PROFILE": "strict"}),
                  patch("backend.app.db.catalog_labels.get_db_profile",
                        return_value={"type": "postgres" if portable else "sqlite"})):
                with closing(sqlite3.connect(get_db_profile("retail_eval")["database"])) as conn, conn:
                    conn.execute("INSERT INTO p_asset_table (asset_id, table_name, table_cn_name) VALUES (?,?,?)",
                                 (self.parent, "AD_LOG", "Audit"))
                    conn.executemany(
                        "INSERT INTO p_asset_field (asset_id, field_name, field_cn_name, field_desc) VALUES (?,?,?,?)",
                        [(self.parent, *values) for values in fields],
                    )
                mode = ModeAwareRetrievalProvider(local_retrieval_provider, None, lambda: {"retrievalMode": "local"})
                plan = {"queryType": "natural_language", "keyConcepts": [], "queries": [field],
                        "supplementalQuery": None}
                service = AIAskService(mode, RecordedSelector({query: plan}), assets_service, report_service)
                with TestClient(create_fastapi_app(ai_ask_service_instance=service)) as client:
                    response = client.post("/api/ai/ask/stream", json={"query": query, "topK": 1})
                frames = list(parse_sse(response.content))
                self.assertEqual(["answer", "done"], [event for event, _ in frames[-2:]])
                answer = frames[-2][1]["data"]["response"]
                self.assertEqual([self.parent] if answered else [], [ref["assetId"] for ref in answer["citations"]])
                if not answered:
                    self.assertEqual("insufficient_evidence", answer["status"])

    def test_unquoted_parent_keeps_literal_whitespace_in_field_labels(self):
        literal = field_question("在AD_LOG中，哪个字段表示 Oil  Temp？")
        quoted = field_question("在「Audit」中，哪个字段表示 Oil  Temp？")
        self.assertEqual(0, literal.field_match("a", "Oil Temp"))
        self.assertEqual(256, literal.field_match("b", "Oil  Temp"))
        self.assertEqual(quoted.field_match("a", "Oil Temp"), quoted.field_match("b", "Oil  Temp"))
        empty = field_question("在「Audit」中，哪个字段表示「   」？")
        self.assertEqual(0, empty.field_match("audit_id", "Audit ID", "事件编号"))

    def test_catalog_probes_include_the_balanced_registered_name_and_its_prefix(self):
        title = "标定温度（不含离线设备）"
        question = f"{title}的计算公式是什么？"
        self.assertTrue({title, "标定温度"} <= set(indicator_probe_terms(question)))
        self.assertIn(title, indicator_probe_terms(f"{title}按月统计时的公式是什么？"))
        separate = self.m.model_copy(update={"asset_id": self.metric + "_FILTERED", "display_name": title})
        separate._indicator_registration = IndicatorRegistration(formula="SUM(filtered_samples)")
        self.assertEqual([separate], answer_scope(question, [self.m, separate], RegisteredEdges()).required)

    def test_metric_code_inside_a_longer_name_and_field_type_collision(self):
        short = self.m.model_copy(update={"name": "TEMP", "asset_id": "TEMP"})
        long = self.m.model_copy(update={"display_name": "TEMP增长率"})
        long._indicator_registration = IndicatorRegistration(formula="SUM(delta)")
        scope = answer_scope("TEMP增长率的计算公式是什么？", [short, long], RegisteredEdges())
        self.assertEqual([long], scope.required)
        missing = answer_scope("TEMP增长率的计算公式是什么？", [short], RegisteredEdges())
        self.assertFalse(missing.allowed)
        self.assertFalse(answer_scope("如何计算TEMP增长率？", [short], RegisteredEdges()).allowed)
        for query in ("标定温度异常率的公式是什么？", "「标定温度」按时交付率的公式是什么？",
                      "标定温度公式增长率的计算公式是什么？", "“标定温度”的在途率的计算公式是什么？",
                      "TEMP（不含离线设备）的增长率的计算公式是什么？",
                      "TEMP仅统计线上订单时的同比增长率，按月统计时的公式是什么？",
                      "TEMP按月统计时的同比增长率，按月统计时的公式是什么？",
                      "TEMP仅统计线上订单时「同比增长率」按月统计时的公式是什么？",
                      "标定温度公式是什么？湿度的统计口径是什么？"):
            self.assertFalse(answer_scope(query, [short], RegisteredEdges()).allowed)
        self.assertFalse(answer_scope("冰点标定温度的公式是什么？", [self.m], RegisteredEdges()).allowed)
        for question in ("「标定温度」按月统计时的计算公式是什么？", "如何计算TEMP（不含离线设备）？",
                         "TEMP仅统计在线设备时的计算公式是什么？"):
            scoped = answer_scope(question, [short], RegisteredEdges())
            self.assertEqual([short], scoped.required)
            self.assertIn("适用性", scoped.gap)
        multi_clause = answer_scope("标定温度公式是什么？另外请给出统计口径。", [short], RegisteredEdges())
        self.assertEqual([short], multi_clause.required)
        self.assertIn("caliber", multi_clause.indicator_answer.required)
        self.assertEqual([short], answer_scope("What is the TEMP formula?", [short], RegisteredEdges()).required)
        for question in ("What is TEMP?", "TEMP是什么？"):
            self.assertIn("definition", answer_scope(question, [short], RegisteredEdges()).indicator_answer.required)
        lineage = short.model_copy(update={"display_name": "Lineage"})
        self.assertFalse(answer_scope("What is the Lineage Growth formula?", [lineage], RegisteredEdges()).allowed)
        field = self.a.model_copy(update={"display_name": self.m.display_name})
        for question in ("标定温度字段的定义是什么？", "标定温度是哪个字段？"):
            scoped = answer_scope(question, [field, self.m], RegisteredEdges())
            self.assertEqual([field], scoped.required)

    def test_constrained_field_question_cannot_substitute_another_parent(self):
        table = self.t.model_copy(update={"table_display_name": "全站设备巡检日表",
                                           "display_name": "全站设备巡检日表"})
        target = self.a.model_copy(update={"field_description": "换算后的标定电压（伏）"})
        other = self.homonym.model_copy(update={"field_display_name": "标定电压",
                                               "field_description": "换算后的标定电压（伏）"})
        for clause in ("SENSOR_LOG", "每日设备巡检", "全站设备巡检日表"):
            question = f"{clause}里哪个字段表示换算后的标定电压？"
            with self.subTest(clause=clause):
                scope = answer_scope(question, [table, target, self.b, other], RegisteredEdges())
                self.assertEqual([target], scope.allowed)
                self.assertEqual([target], scope.required)
                self.assertFalse(answer_scope(question, [table, other], RegisteredEdges()).allowed)
        for question in ("请问在 SENSOR_LOG 表中，哪个字段表示 dry_temp？",
                         "在全站设备巡检日表 SENSOR_LOG 中，哪个字段表示 dry_temp？",
                         "在 SENSOR_LOG（全站设备巡检日表）中，哪个字段表示 dry_temp？",
                         "在「SENSOR_LOG（全站设备巡检日表）」中，哪个字段表示 dry_temp？",
                         "在 `SENSOR_LOG` 表中，dry_temp 对应哪个字段？"):
            self.assertEqual([target], answer_scope(question, [table, target, other], RegisteredEdges()).required)
        unrelated = target.model_copy(update={"field_description": "换算后的标定温度（摄氏度）"})
        self.assertFalse(answer_scope("SENSOR_LOG里哪个字段表示换算后的标定电压？",
                                      [table, unrelated, other], RegisteredEdges()).allowed)
        substring = target.model_copy(update={"field_description": "amount paid"})
        self.assertFalse(answer_scope("SENSOR_LOG里哪个字段表示 id？",
                                      [table, substring], RegisteredEdges()).allowed)
        for description in ("记录不含税金额", "记录不含税的销售金额", "换算后的不含税金额"):
            negated = target.model_copy(update={"field_description": description})
            self.assertFalse(answer_scope("SENSOR_LOG里哪个字段表示换算后的含税金额？",
                                          [table, negated], RegisteredEdges()).allowed)
        self.assertFalse(answer_scope("设备巡检表里哪个字段表示 dry_temp？",
                                      [table, target], RegisteredEdges()).allowed)
        english = table.model_copy(update={"display_name": "Orders", "table_display_name": "Orders"})
        self.assertEqual([target], answer_scope("在 Orders 表中，哪个字段表示 dry_temp？",
                                                [english, target], RegisteredEdges()).required)
        misleading = table.model_copy(update={"asset_id": self.other, "name": "ARCHIVE",
                                              "table_name": "ARCHIVE", "display_name": "SENSOR_LOG"})
        question = "在 `SENSOR_LOG` 表中，哪个字段表示 dry_temp？"
        self.assertFalse(answer_scope(question, [misleading, other], RegisteredEdges()).allowed)
        self.assertEqual([target], answer_scope(question, [misleading, other, table, target],
                                                RegisteredEdges()).required)
        composite = misleading.model_copy(update={"table_display_name": "SENSOR_LOG（全站设备巡检日表）",
                                                  "display_name": "SENSOR_LOG（全站设备巡检日表）"})
        self.assertFalse(answer_scope("在 SENSOR_LOG（全站设备巡检日表）中，哪个字段表示 dry_temp？",
                                      [composite, other], RegisteredEdges()).allowed)
        paid = target.model_copy(update={"field_display_name": "已支付订单金额",
                                        "field_description": "已支付订单金额，不包括取消订单"})
        self.assertFalse(answer_scope("SENSOR_LOG里哪个字段表示取消订单金额？",
                                      [table, paid], RegisteredEdges()).allowed)
        refund = target.model_copy(update={"field_display_name": "退款订单数",
                                           "field_description": "无退款订单时记为零"})
        self.assertEqual([refund], answer_scope("SENSOR_LOG里哪个字段表示退款订单数？",
                                               [table, refund], RegisteredEdges()).required)
        fiscal = target.model_copy(update={"field_display_name": "含税金额",
                                           "field_description": "订单金额均不含税"})
        self.assertFalse(answer_scope("SENSOR_LOG里哪个字段表示含税金额？",
                                      [table, fiscal], RegisteredEdges()).allowed)
        excluded = fiscal.model_copy(update={"field_display_name": "不计入退款的销售额",
                                             "field_description": "不计入退款的销售额"})
        self.assertEqual([excluded], answer_scope("SENSOR_LOG里哪个字段表示不计入退款的销售额？",
                                                 [table, excluded], RegisteredEdges()).required)
        acronym = table.model_copy(update={"table_display_name": "销售 KPI", "display_name": "销售 KPI"})
        self.assertEqual([target], answer_scope("在「销售 KPI」中，哪个字段表示 dry_temp？",
                                               [acronym, target], RegisteredEdges()).required)
        conflict = excluded.model_copy(update={"field_description": "计算销售额时计入退款"})
        self.assertFalse(answer_scope("SENSOR_LOG里哪个字段表示不计入退款的销售额？",
                                      [table, conflict], RegisteredEdges()).allowed)
        default_conflict = fiscal.model_copy(update={"field_description": "金额不含税且默认值为0"})
        self.assertFalse(answer_scope("SENSOR_LOG里哪个字段表示含税金额？",
                                      [table, default_conflict], RegisteredEdges()).allowed)
        different = fiscal.model_copy(update={"field_display_name": "不含税金额", "field_description": ""})
        self.assertFalse(answer_scope("SENSOR_LOG里哪个字段表示换算后的含税金额？",
                                      [table, different], RegisteredEdges()).allowed)
        member = target.model_copy(update={"field_display_name": "会员标识",
                                           "field_description": "会员代理键，非会员小票为空"})
        self.assertEqual([member], answer_scope("SENSOR_LOG里哪个字段表示会员标识？",
                                               [table, member], RegisteredEdges()).required)
        versioned = table.model_copy(update={"table_display_name": "销售 v2", "display_name": "销售 v2"})
        wrong_version = misleading.model_copy(update={"name": "v2", "table_name": "v2",
                                                     "display_name": "销售", "table_display_name": "销售"})
        for name in ("销售 v2", "「销售 v2」"):
            scoped = answer_scope(f"在{name}中，哪个字段表示 dry_temp？",
                                  [versioned, target, wrong_version, other], RegisteredEdges())
            self.assertEqual([target], scoped.required)
        for title in ("销售 v20日表", "销售 v2.1日表"):
            daily_prefix = versioned.model_copy(update={"table_display_name": title, "display_name": title})
            self.assertFalse(answer_scope("在每日销售 v2中，哪个字段表示 dry_temp？",
                                          [daily_prefix, target], RegisteredEdges()).allowed)
        versioned_underscore = versioned.model_copy(update={"table_display_name": "销售 v2_1",
                                                            "display_name": "销售 v2_1"})
        wrong_underscore = wrong_version.model_copy(update={"name": "v2_1", "table_name": "v2_1"})
        for parent in ("销售 v2_1", "销售 v2_1 表", "销售 v2_1表"):
            ambiguous_title = f"在{parent}中，哪个字段表示 dry_temp？"
            self.assertEqual(("v2_1", "销售 v2_1"), field_question(ambiguous_title).parent_probes)
            for nodes, expected in (
                ([versioned_underscore, target, wrong_underscore, other], []),
                ([versioned_underscore, target], [target]),
            ):
                self.assertEqual(expected, answer_scope(ambiguous_title, nodes, RegisteredEdges()).allowed)
        parenthesized_title = versioned.model_copy(update={"table_display_name": "销售（v3）",
                                                         "display_name": "销售（v3）"})
        wrong_v3 = wrong_version.model_copy(update={"name": "v3", "table_name": "v3"})
        version_nodes = [parenthesized_title, target, wrong_v3, other]
        quoted_v3 = answer_scope("在「销售（v3）」中，哪个字段表示 dry_temp？", version_nodes, RegisteredEdges())
        self.assertEqual([target], quoted_v3.allowed)
        self.assertFalse(answer_scope("在销售（v3）中，哪个字段表示 dry_temp？",
                                      version_nodes, RegisteredEdges()).allowed)
        unknown = answer_scope("MISSING_TABLE里哪个字段表示标定电压？",
                               [table, target, other], RegisteredEdges())
        self.assertFalse(unknown.allowed)
        duplicate = other.model_copy(update={"table_display_name": "备用设备巡检日表"})
        ambiguous = answer_scope("每日设备巡检里哪个字段表示标定电压？",
                                 [table, target, duplicate], RegisteredEdges())
        self.assertFalse(ambiguous.allowed)
        self.assertIn("多个", ambiguous.gap)

    def test_explicit_registered_policy_resolves_only_the_requested_fact(self):
        self.m._indicator_registration = IndicatorRegistration(
            caliber="按采样次数而非告警次数计算。上线日期（待确认）。不计入离线设备。",
        )
        query = "标定温度按采样次数还是告警次数统计？离线设备计入吗？"
        self.assertFalse(answer_scope(query, [self.m], RegisteredEdges()).gap)
        self.m._indicator_registration = IndicatorRegistration(
            caliber="按采样次数而非告警次数计算，以上方案（待确认）。不计入离线设备。",
        )
        self.assertIn("适用性", answer_scope(query, [self.m], RegisteredEdges()).gap)
        for population in ("离线设备的保养记录", "离线设备和停机设备的维修费用"):
            self.m._indicator_registration = IndicatorRegistration(
                caliber=f"按采样次数而非告警次数计算。不计入{population}。",
            )
            self.assertIn("适用性", answer_scope(query, [self.m], RegisteredEdges()).gap)

    def test_original_indicator_target_survives_a_plan_that_omits_it(self):
        metric = "设备校准公式指标"
        questions = (
            (f"{metric}按采样次数还是告警次数统计？离线设备计入吗？", "统计口径"),
            (f"仅统计离线设备的{metric}怎么算？", "所问业务限定条件的适用性"),
            (f"{metric}（不含离线设备）的计算公式是什么？", "所问业务限定条件的适用性"),
            (f"{metric}仅统计离线设备时的计算公式是什么？", "所问业务限定条件的适用性"),
            (f"{metric}的登记公式和统计口径是什么？", "登记公式"),
            (f"“{metric}”的增长率怎么算？", None),
        )
        plan = {"queryType": "natural_language", "keyConcepts": ["无关计划词"],
                "queries": ["无关计划词", "其他改写"], "supplementalQuery": None}
        with sqlite_catalog(), patch.dict("os.environ", {"PUBLIC_CATALOG_PROFILE": "strict"}):
            with closing(sqlite3.connect(get_db_profile("retail_eval")["database"])) as conn, conn:
                conn.execute(
                    """INSERT INTO p_indicator_item
                       (indicator_pk, indicator_id, indicator_name, meaning_desc, caliber_desc,
                        caliber_formula, dimension_code, status_code, registrar_name, registered_date)
                       VALUES (9000, ?, ?, '按采样次数统计，告警次数另计', '仅统计采样次数，排除离线设备',
                               'SUM(samples)', 'ops', 'enabled', '合成目录', '2025-01-01')""",
                    (self.metric, metric),
                )
                conn.execute(
                    """INSERT INTO p_indicator_item
                       (indicator_pk, indicator_id, indicator_name, caliber_formula,
                        dimension_code, status_code, registrar_name, registered_date)
                       VALUES (9001, ?, ?, 'SUM(samples)', 'ops', 'enabled', '合成目录', '2025-01-01')""",
                    (self.metric + "_BASE", "设备校准"),
                )
            external = Mock()
            external.recommend.side_effect = lambda query, **_: RagRecommendationsResponse(
                query=query, status="available", count=0, recommendations=[],
            )
            for mode, enabled in (("local", False), ("hybrid", False), ("hybrid", True), ("external", True)):
                config = {"retrievalMode": mode, "enabled": enabled,
                          "serviceUrl": "https://example.invalid"}
                provider = ModeAwareRetrievalProvider(local_retrieval_provider, external, lambda: config)
                selector = RecordedSelector({query: plan for query, _ in questions})
                base = AIAskService(provider, selector, assets_service, report_service)
                with TestClient(create_fastapi_app(ai_ask_service_instance=base)) as client:
                    for query, expected in questions:
                        with self.subTest(mode=mode, enabled=enabled, query=query):
                            response = client.post("/api/ai/ask/stream", json={"query": query, "topK": 5})
                            frames = list(parse_sse(response.content))
                            self.assertEqual(["answer", "done"], [name for name, _ in frames[-2:]])
                            searches = {step["step_id"] for name, step in frames
                                        if name.startswith("step_") and step["step_id"].startswith("search-")}
                            self.assertLessEqual(len(searches), 4)
                            answer = frames[-2][1]["data"]["response"]
                            if mode == "hybrid" and enabled:
                                self.assertFalse(answer["citations"] or answer["candidates"])
                                self.assertEqual("retrieval_unavailable", answer["status"])
                                external.recommend.assert_not_called()
                                continue
                            if mode == "external" or expected is None:
                                self.assertFalse(answer["citations"])
                                if expected is None:
                                    self.assertEqual("insufficient_evidence", answer["status"])
                                continue
                            self.assertEqual([self.metric], [c["assetId"] for c in answer["citations"]])
                            self.assertIn("排除离线设备", answer["answer"])
                            self.assertIn(expected, answer["answer"])
                            if expected == "所问业务限定条件的适用性":
                                self.assertEqual("partial_answer", answer["status"])

    def test_scoped_field_lookup_keeps_a_late_field_in_a_wide_parent(self):
        query = "在设备校准汇总表中，哪个字段表示机组标签？"
        plan = {"queryType": "natural_language", "keyConcepts": ["机组标签"],
                "queries": ["机组标签"], "supplementalQuery": None}
        with sqlite_catalog():
            with closing(sqlite3.connect(get_db_profile("retail_eval")["database"])) as conn, conn:
                conn.executemany(
                    "INSERT INTO p_asset_table (asset_id, table_name, table_cn_name) VALUES (?, ?, ?)",
                    [(self.parent, "CALIBRATION_SUMMARY", "设备校准汇总"),
                     (self.other, "DEVICE_ACTIVITY", "设备活动流水")],
                )
                conn.executemany(
                    "INSERT INTO p_asset_field (asset_id, field_name, field_cn_name) VALUES (?, ?, ?)",
                    [(self.other, "label", "机组标签"),
                     *((self.parent, f"extra_{n}", "外围字段") for n in range(25)),
                     (self.parent, "unit_label", "机组标签")],
                )
                field_id, = conn.execute("SELECT field_id FROM p_asset_field WHERE field_name='unit_label'").fetchone()
            mode = ModeAwareRetrievalProvider(local_retrieval_provider, None, lambda: {"retrievalMode": "local"})
            base = AIAskService(mode, RecordedSelector({query: plan}), assets_service, report_service)
            with TestClient(create_fastapi_app(ai_ask_service_instance=base)) as client:
                frames = list(parse_sse(client.post(
                    "/api/ai/ask/stream", json={"query": query, "topK": 1},
                ).content))
            planning = next(frame["data"] for event, frame in frames
                            if event == "step_complete" and frame["step_id"] == "planning")
            self.assertEqual({"机组标签", "设备校准汇总"}, set(planning["queries"]))
            self.assertEqual(["answer", "done"], [name for name, _ in frames[-2:]])
            answer = frames[-2][1]["data"]["response"]
            self.assertEqual([(self.parent, field_id)], [(c["assetId"], c["fieldId"]) for c in answer["citations"]])

    def test_ambiguous_basis_text_does_not_discharge_the_choice(self):
        self.m._indicator_registration = IndicatorRegistration(
            caliber="按订单数或用户数统计，统计依据待定。", definition="订单数、用户数",
        )
        scope = answer_scope("标定温度按订单数还是用户数统计？", [self.m], RegisteredEdges())
        self.assertIn("适用性", scope.gap)
        self.m._indicator_registration = IndicatorRegistration(
            caliber="不能按订单数统计，用户数也不适用。", definition="订单数、用户数",
        )
        self.assertIn("适用性", answer_scope(
            "标定温度按订单数还是用户数统计？", [self.m], RegisteredEdges(),
        ).gap)
        for caliber in ("按订单数或者用户数统计。", "按订单数，也可以按用户数统计。", "按订单数统计。此口径已废弃。",
                        "按订单数统计。最终口径待确认。", "按订单数统计（待确认）。",
                        "按订单数统计。是否包含离线设备仍待确认。"):
            self.m._indicator_registration = IndicatorRegistration(caliber=caliber, definition="订单数、用户数")
            self.assertIn("适用性", answer_scope(
                "标定温度按订单数还是用户数统计？", [self.m], RegisteredEdges(),
            ).gap)
        self.m._indicator_registration = IndicatorRegistration(
            caliber="按订单数而非用户数计算，不含取消或退款订单。", definition="订单数、用户数",
        )
        self.assertIn("适用性", answer_scope(
            "标定温度按付费订单数还是退款用户数统计？", [self.m], RegisteredEdges(),
        ).gap)
        self.assertFalse(answer_scope(
            "标定温度按订单数还是用户数统计？", [self.m], RegisteredEdges(),
        ).gap)
        self.m._indicator_registration = IndicatorRegistration(
            caliber="按订单数而非用户数计算，不计入取消订单的运费。", definition="订单数、用户数",
        )
        self.assertIn("适用性", answer_scope(
            "标定温度按订单数还是用户数统计？取消订单计入吗？", [self.m], RegisteredEdges(),
        ).gap)

    def test_unicode_namesakes_and_anchored_source_obligation(self):
        with sqlite_catalog():
            with closing(sqlite3.connect(get_db_profile("retail_eval")["database"])) as conn, conn:
                conn.executemany(
                    """INSERT INTO p_indicator_item
                       (indicator_pk, indicator_id, indicator_name, dimension_code,
                        status_code, registrar_name, registered_date)
                       VALUES (?, ?, ?, 'ops', 'enabled', '合成目录', '2025-01-01')""",
                    [(9001, "OBS_QUAL_A", "MÉTRIQUE"), (9002, "OBS_QUAL_B", "métrique"),
                     (9003, "OBS_QUAL_C", "Straße"), (9004, "OBS_QUAL_D", "STRASSE"),
                     (9005, "OBS_QUAL_E", "ΚΌΣΜΟΣ"), (9006, "OBS_QUAL_F", "κόσμος"),
                     *((9100 + n, f"OBS_{n}", "密集登记项" if n < 10 else f"独立登记项{n}")
                       for n in range(101))],
                )
            mode = ModeAwareRetrievalProvider(local_retrieval_provider, None, lambda: {"retrievalMode": "local"})
            base = AIAskService(mode, RecordedSelector({}), assets_service, report_service)
            with TestClient(create_fastapi_app(ai_ask_service_instance=base)) as client:
                def ask(query):
                    response = client.post("/api/ai/ask/stream", json={"query": query, "topK": 5})
                    return list(parse_sse(response.content))[-2][1]["data"]["response"]

                for name in ("Métrique", "Straße", "STRASSE", "ΚΌΣΜΟΣ"):
                    ambiguity = ask(f"{name}的计算公式是什么？")
                    self.assertIn("同名指标", ambiguity["answer"])
                    self.assertFalse(ambiguity["citations"])
                crowded = ask("密集登记项是什么？")
                self.assertIn("同名指标", crowded["answer"])
                self.assertFalse(crowded["citations"])
                addressed = ask("OBS_8（密集登记项）的计算公式是什么？")
                self.assertEqual(["OBS_8"], [ref["assetId"] for ref in addressed["citations"]])
                self.assertIn("登记公式", addressed["answer"])
                for query in ("销售额用哪一张表取数？", "What is the source table for ORD00001?"):
                    source = ask(query)
                    self.assertEqual("answered", source["status"], source)
                    self.assertEqual({"indicator", "table"}, {ref["assetType"] for ref in source["citations"]})
                definition = ask("销售额这个指标是什么？")
                self.assertIn("登记定义", definition["answer"])
                bounded = ask("What is ORD00001 for cancelled orders?")
                self.assertEqual("partial_answer", bounded["status"], bounded)
                self.assertIn("适用性", bounded["answer"])

    def test_all_home_examples_against_seeded_local_catalog(self):
        path = Path(__file__).resolve().parents[2] / "config/portal-recommendation-defaults.json"
        questions = json.loads(path.read_text())["ai_example"]
        registered = {
            "销售额": ("ORD00001", 22, "SUM(gross_sales_amount)"),
            "活动转化率": ("MKT00003", 26, "SUM(order_count)"),
            "可售库存量": ("INV00001", 25, "SUM(available_qty)"),
            "活跃会员数": ("MEM00002", 21, "SUM(active_member_count)"),
        }
        with sqlite_catalog(), patch.dict("os.environ", {"PUBLIC_CATALOG_PROFILE": "strict"}):
            mode = ModeAwareRetrievalProvider(local_retrieval_provider, None, lambda: {"retrievalMode": "local"})
            base = AIAskService(mode, RecordedSelector({}), assets_service, report_service)
            for identity_resolver in (None, lambda _: Identity("admin", "admin", "评测")):
                with TestClient(create_fastapi_app(ai_ask_service_instance=base, identity_resolver=identity_resolver)) as client:
                    for question in questions:
                        with self.subTest(question=question, admin=identity_resolver is not None):
                            response = client.post("/api/ai/ask/stream", json={"query": question})
                            self.assertEqual(200, response.status_code)
                            frames = list(parse_sse(response.content))
                            self.assertEqual(["answer", "done"], [kind for kind, _ in frames[-2:]])
                            answer = frames[-2][1]["data"]["response"]
                            done = frames[-1][1]["data"]
                            self.assertEqual("completed", done["status"])
                            self.assertEqual(answer["reasonCode"], done.get("reasonCode"))
                            self.assertEqual(
                                len({frame["step_id"] for kind, frame in frames if kind.startswith("step_")}),
                                done["stepCount"],
                            )
                            has_generation = any(frame["step_id"] == "generating" for _, frame in frames)
                            self.assertEqual(answer["generationStatus"] == "completed", has_generation)
                            registration = next((value for name, value in registered.items() if question.startswith(name)), None)
                            if registration:
                                metric, table, formula = registration
                                self.assertIn(("indicator", metric), {(c["assetType"], c["assetId"]) for c in answer["citations"]})
                                self.assertIn(("table", table), {(c["assetType"], c["assetId"]) for c in answer["citations"]})
                                self.assertIn(formula, answer["answer"])
                            else:
                                self.assertIn(answer["status"], ("answered", "partial_answer", "insufficient_evidence"))

    def test_invalid_selection_diagnostics_and_one_repair(self):
        scope = AnswerScope("explanation", [self.a, self.b], [self.a], single=True)
        cases = [
            ("invalid_json", "{"), ("invalid_structure", '{"questionType":[],"claims":[]}'),
            ("unknown_candidate_key", output(claim("not-present"))),
            ("wrong_asset_type", output(claim(assetType="report"))),
            ("field_parent_mismatch", output(claim(assetId=self.other, fieldId=self.left))),
            ("duplicate_claim", output(claim(), claim())),
            ("conflicting_claim", output(claim(), claim(role="related"))),
            ("missing_required_role", output(claim("e2"))),
            ("out_of_scope", output(claim(), claim("e2"))),
        ]
        for category, invalid in cases:
            for recovered in (True, False):
                with self.subTest(category=category, recovered=recovered):
                    provider = Mock()
                    provider.complete_json.side_effect = [invalid, output(claim()) if recovered else invalid]
                    with self.assertLogs("backend.app.services.answer_evidence", level="INFO") as logs:
                        _, selected, error = select_evidence(provider, "sensitive question", "all", scope)
                    calls = provider.complete_json.call_args_list
                    self.assertEqual(2, len(calls))
                    self.assertEqual(category, calls[1].kwargs["user_payload"]["selectionError"])
                    self.assertNotIn("sensitive question", str(logs.output))
                    self.assertNotIn("dry_temp", str(logs.output))
                    self.assertEqual([(self.a, "direct")] if recovered else [], selected)
                    self.assertEqual(recovered, error is None)

    def test_short_field_subject_requires_a_parent_when_names_overlap(self):
        first = self.a.model_copy(update={"display_name": "入口温度"})
        second = self.homonym.model_copy(update={"display_name": "出口温度"})
        for nodes in ([first, second], [second, first]):
            scope = answer_scope("温度字段是指哪个温度？", nodes, RegisteredEdges())
            self.assertFalse(scope.allowed)
            self.assertIn("父表", scope.gap)
            self.assertEqual([first], answer_scope("入口温度字段是什么意思？", nodes, RegisteredEdges()).allowed)
            self.assertEqual([second], answer_scope("DEVICE_RAW 的温度字段是什么意思？", nodes, RegisteredEdges()).allowed)
        self.assertEqual([first], answer_scope("温度字段的含义？", [first], RegisteredEdges()).allowed)

    def test_direct_claim_must_address_the_requested_attribute(self):
        query = "标定设备采用哪种参考标准？"
        other = self.a.model_copy(update={
            "display_name": "设备代码", "table_description": "参考标准", "match_reason": "参考标准",
        })
        proof = self.b.model_copy(update={"description": "参考标准由实验室登记"})
        for claims, accepted in (([claim()], False), ([claim("e2", "related")], False),
                                 ([claim(), claim("e2")], False), ([claim("e2")], True)):
            scope = answer_scope(query, [other, proof], RegisteredEdges())
            provider = Mock()
            provider.complete_json.return_value = output(*claims)
            _, selected, error = select_evidence(provider, query, "all", scope)
            self.assertIsNone(error)
            self.assertEqual([(proof, "direct")] if accepted else [], selected)
            self.assertEqual(not accepted, bool(scope.gap))
            provider.complete_json.assert_called_once()

    def test_attribute_evidence_does_not_cover_an_unrelated_extra_claim(self):
        query = "标定设备采用哪种参考标准？"
        proof = self.b.model_copy(update={"description": "参考标准由实验室登记"})
        scope = answer_scope(query, [proof, self.a], RegisteredEdges())
        provider = Mock()
        provider.complete_json.return_value = output(claim(), claim("e2", "related"))
        _, selected, error = select_evidence(provider, query, "all", scope)
        self.assertIsNone(error)
        self.assertFalse(selected)
        self.assertTrue(scope.gap)
        provider.complete_json.assert_called_once()

    def test_unknown_or_unregistered_attribute_is_not_an_answer(self):
        provider = Mock()
        provider.complete_json.return_value = output(claim())
        for statement in ("参考标准", "目录未登记参考标准", "参考标准待确认", "不包含参考标准"):
            target = self.a.model_copy(update={"description": statement})
            scope = AnswerScope("general", [target])
            _, selected, error = select_evidence(provider, "标定时用什么参考标准？", "all", scope)
            self.assertIsNone(error)
            self.assertFalse(selected, statement)
            self.assertTrue(scope.gap)

    def test_field_locator_is_not_a_missing_attribute(self):
        provider = Mock()
        provider.complete_json.return_value = output(claim())
        target = self.a.model_copy(update={"description": "记录设备温度，单位为摄氏度"})
        for query in ("温度用哪个字段？", "温度使用哪个字段记录？", "温度用什么字段存储？", "温度用哪一列来表示？"):
            with self.subTest(query=query):
                scope = answer_scope(query, [target], RegisteredEdges())
                result = RagRecommendationsResponse(
                    query=query, status="available", count=1, elapsedMs=1,
                    recommendations=[RagRecommendation(
                        assetId=target.asset_id, fieldId=target.field_id,
                        assetType="field", name=target.name,
                        relatedTable={"assetId": target.asset_id, "name": target.table_name},
                    )],
                )
                result._search_terms = {identity(target): {"温度"}}
                _, selected, error = select_evidence(provider, query, "all", scope, retrievals=[result])
                self.assertIsNone(error)
                self.assertEqual([(target, "direct")], selected)

    def test_missing_description_preserves_identity_and_marks_explanation_incomplete(self):
        scope = AnswerScope("explanation", [self.a], [self.a])
        provider = Mock()
        provider.complete_json.return_value = output(claim())
        _, selected, error = select_evidence(provider, "该字段的业务含义是什么？", "all", scope)
        self.assertIsNone(error)
        self.assertEqual([(self.a, "direct")], selected)
        self.assertTrue(scope.gap)

    def test_bad_semantics_with_correct_indicator_citation(self):
        expected = {("indicator", self.metric, None)}
        body = "优惠前金额与实付不同，但GMV按实付，SUM(sales_amount)，包含已取消订单，退款计入GMV。"
        checks = semantic_checks({"id": "gmv-caliber"}, body, expected, expected, expected, RegisteredEdges())
        self.assertTrue(checks["targets"])
        for facet in ("grossFormula", "cancelled", "refunds"):
            self.assertFalse(checks[facet])

    def test_all_entry_points_and_revocation_during_selection(self):
        with sqlite_catalog():
            enabled = True
            class Selector(RecordedSelector):
                revoke = False
                def complete_json(self, **kwargs):
                    nonlocal enabled
                    if self.revoke and "candidates" in kwargs["user_payload"]:
                        enabled = False
                    return super().complete_json(**kwargs)
            selector = Selector({})
            mode = ModeAwareRetrievalProvider(local_retrieval_provider, None, lambda: {"retrievalMode": "local"},
                                              access_checker=lambda *_: enabled)
            base = AIAskService(mode, selector, assets_service, report_service)
            with TestClient(create_fastapi_app(ai_ask_service_instance=base)) as client:
                for suffix in ("", "/progress", "/stream"):
                    for question, expected in ((DUAL, {(22, 179), (22, 180)}),
                                               ("DWS_TRADE_SALES_STAT_1D.sales_amount", {(22, 179)}),
                                               ("sales_amount", {(13, 109), (19, 156), (22, 179)})):
                        for selector.revoke in (False, True):
                            enabled = True
                            r = client.post("/api/ai/ask"+suffix, json={"query": question})
                            self.assertEqual(200, r.status_code)
                            if suffix == "/stream":
                                frames = list(parse_sse(r.content))
                                self.assertEqual(["answer", "done"], [n for n, _ in frames[-2:]])
                                body = frames[-2][1]["data"]["response"]
                            elif suffix:
                                body = json.loads(r.text.strip().splitlines()[-1].removeprefix("data: "))
                            else:
                                body = r.json()
                            if selector.revoke:
                                self.assertEqual("retrieval_unavailable", body["status"])
                                self.assertEqual([], body["citations"])
                            else:
                                self.assertEqual("answered", body["status"], body)
                                self.assertEqual(expected, {(c["assetId"], c["fieldId"]) for c in body["citations"]})
                                self.assertTrue(all(c["assetType"] == "field" for c in body["candidates"]))

    def test_current_local_semantics_refuse_missing_evidence_without_citations(self):
        rows = asyncio.run(replay_answers())
        self.assertEqual(28, len(rows))
        changed_handoffs = {name for name, row in rows.items() if not row.get("handoffIdentitiesMatch", True)}
        self.assertEqual({"sales-table-2", "gross-field-2", "gmv-caliber-2", "order-api-2"}, changed_handoffs)
        for name, row in rows.items():
            with self.subTest(name=name):
                self.assertTrue(row["terminalComplete"])
                if name in {"sales-table-2", "gross-field-2"}:
                    self.assertEqual("insufficient_evidence", row["status"])
                    self.assertEqual([], row["citations"])
                    self.assertEqual(["citation_mismatch", "answer_status", "missing_point"], row["frozenFailures"])
                    continue
                if "semantic" in row:
                    self.assertTrue(row["selectionCorrect"] and row["finalCitationsCorrect"])
                    self.assertTrue(all(row["semantic"].values()), row)
                expected = {"gmv-caliber-1": ["citation_mismatch"], "gmv-caliber-2": ["answer_status"]}
                self.assertEqual(expected.get(name, []), row["frozenFailures"])

    def test_frozen_and_independent_semantic_replay(self):
        with recorded_local_inputs():
            rows = asyncio.run(replay_answers())
        self.assertEqual(28, len(rows))
        for name, row in rows.items():
            with self.subTest(name=name):
                self.assertTrue(row["terminalComplete"])
                if name == "order-api-2":
                    # The retired multi-key inputs return three APIs with
                    # no named target. The current literal case above still
                    # requires the original answer and ORDER_QUERY citation.
                    self.assertTrue(row["handoffIdentitiesMatch"])
                    self.assertEqual(["api/ORDER_QUERY"], row["authoritativeHits"])
                    self.assertEqual("insufficient_evidence", row["status"])
                    self.assertEqual([], row["citations"])
                    self.assertEqual(["citation_mismatch", "answer_status", "missing_point"], row["frozenFailures"])
                    continue
                if "semantic" in row:
                    self.assertTrue(row["selectionCorrect"] and row["finalCitationsCorrect"])
                    self.assertTrue(all(row["semantic"].values()), row)
                self.assertTrue(row.get("handoffIdentitiesMatch", True))
                expected = {
                    "gmv-caliber-1": ["citation_mismatch"],
                    "gmv-caliber-2": ["answer_status"],
                }
                self.assertEqual(expected.get(name, []), row["frozenFailures"])
