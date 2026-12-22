"""Replay only the frozen R2 lookup inputs to isolate downstream evidence checks."""

import json
from contextlib import contextmanager
from unittest.mock import patch

from backend.app.services import ai_ask_execution_service as execution
from backend.app.services.retrieval_provider import LocalSearchProvider
from scripts.retail_eval.answer_replay import BASELINE


@contextmanager
def recorded_local_inputs():
    """Use the historical literals and scopes, never recorded hits or answers.

    These sequential offline cases wait for all search workers before moving
    to the next question. Unknown questions keep the current lookup behavior.
    """
    records = {row["question"]: row for row in json.loads(BASELINE.read_text()).values()}
    current = execution._local_lookups
    search = LocalSearchProvider.recommend
    scopes = {}

    def lookups(question, *args):
        scopes.clear()
        if question not in records:
            return current(question, *args)
        row = records[question]
        scopes.update((call["query"], call["scope"]) for call in row["calls"])
        return list(row["plan"])

    def scoped(provider, query, **options):
        if query in scopes:
            options["scope"] = scopes[query]
        return search(provider, query, **options)

    with patch.object(execution, "_local_lookups", lookups), patch.object(LocalSearchProvider, "recommend", scoped):
        yield
