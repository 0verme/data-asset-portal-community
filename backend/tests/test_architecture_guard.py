import json
import unittest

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

    def test_control_change_is_reported_and_original_rules_still_apply(self):
        changed = self.base | {guard.GUARD: b"pass\n", USE: CALLER.replace(b"terms, 5", b"terms, 99")}
        failures, controls = guard.compare(self.base, changed, BASE)
        self.assertIn(guard.GUARD, controls)
        self.assertTrue(any(guard.REWRITE in problem for problem in failures))


if __name__ == "__main__":
    unittest.main()
