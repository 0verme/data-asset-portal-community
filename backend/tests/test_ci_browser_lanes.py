"""Browser routing contracts: no silent no-op lane or cross-runner evidence paths."""
import os
import re
import subprocess
import tempfile
import unittest
from pathlib import Path

import yaml


WORKFLOW = Path(__file__).resolve().parents[2] / '.github/workflows/ci.yml'
LANES = list('abcdef')


class BrowserLaneTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        jobs = yaml.safe_load(WORKFLOW.read_text())['jobs']
        cls.job = jobs['frontend-browser']
        cls.check = jobs['frontend-gate']['steps'][-1]

    def test_exact_matrix_and_evidence_colocation(self):
        self.assertEqual(self.job['strategy'], {'fail-fast': False, 'matrix': {'lane': LANES}})
        roots = {}
        test_lanes = set()
        steps = self.job['steps']
        for step in steps:
            command = step.get('run', '')
            if 'npm run test:browser' not in command:
                continue
            guard = re.fullmatch(r"matrix\.lane == '([a-f])'", step['if'])
            self.assertIsNotNone(guard, step['name'])
            lane = guard[1]
            test_lanes.add(lane)
            sources = step.get('env', {}).get('DAP_KUMO_TEST_OUTPUT', '') + '\n' + command
            for root in re.findall(r'(?:\$\{\{ runner.temp \}\}|\$\{RUNNER_TEMP\})/([\w-]+)', sources):
                self.assertEqual(roots.setdefault(root, lane), lane, root)
        self.assertEqual(test_lanes, set(LANES))
        lineage = next(step for step in steps if step.get('id') == 'lineage')
        for step in steps:
            if not step.get('uses', '').startswith('actions/upload-artifact@'):
                continue
            for path in step['with']['path'].splitlines():
                root = re.match(r'\$\{\{ runner.temp \}\}/([\w-]+)/', path)[1]
                condition = step['if']
                if "steps.lineage.outcome == 'failure'" in condition:
                    condition = lineage['if']
                self.assertIn(f"matrix.lane == '{roots[root]}'", condition, step['name'])

    def test_gate_requires_all_six_distinct_success_receipts(self):
        receipt = self.job['steps'][-1]
        self.assertEqual(receipt['id'], 'receipt')
        self.assertNotIn('if', receipt)  # implicit success(), after all evidence steps
        self.assertEqual(receipt['env'], {'LANE': '${{ matrix.lane }}', 'TOTAL': '${{ strategy.job-total }}'})
        self.assertEqual(self.job['outputs'], {k: '${{ steps.receipt.outputs.' + k + ' }}' for k in LANES})
        self.assertEqual(self.check['if'], "needs.frontend-browser.result == 'success'")
        self.assertEqual(self.check['env']['LANES'], ','.join('${{ needs.frontend-browser.outputs.' + k + ' }}' for k in LANES))
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / 'output'
            for lane, count in [(k, 6) for k in LANES] + [('f', 7), ('f', 5)]:
                result = subprocess.run(['sh', '-e', '-c', receipt['run']], env={**os.environ, 'LANE': lane, 'TOTAL': str(count), 'GITHUB_OUTPUT': str(out)})
                self.assertEqual(result.returncode == 0, count == 6)
            self.assertEqual(out.read_text().splitlines(), [f'{k}={k}' for k in LANES])
        for receipts in ('a,b,c,d,e,f', 'a,b,c,,e,f', 'a,b,c,d,e,e', 'a,b,c,d,e,', ''):
            result = subprocess.run(['sh', '-e', '-c', self.check['run']], env={**os.environ, 'LANES': receipts})
            self.assertEqual(result.returncode == 0, receipts == 'a,b,c,d,e,f')

    def test_each_lane_installs_its_headless_engines_together_and_propagates_failure(self):
        install, = [s for s in self.job['steps'] if 'playwright install' in s.get('run', '')]
        self.assertNotIn('if', install)
        self.assertNotIn('continue-on-error', install)
        self.assertEqual(install['env'], {'LANE': '${{ matrix.lane }}'})
        lineage, = [s for s in self.job['steps'] if s.get('id') == 'lineage']
        self.assertEqual(lineage['if'], "matrix.lane == 'b'")
        with tempfile.TemporaryDirectory() as tmp:
            npx = Path(tmp) / 'npx'
            npx.write_text('#!/bin/sh\nprintf "%s\\n" "$*"\nexit "$EXIT"\n')
            npx.chmod(0o700)
            for lane in [*LANES, 'unknown']:
                for code in ('0', '17'):
                    with self.subTest(lane=lane, code=code):
                        result = subprocess.run(
                            ['/bin/sh', '-e', '-c', install['run']],
                            env={'LANE': lane, 'PATH': tmp, 'EXIT': code}, capture_output=True, text=True,
                        )
                        if lane not in LANES:
                            self.assertNotEqual(result.returncode, 0)
                            self.assertEqual(result.stdout, '')
                            continue
                        self.assertEqual(result.returncode, int(code))
                        engines = 'chromium webkit firefox' if lane == 'b' else 'chromium webkit'
                        self.assertEqual(result.stdout.splitlines(), [
                            f'--no-install playwright install --with-deps --only-shell {engines}',
                        ])
