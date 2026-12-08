#!/usr/bin/env python3
"""Replay public PR Git trees with the current scanner (no historical code execution)."""

import argparse
import json
import subprocess
import time
from collections import Counter
from pathlib import Path

import architecture_guard as guard

FIXTURE = Path(__file__).resolve().parents[1] / 'backend/tests/fixtures/architecture_history.json'


def replay(case, clones):
    base, head = case['base'], case['head']
    diff = guard.git('-c', 'diff.renames=true', 'diff', '--no-ext-diff', '--no-textconv', base, head)
    patch_id = guard.git('patch-id', '--stable', data=diff).decode().split()[0]
    if patch_id != case['patch_id']:
        raise ValueError(f"PR #{case['pr']}: patch ID changed: {patch_id}")
    base_hard, base_debt = guard.scan(guard.read_tree(base), clones)
    head_hard, head_debt = guard.scan(guard.read_tree(head), clones)
    # Subtract the exact fingerprints before grouping for readable output: a change
    # to a measured call remains visible even when its file/symbol stays identical.
    counts = Counter()
    for row, count in (head_debt - base_debt).items():
        rule, path, symbol, kind, target, *_ = row
        counts[f'{rule} {path}:{symbol} {kind} {target}'] += count
    return {'debt': dict(sorted(counts.items())), 'hard': sorted(head_hard - base_hard)}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--main', default='origin/main', help='Main tree for baseline/clone comparison')
    args = parser.parse_args()
    start = time.perf_counter()
    cases = json.loads(FIXTURE.read_text())
    try:
        main_sha = guard.git('rev-parse', '--verify', f'{args.main}^{{commit}}').decode().strip()
        main_files = guard.read_tree(main_sha)
        _, allowed = guard.load_baseline(main_files)
        clones = guard.KNOWN_CLONES | {row[6]: (row[0], row[4]) for row in sorted(allowed) if row[6]}
        problems, observations = guard.scan(main_files, clones)
        print(f'main={main_sha} observations={sum(observations.values())} baseline={sum(allowed.values())}')
        failed = bool(problems or observations != allowed)
        for case in cases:
            actual = replay(case, clones)
            matches = actual == case['expected']
            failed |= not matches
            print(f"#{case['pr']} {'MATCH' if matches else 'DRIFT'}: "
                  f"{sum(actual['debt'].values())} new/changed observations, {len(actual['hard'])} hard findings")
            for rule, count in actual['debt'].items():
                print(f'  {count} {rule}')
            for finding in actual['hard']:
                print(f'  {finding}')
        print(f'Historical replay: {time.perf_counter() - start:.2f}s; matching observations are not policy approvals')
        return int(failed)
    except (KeyError, ValueError, subprocess.CalledProcessError) as exc:
        parser.exit(1, f'History unavailable or unverifiable (requires complete public Git history): {exc}\n')


if __name__ == '__main__':
    raise SystemExit(main())
