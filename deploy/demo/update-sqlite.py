#!/usr/bin/env python3
"""Checkpoint a stopped public Demo database for the host-local updater."""

from __future__ import annotations

import argparse
import fcntl
import hashlib
import json
import os
import sqlite3
import stat
import sys
from contextlib import ExitStack, closing
from pathlib import Path

from registered_sqlite import RegisteredDemo
from sqlite_maintenance import (
    Refused, canonical, check_replaceable, database_identity, file_identity, fsync_directory,
    restore_sqlite, sidecars, sqlite_backup, temporary_file, verify_copy,
)


def digest(path):
    with path.open('rb') as stream:
        return hashlib.file_digest(stream, 'sha256').hexdigest()


def verified_ledger(path, registered=None):
    verify_copy(path, registered=registered)
    with closing(sqlite3.connect(path.as_uri() + '?mode=ro', uri=True)) as db:
        if db.execute('PRAGMA foreign_key_check').fetchone():
            raise Refused('SQLite foreign key check failed')
        rows = db.execute('SELECT version_num FROM alembic_version').fetchall()
        if len(rows) != 1 or not rows[0][0]:
            raise Refused('SQLite does not have a single known revision')
        return rows[0][0]


def stopped_database_state(path):
    # Include physical SQLite metadata (e.g. user_version and implicit rowids),
    # not just SQL dumps of accessible rows. A WAL checkpoint between stops is
    # treated conservatively as a change. SHM is only a transient WAL index.
    shm = path.with_name(path.name + '-shm')
    wal = path.with_name(path.name + '-wal')
    return {entry.name: digest(entry) for entry in [path, *sidecars(path)]
            if entry != shm and not (entry == wal and entry.stat().st_size == 0)}


def validate_target(target, *, report=False):
    # This action runs under the existing deployment interpreter from the
    # current checkout. Unregistered recovery needs only the system Python.
    sys.path.insert(0, str(Path.cwd()))
    from backend.app.settings import load_runtime_env
    load_runtime_env()
    from backend.app.db.facade import DEFAULT_CONFIG_PATH, get_db_profile, resolve_db_profile_name
    if resolve_db_profile_name() != 'public_demo':
        raise Refused('effective database profile is not public_demo')
    config = get_db_profile('public_demo')
    if config['type'] != 'sqlite' or Path(config['database']) != target:
        raise Refused('effective database is not the authorized Demo SQLite file')
    registered = RegisteredDemo.from_config(config)
    if not registered:
        check_replaceable(target)
    profile_path = Path(os.environ.get('ASSET_DB_CONFIG_PATH') or DEFAULT_CONFIG_PATH).resolve(strict=True)
    if '\n' in str(profile_path):
        raise Refused('unsupported database profile path')
    if report:
        print(profile_path)
        print('profile-config sha256=' + digest(profile_path))
        if registered:
            print('registered-v1=' + registered.proof)
    return registered


def checkpoint(action, target, state):
    marker = target.with_name(target.name + '.deploying')
    snapshot = state / 'database.sqlite'
    metadata = state / 'database.json'
    info = target.lstat()
    identity = file_identity(info)
    if action == 'target':
        validate_target(target, report=True)
        return
    # Supplied by the private, locked preflight. Without this proof all
    # existing unregistered checks (including partial enrollment) still apply.
    config = state / 'config.sha256'
    pins = [line for line in config.read_text().splitlines()
            if line.startswith('registered-v1=')] if config.is_file() else []
    registered = validate_target(target) if pins else None
    if pins and (not registered or pins != ['registered-v1=' + registered.proof]):
        raise Refused('registered catalog changed after preflight')
    if action == 'capture':
        if metadata.exists() or snapshot.exists() or os.path.lexists(marker):
            raise Refused('an update checkpoint or write gate already exists')
        with closing(sqlite3.connect(target.as_uri() + '?mode=ro', uri=True)) as db:
            journal_mode, = db.execute('PRAGMA journal_mode').fetchone()
        if journal_mode not in {'delete', 'wal'}:
            raise Refused('unsupported persistent journal mode')
        with ExitStack() as stack:
            copy, fd = temporary_file(stack, state, '.update-backup-')
            sqlite_backup(target, copy, registered=registered)
            ledger = verified_ledger(copy, registered)
            if identity != database_identity(target):
                raise Refused('authorized database was replaced during backup')
            proof = dict(target=str(target), ledger=ledger, target_identity=identity,
                         mode=stat.S_IMODE(info.st_mode), owner=(info.st_uid, info.st_gid),
                         journal_mode=journal_mode, snapshot_identity=database_identity(copy), sha256=digest(copy))
            if registered:
                proof.update(registration=registered.proof, baseline=stopped_database_state(target))
            os.fsync(fd)
            copy.replace(snapshot)
            with metadata.open('x') as out:
                json.dump(proof, out)
                out.flush()
                os.fsync(out.fileno())
            fsync_directory(state)
        print(f'CHECKPOINT: SQLite snapshot verified revision={ledger}')
        return

    proof = json.loads(metadata.read_text())
    if proof['target'] != str(target):
        raise Refused('checkpoint does not belong to the authorized database')
    if proof.get('registration') != (registered.proof if registered else None):
        raise Refused('registration proof does not match the checkpoint')
    if registered:
        # The same-head lane never migrates or replays this database. Guard
        # every phase, including success after startup and the failure path.
        if (identity != tuple(proof['target_identity'])
                or (info.st_uid, info.st_gid) != tuple(proof['owner'])
                or stat.S_IMODE(info.st_mode) != proof['mode']
                or stopped_database_state(target) != proof['baseline']
                or verified_ledger(target, registered) != proof['ledger']):
            raise Refused('registered database changed; keep the gate and reconcile')
    restored = state / 'restored-identity.json'
    if action == 'clear':
        expected = json.loads(restored.read_text()) if restored.exists() else proof['target_identity']
        if identity != tuple(expected):
            raise Refused('authorized database was replaced before clearing the write gate')
        database_identity(marker)
        if marker.read_text() != state.name:
            raise Refused('write gate does not belong to this update')
        # Unlink is the write-availability commit point. If the sync fails,
        # the wrapper must retain the checkpoint but must not auto-restore it.
        marker.unlink()
        fsync_directory(target.parent)
        return
    if identity != tuple(proof['target_identity']):
        raise Refused('authorized database was replaced since backup')
    if ((info.st_uid, info.st_gid) != tuple(proof['owner'])
            or stat.S_IMODE(info.st_mode) != proof['mode']):
        raise Refused('database ownership or mode changed since backup')
    if action == 'freeze':
        # A top-level deployment may fail before capture. Never claim a
        # marker belonging to another or interrupted deployment.
        file = marker.open('x')
        try:
            with file:
                file.write(state.name)
                file.flush()
                os.fsync(file.fileno())
            fsync_directory(target.parent)
        except Exception:
            marker.unlink()
            raise
        return
    candidate_state = state / 'candidate-files.json'
    if action == 'candidate-state':
        if not registered:
            check_replaceable(target)
        data = stopped_database_state(target)
        with ExitStack() as stack:
            temp, fd = temporary_file(stack, state, '.candidate-files-')
            temp.write_text(json.dumps(data))
            os.fsync(fd)
            temp.replace(candidate_state)
            fsync_directory(state)
        return
    if (action == 'restore' and candidate_state.exists()
            and stopped_database_state(target) != json.loads(candidate_state.read_text())):
        raise Refused('database changed after candidate startup; preserve both states for reconciliation')
    if action == 'verify-old':
        if verified_ledger(target, registered) != proof['ledger']:
            raise Refused('active database ledger differs from the old revision')
        return
    if (database_identity(canonical(snapshot)) != tuple(proof['snapshot_identity'])
            or sidecars(snapshot) or digest(snapshot) != proof['sha256']
            or verified_ledger(snapshot, registered) != proof['ledger']):
        raise Refused('rollback snapshot failed identity, digest or ledger verification')
    if not marker.is_file() or marker.is_symlink() or marker.read_text() != state.name:
        raise Refused('cannot restore without the owned write gate')
    if registered:
        print('ROLLBACK_STEP: registered SQLite unchanged; code rollback only')
        return
    # Keep both sides for private reconciliation even when the service recovers.
    failed = state / 'failed.sqlite'
    if os.path.lexists(failed):
        raise Refused('existing failed-state snapshot requires operator review')
    with ExitStack() as stack:
        copy, fd = temporary_file(stack, state, '.failed-')
        sqlite_backup(target, copy)
        os.fsync(fd)
        copy.replace(failed)
        fsync_directory(state)
        restored_identity = restore_sqlite(
            stack, target, snapshot, target_identity=identity,
            snapshot_identity=tuple(proof['snapshot_identity']), original_info=info,
            journal_mode=proof['journal_mode'],
        )
    if verified_ledger(target) != proof['ledger']:
        raise Refused('restored database ledger differs from the old revision')
    with restored.open('x') as out:
        json.dump(restored_identity, out)
        out.flush()
        os.fsync(out.fileno())
    fsync_directory(state)
    print(f'ROLLBACK_STEP: SQLite snapshot restored revision={proof["ledger"]}')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('action', choices=('target', 'capture', 'freeze', 'candidate-state', 'restore', 'verify-old', 'clear'))
    parser.add_argument('--lock', type=Path, required=True)
    parser.add_argument('--database', type=Path, required=True)
    parser.add_argument('--state', type=Path, required=True)
    args = parser.parse_args()
    try:
        os.umask(0o077)
        # Debian /var/lock can alias /run/lock. The inode must match the
        # existing shared descriptor, regardless of the directory spelling.
        if not args.lock.is_absolute() or file_identity(os.fstat(9)) != database_identity(args.lock.resolve(strict=True)):
            raise Refused('inherited lock does not match the configured shared lock')
        fcntl.flock(9, fcntl.LOCK_EX | fcntl.LOCK_NB)
        target, state = canonical(args.database), canonical(args.state)
        if not state.is_dir() or state.stat().st_uid != os.geteuid() or state.stat().st_mode & 0o077:
            raise Refused('checkpoint directory is not private to the update user')
        checkpoint(args.action, target, state)
    except Exception as exc:
        print(f'CHECKPOINT_ERROR: action={args.action} ' +
              (str(exc) if isinstance(exc, Refused) else type(exc).__name__), file=sys.stderr)
        return 1
    return 0


if __name__ == '__main__':
    sys.exit(main())
