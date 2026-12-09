import json
import unittest
from unittest.mock import patch

from scripts import architecture_guard as guard


BASE = "a" * 40
PLANNER = "backend/app/services/local_query_plan.py"
USE = "backend/app/services/use_plan.py"
SOURCE = b"""def local_keywords(terms, limit):
    return sorted(terms, key=lambda term: -len(term))[:limit]
"""
CALLER = b"""from .local_query_plan import local_keywords as compile_terms

def discover(terms):
    return compile_terms(terms, 5)
"""


def with_baseline(files):
    errors, debt = guard.scan(files, {})
    assert not errors
    return files | {
        guard.BASELINE: json.dumps({
            "version": 1, "audited_base": BASE, "entries": list(sorted(debt.elements())),
        }).encode(),
    }


class ArchitectureGuardTests(unittest.TestCase):
    def setUp(self):
        self.base = with_baseline({PLANNER: SOURCE, USE: CALLER})

    def codes(self, candidate):
        return guard.compare(self.base, candidate, BASE)[0]

    def assertRule(self, rule, candidate):
        self.assertTrue(any(rule in item for item in self.codes(candidate)), self.codes(candidate))

    def test_baseline_and_ordinary_search_and_evidence_are_allowed(self):
        source = br'''import re
from collections import Counter

def verify(parent, field, aliases, candidates, bound):
    fragments = re.findall(r"[\u3400-\u9fff]+", parent.display_name)
    eligible = {item.identity: item for item in candidates if item.parent_id == parent.id}
    evidence_types = Counter(item.kind for item in eligible.values())
    return sorted(eligible.values(), key=lambda item: (item.kind, item.identity))[:bound]
'''
        self.assertFalse(self.codes(self.base | {"backend/app/authority.py": source}))

    def test_known_rewrite_cannot_change_expand_move_copy_or_be_renamed(self):
        self.assertRule(guard.REWRITE, self.base | {PLANNER: SOURCE.replace(b"-len", b"len")})
        renamed = SOURCE.replace(b"local_keywords", b"candidate_terms").replace(b"terms", b"words")
        self.assertRule(guard.REWRITE, self.base | {"backend/app/copied.py": renamed})
        moved = {path: data for path, data in self.base.items() if path != PLANNER}
        self.assertRule(guard.REWRITE, moved | {"backend/app/moved.py": renamed})
        self.assertRule(guard.REWRITE, self.base | {USE: CALLER.replace(b"terms, 5", b"terms, 10")})

    def test_wrapper_and_constant_dynamic_import_are_new_edges(self):
        for new_code in (
            b"from .local_query_plan import local_keywords as helper\nwrapper = helper\n",
            b"import importlib as loader\nplan = loader.import_module('.local_query_plan', __package__)\n"
            b"def discover(text):\n    return plan.local_keywords(text, 7)\n",
        ):
            with self.subTest(source=new_code):
                self.assertRule(guard.REWRITE, self.base | {"backend/new_consumer.py": new_code})

    def test_new_module_reexport_is_itself_a_debt_edge(self):
        changed = self.base | {
            "backend/app/proxy.py": b"from .local_query_plan import local_keywords as forwarded\n",
            "backend/app/use_proxy.py": b"from .proxy import forwarded\n"
                                      b"def discover(terms): return forwarded(terms, 50)\n",
        }
        self.assertRule(guard.REWRITE, changed)

    def test_retired_signature_still_rejects_reintroduction(self):
        retired = with_baseline({})
        signature = next(row[6] for row in guard.load_baseline(self.base)[1] if row[6])
        renamed = SOURCE.replace(b"local_keywords", b"candidate_terms")
        with patch.dict(guard.KNOWN_CLONES, {signature: (guard.REWRITE, "local_keywords")}):
            failures, _ = guard.compare(retired, retired | {"backend/app/renamed.py": renamed}, BASE)
        self.assertTrue(any(guard.REWRITE in item for item in failures), failures)

    def test_changes_to_legacy_discovery_budgets_cannot_expand_ratchet(self):
        path = "backend/app/services/indicator_development_search.py"
        files = {path: b"_DIRECTORY_LIMIT = 100\n_ROLE_LIMIT = 8\n"}
        base = with_baseline(files)
        failures, _ = guard.compare(
            base, base | {path: files[path].replace(b"100", b"1000").replace(b"8", b"80")}, BASE,
        )
        self.assertTrue(any("legacy budget _DIRECTORY_LIMIT" in item for item in failures))
        self.assertTrue(any("legacy budget _ROLE_LIMIT" in item for item in failures))

    def test_fuzzy_token_frequency_and_fusion_are_distinct_rules(self):
        cases = [
            (guard.MATCHING, b"from difflib import SequenceMatcher as S\ndef f(a, b): return S(None, a, b).ratio()"),
            (guard.MATCHING, br'''import re
def f(text):
    return re.findall(r"[a-z]+|[\u3400-\u9fff]+", text)
'''),
            (guard.MATCHING, b"def f(freq, hits): return sum(1/freq[token] for token in hits)"),
            (guard.FUSION, b"def f(scores, key, rank): scores[key] += 1 / (60 + rank)"),
            (guard.DISCOVERY, b"def f(catalog): return catalog.get_indicator_page(keyword='term')"),
            (guard.DISCOVERY, b"from .indicator_development_search import IndicatorSearch as S\n"
             b"def f(catalog, role):\n    finder = S(catalog)\n    return finder.role(role, [])\n"),
        ]
        for rule, source in cases:
            with self.subTest(rule=rule, source=source):
                self.assertRule(rule, self.base | {"backend/app/synthetic.py": source})

    def test_dependencies_and_test_boundaries(self):
        legal = {"backend/requirements.txt": b"FastAPI==1\nSQLAlchemy==2\nhttpx==1\n"}
        self.assertFalse(self.codes(self.base | legal))
        self.assertRule("DAP-DEP-01", self.base | {
            "backend/requirements.txt": b"-r constraints-ai.txt\n",
            "backend/constraints-ai.txt": b"Sentence_Transformers[cpu]==3\n",
        })
        self.assertRule("DAP-DEP-01", self.base | {"backend/new.py": b"import dap_rag_lab as x\n"})
        self.assertRule(guard.DISCOVERY, self.base | {
            "backend/new.py": b"from backend.tests import discovery\n",
        })

    def test_ratchet_allows_deletion_with_a_matching_reduction(self):
        retired = with_baseline({})
        self.assertRule("archive the recognition signature", retired)
        signatures = {row[6]: (row[0], row[4]) for row in guard.load_baseline(self.base)[1] if row[6]}
        with patch.dict(guard.KNOWN_CLONES, signatures):
            self.assertFalse(self.codes(retired))
        self.assertRule("stale baseline", {guard.BASELINE: self.base[guard.BASELINE]})
        self.assertRule("new or changed debt", self.base | with_baseline({}))

    def test_extra_debt_and_self_updated_baseline_fail(self):
        candidate = with_baseline({
            PLANNER: SOURCE,
            USE: CALLER.replace(b"terms, 5", b"terms, 10"),
        })
        self.assertRule("expanded baseline", candidate)
        # Replacing an old observation with a new one cannot preserve a count budget.
        self.assertEqual(len(guard.load_baseline(candidate)[1]), len(guard.load_baseline(self.base)[1]))

    def test_budget_only_rrf_and_query_top_k_changes_are_new_debt(self):
        path = "backend/app/services/ai_ask_execution_service.py"
        source = b"_RRF_K = 60\n_MAX_TOTAL_SEARCHES = 4\n_MAX_INITIAL_QUERIES = 3\n"
        base = with_baseline({path: source, PLANNER: SOURCE, USE: CALLER})
        for old, new in ((b"60", b"61"), (b"= 4", b"= 40"), (b"= 3", b"= 30")):
            with self.subTest(old=old):
                failures, _ = guard.compare(base, base | {path: source.replace(old, new)}, BASE)
                self.assertEqual(len(failures), 2)  # new and stale fingerprints
        failures, _ = guard.compare(base, base | {USE: CALLER.replace(b", 5", b", 50")}, BASE)
        self.assertTrue(any("new or changed debt" in problem for problem in failures))

    def test_shared_shortlist_cutoff_cannot_change_by_constant_only(self):
        path = guard.FUSION_CUTOFF_PATH
        source = b"_MAX_CANDIDATES = 20\n"
        base = self.base | {path: source}
        failures, _ = guard.compare(base, base | {path: b"_MAX_CANDIDATES = 200\n"}, BASE)
        self.assertEqual(len(failures), 1)
        self.assertIn(f"{guard.FUSION} {path}:<module>: new or changed shared cutoff binding", next(iter(failures)))
        self.assertEqual(guard.compare(base, base | {path: source + b"_EVIDENCE_BUDGET = 80\n"}, BASE),
                         (set(), []))

    def test_shared_cutoff_binding_and_consumption_ratchet(self):
        cutoff, execution = guard.FUSION_CUTOFF_PATH, guard.FUSION_EXECUTION_PATH
        source = b'_MAX_CANDIDATES = 20\n'
        merge = b'''from .ai_ask_service import _MAX_CANDIDATES
class AIAskExecutionService:
    def _merge_results(self, ranked):
        return ranked[:_MAX_CANDIDATES]
'''
        base = with_baseline({cutoff: source, execution: merge})
        for change in (
            {cutoff: source + b'_MAX_CANDIDATES = 200\n'},
            {cutoff: source + b'if active:\n    _MAX_CANDIDATES: int = 200\n'},
            {cutoff: b'if active:\n    _MAX_CANDIDATES = 20\n'},
            {cutoff: source + b'def f():\n    global _MAX_CANDIDATES\n    _MAX_CANDIDATES *= 10\n'},
            {cutoff: b'from .budget import SHARED\n_MAX_CANDIDATES = SHARED\n'},
            {execution: merge.replace(b'ranked[:_MAX_CANDIDATES]', b'ranked[:200]')},
            {execution: merge.replace(b'ranked[:_MAX_CANDIDATES]', b'ranked[:_MAX_CANDIDATES] if preserve_types else ranked')},
            {'backend/app/startup.py': b'from .services import ai_ask_execution_service as m\nopts = m\nopts._MAX_CANDIDATES = 100\n'},
            {execution: merge.replace(b'class ', b'cap = _MAX_CANDIDATES\ncap = 200\nclass ').replace(
                b'ranked[:_MAX_CANDIDATES]', b'ranked[:cap]')},
            {execution: merge + b'from . import ai_ask_service as options\nmodule = options\nmodule._MAX_CANDIDATES = 200\n'},
        ):
            with self.subTest(change=change):
                errors, _ = guard.compare(base, base | change, BASE)
                self.assertTrue(any('shared cutoff' in error for error in errors), errors)
        unrelated = {cutoff: source + b'_PARENT_EVIDENCE_LIMIT = 100\n',
                     execution: merge.replace(b'import _MAX_CANDIDATES', b'import _MAX_CANDIDATES, Other')}
        self.assertFalse(guard.compare(base, base | unrelated, BASE)[0])
        retired = with_baseline({})
        self.assertFalse(guard.compare(base, retired, BASE)[0])
        self.assertTrue(guard.compare(retired, base, BASE)[0])
        self.assertEqual(guard.cutoff_changes(base, retired), set())
        self.assertTrue(guard.cutoff_changes(retired, base))

    def test_cutoff_caps_selected_branch_and_keeps_sibling_aliases_independent(self):
        path = guard.FUSION_EXECUTION_PATH
        source = b'''class AIAskExecutionService:
    def _merge_results(self, ranked, preserve_types):
        if preserve_types and len(ranked) > _MAX_CANDIDATES:
            return ranked[:_MAX_CANDIDATES]
        return ranked[:_MAX_CANDIDATES]
    def select(self, ranked):
        limit = _MAX_CANDIDATES
        return ranked[:limit]
    def evidence(self):
        limit = 50
        return limit
'''
        before = {path: source}
        self.assertTrue(guard.cutoff_changes(before, {path: source.replace(b'            return ranked[:_MAX_CANDIDATES]',
                                                                                    b'            return ranked')}))
        self.assertTrue(guard.cutoff_changes(before, {path: source.replace(b'        return ranked[:_MAX_CANDIDATES]\n    def select',
            b'        if preserve_types:\n            return ranked\n        return ranked[:_MAX_CANDIDATES]\n    def select')}))
        self.assertFalse(guard.cutoff_changes(before, {path: source.replace(b'limit = 50', b'limit = 80')}))

    def test_literal_dynamic_loader_alias_is_an_edge_but_evidence_text_is_not(self):
        path = "backend/app/new_consumer.py"
        source = b"""import importlib as imports
loader = imports.import_module
load = loader
plan = load(name='.local_' + 'query_plan', package=__package__)
"""
        failures = self.codes(self.base | {path: source})
        self.assertTrue(any("edge local_query_plan" in item for item in failures), failures)
        benign = b"""def evidence(parent):
    return {'formula': '1 / (60 + rank)', 'parent': parent.id,
            'citation': 'local_query_plan.local_keywords'}
"""
        self.assertFalse(self.codes(self.base | {path: benign}))

    def test_dynamic_helper_alias_still_fingerprints_call_arguments(self):
        path = 'backend/app/consumer.py'
        source = b'''from importlib import import_module as load
plan = load('backend.app.services.local_query_plan')
rewrite: object = plan.local_keywords
alias = rewrite
alias(query, 5)
'''
        original = with_baseline({path: source})
        errors, _ = guard.compare(original, original | {path: source.replace(b'query, 5', b'query, 50')}, BASE)
        self.assertTrue(any('new or changed debt' in error and 'edge local_query_plan.local_keywords' in error
                            for error in errors), errors)
        self.assertFalse(guard.compare(original, original, BASE)[0])

    def test_loader_source_order_lexical_scopes_and_annotation_forms(self):
        def scan(source, extras=None):
            reviews = set()
            hard, debt = guard.scan({'backend/app/consumer.py': source} | (extras or {}), {}, loader_reviews=reviews)
            return hard, sum(debt.values()), reviews

        for source, count in (
            (b"import importlib\nimportlib.import_module('local_query_plan')", 1),
            (b"from builtins import __import__ as load\nload('local_query_plan')", 1),
            (b"from importlib import import_module as load\ncopy: object = load\ncopy('local_query_plan')", 1),
            (b"from importlib import import_module as load\ncopy: load\ncopy('local_query_plan')", 0),
            (b"from importlib import import_module as load\nload: object\nload('local_query_plan')", 1),
            (b"from importlib import import_module as load\ndef f(load): return load('local_query_plan')", 0),
            (b"from importlib import import_module as load\ndef f():\n load('local_query_plan')\n load = other", 0),
            (b"from importlib import import_module as load\ndef f():\n load: object\n load('local_query_plan')", 0),
            (b"from importlib import import_module as load\ndef f(): return load('local_query_plan')", 1),
            (b"from importlib import import_module as load\ndef f():\n global load\n return load('local_query_plan')", 1),
            (b"from importlib import import_module as load\ntry: load('local_query_plan')\nexcept ImportError: pass", 1),
            (b"from importlib import import_module as load\nwith lock: load('local_query_plan')", 1),
            (b"from importlib import import_module as load\nfor row in rows: load('local_query_plan')", 1),
            (b"import importlib\nimportlib = importlib.import_module('importlib')\nimportlib.import_module('local_query_plan')", 1),
            (b"for registry[__import__('local_query_plan')] in rows: pass", 1),
            (b"with ctx as registry[__import__('local_query_plan')]: pass", 1),
            (b"for registry['local_query_plan'] in rows: pass\nwith ctx as registry['local_query_plan']: pass", 0),
            (b"from importlib import import_module as load\ndef f(rows):\n [load for load in rows]\n return load('local_query_plan')", 1),
            (b"def f(arg: __import__('local_query_plan').T): pass", 1),
            (b"from __future__ import annotations\ndef f(arg: __import__('local_query_plan').T): pass", 0),
            (b"try: risky()\nexcept __import__('local_query_plan').Error: pass", 1),
            (b"registry[__import__('local_query_plan')] = handler", 1),
            (b"registry[__import__('local_query_plan')] += 1", 1),
            (b"del registry[__import__('local_query_plan')]", 1),
            (b"registry['__import__(local_query_plan)'] = handler", 0),
            (b"match value:\n case 1:\n  def f(): return __import__('local_query_plan')", 1),
            (b"match value:\n case loader:\n  loader('local_query_plan')", 0),
            (b"if (plan := __import__('local_query_plan')): pass", 1),
            (b"[__import__('local_query_plan') for row in rows]", 1),
            (b"[__import__('local_query_plan') for __import__ in callbacks]", 0),
            (b"from importlib import import_module as load\nload('local_query_plan').local_keywords(query, 5)", 2),
            (b"def f():\n from importlib import import_module as load\n return load('local_query_plan')\n"
             b"def g(): return load('local_query_plan')", 1),
            (b"from importlib import import_module as load\nload = ordinary\nload('local_query_plan')", 0),
            (b"from importlib import import_module as load\nif False: load('local_query_plan')", 0),
            (b"from importlib import import_module as load\nif flag: load('local_query_plan')", 1),
            (b"if flag:\n from importlib import import_module as load\nelse:\n from importlib import import_module as load\n"
             b"load('local_query_plan')", 1),
        ):
            with self.subTest(source=source):
                hard, edges, reviews = scan(source)
                self.assertEqual((hard, edges, reviews), (set(), count, set()))

        proxy = {'backend/app/proxy.py': b'from importlib import import_module as load\nforward: object = load\n'}
        for source in (b'from .proxy import forward\nforward("local_query_plan")',
                       b'from . import proxy as p\np.forward("local_query_plan")',
                       b'import backend.app.proxy\nbackend.app.proxy.forward("local_query_plan")'):
            with self.subTest(source=source):
                self.assertEqual(scan(source, proxy), (set(), 1, set()))
        self.assertEqual(scan(b'from .proxy import forward\ncitation = "forward(local_query_plan)"', proxy),
                         (set(), 0, set()))

    def test_loader_uncertainty_goes_to_review_not_a_fabricated_edge(self):
        cases = (
            b'from importlib import import_module as load\nload(user_string)',
            b'from importlib import import_module as load\nif flag: load = ordinary\nload("local_query_plan")',
            b'from importlib import import_module as load\ndef f(): return load("local_query_plan")\nload = ordinary',
            b'from importlib import import_module as load\ndef f():\n global load\n load("local_query_plan")\n load = other',
            b'import importlib\ngetattr(importlib, function_name)("local_query_plan")',
            b'import importlib\nimportlib.import_module = other\nimportlib.import_module("local_query_plan")',
            b'from importlib import import_module as load\ndef replace():\n global load\n load = other\n'
            b'replace()\nload("local_query_plan")',
            b'import importlib\nload = importlib.import_module if flag else other\nload(name)',
            b'import importlib\ndef setup():\n global load\n load = importlib.import_module\nsetup()\nload(name)',
            b'import importlib\ndef setup(fn=importlib.import_module): return fn(name)',
            b'__import__("torch", globals(), locals(), (), 1)',
        )
        for source in cases:
            with self.subTest(source=source):
                reviews = set()
                self.assertEqual(guard.scan({'backend/app/consumer.py': source}, {}, loader_reviews=reviews),
                                 (set(), {}))
                self.assertTrue(reviews)
        hard, _ = guard.scan({'backend/app/consumer.py': b'__import__("torch")'}, {})
        self.assertTrue(any('DAP-DEP-01' in finding for finding in hard))
        reviews = set()
        guard.scan({'backend/app/settings.py': b'if (token := getenv(name)) and token.strip(): pass'},
                   {}, loader_reviews=reviews)
        self.assertFalse(reviews)

    def test_changed_export_reports_unresolved_loader_in_an_unchanged_caller(self):
        exporter, consumer = 'backend/app/proxy.py', 'backend/app/consumer.py'
        base = with_baseline({exporter: b'def read(value): return value\n',
                              consumer: b'from .proxy import read\nread(runtime_value)\n'})
        head = base | {exporter: b'from importlib import import_module as read\n'}
        reviews = set()
        self.assertFalse(guard.compare(base, head, BASE, loader_reviews=reviews)[0])
        self.assertEqual(reviews, {(consumer, 2)})

    def assertLoaderLocation(self, bad, good):
        path = 'backend/app/review_fixture.py'
        blocked, _ = guard.scan({path: bad}, {})
        self.assertTrue(any(f'DAP-DEP-01 {path}:' in finding and finding.endswith(': torch')
                            for finding in blocked), blocked)
        reviews = set()
        self.assertEqual(guard.scan({path: good}, {}, loader_reviews=reviews), (set(), {}))
        self.assertFalse(reviews)

    def test_review_eager_annotations_include_module_parameter_and_return(self):
        for source in (
            b"value: __import__('torch').Tensor",
            b"def f(value: __import__('torch').Tensor): pass",
            b"def f() -> __import__('torch').Tensor: pass",
        ):
            with self.subTest(source=source):
                self.assertLoaderLocation(source, b'from __future__ import annotations\n' + source)
        # A local variable annotation does not execute under Python 3.11–3.13.
        self.assertFalse(guard.scan({'backend/app/fixture.py': b"def f(): value: __import__('torch').Tensor"}, {})[0])

    def test_review_except_type_is_evaluated_before_handler_target(self):
        for keyword in (b'except ', b'except* '):
            source = b'try: risky()\n' + keyword + b"__import__('torch').Error as __import__: pass"
            self.assertLoaderLocation(source, source.replace(b"__import__('torch').Error", b'LookupError'))

    def test_review_evaluated_assignment_targets(self):
        for source in (
            b"registry[__import__('torch')] = handler",
            b"__import__('torch').entry = handler",
            b"registry[__import__('torch')] += 1",
            b"del __import__('torch').entry",
        ):
            with self.subTest(source=source):
                self.assertLoaderLocation(source, source.replace(b"__import__('torch')", b'module'))

    def test_review_match_nested_function_retains_lexical_loader(self):
        source = b"match selector:\n case 1:\n  def helper(): return __import__('torch')"
        self.assertLoaderLocation(source, source.replace(b'helper()', b'helper(__import__)'))

    def test_review_loader_obtained_by_importing_importlib(self):
        source = b"import importlib\nimportlib = importlib.import_module('importlib')\nimportlib.import_module('torch')"
        self.assertLoaderLocation(source, source.replace(b"import_module('torch')", b"import_module('math')"))

    def test_review_sync_and_async_for_with_targets_evaluate_expressions(self):
        for source in (
            b"for registry[__import__('torch')] in items: pass",
            b"with ctx as __import__('torch').entry: pass",
            b"async def f():\n async for registry[__import__('torch')] in items: pass",
            b"async def f():\n async with ctx as __import__('torch').entry: pass",
        ):
            with self.subTest(source=source):
                self.assertLoaderLocation(source, source.replace(b"__import__('torch')", b'target'))

    def test_review_cutoff_parameter_shadow_and_default_are_ratcheted(self):
        path = guard.FUSION_EXECUTION_PATH
        source = b'''from .ai_ask_service import _MAX_CANDIDATES
class AIAskExecutionService:
    def _merge_results(self, rows):
        return rows[:_MAX_CANDIDATES]
'''
        files = with_baseline({path: source})
        for declaration in (b', *, _MAX_CANDIDATES: int = 200', b', _MAX_CANDIDATES=200, /',
                            b', _MAX_CANDIDATES=200', b', *, _MAX_CANDIDATES', b', **_MAX_CANDIDATES'):
            with self.subTest(declaration=declaration):
                proposed = source.replace(b'rows):', b'rows' + declaration + b'):')
                errors, _ = guard.compare(files, files | {path: proposed}, BASE)
                self.assertTrue(any('new or changed shared cutoff binding' in error for error in errors), errors)
        audited = source.replace(b'rows):', b'rows, *, _MAX_CANDIDATES=20):')
        errors, _ = guard.compare(files | {path: audited}, files | {path: audited.replace(b'=20', b'=200')}, BASE)
        self.assertTrue(any('new or changed shared cutoff binding' in error for error in errors), errors)
        self.assertFalse(guard.compare(files, files | {path: source.replace(b'rows):', b'rows, *, evidence_limit=200):')}, BASE)[0])

    def test_review_loop_carried_loader_uses_manual_review(self):
        source = b"for i in range(2):\n if i: load('torch')\n from importlib import import_module as load"
        path = 'backend/app/fixture.py'
        for candidate, expected in ((source, {(path, 2)}),
                                    (source.replace(b'from importlib import import_module as load', b'load = ordinary'), set())):
            with self.subTest(source=candidate):
                reviews = set()
                self.assertEqual(guard.scan({path: candidate}, {}, loader_reviews=reviews), (set(), {}))
                self.assertEqual(reviews, expected)

    def test_review_cutoff_tracks_for_targets_without_tracking_ordinary_loop_variables(self):
        path = guard.FUSION_EXECUTION_PATH
        source = b'class AIAskExecutionService:\n async def _merge_results(self, rows):\n  return rows[:_MAX_CANDIDATES]'
        files = with_baseline({path: source})
        for prefix in (b'for', b'async for'):
            with self.subTest(prefix=prefix):
                loop = b'  ' + prefix + b' _MAX_CANDIDATES in changes: pass\n'
                proposed = source.replace(b'  return', loop + b'  return')
                errors, _ = guard.compare(files, files | {path: proposed}, BASE)
                self.assertTrue(any('new or changed shared cutoff binding' in error for error in errors), errors)
                ordinary = source.replace(b'  return', loop.replace(b'_MAX_CANDIDATES', b'count') + b'  return')
                self.assertFalse(guard.compare(files, files | {path: ordinary}, BASE)[0])

    def test_review_expression_scopes_and_short_circuit_preserve_literal_import(self):
        for bad, good in (
            (b"[None for registry[__import__('torch')] in items]", b"[None for registry['torch'] in items]"),
            (b"lambda dep=__import__('torch'): dep", b"lambda dep='torch': dep"),
            (b"False and (__import__ := object())\n__import__('torch')", b"True or __import__('torch')"),
            (b"from importlib import import_module as load\ndef outer(load):\n def nested():\n  global load\n  load('torch')",
             b"from importlib import import_module as load\ndef outer(load):\n def nested(): load('torch')"),
        ):
            with self.subTest(source=bad):
                self.assertLoaderLocation(bad, good)
        path = 'backend/app/fixture.py'
        reviews = set()
        source = b"from importlib import import_module as load\ndef f(): load('torch')\nf()\ndel load"
        self.assertEqual(guard.scan({path: source}, {}, loader_reviews=reviews), (set(), {}))
        self.assertEqual(reviews, {(path, 2)})

    def test_review_builtin_is_visible_on_first_loop_iteration_before_rebind(self):
        bad = b"for i in range(1):\n __import__('torch')\n __import__ = object()"
        good = b"for i in range(1):\n __import__ = object()\n __import__('torch')"
        self.assertLoaderLocation(bad, good)

    def test_review_class_comprehension_and_lambda_use_lexical_scope(self):
        body = b"class C:\n __import__ = object()\n"
        for bad, good in (
            (b" data = [__import__('torch') for i in range(1)]", b" data = [i for i in __import__('torch')]"),
            (b" f = lambda: __import__('torch')", b" f = lambda value=__import__('torch'): value"),
        ):
            with self.subTest(source=bad):
                self.assertLoaderLocation(body + bad, body + good)

    def test_review_handler_can_see_intermediate_loader_binding(self):
        path = 'backend/app/fixture.py'
        source = b"try:\n from importlib import import_module as load\n risky()\n load = object()\nexcept Exception: load('torch')"
        for candidate, expected in ((source, {(path, 5)}),
                                    (source.replace(b'from importlib import import_module as load', b'load = ordinary'), set())):
            with self.subTest(candidate=candidate):
                reviews = set()
                self.assertEqual(guard.scan({path: candidate}, {}, loader_reviews=reviews), (set(), {}))
                self.assertEqual(reviews, expected)

    def test_review_deferred_function_preserves_implicitly_shadowed_builtin(self):
        path = 'backend/app/fixture.py'
        source = b"def f(): return __import__('torch')\nf()\n__import__ = object()"
        for candidate, expected in ((source, {(path, 1)}),
                                    (b"__import__ = object()\ndef f(): return __import__('torch')\nf()", set()),
                                    (b"def f(__import__): return __import__('torch')", set())):
            with self.subTest(candidate=candidate):
                reviews = set()
                self.assertEqual(guard.scan({path: candidate}, {}, loader_reviews=reviews), (set(), {}))
                self.assertEqual(reviews, expected)

    def test_review_nested_class_body_does_not_inherit_outer_class_namespace(self):
        body = b"class C:\n __import__ = object()\n"
        self.assertLoaderLocation(body + b" class D: dep = __import__('torch')",
                                  body + b" class D(__import__('torch')): pass")

    def test_review_break_can_export_intermediate_loader_binding(self):
        path = 'backend/app/fixture.py'
        source = b"for item in queue:\n from importlib import import_module as load\n if ready(item): break\n load = object()\nload('torch')"
        for candidate, expected in ((source, {(path, 5)}), (source.replace(b'if ready(item): break', b'pass'), set())):
            with self.subTest(candidate=candidate):
                reviews = set()
                self.assertEqual(guard.scan({path: candidate}, {}, loader_reviews=reviews), (set(), {}))
                self.assertEqual(reviews, expected)

    def test_review_comprehension_walrus_joins_enclosing_binding(self):
        path = 'backend/app/fixture.py'
        for expr in (
            b'[(load := loader) for _ in items]',
            b'[(load := loader) for row in rows for _ in row]',
            b'[[(load := loader) for _ in row] for row in rows]',
            b'{key: (load := loader) for key in keys}',
        ):
            with self.subTest(expr=expr):
                source = b'from builtins import __import__ as loader\nload = ordinary\n' + expr + b"\nload('torch')"
                reviews = set()
                self.assertEqual(guard.scan({path: source}, {}, loader_reviews=reviews), (set(), {}))
                self.assertEqual(reviews, {(path, 4)})
        for expr in (b'[(load := loader) for _ in []]',
                     b'[(load := loader) for row in rows for _ in ()]',
                     b'[[(load := loader) for _ in ()] for row in rows]',
                     b'[(load := ordinary) for _ in items]'):
            with self.subTest(expr=expr):
                source = b'from builtins import __import__ as loader\nload = ordinary\n' + expr + b"\nload('torch')"
                reviews = set()
                self.assertEqual(guard.scan({path: source}, {}, loader_reviews=reviews), (set(), {}))
                self.assertFalse(reviews)
        builtin = b"[(__import__ := ordinary) for _ in items]\n__import__('torch')"
        reviews = set()
        self.assertEqual(guard.scan({path: builtin}, {}, loader_reviews=reviews), (set(), {}))
        self.assertEqual(reviews, {(path, 2)})
        self.assertEqual(guard.scan({path: builtin.replace(b'items', b'[]')}, {})[0], {f'DAP-DEP-01 {path}:2: torch'})
        # A comprehension walrus still makes this a fast local, even if the
        # builtin call is before the assignment or no iteration can execute.
        local = b"def f():\n __import__('torch')\n [(__import__ := ordinary) for _ in []]"
        self.assertFalse(guard.scan({path: local}, {})[0])
        shadow = (b'from builtins import __import__ as loader\n__import__ = None\n'
                  b"[(__import__ := loader) for _ in range(1)]\n__import__('torch')")
        reviews = set()
        self.assertEqual(guard.scan({path: shadow}, {}, loader_reviews=reviews), (set(), {}))
        self.assertEqual(reviews, {(path, 4)})

    def test_review_comprehension_preserves_definite_loader_on_noop_paths(self):
        path = 'backend/app/fixture.py'
        for source in (
            b"[(__import__ := str) for _ in (1,) if 0]\n__import__('torch')",
            b"((__import__ := str) for _ in (1,))\n__import__('torch')",
            b"from importlib import import_module as load\n[(load := load) for _ in items]\nload('torch')",
            b"from importlib import import_module as load\ndef setup():\n global load\n [(load := str) for _ in ()]\nload('torch')",
        ):
            with self.subTest(source=source):
                self.assertTrue(guard.scan({path: source}, {})[0])
        self.assertFalse(guard.scan({path: b"[__import__('torch') for _ in [] if (__import__ := str)]"}, {})[0])

    def test_review_walrus_argument_does_not_change_already_evaluated_callable(self):
        bad = b"from importlib import import_module as load\nload('torch', (load := str))"
        good = b"load = ordinary\nload('torch', (load := __import__))"
        self.assertLoaderLocation(bad, good)

    def test_review_walrus_rebind_marks_deferred_loader_timing_uncertain(self):
        path = 'backend/app/fixture.py'
        source = b"from importlib import import_module as load\ndef f(): return load('torch')\nf()\n"
        reviews = set()
        self.assertEqual(guard.scan({path: source + b'(load := str)'}, {}, loader_reviews=reviews), (set(), {}))
        self.assertIn((path, 2), reviews)
        reviews = set()
        ordinary = source.replace(b'from importlib import import_module as load', b'load = str')
        self.assertEqual(guard.scan({path: ordinary + b'(load := ordinary)'}, {}, loader_reviews=reviews), (set(), {}))
        self.assertFalse(reviews)

    def test_review_walrus_preserves_default_capture_and_expression_order(self):
        prefix = b'from importlib import import_module as load\n'
        self.assertLoaderLocation(prefix + b"assert True, (load := str)\nload('torch')",
                                  b"load = ordinary\nassert True, (load := __import__)\nload('torch')")
        self.assertLoaderLocation(prefix + b"{0: load('torch'), (load := str): None}",
                                  b"load = ordinary\n{0: load('torch'), (load := __import__): None}")
        path = 'backend/app/fixture.py'
        source = prefix + b"def f(load=load, other=(load := str)): return load('torch')\nf()"
        for candidate, expected in ((source, {(path, 2)}),
                                    (source.replace(b'load=load', b'load=str'), set())):
            reviews = set()
            self.assertEqual(guard.scan({path: candidate}, {}, loader_reviews=reviews), (set(), {}))
            self.assertEqual(reviews, expected)

    def test_review_boolean_result_retains_possible_loader(self):
        path = 'backend/app/fixture.py'
        prefix = b'from importlib import import_module as load\n'
        for expr, expected in ((b'load or None', {(path, 3)}),
                               (b'flag and load', {(path, 3)}),
                               (b'False or load', set()),
                               (b'False and load', set()),
                               (b'ordinary or None', set())):
            with self.subTest(expr=expr):
                reviews = set()
                source = prefix + b'load = ' + expr + b"\nload('torch')"
                findings, debt = guard.scan({path: source}, {}, loader_reviews=reviews)
                self.assertFalse(debt)
                self.assertEqual(findings, {f'DAP-DEP-01 {path}:3: torch'} if expr == b'False or load' else set())
                self.assertEqual(reviews, expected)

    def test_review_module_class_global_writes_and_deletes(self):
        for body in (b' from builtins import __import__', b' __import__ = importer', b' del __import__'):
            with self.subTest(body=body):
                prefix = b'from builtins import __import__ as importer\n__import__ = None\nclass C:\n'
                source = prefix + b' global __import__\n' + body + b"\n__import__('torch')"
                self.assertLoaderLocation(source, source.replace(b' global __import__\n', b''))
        path = 'backend/app/fixture.py'
        source = (b'__import__ = None\nclass C:\n global __import__\n'
                  b" if flag: from builtins import __import__\n__import__('torch')")
        for candidate, expected in ((source, {(path, 5)}), (source.replace(b'if flag', b'if False'), set()),
                                    (source.replace(b'from builtins import __import__', b'__import__ = ordinary'), set())):
            reviews = set()
            self.assertEqual(guard.scan({path: candidate}, {}, loader_reviews=reviews), (set(), {}))
            self.assertEqual(reviews, expected)

    def test_review_nested_class_global_loader_requires_review(self):
        path = 'backend/app/fixture.py'
        prefix = b"__import__ = None\nclass Outer:\n class Inner:\n  global __import__\n"
        source = prefix + b"  from builtins import __import__\n__import__('torch')"
        reviews = set()
        self.assertEqual(guard.scan({path: source}, {}, loader_reviews=reviews), (set(), {}))
        self.assertEqual(reviews, {(path, 3), (path, 6)})
        reviews = set()
        ordinary = source.replace(b'from builtins import __import__', b'__import__ = ordinary')
        self.assertEqual(guard.scan({path: ordinary}, {}, loader_reviews=reviews), (set(), {}))
        self.assertFalse(reviews)

    def test_review_class_global_exports_and_evaluated_headers(self):
        provider = 'backend/app/provider.py'
        consumer = 'backend/app/consumer.py'
        files = {provider: b'class C:\n global __import__\n from builtins import __import__',
                 consumer: b"from .provider import __import__ as load\nload('torch')"}
        self.assertEqual(guard.scan(files, {})[0], {f'DAP-DEP-01 {consumer}:2: torch'})
        self.assertLoaderLocation(b"load = str\nclass C:\n global load\n def f(self, default=(load := __import__)): pass\nload('torch')",
                                  b"load = str\nclass C:\n def f(self, default=(load := __import__)): pass\nload('torch')")

    def test_review_class_global_paths_with_uncertain_order_go_to_review(self):
        path = 'backend/app/fixture.py'
        for source, line in (
            (b"load = str\ntry:\n class C:\n  global load\n  load = __import__\n  may_raise()\n  load = str\nexcept ValueError:\n load('torch')", 9),
            (b"load = str\nfor row in rows:\n load('torch')\n class C:\n  global load\n  load = __import__", 3),
            (b"from importlib import import_module as load\ndef f():\n class C:\n  global load\n  load('torch')\nf()\nload = str", 5),
            (b"load = str\ndef f():\n global load\n load = False or __import__\nf()\nload('torch')", 6),
            (b"__import__ = str\nclass C:\n global __import__\n del __import__\ndef f():\n global __import__\n __import__ = str\nf()\n__import__('torch')", 9),
        ):
            with self.subTest(source=source):
                reviews = set()
                self.assertEqual(guard.scan({path: source}, {}, loader_reviews=reviews), (set(), {}))
                self.assertIn((path, line), reviews)

    def test_review_boolean_chain_keeps_earlier_short_circuit_path(self):
        path = 'backend/app/fixture.py'
        prefix = b'from importlib import import_module as load\n'
        for source, expected in ((b"flag and True and (load := str)\nload('torch')", {(path, 3)}),
                                 (b"True and True and (load := str)\nload('torch')", set())):
            with self.subTest(source=source):
                reviews = set()
                self.assertEqual(guard.scan({path: prefix + source}, {}, loader_reviews=reviews), (set(), {}))
                self.assertEqual(reviews, expected)

    def test_review_lambda_default_walrus_updates_free_binding(self):
        prefix = b'from builtins import __import__ as importer\n__import__ = None\n'
        self.assertLoaderLocation(prefix + b"f = lambda unused=(__import__ := importer): __import__('torch')\nf()",
                                  prefix + b"f = lambda unused=(__import__ := str): __import__('torch')\nf()")

    def test_review_chained_comparison_keeps_skipped_walrus_path(self):
        path = 'backend/app/fixture.py'
        prefix = b'from importlib import import_module as load\n'
        for source, expected in (
            (prefix + b"0 > 1 > (load := str)\nload('torch')", {(path, 3)}),
            (prefix + b"1 > (load := str)\nload('torch')", set()),
        ):
            with self.subTest(source=source):
                reviews = set()
                self.assertEqual(guard.scan({path: source}, {}, loader_reviews=reviews), (set(), {}))
                self.assertEqual(reviews, expected)

    def test_review_conditional_walrus_joins_only_possible_writes(self):
        prefix = b'from importlib import import_module as load\n'
        self.assertLoaderLocation(prefix + b"ignored = (load := str) if False else None\nload('torch')",
                                  prefix + b"ignored = (load := str) if True else None\nload('torch')")
        path = 'backend/app/fixture.py'
        source = prefix + b"ignored = (load := str) if flag else None\nload('torch')"
        reviews = set()
        self.assertEqual(guard.scan({path: source}, {}, loader_reviews=reviews), (set(), {}))
        self.assertEqual(reviews, {(path, 3)})

    def test_review_declared_global_deletion_uses_builtin_lookup(self):
        source = b"__import__ = object()\ndef f():\n global __import__\n del __import__\n __import__('torch')\nf()"
        self.assertLoaderLocation(source, source.replace(b' global __import__\n', b'').replace(
            b' del __import__', b' __import__ = ordinary\n del __import__'))
        self.assertLoaderLocation(source.replace(b' del __import__', b' if True: del __import__'),
                                  source.replace(b' del __import__', b' if False: del __import__'))

    def test_review_declared_global_deletion_defers_nested_loader_timing(self):
        path = 'backend/app/fixture.py'
        source = b"__import__ = str\ndef outer():\n global __import__\n def inner(): __import__('torch')\n inner()\n del __import__"
        reviews = set()
        self.assertEqual(guard.scan({path: source}, {}, loader_reviews=reviews), (set(), {}))
        self.assertIn((path, 4), reviews)

    def test_review_unpack_preserves_parallel_loader_bindings(self):
        prefix = b'from importlib import import_module as load\nother = ordinary\n'
        for assignment in (b'load, other = load, None', b'[other, load] = [load, other]',
                           b'other, (load, extra) = None, (load, None)'):
            with self.subTest(assignment=assignment):
                call = b"\nother('torch')" if assignment.startswith(b'[other') else b"\nload('torch')"
                self.assertLoaderLocation(prefix + assignment + call,
                                          prefix + b'load, other = ordinary, None' + call)
        reviews = set()
        path = 'backend/app/fixture.py'
        source = prefix + b"load, *rest = (load, None)\nload('torch')"
        self.assertEqual(guard.scan({path: source}, {}, loader_reviews=reviews), (set(), {}))
        self.assertTrue(reviews)

    def test_review_unpack_snapshots_elements_left_to_right(self):
        self.assertLoaderLocation(b"alias, _ = (saved := __import__), 0\nalias('torch')",
                                  b"load = str\nalias, _ = load, (load := __import__)\nalias('torch')")
        path = 'backend/app/fixture.py'
        source = b"from importlib import import_module as load\nload, *rest = str, 42\nload('torch')"
        reviews = set()
        self.assertEqual(guard.scan({path: source}, {}, loader_reviews=reviews), (set(), {}))
        self.assertFalse(reviews)

    def test_review_continue_can_carry_intermediate_loader_binding(self):
        path = 'backend/app/fixture.py'
        for source, line in (
            (b'''for i in range(2):
    if i:
        load('torch')
    from importlib import import_module as load
    if not i:
        continue
    load = object()
''', 3),
            (b'''load = ordinary
while load('torch'):
    from importlib import import_module as load
    try:
        if retry:
            continue
    finally:
        record_attempt()
    load = object()
''', 2),
        ):
            with self.subTest(source=source):
                reviews = set()
                self.assertEqual(guard.scan({path: source}, {}, loader_reviews=reviews), (set(), {}))
                self.assertEqual(reviews, {(path, line)})

    def test_review_continue_does_not_invent_a_loop_carried_import(self):
        path = 'backend/app/fixture.py'
        for source in (
            # Neither loop can carry the temporary loader: the continue (or
            # break) is taken only after an ordinary function replaces it.
            b'''for item in items:
    if item:
        load('torch')
    from importlib import import_module as load
    load = ordinary
    if item:
        continue
    break
''',
            b'''load = ordinary
while ready():
    if skip:
        continue
    load('torch')
    load = other_ordinary
    if done:
        break
''',
            # An inner continue must not feed the enclosing loop's reentry.
            b'''for row in rows:
    if row:
        load('torch')
    from importlib import import_module as load
    for part in row:
        if part:
            continue
        break
    load = ordinary
''',
        ):
            with self.subTest(source=source):
                reviews = set()
                self.assertEqual(guard.scan({path: source}, {}, loader_reviews=reviews), (set(), {}))
                self.assertFalse(reviews)

    def test_review_continue_keeps_definite_loader_after_loop_else(self):
        path = 'backend/app/fixture.py'
        for header in (b'for item in items:', b'while ready():'):
            with self.subTest(loop=header):
                source = b'from importlib import import_module as load\n' + header + b'''
    load = ordinary
    if skip:
        continue
    from importlib import import_module as load
else:
    from importlib import import_module as load
load('torch')
'''
                reviews = set()
                findings, _ = guard.scan({path: source}, {}, loader_reviews=reviews)
                self.assertEqual(findings, {f'DAP-DEP-01 {path}:9: torch'})
                self.assertFalse(reviews)

    def test_review_continue_applies_cleanup_before_reentry(self):
        path = 'backend/app/fixture.py'
        for source, line in (
            (b'''from importlib import import_module as load
for item in items:
    try:
        load = ordinary
        continue
    finally:
        from importlib import import_module as load
load('torch')
''', 8),
            (b'''for item in items:
    try:
        read(item)
    except ImportError as __import__:
        continue
__import__('torch')
''', 6),
        ):
            with self.subTest(source=source):
                reviews = set()
                findings, _ = guard.scan({path: source}, {}, loader_reviews=reviews)
                self.assertEqual(findings, {f'DAP-DEP-01 {path}:{line}: torch'})
                self.assertFalse(reviews)

    def test_review_continue_preserves_existing_conservative_break_result(self):
        path = 'backend/app/fixture.py'
        source = b'''load = ordinary
for item in items:
    load('torch')
    if stop:
        from importlib import import_module as load
        break
    if retry:
        continue
'''
        # Break handling is already conservative in the base Guard. A continue
        # after it must neither introduce a hard error nor change that notice.
        for candidate in (source, source.replace(b'    if retry:\n        continue\n', b'')):
            with self.subTest(source=candidate):
                reviews = set()
                self.assertEqual(guard.scan({path: candidate}, {}, loader_reviews=reviews), (set(), {}))
                self.assertEqual(reviews, {(path, 3)})

    def test_review_lazy_expression_uses_later_lexical_loader(self):
        path = 'backend/app/fixture.py'
        binding = b'\nfrom importlib import import_module as load\n'
        for expression in (b"f = lambda: load('torch')", b"f = (load('torch') for i in items)"):
            with self.subTest(expression=expression):
                reviews = set()
                self.assertEqual(guard.scan({path: expression + binding}, {}, loader_reviews=reviews), (set(), {}))
                self.assertEqual(reviews, {(path, 1)})
        for expression in (b"f = lambda load: load('torch')", b"f = (load('torch') for load in actions)"):
            reviews = set()
            self.assertEqual(guard.scan({path: expression + binding}, {}, loader_reviews=reviews), (set(), {}))
            self.assertFalse(reviews)

    def test_review_reexport_of_loader_module_resolves_each_attribute(self):
        path = 'backend/app/fixture.py'
        files = {'backend/app/proxy.py': b'import importlib as loader',
                 path: b"from . import proxy\nproxy.loader.import_module('torch')"}
        self.assertEqual(guard.scan(files, {})[0], {f'DAP-DEP-01 {path}:2: torch'})
        self.assertFalse(guard.scan(files | {path: files[path].replace(b"'torch'", b"'math'")}, {})[0])

    def test_review_cutoff_tracks_selection_mutation_but_not_logging(self):
        path = guard.FUSION_EXECUTION_PATH
        source = b'''class AIAskExecutionService:
    def _merge_results(self, ranked):
        selected = set()
        for index in range(len(ranked)):
            if len(selected) >= _MAX_CANDIDATES:
                break
            selected.add(index)
        return [ranked[index] for index in sorted(selected)]
'''
        base = {path: source}
        self.assertTrue(guard.cutoff_changes(base, {path: source.replace(b'selected = set()', b'selected = set(range(len(ranked)))')}))
        self.assertFalse(guard.cutoff_changes(base, {path: source.replace(b'            selected.add(index)',
                                 b'            log(index)\n            selected.add(index)')}))

    def test_review_module_deletion_restores_builtin_not_deleted_fast_local(self):
        call = b"__import__('torch')"
        self.assertLoaderLocation(b'__import__ = object()\ndel __import__\n' + call,
                                  b'__import__ = object()\n' + call)
        self.assertLoaderLocation(b'__import__ = object()\nif flag: del __import__\nelse: del __import__\n' + call,
                                  b'def f(__import__):\n del __import__\n ' + call)
        self.assertLoaderLocation(b'try: risky()\nexcept Error as __import__: pass\n' + call,
                                  b'__import__ = object()\nclass C:\n __import__ = other\n del __import__\n ' + call)
        reviews = set()
        hard, _ = guard.scan({'backend/app/fixture.py': b'__import__ = object()\nif flag: del __import__\n' + call},
                             {}, loader_reviews=reviews)
        self.assertFalse(hard)
        self.assertEqual(reviews, {('backend/app/fixture.py', 3)})

    def test_control_scope_test_removal_and_workflow_edits_need_review_without_debt(self):
        test = "backend/tests/test_architecture_guard.py"
        workflow = ".github/workflows/ci.yml"
        base = self.base | {
            guard.GUARD: b"NON_RUNTIME = ('backend/tests/',)\n",
            test: b"def test_guard(): assert scanner_checks_production()\n",
            workflow: b"steps:\n  - name: Architecture Guard (all changes)\n",
        }
        mutations = [
            (guard.GUARD, b"NON_RUNTIME = ('backend/tests/', 'backend/app/')\n"),
            (test, None),
            (test, b"@unittest.skip('synthetic')\ndef test_guard(): pass\n"),
            (workflow, b"steps:\n  - name: Architecture Guard (all changes)\n    if: false\n"),
        ]
        for path, data in mutations:
            with self.subTest(path=path, data=data):
                candidate = base.copy()
                if data is None:
                    del candidate[path]
                else:
                    candidate[path] = data
                self.assertEqual(guard.compare(base, candidate, BASE), (set(), [path]))
        failures, controls = guard.compare(base, base | {"README.md": b"edited docs"}, BASE)
        self.assertEqual((failures, controls), (set(), []))

    def test_control_change_is_reported_and_original_rules_still_apply(self):
        changed = self.base | {guard.GUARD: b"pass\n", USE: CALLER.replace(b"terms, 5", b"terms, 99")}
        failures, controls = guard.compare(self.base, changed, BASE)
        self.assertIn(guard.GUARD, controls)
        self.assertTrue(any(guard.REWRITE in problem for problem in failures))


if __name__ == "__main__":
    unittest.main()
