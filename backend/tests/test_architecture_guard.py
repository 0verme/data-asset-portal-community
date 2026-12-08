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
        self.assertFalse(self.codes(with_baseline({})))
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
        self.assertEqual(failures, {f"{guard.FUSION} {path}: changed shared cutoff _MAX_CANDIDATES"})
        self.assertEqual(guard.compare(base, base | {path: source + b"_EVIDENCE_BUDGET = 80\n"}, BASE),
                         (set(), []))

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
