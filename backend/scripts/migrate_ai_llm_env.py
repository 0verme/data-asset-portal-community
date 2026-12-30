#!/usr/bin/env python3
"""Migrate legacy non-secret AI environment settings before starting a new release."""

from __future__ import annotations

import argparse
import json
import logging
import os
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
BOOLEAN_FIELDS = {"enabled", "indicatorDevelopmentEnabled", "disableThinking"}
INTEGER_FIELDS = {"timeoutMs", "maxTokens"}


class MigrationError(ValueError):
    """Operator-safe error with field names only."""


def historical_environment():
    # These reads are exclusive to the compatibility migration command.
    return {
        "enabled": os.getenv("AI_ASK_ENABLED"),
        "indicatorDevelopmentEnabled": os.getenv("AI_INDICATOR_DEVELOPMENT_ENABLED"),
        "baseUrl": os.getenv("AI_LLM_BASE_URL"),
        "model": os.getenv("AI_LLM_MODEL"),
        "timeoutMs": os.getenv("AI_LLM_TIMEOUT_MS"),
        "maxTokens": os.getenv("AI_LLM_MAX_TOKENS"),
        "disableThinking": os.getenv("AI_LLM_DISABLE_THINKING"),
    }


def migration_patch(stored):
    from pydantic import ValidationError

    from backend.app.contracts.ai_llm_quota import AiAskLlmStoredConfig
    from backend.app.settings import parse_bool

    legacy = historical_environment()
    if stored is not None:
        # Historical stored records used DB and contract defaults for the six
        # original fields, and fell back only for the absent child switch.
        legacy = {
            "indicatorDevelopmentEnabled": legacy["indicatorDevelopmentEnabled"],
        } if "indicator_development_enabled" not in stored.model_fields_set else {}
    patch = {}
    for field, raw in legacy.items():
        if raw is None:
            continue
        value = raw.strip()
        if field in BOOLEAN_FIELDS:
            folded = value.lower()
            if not parse_bool(folded) and folded not in {"", "0", "false", "no", "off"}:
                raise MigrationError(f"invalid legacy boolean for {field}")
            patch[field] = parse_bool(folded)
        elif field in INTEGER_FIELDS:
            if not value:
                continue
            try:
                patch[field] = int(value)
            except ValueError:
                raise MigrationError(f"invalid legacy integer for {field}") from None
        else:
            patch[field] = value
    saved = stored.model_dump(by_alias=True, exclude_unset=True) if stored is not None else {}
    try:
        desired = AiAskLlmStoredConfig.model_validate(saved | patch)
    except ValidationError as error:
        # Pydantic's input/context can contain deployment values.
        fields = [entry["loc"][0] for entry in error.errors(include_input=False) if entry["loc"]]
        raise MigrationError("invalid legacy AI settings" + (": " + ", ".join(fields) if fields else "")) from None
    validated = desired.model_dump(by_alias=True)
    return {key: validated[key] for key in patch}, desired


def migrate(*, apply=False, verify=False):
    from backend.app.db.facade import database_transaction
    from backend.app.services.ai_llm_daily_quota import daily_llm_quota_service as quota
    from backend.app.services.system_management_service import system_management_service as system
    from backend.app.services.ai_credentials import lookup
    from backend.app.settings import get_ai_llm_max_concurrency

    with database_transaction() as transaction:
        if apply:
            quota.lock_configuration()
        source, stored = quota.read_stored_llm_config()
        quota.snapshot(transaction=transaction)
        patch, desired = migration_patch(stored)
        if patch and desired.enabled:
            # A new import starts off without a key. Backfilling a child never
            # changes a saved parent switch; dispatch still needs a bound key.
            has_key = bool(lookup("llm", desired.base_url))
            if not has_key and "enabled" in patch:
                patch["enabled"] = False
            elif has_key and get_ai_llm_max_concurrency() is None:
                raise MigrationError("enabled AI requires a valid model concurrency")
        if verify and patch:
            raise MigrationError("migration still required; rerun with --apply before removing legacy inputs")
        if not apply or not patch:
            return sorted(patch)
        if source == "absent":
            quota.seed_missing_configuration()
        system.update_ai_llm_daily_quota(
            patch, system_actor="legacy-ai-env-migration", transaction=transaction,
            backfill_missing_child=source == "legacy",
        )
        _, persisted = quota.read_stored_llm_config()
        previous = stored.model_dump(by_alias=True, exclude_unset=True) if stored is not None else {}
        if persisted is None or persisted.model_dump(by_alias=True, exclude_unset=True) != (previous | patch):
            raise MigrationError("persisted AI settings did not match the migration plan")
        return sorted(patch)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--profile", required=True, help="Must match the application's effective ASSET_DB_PROFILE")
    actions = parser.add_mutually_exclusive_group()
    actions.add_argument("--apply", action="store_true", help="Commit validated missing settings")
    actions.add_argument("--verify", action="store_true", help="Fail if any settings still require migration")
    args = parser.parse_args()
    os.chdir(REPO)
    sys.path.insert(0, str(REPO))
    logging.disable(logging.CRITICAL)
    try:
        from backend.app.settings import load_runtime_env

        load_runtime_env()
        from backend.app.db.facade import resolve_db_profile_name

        if resolve_db_profile_name() != args.profile:
            raise MigrationError("effective database profile differs from --profile")
        fields = migrate(apply=args.apply, verify=args.verify)
    except Exception as error:
        message = str(error) if isinstance(error, MigrationError) else type(error).__name__
        print(f"AI settings migration failed: {message}", file=sys.stderr)
        return 1
    status = "applied" if args.apply and fields else "pending" if fields else "up_to_date"
    print(json.dumps({"status": status, "fields": fields}, sort_keys=True))
    return 0


if __name__ == "__main__":
    sys.exit(main())
