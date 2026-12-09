import hashlib
import json
import os
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from scripts import architecture_guard as guard
from scripts import replay_architecture_history as history


class FrozenGitTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.repo = Path(self.temp.name) / 'working repo'
        self.repo.mkdir()
        self.git('init', '--template=', '--object-format=sha1')
        self.git('config', 'user.name', 'Synthetic fixture')
        self.git('config', 'user.email', 'fixture@demo.invalid')
        self.git('config', 'commit.gpgsign', 'false')
        self.git('config', 'core.autocrlf', 'false')
        (self.repo / 'old name.py').write_bytes(b'one\n' * 4 + b'two\n')
        (self.repo / 'image.png').write_bytes(b'\0\x01\x03')
        self.base = self.commit()
        (self.repo / 'old name.py').rename(self.repo / 'new name.py')
        (self.repo / 'new name.py').write_bytes(b'one\n' * 4 + b'three\n')
        (self.repo / 'image.png').write_bytes(b'\0\x02\x04')
        self.head = self.commit()
        self.git('update-ref', 'refs/history/main', self.base)
        self.git('update-ref', 'refs/history/pr/1', self.head)

    def git(self, *args):
        env = {key: value for key, value in os.environ.items() if not key.startswith('GIT_')}
        env.update(GIT_CONFIG_NOSYSTEM='1', GIT_CONFIG_GLOBAL=os.devnull)
        return subprocess.check_output(['git', '-C', str(self.repo), *args], stderr=subprocess.PIPE,
                                       env=env).decode().strip()

    def commit(self):
        self.git('add', '-A')
        self.git('commit', '-m', 'synthetic history')
        return self.git('rev-parse', 'HEAD')

    def test_frozen_diff_ignores_local_global_environment_and_worktree_overrides(self):
        with history.frozen_git(self.repo) as (run, _):
            expected = history.diff_ids(run, self.base, self.head)
        for key, value in (('diff.renames', 'false'), ('diff.algorithm', 'histogram'), ('diff.context', '0'),
                           ('diff.mnemonicPrefix', 'true'), ('diff.noprefix', 'true'), ('core.abbrev', '4'),
                           ('diff.external', 'does-not-exist'), ('diff.relative', 'true')):
            self.git('config', key, value)
        gitdir = self.repo / '.git'
        (gitdir / 'info').mkdir(exist_ok=True)
        (gitdir / 'info' / 'attributes').write_text('*.png text\n*.py -diff\n')
        (gitdir / 'info' / 'grafts').write_text(f'{self.head}\n')
        self.git('replace', self.head, self.base)
        (self.repo / '.gitattributes').write_text('*.py -diff\n')
        config = Path(self.temp.name) / 'global.gitconfig'
        config.write_text('[diff]\n\tinterHunkContext = 99\n\trenameLimit = 1\n')
        xdg = Path(self.temp.name) / 'xdg'
        (xdg / 'git').mkdir(parents=True)
        (xdg / 'git' / 'attributes').write_text('*.py -diff\n*.png text\n')
        with patch.dict(os.environ, {'GIT_CONFIG_GLOBAL': str(config), 'GIT_EXTERNAL_DIFF': 'not-a-program',
                                     'GIT_DIR': '/nonexistent', 'GIT_DIFF_OPTS': '--unified=20',
                                     'XDG_CONFIG_HOME': str(xdg)}):
            with history.frozen_git(self.repo) as (run, ref):
                self.assertEqual(ref('refs/history/pr/1'), self.head)
                history.require_ancestor(run, self.base, self.head)
                self.assertEqual(history.diff_ids(run, self.base, self.head), expected)
        self.assertNotEqual(expected[0], expected[1])

    def test_fixture_git_commands_never_use_caller_git_directory(self):
        outer = self.repo / '.git'
        with patch.dict(os.environ, {'GIT_DIR': str(outer), 'GIT_WORK_TREE': str(self.repo)}):
            other = FrozenGitTests()
            try:
                other.setUp()
                other.git('update-ref', 'refs/history/fixture-only', other.head)
                self.assertFalse(self.git('for-each-ref', 'refs/history/fixture-only'))
                self.assertTrue(other.git('for-each-ref', 'refs/history/fixture-only'))
            finally:
                other.doCleanups()

    def test_complete_commits_and_reachability_fail_closed(self):
        with history.frozen_git(self.repo) as (run, ref):
            history.require_commit(run, 'base', self.base)
            self.assertEqual(ref('refs/history/main'), self.base)
            with self.assertRaisesRegex(ValueError, 'complete lowercase'):
                history.require_commit(run, 'base', self.base[:8])
            with self.assertRaisesRegex(ValueError, 'missing object'):
                history.require_commit(run, 'base', 'f' * 40)
            with self.assertRaisesRegex(ValueError, 'is not a commit'):
                history.require_commit(run, 'base', self.git('rev-parse', 'HEAD^{tree}'))
            with self.assertRaisesRegex(ValueError, 'is not reachable'):
                history.require_ancestor(run, self.head, self.base)
            with self.assertRaisesRegex(ValueError, 'frozen head.*does not match'):
                history.replay({'pr': 1, 'base': self.base, 'head': self.base}, run, ref, self.base)
        (self.repo / '.git' / 'shallow').write_text(self.head + '\n')
        with self.assertRaisesRegex(ValueError, 'shallow source'):
            with history.frozen_git(self.repo):
                self.fail('shallow repository accepted')

    def test_manifest_requires_all_eight_distinct_prs(self):
        manifest = Path(self.temp.name) / 'manifest.json'
        cases = [{'pr': pr} for pr in sorted(history.FROZEN_PRS)]
        manifest.write_text(json.dumps(cases))
        self.assertEqual(history.load_cases(manifest), cases)
        for partial in ([], cases[:-1], cases[:-1] + cases[:1]):
            manifest.write_text(json.dumps(partial))
            with self.assertRaisesRegex(ValueError, 'eight distinct'):
                history.load_cases(manifest)

    def test_github_diff_receipt_rejects_different_bytes(self):
        directory = Path(self.temp.name)
        patch_file = directory / '1.diff'
        with history.frozen_git(self.repo) as (run, _):
            diff = run('diff', self.base, self.head)
            case = {'pr': 1, 'github_diff_sha256': hashlib.sha256(diff).hexdigest(),
                    'patch_id': run('patch-id', '--stable', data=diff).decode().split()[0]}
            patch_file.write_bytes(diff)
            history.verify_github_diff(case, run, directory)
            patch_file.write_bytes(diff + b'\n')
            with self.assertRaisesRegex(ValueError, 'GitHub diff receipt mismatch'):
                history.verify_github_diff(case, run, directory)


class FrozenPolicyTests(unittest.TestCase):
    def test_only_paired_parent_context_is_classified_without_weakening_guard(self):
        path = guard.FUSION_EXECUTION_PATH
        before = b'''class AIAskExecutionService:
    def _merge_results(self, items, *, preserve_types=False):
        ranked = sorted(items, key=lambda item: (not item['exact'], -item['rrfScore']))
        return ranked
    def ask(self, query, items):
        try:
            merged = self._merge_results(items, preserve_types=True)
            if not merged:
                merged = self._merge_results(items, preserve_types=False)
            return merged
        except ValueError:
            return []
'''
        after = b'from .field_question import field_question\n' + before
        after = after.replace(b'preserve_types=False):', b'preserve_types=False, located_field=None):')
        after = after.replace(b'        ranked =', b'''        def parent_priority(item):
            if located_field is None:
                return 0
            rec = item['recommendation']
            table = rec if rec.asset_type == 'table' else rec.related_table
            if table is None or rec.asset_type not in {'table', 'field'}:
                return 0
            return located_field.parent_match(table.name, table.display_name or '', table.description or '')
        ranked =''')
        after = after.replace(b"item['exact'],", b"item['exact'], -parent_priority(item),")
        after = after.replace(b'try:\n', b'try:\n            located_field = field_question(query)\n')
        for option in (b'True', b'False'):
            after = after.replace(b'preserve_types=' + option + b')\n',
                                  b'preserve_types=' + option + b', located_field=located_field)\n')
        base = {path: before}
        _, old = guard.scan(base, {})
        for data, expected in ((after, 2),
                               (after.replace(b'items, preserve_types=True', b'expanded, preserve_types=True'), 1),
                               (after.replace(b'-item[\'rrfScore\']', b'item[\'rrfScore\']'), 0),
                               (after.replace(b'located_field = field_question(query)', b'located_field = untrusted(query)'), 0),
                               (after.replace(b'located_field = field_question(query)',
                                              b'field_question = replacement\n            located_field = field_question(query)'), 0),
                               (after.replace(b'located_field=located_field)', b'located_field=other)'), 0)):
            with self.subTest(expected=expected):
                head = {path: data}
                _, new = guard.scan(head, {})
                self.assertEqual(sum((new - old).values()), 2)
                self.assertEqual(history.parent_evidence_edges(base, head, old, new), expected)

    def test_retired_signature_historical_verdict_is_independent_of_live_baseline(self):
        source = b'def smart_limit(rows):\n    return sorted(rows, key=lambda item: -len(item))[:5]\n'
        path = 'backend/app/example.py'
        fn = guard.ast.parse(source).body[0]
        digest = guard.fingerprint(fn, portable=True)
        with patch.dict(guard.KNOWN_CLONES, {digest: (guard.MATCHING, 'synthetic retired ranker')}):
            _, original = guard.scan({path: source}, guard.KNOWN_CLONES)
            for unrelated_baseline in (b'{"entries": []}', b'{"entries": ["not read by replay"]}'):
                self.assertEqual(guard.scan({path: source, guard.BASELINE: unrelated_baseline}, guard.KNOWN_CLONES)[1],
                                 original)
                self.assertFalse(guard.scan({path: b'def exact(rows):\n    return rows[:5]\n'}, guard.KNOWN_CLONES)[1])
        self.assertEqual(sum(original.values()), 1)
