#!/usr/bin/env python3
"""Reset every portal user's password to their current username."""
from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path

if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from backend.app.db.facade import (  # noqa: E402
    DEFAULT_PROFILE_ENV,
    database_transaction,
    execute_many,
    fetch_all,
    load_db_profiles,
)
from backend.app.db.tables import admin_user  # noqa: E402
from backend.app.services.auth_service import build_password_hash, new_session_version  # noqa: E402

TABLE_ADMIN_USER = admin_user.fullname


def resolve_profile(explicit_profile: str | None = None) -> str:
    profiles = load_db_profiles()
    candidates = (
        explicit_profile,
        os.getenv(DEFAULT_PROFILE_ENV),
        "primary",
    )
    for candidate in candidates:
        profile = (candidate or "").strip()
        if profile and profile in profiles:
            return profile
    available = ", ".join(sorted(profiles)) or "(none)"
    raise RuntimeError(f"No usable database profile found. Available profiles: {available}")


def _load_users(profile: str) -> list[tuple[int, str]]:
    columns, rows = fetch_all(
        profile,
        f"SELECT id, username FROM {TABLE_ADMIN_USER} ORDER BY id",
    )
    users = [dict(zip(columns, row)) for row in rows]
    invalid_ids = [str(user["id"]) for user in users if not str(user.get("username") or "").strip()]
    if invalid_ids:
        raise RuntimeError(f"Refusing to reset users with blank usernames: {', '.join(invalid_ids)}")
    return [(int(user["id"]), str(user["username"]).strip()) for user in users]


def preview_password_reset(profile: str) -> list[tuple[int, str]]:
    return _load_users(profile)


def reset_all_user_passwords(profile: str) -> int:
    with database_transaction():
        users = _load_users(profile)
        rows = []
        for user_id, username in users:
            # Check for collisions against the version at write time, even
            # when a password was changed after the users were loaded.
            version = new_session_version()
            fallback = new_session_version(version)
            rows.append((build_password_hash(username), version, fallback, version, user_id))
        execute_many(
            profile,
            f"""
UPDATE {TABLE_ADMIN_USER}
SET password_hash = ?,
    session_version = CASE WHEN session_version = ? THEN ? ELSE ? END,
    updated_at = CURRENT_TIMESTAMP
WHERE id = ?
""".strip(),
            rows,
        )
    return len(users)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Reset every portal user's password to their current username.",
    )
    parser.add_argument("--profile", help="select the first configured profile from --profile, ASSET_DB_PROFILE, then primary")
    parser.add_argument("--config", help="database profile YAML path")
    parser.add_argument(
        "--apply",
        action="store_true",
        help="perform the reset; without this flag the script only previews",
    )
    parser.add_argument(
        "--yes",
        action="store_true",
        help="skip the interactive confirmation (requires --apply)",
    )
    args = parser.parse_args(argv)

    if args.yes and not args.apply:
        parser.error("--yes requires --apply")
    if args.config:
        os.environ["ASSET_DB_CONFIG_PATH"] = args.config

    profile = resolve_profile(args.profile)
    users = preview_password_reset(profile)
    print(f"profile={profile} users={len(users)}")

    if not args.apply:
        print("Dry run only. Re-run with --apply to reset all passwords.")
        return 0

    print("WARNING: Every portal user will be able to sign in with their username as the password.")
    print("Existing sessions will be invalidated for all reset accounts.")
    if not args.yes and input('Type "RESET ALL" to continue: ').strip() != "RESET ALL":
        print("Cancelled. No passwords were changed.")
        return 1

    updated = reset_all_user_passwords(profile)
    print(f"Reset complete. updated={updated}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
