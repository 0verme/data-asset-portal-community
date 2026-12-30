"""Run one of two CI shards of `unittest discover -s backend/tests`."""

import argparse
import hashlib
import json
import os
import unittest


# Whole-module weights from P4.0's Python 3.11/3.13 case + class fixture
# timings (#888). Leave room on B for the supplemental checks, notably MCP.
# Unlisted modules (including new ones) always run, on a stable hash bucket.
OVERRIDES = {
    "test_answer_evidence": "b",
    "test_dws_incremental_migrations": "b",
    "test_open_catalog": "b",
    "test_open_metric": "a",
    "test_schema_migrate_cli": "b",
    "test_typed_indicator_search": "b",
}
SHARDS = ("a", "b")


def shard_for_module(module):
    if module in OVERRIDES:
        return OVERRIDES[module]
    return SHARDS[hashlib.sha256(module.encode("utf-8")).digest()[0] % len(SHARDS)]


def iter_cases(suite):
    # Standard unittest discovery uses nested vanilla suites. Do not silently
    # flatten a future custom suite with its own run/fixture behavior.
    if type(suite) is unittest.TestSuite:
        for child in suite:
            yield from iter_cases(child)
    elif isinstance(suite, unittest.TestCase):
        yield suite
    else:
        raise ValueError(f"Unsupported discovery node: {type(suite)}")


def partition(suite):
    batches = {shard: unittest.TestSuite() for shard in SHARDS}
    ids = set()
    plan = []
    for case in iter_cases(suite):
        test_id = case.id()
        if test_id in ids:
            raise ValueError(f"Duplicate discovered test ID: {test_id}")
        ids.add(test_id)
        shard = shard_for_module(type(case).__module__)
        batches[shard].addTest(case)
        plan.append((shard, test_id))
    if not all(batch.countTestCases() for batch in batches.values()):
        raise ValueError("Empty backend shard; expected tests in both shards")
    digest = hashlib.sha256(json.dumps(plan).encode("utf-8")).hexdigest()
    return batches, digest


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--shard", required=True, choices=SHARDS)
    args = parser.parse_args()
    loader = unittest.TestLoader()
    suite = loader.discover("backend/tests")
    if loader.errors:
        parser.exit(1, "Backend discovery failed:\n" + "\n".join(loader.errors))
    try:
        batches, digest = partition(suite)
    except ValueError as exc:
        parser.exit(1, f"Backend partition failed: {exc}\n")
    counts = ", ".join(f"{shard}={batch.countTestCases()}" for shard, batch in batches.items())
    print(f"Backend discovery plan {digest}: {counts}; running {args.shard}", flush=True)
    # unittest drops each finished case from the running batch. The original
    # discovery tree would otherwise retain its application and client too.
    batch = batches[args.shard]
    del suite, batches
    if not unittest.TextTestRunner(verbosity=2).run(batch).wasSuccessful():
        return 1
    if output := os.environ.get("GITHUB_OUTPUT"):
        with open(output, "a", encoding="utf-8") as handle:
            print(f"plan={digest}", file=handle)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
