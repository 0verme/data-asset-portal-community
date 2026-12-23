"""Replay only the frozen R2 lookup inputs to isolate downstream evidence checks."""

import json
from contextlib import contextmanager
from unittest.mock import patch

from backend.app.services import ai_ask_execution_service as execution
from backend.app.services.retrieval_provider import LocalSearchProvider
from scripts.retail_eval.answer_replay import BASELINE


@contextmanager
def recorded_local_inputs(lookups_by_question=None):
    """Use the historical literals and scopes, never recorded hits or answers.

    These sequential offline cases wait for all search workers before moving
    to the next question. Unknown questions keep the current lookup behavior.
    """
    if lookups_by_question is None:
        lookups_by_question = {}
        for row in json.loads(BASELINE.read_text()).values():
            by_query = {call["query"]: call["scope"] for call in row["calls"]}
            lookups_by_question[row["question"]] = [(q, by_query[q]) for q in row["plan"]]
    current = execution._local_lookups
    search = LocalSearchProvider.recommend
    scopes = {}

    def lookups(question, *args):
        scopes.clear()
        if question not in lookups_by_question:
            return current(question, *args)
        scopes.update(lookups_by_question[question])
        return list(scopes)

    def scoped(provider, query, **options):
        if query in scopes:
            options["scope"] = scopes[query]
        return search(provider, query, **options)

    with patch.object(execution, "_local_lookups", lookups), patch.object(LocalSearchProvider, "recommend", scoped):
        yield
