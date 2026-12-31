#!/usr/bin/env python3
"""Run the public_demo reset under the existing host reset/update flock."""

from __future__ import annotations

import argparse
import fcntl
import hashlib
import json
import os
import signal
import sqlite3
import subprocess
import sys
from contextlib import ExitStack, closing
from datetime import date, datetime
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from registered_sqlite import RegisteredDemo, reset_mutable
from sqlite_maintenance import (
    Refused, canonical, check_replaceable, database_identity, file_identity, fsync_directory,
    preserve_metadata, reject_metric_identity, restore_sqlite, sidecars, sqlite_backup, temporary_file,
)

REPO = HERE.parents[1]
PROFILE = "public_demo"
LOCK_FD = 9  # Inherited from the host's reset-seed.sh.
SERVICE = "data-asset-portal"
SYSTEMCTL = "/usr/bin/systemctl"


def log(message):
    print(f"[{datetime.now().astimezone().isoformat(timespec='seconds')}] {message}", flush=True)


def effective_target(authorized):
    """Resolve the active target, including any reviewed catalog registration."""
    from backend.app.settings import load_runtime_env

    inherited = dict(os.environ)
    try:
        if inherited.get("ASSET_DB_PROFILE", PROFILE).strip() != PROFILE:
            raise Refused("inherited database profile is not public_demo")
        load_runtime_env()
        from backend.app.db.facade import (
            DEFAULT_CONFIG_PATH,
            get_db_profile,
            resolve_db_profile_name,
        )

        if os.environ.get("ASSET_DB_PROFILE", "").strip() != PROFILE:
            raise Refused("effective database profile is not public_demo")
        resolve_db_profile_name()
        config = get_db_profile(PROFILE)
        if config["type"] != "sqlite":
            raise Refused("effective database provider is not SQLite")
        if Path(config["database"]) != authorized:
            raise Refused("effective SQLite file differs from the authorized target")
        config_path = Path(os.environ.get("ASSET_DB_CONFIG_PATH") or DEFAULT_CONFIG_PATH)
        return config_path.resolve(strict=True), RegisteredDemo.from_config(config)
    finally:
        os.environ.clear()
        os.environ.update(inherited)


def run_command(command, *, env=None):
    # Tool output may contain runtime paths, configuration values or credentials.
    subprocess.run(
        command, cwd=REPO, env=env, pass_fds=(LOCK_FD,),
        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=True,
    )


def service_state():
    try:
        result = subprocess.run(
            [SYSTEMCTL, "is-active", SERVICE], pass_fds=(LOCK_FD,),
            capture_output=True, text=True, check=False,
        )
    except OSError:
        return "unknown"
    value = result.stdout.strip()
    return value if value in {"active", "inactive", "failed", "activating", "deactivating"} else "unknown"


def change_service(action, expected):
    run_command(["sudo", "-n", SYSTEMCTL, action, SERVICE])
    if service_state() != expected:
        raise Refused(f"service failed to reach {expected} state")
    log(f"SERVICE_STATE: {expected}")


class Reset:
    def __init__(self, args):
        self.args = args
        self.stage = "preflight"
        self.stop_attempted = False
        self.replace_attempted = False
        self.backup = None
        self.registered = None
        self.reset_state = None

    def check_identity(self, identity):
        canonical(self.database)
        if database_identity(self.database) != identity:
            raise Refused("authorized database was replaced")

    def check_target(self, identity):
        self.check_identity(identity)
        if effective_target(self.database) != (self.config, self.registered):
            raise Refused("effective SQLite target changed")
        self.check_identity(identity)
        return sidecars(self.database)

    def save_database(self, stack):
        self.check_target(self.original)
        temporary, fd = temporary_file(stack, self.backups, ".reset-backup-")
        if self.registered:
            sqlite_backup(self.database, temporary, registered=self.registered)
            with temporary.open("rb") as source:
                self.backup_digest = hashlib.file_digest(source, "sha256").digest()
        else:
            sqlite_backup(self.database, temporary)
        self.check_target(self.original)
        os.fsync(fd)
        name = f"{self.database.name}.{datetime.now():%Y%m%dT%H%M%S.%f}"
        backup = self.backups / name
        temporary.rename(backup)
        fsync_directory(self.backups)
        self.backup = backup
        self.backup_identity = file_identity(os.fstat(fd))
        log("BACKUP: SQLite snapshot verified")

    def prepare_replacement(self, stack):
        replacement, fd = temporary_file(stack, self.database.parent, ".reset-new-")
        preserve_metadata(fd, self.original_info)
        self.replacement_identity = file_identity(os.fstat(fd))
        self.check_target(self.original)
        # Flush the old WAL through SQLite before swapping the main file. An
        # interrupted swap must never leave the old main without its commits.
        with closing(sqlite3.connect(self.database.as_uri() + "?mode=rw", uri=True)) as db:
            reject_metric_identity(db)
            if db.execute("PRAGMA journal_mode=DELETE").fetchone() != ("delete",):
                raise Refused("could not close the live SQLite journal")
        if self.check_target(self.original):
            raise Refused("SQLite sidecars remained after stopping writes")
        self.replace_attempted = True
        replacement.replace(self.database)

    def carry_forward_usage(self):
        """Preserve the stopped service's current-day global usage from its verified backup."""
        from backend.app.ai_llm_quota_contract import AI_LLM_QUOTA_SCOPE
        from backend.app.services.ai_llm_daily_quota import current_business_date

        if database_identity(self.backup) != self.backup_identity:
            raise Refused("backup file was replaced")
        with closing(sqlite3.connect(self.backup.as_uri() + "?mode=ro", uri=True)) as source:
            exists = source.execute(
                "SELECT 1 FROM sqlite_schema WHERE type = 'table' AND name = 'p_ai_llm_daily_usage'"
            ).fetchone()
            if not exists:
                return  # A database from before the quota migration has no usage.
            rows = source.execute(
                "SELECT scope_key, business_date, used_count FROM p_ai_llm_daily_usage"
            ).fetchall()
        if len(rows) != 1:
            raise Refused("invalid global AI usage in snapshot")
        scope, business_date, count = rows[0]
        try:
            canonical_date = date.fromisoformat(business_date).isoformat()
        except (TypeError, ValueError):
            raise Refused("invalid AI business date in snapshot") from None
        if scope != AI_LLM_QUOTA_SCOPE or canonical_date != business_date or type(count) is not int or count < 0:
            raise Refused("invalid global AI usage in snapshot")
        if business_date != current_business_date().isoformat():
            return

        self.check_target(self.replacement_identity)
        with closing(sqlite3.connect(self.database.as_uri() + "?mode=rw", uri=True)) as target:
            with target:
                result = target.execute(
                    "UPDATE p_ai_llm_daily_usage SET business_date = ?, used_count = ?, "
                    "updated_at = CURRENT_TIMESTAMP WHERE scope_key = ?",
                    (business_date, count, AI_LLM_QUOTA_SCOPE),
                )
                if result.rowcount != 1:
                    raise Refused("could not restore the seeded global AI usage row")
        log("AI_USAGE: current business-day count preserved")

    def carry_forward_credentials(self):
        """Copy only address-bound envelopes within this authorized reset."""
        if database_identity(self.backup) != self.backup_identity:
            raise Refused("backup file was replaced")
        with closing(sqlite3.connect(self.backup.as_uri() + "?mode=ro", uri=True)) as source:
            if not source.execute(
                "SELECT 1 FROM sqlite_schema WHERE type = 'table' AND name = 'p_ai_credential'"
            ).fetchone():
                return
            rows = source.execute("SELECT kind, ciphertext FROM p_ai_credential LIMIT 3").fetchall()
        if not rows:
            return
        if len(rows) > 2 or any(
            kind not in ("llm", "rag") or not isinstance(value, str)
            or not value.startswith("v1.") or len(value) > 6000 for kind, value in rows
        ):
            raise Refused("invalid provider credential store in snapshot")
        self.check_target(self.replacement_identity)
        with closing(sqlite3.connect(self.database.as_uri() + "?mode=rw", uri=True)) as db, db:
            db.executemany("INSERT INTO p_ai_credential(kind, ciphertext) VALUES (?, ?)", rows)

    def rebuild(self):
        env = {
            **os.environ, "ASSET_DB_PROFILE": PROFILE,
            "ASSET_DB_CONFIG_PATH": str(self.config),
        }
        self.stage = "schema-apply"
        self.check_target(self.replacement_identity)
        run_command([
            sys.executable, "backend/scripts/schema_migrate.py", "apply",
            "--profile", PROFILE, "--config", str(self.config),
        ], env=env)
        self.stage = "seed"
        self.check_target(self.replacement_identity)
        run_command([
            sys.executable, "demo/seed_sqlite.py", "--with-governance",
            "--without-demo-admin", "--database", str(self.database),
        ], env=env)
        self.stage = "restore-ai-usage"
        self.carry_forward_usage()
        self.stage = "restore-credentials"
        self.carry_forward_credentials()
        self.stage = "restore-personal-overrides"
        self.check_target(self.replacement_identity)
        run_command([
            sys.executable, str(REPO / "deploy/demo/restore-personal-overrides.py"),
            "--overrides", str(self.args.overrides), "--authorized-database", str(self.database),
        ], env=env)
        self.check_target(self.replacement_identity)

    def prepare_security(self):
        """Run existing host-managed identity provisioning before exposing the new DB."""
        from werkzeug.security import check_password_hash

        from demo.seed_loader import ADMIN_USER

        self.check_target(self.replacement_identity)
        hook = getattr(self.args, "prepare_security", None)
        if hook:
            command = canonical(hook)
            if not command.is_file() or not os.access(command, os.X_OK):
                raise Refused("security preparation command must be an executable file")
            run_command([str(command)], env={
                **os.environ, "ASSET_DB_PROFILE": PROFILE,
                "ASSET_DB_CONFIG_PATH": str(self.config),
            })
        self.check_target(self.replacement_identity)
        with closing(sqlite3.connect(self.database.as_uri() + "?mode=ro", uri=True)) as db:
            reject_metric_identity(db)
            row = db.execute(
                "SELECT password_hash FROM p_admin_user WHERE username = ? AND status = 'ACTIVE'",
                (ADMIN_USER["username"],),
            ).fetchone()
        if row and check_password_hash(row[0], ADMIN_USER["password"]):
            raise Refused("the public Demo cannot start with the default Community admin credential")

    def reset_registered(self):
        # This path retains security and authorization rows. Do not re-seed
        # accounts, replay stale settings, or run replacement provisioning.
        self.stage = "verify-operational-baseline"
        run_command([
            sys.executable, str(REPO / "deploy/demo/restore-personal-overrides.py"),
            "--overrides", str(self.args.overrides), "--authorized-database", str(self.database), "--check",
        ], env={**os.environ, "ASSET_DB_PROFILE": PROFILE, "ASSET_DB_CONFIG_PATH": str(self.config)})
        self.stage = "in-place-reset"
        self.check_target(self.original)
        with self.registered.writer() as db:
            state = reset_mutable(db)
            self.check_target(self.original)
        self.reset_state = state
        self.check_target(self.original)
        log("IN_PLACE: reviewed catalog retained, unbound Demo data reset")

    def undo_registered(self):
        change_service("stop", "inactive")
        self.check_target(self.original)
        if database_identity(canonical(self.backup)) != self.backup_identity or sidecars(self.backup):
            raise Refused("registered reset backup was replaced")
        with self.backup.open("rb") as source:
            if hashlib.file_digest(source, "sha256").digest() != self.backup_digest:
                raise Refused("registered reset backup was altered")
        with self.registered.writer() as db:
            with closing(sqlite3.connect(self.backup.as_uri() + "?mode=ro", uri=True)) as old:
                old.execute("BEGIN")
                self.registered.verify(old)
                reset_mutable(db, previous=old, expected=self.reset_state)
            self.check_target(self.original)
        log("ROLLBACK: unbound Demo data restored in place")

    def recover(self, stack):
        if not self.stop_attempted:
            log("ROLLBACK: not needed")
            return
        try:
            identity = self.original
            if self.reset_state is not None:
                self.undo_registered()
            elif self.replace_attempted and database_identity(self.database) == self.replacement_identity:
                change_service("stop", "inactive")
                identity = self.restore_database(stack)
                log("ROLLBACK: database restored")
            else:
                log("ROLLBACK: database replacement not performed")
            self.check_target(identity)
        except Exception as exc:
            log(f"ROLLBACK: FAIL ({reason(exc)})")
            log(f"SERVICE_RECOVERY: {service_state()}")
            return
        try:
            if service_state() != "active":
                change_service("start", "active")
            log("SERVICE_RECOVERY: active")
        except Exception as exc:
            log(f"SERVICE_RECOVERY: FAIL ({reason(exc)}) state={service_state()}")

    def restore_database(self, stack):
        self.check_target(self.replacement_identity)
        return restore_sqlite(
            stack, self.database, self.backup, target_identity=self.replacement_identity,
            snapshot_identity=self.backup_identity, original_info=self.original_info,
        )

    def prune_backups(self):
        files = sorted(
            (file for file in self.backups.glob(self.database.name + ".[0-9]*")
             if file.is_file() and not file.is_symlink()),
            reverse=True,
        )
        for file in files[7:]:
            file.unlink()

    def run(self):
        with ExitStack() as stack:
            try:
                # Confirm the reset wrapper still owns the lock; never open a
                # different lock file or drop the descriptor in child processes.
                file_identity(os.fstat(LOCK_FD))
                fcntl.flock(LOCK_FD, fcntl.LOCK_EX | fcntl.LOCK_NB)
                self.database = canonical(self.args.authorized_database)
                if os.path.lexists(self.database.with_name(self.database.name + '.deploying')):
                    raise Refused("unfinished Demo deployment; keep database for recovery")
                self.backups = canonical(self.args.backup_dir)
                if not self.backups.is_dir() or not self.args.overrides.is_file():
                    raise Refused("backup directory or operational baseline is missing")
                self.config, self.registered = effective_target(self.database)
                fd = os.open(self.database, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
                stack.callback(os.close, fd)
                self.original_info = os.fstat(fd)
                self.original = file_identity(self.original_info)
                self.check_target(self.original)
                if not self.registered:
                    check_replaceable(self.database)
                version = json.loads((REPO / "demo/manifest.json").read_text())["version"]
                if type(version) is not int:
                    raise Refused("invalid seed version")
                log(f"SEED_VERSION: {version}")
                self.stage = "stop-service"
                self.stop_attempted = True
                change_service("stop", "inactive")
                self.stage = "backup"
                self.save_database(stack)
                if self.registered:
                    self.reset_registered()
                else:
                    self.stage = "replace-database"
                    self.prepare_replacement(stack)
                    self.rebuild()
                    self.stage = "prepare-security"
                    self.prepare_security()
                self.stage = "start-service"
                change_service("start", "active")
                self.stage = "smoke"
                run_command(self.args.smoke)
                if service_state() != "active":
                    raise Refused("service is not active after smoke checks")
                if self.registered:
                    self.check_target(self.original)
            except Exception as exc:
                log(f"FAILURE: stage={self.stage} ({reason(exc)})")
                self.recover(stack)
                return 1

            try:
                self.prune_backups()
            except OSError:
                log("BACKUP_PRUNE: failed")
            return 0


def reason(exc):
    return str(exc) if isinstance(exc, Refused) else type(exc).__name__


def interrupted(signum, _frame):
    raise Refused(f"interrupted by signal {signum}")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--authorized-database", required=True, type=Path)
    parser.add_argument("--backup-dir", required=True, type=Path)
    parser.add_argument("--overrides", required=True, type=Path)
    parser.add_argument("--prepare-security", type=Path, help="Trusted host identity provisioning command, before start")
    parser.add_argument("smoke", nargs="+", help="Existing host smoke-check command, after --")
    args = parser.parse_args()
    sys.path.insert(0, str(REPO))
    os.chdir(REPO)
    for sig in (signal.SIGTERM, signal.SIGINT):
        signal.signal(sig, interrupted)
    log("RESET_START")
    reset = Reset(args)
    try:
        result = reset.run()
    except Exception as exc:
        log(f"FAILURE: stage={reset.stage} ({reason(exc)})")
        result = 1
    log("RESET_END: " + ("PASS" if result == 0 else "FAIL"))
    return result


if __name__ == "__main__":
    sys.exit(main())
