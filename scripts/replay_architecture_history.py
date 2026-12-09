#!/usr/bin/env python3
"""Verify frozen public PR Git trees without running historical code."""

import argparse
import ast
import copy
import hashlib
import json
import os
import re
import subprocess
import tempfile
from collections import Counter
from contextlib import contextmanager
from pathlib import Path

if __package__:
    from . import architecture_guard as guard
else:
    import architecture_guard as guard

FIXTURE = Path(__file__).resolve().parents[1] / 'backend/tests/fixtures/architecture_history.json'
SHA = re.compile(r'[0-9a-f]{40}')
FROZEN_PRS = {569, 689, 703, 730, 734, 781, 784, 793}
DIFF_FLAGS = ('--no-ext-diff', '--no-textconv', '--no-color', '--ignore-submodules=none',
              '--find-renames=50%', '-l0', '--diff-algorithm=myers', '--indent-heuristic')


@contextmanager
def frozen_git(repo):
    # Read only objects via an alternate. No source config, refs, grafts, index,
    # worktree, attributes overrides, replacement refs or diff drivers are used.
    env = {key: value for key, value in os.environ.items() if not key.startswith('GIT_')}
    env.update(LC_ALL='C', GIT_CONFIG_NOSYSTEM='1', GIT_CONFIG_GLOBAL=os.devnull,
               GIT_ATTR_NOSYSTEM='1', GIT_NO_REPLACE_OBJECTS='1', GIT_NO_LAZY_FETCH='1',
               GIT_OPTIONAL_LOCKS='0', GIT_TERMINAL_PROMPT='0')

    def command(directory, *args, data=None, overrides=None):
        result = subprocess.run(['git', '-C', directory, *args], input=data,
                                stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                env=env | (overrides or {}))
        if result.returncode:
            message = result.stderr.decode(errors='replace').strip()
            raise ValueError(f"git {args[0]} failed ({result.returncode}): {message}")
        return result.stdout

    if command(repo, 'rev-parse', '--is-shallow-repository').strip() != b'false':
        raise ValueError('shallow source repository: fetch complete history (no --depth)')
    objects = os.fsdecode(command(repo, 'rev-parse', '--path-format=absolute', '--git-path', 'objects').rstrip(b'\n'))
    with tempfile.TemporaryDirectory(prefix='dap-history-') as directory:
        command(directory, 'init', '--bare', '--template=', '--object-format=sha1')
        isolated = {'GIT_ALTERNATE_OBJECT_DIRECTORIES': objects, 'HOME': directory, 'XDG_CONFIG_HOME': directory}
        yield (lambda *args, data=None: command(directory, *args, data=data, overrides=isolated),
               lambda ref: command(repo, 'show-ref', '--hash', '--verify', ref).decode().strip())


def require_commit(run, name, sha):
    if not isinstance(sha, str) or not SHA.fullmatch(sha):
        raise ValueError(f'{name}: expected complete lowercase SHA-1, got {sha!r}')
    try:
        kind = run('cat-file', '-t', sha).strip()
    except ValueError as exc:
        raise ValueError(f'{name}: missing object {sha}; fetch the frozen objects') from exc
    if kind != b'commit':
        raise ValueError(f'{name}: {sha} is not a commit')


def require_ancestor(run, base, head):
    try:
        run('merge-base', '--is-ancestor', base, head)
    except ValueError as exc:
        raise ValueError(f'{base} is not reachable from {head}, or ancestry objects are missing') from exc


def diff_ids(run, base, head):
    # NUL framing preserves arbitrary filenames; full object IDs also identify
    # binary content and mode changes without parsing display-oriented stat output.
    raw = run('diff-tree', '--no-commit-id', '-r', '--raw', '-z', '--abbrev=40',
              *DIFF_FLAGS, base, head, '--')
    patch = run('--attr-source=' + head, '-c', 'core.quotePath=true', 'diff', *DIFF_FLAGS,
                '--patch', '--unified=3', '--inter-hunk-context=0', '--src-prefix=a/', '--dst-prefix=b/',
                '--line-prefix=', '--submodule=short', '--full-index', base, head, '--')
    return stable_patch_id(run, patch), hashlib.sha256(raw).hexdigest()


def stable_patch_id(run, patch):
    ids = run('patch-id', '--stable', data=patch).decode().splitlines()
    if len(ids) != 1 or not SHA.fullmatch(ids[0].partition(' ')[0]):
        raise ValueError('expected one nonempty stable Git patch ID')
    return ids[0].partition(' ')[0]


def verify_github_diff(case, run, directory):
    diff = (directory / f"{case['pr']}.diff").read_bytes()
    if hashlib.sha256(diff).hexdigest() != case['github_diff_sha256'] or stable_patch_id(run, diff) != case['patch_id']:
        raise ValueError(f"PR #{case['pr']}: GitHub diff receipt mismatch")


PARENT_PRIORITY = ast.parse('''
def parent_priority(item):
    if located_field is None:
        return 0
    rec = item['recommendation']
    table = rec if rec.asset_type == 'table' else rec.related_table
    if table is None or rec.asset_type not in {'table', 'field'}:
        return 0
    return located_field.parent_match(table.name, table.display_name or '', table.description or '')
''').body[0]


def parent_evidence_edges(base_files, head_files, base_debt, head_debt):
    """Classify a paired evidence-only delta, never exempt a production call.

    Preserve both original guard fingerprints. Only the exact parent context
    wiring, with the rest of the fusion implementation unchanged, is classified.
    """
    path = guard.FUSION_EXECUTION_PATH
    target = 'ai_ask_execution_service.' + guard.FUSION_SYMBOL
    symbol = 'AIAskExecutionService.ask'

    def function(files, label):
        return next((node for node, name in guard.scopes(ast.parse(files.get(path, b'')))
                     if name == label and isinstance(node, guard.FUNCTIONS)), None)

    merge_base = function(base_files, guard.FUSION_SYMBOL)
    merge_head = function(head_files, guard.FUSION_SYMBOL)
    ask_head = function(head_files, symbol)
    if not (merge_base and merge_head and ask_head):
        return 0
    merge = copy.deepcopy(merge_head)
    if not merge.args.kwonlyargs or merge.args.kwonlyargs[-1].arg != 'located_field':
        return 0
    if guard.fingerprint(merge.args.kw_defaults[-1]) != guard.fingerprint(ast.Constant(None)):
        return 0
    merge.args.kwonlyargs.pop()
    merge.args.kw_defaults.pop()
    helper = [stmt for stmt in merge.body if guard.fingerprint(stmt) == guard.fingerprint(PARENT_PRIORITY)]
    ranked_keys = [n for n in ast.walk(merge) if isinstance(n, ast.Tuple) and len(n.elts) > 1
                   and guard.fingerprint(n.elts[1]) == guard.fingerprint(ast.parse('-parent_priority(item)', mode='eval').body)]
    if len(helper) != 1 or len(ranked_keys) != 1:
        return 0
    merge.body.remove(helper[0])
    ranked_keys[0].elts.pop(1)
    if guard.fingerprint(merge) != guard.fingerprint(merge_base):
        return 0

    tree = ast.parse(head_files[path])
    # Require the exact source import and a single assignment before each call.
    if sum(local == 'field_question' for node in ast.walk(tree) for local, _ in guard.imported(node)) != 1:
        return 0
    sources_import = [node for node in tree.body if isinstance(node, ast.ImportFrom) and node.level == 1
                      and node.module == 'field_question'
                      and ('field_question', 'field_question.field_question') in guard.imported(node)]
    if len(sources_import) != 1:
        return 0
    scope = [*guard.scope_statements(stmt for stmt in tree.body if stmt is not sources_import[0]),
             *guard.scope_statements(ask_head.body)]
    if ('field_question' in guard.LoaderBindings.writes(scope)
            or any(isinstance(node, ast.arg) and node.arg == 'field_question' for node in ast.walk(ask_head.args))):
        return 0
    binding = [node for node in ast.walk(ask_head) if isinstance(node, ast.Name)
               and node.id == 'located_field' and isinstance(node.ctx, (ast.Store, ast.Del))]
    source = ast.parse('located_field = field_question(query)').body[0]
    # In the historical tree both calls follow this binding in the same try body.
    blocks = [node.body for node in ast.walk(ask_head) if isinstance(node, ast.Try)]
    sources = [(block, stmt) for block in blocks for stmt in block
               if guard.fingerprint(stmt) == guard.fingerprint(source)]
    if len(binding) != 1 or len(sources) != 1:
        return 0
    block, assignment = sources[0]
    before = base_debt - head_debt
    after = head_debt - base_debt
    count = 0
    for stmt in block[block.index(assignment) + 1:]:
        for call in ast.walk(stmt):
            if not isinstance(call, ast.Call) or guard.dotted(call.func) != 'self._merge_results':
                continue
            if not call.keywords or call.keywords[-1].arg != 'located_field' or guard.dotted(call.keywords[-1].value) != 'located_field':
                continue
            previous = copy.deepcopy(call)
            previous.keywords.pop()
            key = (guard.FUSION, path, symbol, 'edge', target)
            old = (*key, guard.fingerprint(previous), '')
            new = (*key, guard.fingerprint(call), '')
            if before[old] and after[new]:
                before[old] -= 1
                after[new] -= 1
                count += 1
    return count


def replay(case, run, ref, main):
    pr, base, head = case['pr'], case['base'], case['head']
    require_commit(run, f'PR #{pr} base', base)
    require_commit(run, f'PR #{pr} head', head)
    if ref(f'refs/history/pr/{pr}') != head:
        raise ValueError(f'PR #{pr}: frozen head {head} does not match refs/history/pr/{pr}')
    require_ancestor(run, base, main)
    require_ancestor(run, base, head)
    patch_id, raw_id = diff_ids(run, base, head)
    if patch_id != case['canonical_patch_id'] or raw_id != case['raw_diff_sha256']:
        raise ValueError(f'PR #{pr}: frozen diff changed (patch={patch_id}, raw={raw_id})')
    base_files, head_files = guard.read_tree(base, run), guard.read_tree(head, run)
    base_hard, base_debt = guard.scan(base_files, guard.KNOWN_CLONES)
    head_hard, head_debt = guard.scan(head_files, guard.KNOWN_CLONES)
    counts = Counter()
    for row, count in (head_debt - base_debt).items():
        rule, path, symbol, kind, target, *_ = row
        counts[f'{rule} {path}:{symbol} {kind} {target}'] += count
    hard = (head_hard - base_hard) | guard.cutoff_changes(base_files, head_files)
    return {'debt': dict(sorted(counts.items())), 'hard': sorted(hard),
            'review_paths': guard.architecture_review_paths(base_files, head_files),
            'parent_evidence_edges': parent_evidence_edges(base_files, head_files, base_debt, head_debt)}


def load_cases(path):
    cases = json.loads(path.read_text())
    prs = [case['pr'] for case in cases]
    if len(prs) != len(FROZEN_PRS) or set(prs) != FROZEN_PRS:
        raise ValueError('expected all eight distinct frozen history PRs')
    return cases


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--repo', default='.', help='Complete public object store, bare or working repository')
    parser.add_argument('--main', required=True, help='Full reviewed main commit SHA')
    parser.add_argument('--github-diffs', type=Path, help='Optional directory of original gh pr diff outputs (<PR>.diff)')
    args = parser.parse_args()
    try:
        cases = load_cases(FIXTURE)
        with frozen_git(args.repo) as (run, ref):
            require_commit(run, 'main', args.main)
            require_ancestor(run, args.main, ref('refs/history/main'))
            main_files = guard.read_tree(args.main, run)
            _, allowed = guard.load_baseline(main_files)
            problems, observations = guard.scan(main_files, guard.KNOWN_CLONES)
            print(f'main={args.main} observations={sum(observations.values())} baseline={sum(allowed.values())}')
            failed = bool(problems or observations != allowed)
            if failed:
                for problem in sorted(problems):
                    print(problem)
                for row in sorted((observations - allowed) + (allowed - observations)):
                    print(guard.describe('main baseline drift', row))
            for case in cases:
                if args.github_diffs:
                    verify_github_diff(case, run, args.github_diffs)
                actual = replay(case, run, ref, args.main)
                matches = actual == case['expected']
                failed |= not matches
                raw = sum(actual['debt'].values())
                evidence = actual['parent_evidence_edges']
                print(f"#{case['pr']} {'MATCH' if matches else 'DRIFT'}: {raw} raw observations, "
                      f"{evidence} verified parent-evidence edges, {raw - evidence} remaining observations, "
                      f"{len(actual['hard'])} hard findings")
                if not matches:
                    print(f"  expected {json.dumps(case['expected'], sort_keys=True)}")
                for rule, count in actual['debt'].items():
                    print(f'  {count} {rule}')
                for finding in actual['hard']:
                    print(f'  {finding}')
                for path in actual['review_paths']:
                    print(f'  Architecture review required for discovery or evidence semantics: {path}')
            print('Historical replay: matching observations are not policy approvals')
            return int(failed)
    except (KeyError, OSError, SyntaxError, ValueError) as exc:
        parser.exit(1, f'History unavailable or unverifiable: {exc}\n')


if __name__ == '__main__':
    raise SystemExit(main())
