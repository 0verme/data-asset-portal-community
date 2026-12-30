"""Public Demo checkpoint and write-gate contracts (disposable SQLite only)."""

import fcntl
import json
import os
from pathlib import Path
import sqlite3
import subprocess
import sys
import tempfile
import unittest
from contextlib import closing
from unittest.mock import patch

from fastapi import FastAPI
from fastapi.testclient import TestClient

from backend.app.fastapi.demo_deployment import DemoDeploymentGate

SCRIPT = Path(__file__).resolve().parents[2] / 'deploy/demo/update-sqlite.py'


class DemoCheckpointTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.db = self.root / 'demo.sqlite'
        self.state = self.root / 'update'
        self.state.mkdir(mode=0o700)
        self.marker = self.db.with_name(self.db.name + '.deploying')
        self.lock = self.enterContext((self.root / 'update.lock').open('w'))
        fcntl.flock(self.lock, fcntl.LOCK_EX)
        self.sql("""
            CREATE TABLE alembic_version(version_num TEXT NOT NULL);
            INSERT INTO alembic_version VALUES ('old');
            CREATE TABLE usage (used INTEGER);
            INSERT INTO usage VALUES (17);
            CREATE TABLE ops (name TEXT PRIMARY KEY, value TEXT);
            INSERT INTO ops VALUES ('brand', 'fixture'), ('role', 'maintainer');
        """)
        self.db.chmod(0o640)

    def sql(self, script):
        with closing(sqlite3.connect(self.db)) as db:
            db.executescript(script)

    def rows(self, query):
        with closing(sqlite3.connect(self.db.as_uri() + '?mode=ro', uri=True)) as db:
            return db.execute(query).fetchall()

    def action(self, action, expected=0):
        # Duplicate our already-locked file description in a child shell.
        fd = self.lock.fileno()
        result = subprocess.run([
            'bash', '-c', 'exec 9>&"$1"; shift; exec "$@"', 'bash', str(fd),
            sys.executable, str(SCRIPT), action, '--lock', self.lock.name,
            '--database', str(self.db), '--state', str(self.state),
        ], pass_fds=(fd,), text=True, capture_output=True, timeout=10)
        self.assertEqual(result.returncode, expected, result.stdout + result.stderr)
        return result.stdout + result.stderr

    def test_target_rejects_identity_directory_and_wal_only_enrollment(self):
        config = self.root / 'database.yaml'
        profile = {'type': 'sqlite', 'database': str(self.db), 'metric_identity_dir': str(self.root)}
        with patch.dict(os.environ, {'ASSET_DB_PROFILE': 'public_demo', 'ASSET_DB_CONFIG_PATH': str(config)}):
            config.write_text(json.dumps({'profiles': {'public_demo': profile}}))
            self.assertIn('inode-bound metric catalogs', self.action('target', 1))
            del profile['metric_identity_dir']
            config.write_text(json.dumps({'profiles': {'public_demo': profile}}))
            self.action('target')
            with closing(sqlite3.connect(self.db)) as writer:
                writer.execute('PRAGMA journal_mode=WAL')
                writer.execute('PRAGMA wal_autocheckpoint=0')
                writer.execute('CREATE TABLE P_MACHINE_METRIC_GENERATION(generation TEXT)')
                self.assertNotIn(b'P_MACHINE_METRIC_GENERATION', self.db.read_bytes())
                self.assertIn('inode-bound metric catalogs', self.action('target', 1))
                self.assertIn('inode-bound metric catalogs', self.action('capture', 1))
        self.assertEqual(list(self.state.iterdir()), [])
        self.assertFalse(self.marker.exists())

    def test_partial_enrollment_prevents_candidate_start_and_automatic_rollback(self):
        self.action('capture')
        self.action('freeze')
        self.sql('CREATE TRIGGER machine_metric_create BEFORE INSERT ON usage BEGIN SELECT 1; END')
        before = self.db.stat().st_ino, self.db.read_bytes()
        self.assertIn('inode-bound metric catalogs', self.action('candidate-state', 1))
        self.assertIn('inode-bound metric catalogs', self.action('restore', 1))
        self.assertEqual((self.db.stat().st_ino, self.db.read_bytes()), before)
        self.assertTrue((self.state / 'database.sqlite').is_file())
        self.assertTrue(self.marker.exists())

    def test_partial_commit_restores_same_ledger_rows_and_permissions(self):
        self.action('capture')
        self.action('freeze')
        self.sql('CREATE TABLE partially_migrated(value); UPDATE usage SET used=99; DELETE FROM ops')
        self.action('restore')
        with closing(sqlite3.connect((self.state / 'failed.sqlite').as_uri() + '?mode=ro', uri=True)) as failed:
            self.assertEqual(failed.execute('SELECT used FROM usage').fetchone(), (99,))
            self.assertEqual(failed.execute('PRAGMA integrity_check').fetchone(), ('ok',))
        self.assertEqual(self.rows('SELECT version_num FROM alembic_version'), [('old',)])
        self.assertEqual(self.rows('SELECT used FROM usage'), [(17,)])
        self.assertEqual(self.rows('SELECT * FROM ops ORDER BY name'), [('brand', 'fixture'), ('role', 'maintainer')])
        self.assertEqual(self.rows("SELECT name FROM sqlite_master WHERE name='partially_migrated'"), [])
        self.assertEqual(self.rows('PRAGMA integrity_check'), [('ok',)])
        self.assertEqual(self.rows('PRAGMA foreign_key_check'), [])
        self.assertEqual(self.db.stat().st_mode & 0o777, 0o640)
        self.action('clear')
        self.assertFalse(self.marker.exists())

    def test_restore_without_owned_write_gate_preserves_current_db(self):
        self.action('capture')
        self.action('freeze')
        self.sql('UPDATE usage SET used=99')
        self.marker.write_text("another-update")
        self.assertIn('write gate', self.action('restore', 1))
        self.assertEqual(self.rows('SELECT used FROM usage'), [(99,)])

    def test_corrupt_snapshot_refuses_to_replace_current_db(self):
        self.action('capture')
        self.action('freeze')
        self.sql("UPDATE alembic_version SET version_num='new'")
        (self.state / 'database.sqlite').write_bytes(b'not SQLite')
        before = self.db.read_bytes()
        self.assertIn('snapshot failed', self.action('restore', 1))
        self.assertEqual(self.db.read_bytes(), before)
        self.assertTrue(self.marker.exists())

    def test_unexpected_writes_after_candidate_start_fail_closed(self):
        self.action('capture')
        self.action('freeze')
        self.sql("UPDATE alembic_version SET version_num='new'")
        self.action('candidate-state')
        self.sql('UPDATE usage SET used=18')
        self.assertIn('changed after candidate startup', self.action('restore', 1))
        self.assertEqual(self.rows('SELECT used FROM usage'), [(18,)])
        self.assertTrue(self.marker.exists())

    def test_physical_changes_outside_row_dump_are_not_overwritten(self):
        self.action('capture')
        self.action('freeze')
        self.action('candidate-state')
        self.sql('PRAGMA user_version=22')
        self.assertIn('changed after candidate startup', self.action('restore', 1))
        self.assertEqual(self.rows('PRAGMA user_version'), [(22,)])

    def test_clear_refuses_a_database_replaced_under_the_gate(self):
        self.action('capture')
        self.action('freeze')
        self.db.rename(self.root / 'previous.sqlite')
        self.db.write_bytes((self.root / 'previous.sqlite').read_bytes())
        self.assertIn('replaced before clearing', self.action('clear', 1))
        self.assertTrue(self.marker.exists())

    def test_empty_wal_is_not_a_candidate_write(self):
        self.action('capture')
        self.action('freeze')
        self.action('candidate-state')
        self.db.with_name(self.db.name + '-wal').touch()
        self.action('restore')
        self.assertEqual(self.rows('SELECT used FROM usage'), [(17,)])

    def test_restore_keeps_persistent_wal_mode(self):
        self.sql('PRAGMA journal_mode=WAL')
        self.action('capture')
        self.action('freeze')
        self.sql('UPDATE usage SET used=99')
        self.action('restore')
        self.assertEqual(self.rows('PRAGMA journal_mode'), [('wal',)])
        self.assertEqual(self.rows('SELECT used FROM usage'), [(17,)])

    def test_candidate_start_without_writes_allows_recovery(self):
        self.action('capture')
        self.action('freeze')
        self.sql("UPDATE alembic_version SET version_num='new'")
        self.action('candidate-state')
        self.action('restore')
        self.assertEqual(self.rows('SELECT version_num FROM alembic_version'), [('old',)])


@unittest.skipUnless(sys.platform == 'linux', 'The host updater uses GNU utilities on Linux')
class DemoUpdateShellTests(unittest.TestCase):
    def test_update_and_rollback_through_shell_entry(self):
        hooks = Path(__file__).parent / 'fixtures/demo_update_hooks.sh'
        for scenario, evidence in (
            ('success', ('STATUS: PASS', 'result=0 state=active ledger=new')),
            ('untrusted', ('UNCHANGED: stage=candidate', 'result=16 state=active ledger=old')),
            ('build', ('UNCHANGED: stage=isolated-runtime', 'result=17 state=active ledger=old')),
            ('migrate', ('ROLLBACK_SUCCEEDED: deployment_rc=18', 'result=18 state=active ledger=old')),
            ('identity', ('ROLLBACK_SUCCEEDED: deployment_rc=1', 'result=1 state=active ledger=old')),
            ('publish', ('ROLLBACK_SUCCEEDED: deployment_rc=19', 'result=19 state=active ledger=old')),
            ('corrupt', ('ROLLBACK_FAILED: deployment_rc=19', 'result=3 state=inactive ledger=new')),
            ('uncertain', ('COMMIT_UNCERTAIN:', 'result=3 state=active ledger=new')),
            ('finish-sync', ('COMMIT_UNCERTAIN:', 'result=3 state=active ledger=new')),
            ('freeze', ('ROLLBACK_SUCCEEDED: deployment_rc=1', 'result=1 state=active ledger=old')),
        ):
            with self.subTest(scenario=scenario), tempfile.TemporaryDirectory() as directory:
                result = subprocess.run([
                    'bash', str(hooks), str(SCRIPT.with_name('update-rollback.sh')), directory,
                    sys.executable, scenario,
                ], text=True, capture_output=True, timeout=30)
                output = result.stdout + result.stderr
                self.assertEqual(result.returncode, 0, output)
                for line in evidence:
                    self.assertIn(line, output)


class DemoDeploymentGateTests(unittest.TestCase):
    def test_only_explicit_read_probes_enter_the_app_until_gate_is_removed(self):
        with tempfile.TemporaryDirectory() as directory:
            marker = Path(directory) / 'demo.sqlite.deploying'
            app = FastAPI()
            calls = []

            @app.get('/api/version')
            @app.get('/api/capabilities')
            def status():
                return {'ok': True}

            @app.get('/write-on-read')
            @app.post('/api/version')
            def write():
                calls.append('write')
                return {'ok': True}

            with TestClient(DemoDeploymentGate(app, marker)) as client:
                marker.touch()
                for route in ('/api/version', '/api/capabilities'):
                    self.assertEqual(client.get(route).status_code, 200)
                self.assertEqual(client.get('/write-on-read').status_code, 503)
                self.assertEqual(client.post('/api/version').headers['x-dap-demo-deployment'], 'frozen')
                self.assertEqual(calls, [])
                marker.unlink()
                self.assertEqual(client.get('/write-on-read').status_code, 200)
                self.assertEqual(calls, ['write'])

    def test_native_app_applies_response_headers_to_the_frozen_envelope(self):
        with patch.dict(os.environ, {'APP_SECRET_KEY': 'deployment-gate-test-only'}):
            from backend import asgi

        with tempfile.TemporaryDirectory() as directory:
            marker = Path(directory) / 'demo.sqlite.deploying'
            marker.touch()
            settings = {'SECURITY_HEADERS': {'X-Content-Type-Options': 'nosniff'},
                        'CORS_ORIGINS': ['https://fixture.example'], 'MAX_CONTENT_LENGTH': 8}
            with patch.object(asgi, 'get_runtime_config', return_value=settings), patch.object(
                asgi, 'gate_public_demo', side_effect=lambda app: DemoDeploymentGate(app, marker),
            ):
                runtime = asgi.create_native_app(fastapi_application=FastAPI())
            with TestClient(runtime) as client:
                response = client.get('/api/system/users', headers={'Origin': 'https://fixture.example'})
                self.assertEqual(response.status_code, 503)
                self.assertEqual(response.json()['error']['code'], 'DEMO_DEPLOYMENT_IN_PROGRESS')
                self.assertEqual(response.headers['access-control-allow-origin'], 'https://fixture.example')
                self.assertEqual(response.headers['x-content-type-options'], 'nosniff')
                self.assertEqual(response.headers['cache-control'], 'no-store')
                preflight = client.options('/api/system/users', headers={
                    'Origin': 'https://fixture.example', 'Access-Control-Request-Method': 'GET',
                })
                self.assertEqual(preflight.status_code, 200)
                self.assertEqual(client.post('/api/system/users', content='9' * 9).status_code, 413)
