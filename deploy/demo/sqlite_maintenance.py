"""Shared public Demo reset and deployment SQLite file operations."""

from __future__ import annotations

import os
import shutil
import sqlite3
import stat
import tempfile
import time
from contextlib import closing
from pathlib import Path

SIDECARS = ('-wal', '-shm', '-journal')


class Refused(RuntimeError):
    """A diagnostic that does not contain deployment configuration values."""


IDENTITY_ERROR = 'inode-bound metric catalogs require their identity-aware recovery procedure'


def reject_metric_identity(db):
    # These objects belong to opt-in enrollment, not the ordinary Alembic
    # schema. Even a partial installation requires operator reconciliation.
    if db.execute("""
        SELECT 1 FROM sqlite_schema
        WHERE lower(name) GLOB 'p_machine_metric_*'
           OR lower(name) GLOB 'machine_metric_*'
           OR lower(name) = 'ix_machine_metric_source'
        LIMIT 1
    """).fetchone():
        raise Refused(IDENTITY_ERROR)


def check_replaceable(path):
    identity = database_identity(canonical(path))
    sidecars(path)
    # Read through SQLite so an enrollment in the WAL is also visible.
    with closing(sqlite3.connect(path.as_uri() + '?mode=ro', uri=True)) as db:
        reject_metric_identity(db)
    if database_identity(canonical(path)) != identity:
        raise Refused('authorized database was replaced')


def canonical(path):
    if not path.is_absolute() or path != path.resolve(strict=True):
        raise Refused('a noncanonical path was supplied')
    return path


def file_identity(info):
    if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
        raise Refused('a database, sidecar, or lock is not a singly linked regular file')
    return info.st_dev, info.st_ino


def database_identity(path):
    return file_identity(path.lstat())


def sidecars(path):
    found = []
    for suffix in SIDECARS:
        entry = path.with_name(path.name + suffix)
        try:
            database_identity(entry)
        except FileNotFoundError:
            continue
        found.append(entry)
    return found


def verify_copy(path, *, registered=None):
    with closing(sqlite3.connect(path.as_uri() + '?mode=ro', uri=True)) as reader:
        reader.execute("BEGIN")
        if registered is None:
            reject_metric_identity(reader)
        else:
            registered.verify(reader)
        if reader.execute('PRAGMA integrity_check').fetchall() != [('ok',)]:
            raise Refused('SQLite integrity check failed')
        if not reader.execute("SELECT 1 FROM sqlite_schema WHERE type='table' LIMIT 1").fetchone():
            raise Refused('SQLite backup has no tables')


def sqlite_backup(source, destination, *, registered=None):
    deadline = time.monotonic() + 60

    def progress(*_):
        if time.monotonic() > deadline:
            raise Refused('SQLite backup timed out')

    with closing(sqlite3.connect(source.as_uri() + '?mode=ro', uri=True)) as original:
        with closing(sqlite3.connect(destination)) as backup:
            original.backup(backup, pages=256, progress=progress)
            if backup.execute('PRAGMA journal_mode=DELETE').fetchone() != ('delete',):
                raise Refused('could not make the backup self-contained')
    verify_copy(destination, registered=registered)


def temporary_file(stack, directory, prefix):
    fd, name = tempfile.mkstemp(dir=directory, prefix=prefix)
    path = Path(name)
    stack.callback(path.unlink, missing_ok=True)
    stack.callback(os.close, fd)
    return path, fd


def preserve_metadata(fd, original):
    replacement = os.fstat(fd)
    if (replacement.st_uid, replacement.st_gid) != (original.st_uid, original.st_gid):
        os.fchown(fd, original.st_uid, original.st_gid)
    os.fchmod(fd, stat.S_IMODE(original.st_mode))


def fsync_directory(path):
    fd = os.open(path, os.O_RDONLY | os.O_DIRECTORY)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def restore_sqlite(stack, target, snapshot, *, target_identity, snapshot_identity, original_info, journal_mode='delete'):
    """Replace a stopped database with a verified standalone file."""
    def check_target():
        if database_identity(canonical(target)) != target_identity:
            raise Refused('authorized database was replaced')

    check_target()
    if database_identity(canonical(snapshot)) != snapshot_identity or sidecars(snapshot):
        raise Refused('backup file was replaced or is not standalone')
    temporary, fd = temporary_file(stack, target.parent, '.demo-restore-')
    shutil.copyfile(snapshot, temporary)
    verify_copy(temporary)
    if journal_mode == 'wal':
        with closing(sqlite3.connect(temporary)) as db:
            if db.execute('PRAGMA journal_mode=WAL').fetchone() != ('wal',):
                raise Refused('could not restore SQLite WAL mode')
    elif journal_mode != 'delete':
        raise Refused('unsupported persistent journal mode')
    if sidecars(temporary):
        raise Refused('restored file is not standalone')
    preserve_metadata(fd, original_info)
    os.fsync(fd)
    check_target()
    check_replaceable(target)
    for entry in sidecars(target):
        entry.unlink()
    check_target()
    if sidecars(target):
        raise Refused('SQLite sidecars reappeared during rollback')
    temporary.replace(target)
    fsync_directory(target.parent)
    return file_identity(os.fstat(fd))
