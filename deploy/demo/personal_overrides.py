"""Operations-only contract for the public_demo SQLite baseline."""

from __future__ import annotations

import hashlib
import json
import logging
import os
import stat
import sys
import tempfile
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
PROFILE = "public_demo"
VERSION = 1
GROUPS = ("rag", "ai", "branding", "homepage")
HOMEPAGE_FIELDS = ("items", "groups")
RECOMMENDATION_FIELDS = ("keyword", "category", "sortOrder", "enabled")
MAX_BYTES = 1024 * 1024
ACTOR = "server-deployment"


class BaselineError(ValueError):
    """An error whose message contains no configuration values."""


def load_deployment(authorized_database=None):
    os.chdir(REPO)
    sys.path.insert(0, str(REPO))
    # Infrastructure exceptions can contain input data. Emit only CLI errors.
    logging.disable(logging.CRITICAL)
    from backend.app.settings import load_runtime_env

    load_runtime_env()
    from backend.app.db.facade import get_db_profile, resolve_db_profile_name

    if resolve_db_profile_name() != PROFILE:
        raise BaselineError("effective database profile must be public_demo")
    config = get_db_profile(PROFILE)
    if config["type"] != "sqlite":
        raise BaselineError("effective public_demo database must be SQLite")
    target = Path(config["database"])
    if not target.is_absolute() or target.resolve() != target or not target.is_file():
        raise BaselineError("effective database must be an existing canonical SQLite file")
    if authorized_database is not None and authorized_database != target:
        raise BaselineError("effective database differs from --authorized-database")


@contextmanager
def baseline_transaction(*, write=False):
    from backend.app.db.facade import database_transaction

    with database_transaction() as transaction:
        # SQLite's legacy transaction control does not start a snapshot on SELECT.
        # Acquire the write reservation before reading when applying a baseline.
        connection = transaction.connection_for(PROFILE)
        connection.execute("BEGIN IMMEDIATE" if write else "BEGIN")
        yield transaction


def _unique_pairs(pairs):
    values = {}
    for key, value in pairs:
        if key in values:
            raise BaselineError("duplicate JSON field")
        values[key] = value
    return values


def _read_file(path):
    with os.fdopen(os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK), "rb") as file:
        info = os.fstat(file.fileno())
        if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
            raise BaselineError("baseline must be a singly linked regular file")
        data = file.read(MAX_BYTES + 1)
        if len(data) > MAX_BYTES:
            raise BaselineError("baseline exceeds 1 MiB")
    return data, info


def read_baseline(path):
    raw, _ = _read_file(path)
    try:
        payload = json.loads(raw.decode("utf-8"), object_pairs_hook=_unique_pairs)
    except (UnicodeError, json.JSONDecodeError, RecursionError):
        raise BaselineError("baseline must be valid UTF-8 JSON") from None
    if not isinstance(payload, dict):
        raise BaselineError("baseline must be a JSON object")
    if "schemaVersion" not in payload:
        if set(payload) != {"rag"}:
            raise BaselineError("unversioned baselines may contain only the historical rag group")
    elif type(payload["schemaVersion"]) is not int or payload["schemaVersion"] != VERSION:
        raise BaselineError("unsupported baseline schemaVersion")
    if set(payload) - {"schemaVersion", *GROUPS}:
        raise BaselineError("unknown baseline group; supported groups are rag, ai, branding, homepage")
    groups = {group: payload[group] for group in GROUPS if group in payload}
    if not groups or not all(isinstance(value, dict) for value in groups.values()):
        raise BaselineError("supply at least one baseline group as a JSON object")
    return groups


def _rag_config(payload):
    from backend.app.contracts.rag_search import RagSearchConfig

    config = RagSearchConfig.model_validate(payload)
    if config.service_url:
        # Local mode accepts unused legacy strings. Exclude credential-bearing
        # or otherwise nonportable legacy URLs from the baseline.
        RagSearchConfig.model_validate({"serviceUrl": config.service_url})
    return config.model_dump(by_alias=True)


def _brand_config(config):
    # The service projects allowed fields and locales even for historical rows.
    return {**config, "login": {"hint": config["login"]["hint"]}}


def _recommendations(rows):
    return [{field: row[field] for field in RECOMMENDATION_FIELDS} for row in rows]


def _homepage_items(payload):
    items = payload.get("items")
    if not isinstance(items, list):
        raise BaselineError("homepage items must be an array")
    identities = set()
    for row in items:
        if not isinstance(row, dict) or set(row) != set(RECOMMENDATION_FIELDS):
            raise BaselineError("homepage entries require keyword, category, sortOrder and enabled")
        if (
            not isinstance(row["keyword"], str) or not isinstance(row["category"], str)
            or type(row["sortOrder"]) is not int or row["enabled"] not in ("Y", "N")
        ):
            raise BaselineError("homepage entry has an invalid field type or enabled value")
        identity = row["category"], row["keyword"]
        if identity in identities:
            raise BaselineError("homepage contains a duplicate category and keyword")
        identities.add(identity)
    # Keep order among equal ranks. The API uses ascending rank and row ID.
    return sorted(items, key=lambda item: item["sortOrder"])


def _rag_step(payload, transaction, apply):
    from backend.app.contracts.rag_search import RagSearchConfigUpdate, resolve_retrieval_mode
    from backend.app.services.system_management_service import system_management_service as system
    from backend.app.services.ai_credentials import lookup

    current = system.get_rag_search_config()
    for key in ("retrievalMode", "retrieval_mode"):
        if payload.get(key) == "hybrid":
            # Validate the retired value and URL before converting the offline
            # baseline. A live admin PUT must never accept the retired mode.
            saved = _rag_config({"enabled": current["enabled"], **payload})
            target = resolve_retrieval_mode(saved)
            print(f"Retired Hybrid baseline targets {target}. External requires live index verification.",
                  file=sys.stderr)
            payload = {**payload, key: target, "requireIndexProof": True}
            break
    update = RagSearchConfigUpdate.model_validate(payload)
    if ("require_index_proof" in update.model_fields_set and not update.require_index_proof
            and (current.get("requireIndexProof") or current.get("retrievalMode") == "hybrid")):
        raise BaselineError("cannot drop the existing index proof requirement")
    patch = update.model_dump(by_alias=True, exclude_unset=True)
    if current.get("retrievalMode") == "hybrid" and "retrievalMode" in patch:
        patch["requireIndexProof"] = True
        if patch["retrievalMode"] == "external" and patch.get("enabled", current["enabled"]):
            # No logged-in administrator is available offline. Preserve the old
            # row until the live migration check succeeds or Local is chosen.
            del patch["retrievalMode"]
            print("Existing Hybrid row retained. Verify External in the admin console.", file=sys.stderr)
    expected = _rag_config(current | patch)
    if (expected["enabled"] and resolve_retrieval_mode(expected) != "local"
            and not lookup("rag", expected["serviceUrl"])):
        raise BaselineError("enabled external RAG requires a saved credential for this service address")
    if apply and current != expected:
        system.update_rag_search_config(patch, system_actor=ACTOR, transaction=transaction)
        current = system.get_rag_search_config()
    if not apply:
        # Match the effective values exported by snapshot() without migrating
        # the stored row or assuming proof for ordinary External deployments.
        if current.get("retrievalMode") == "hybrid" and expected.get("requireIndexProof"):
            current["requireIndexProof"] = True
        if "retrievalMode" in patch:
            current["retrievalMode"] = resolve_retrieval_mode(current)
    return current == expected


def _ai_step(payload, transaction, apply):
    from backend.app.contracts.ai_llm_quota import AiAskLlmConfigUpdate, AiAskLlmStoredConfig
    from backend.app.services.ai_llm_daily_quota import daily_llm_quota_service as quota
    from backend.app.services.system_management_service import system_management_service as system
    from backend.app.services.ai_credentials import lookup

    patch = AiAskLlmConfigUpdate.model_validate(payload).model_dump(by_alias=True, exclude_unset=True, exclude_none=True)
    current = system.get_ai_llm_daily_quota(transaction=transaction)
    _, stored = quota.read_stored_llm_config()
    persisted = stored.model_dump(by_alias=True, exclude_unset=True) if stored else {}
    persisted["dailyLimit"] = current["dailyLimit"]
    preferences = {name: current[name] for name in AiAskLlmStoredConfig.model_json_schema()["properties"]}
    desired = AiAskLlmStoredConfig.model_validate(preferences | {k: v for k, v in patch.items() if k != "dailyLimit"})
    if patch.keys() - {"dailyLimit"} and desired.enabled and not lookup("llm", desired.base_url):
        raise BaselineError("enabled AI requires a saved credential for this model address")
    if apply and any(persisted.get(key) != value for key, value in patch.items()):
        system.update_ai_llm_daily_quota(patch, system_actor=ACTOR, transaction=transaction)
        _, stored = quota.read_stored_llm_config()
        persisted = stored.model_dump(by_alias=True, exclude_unset=True) if stored else {}
        persisted["dailyLimit"] = quota.get_daily_limit()
    observed = persisted if apply else current
    return all(observed.get(key) == value for key, value in patch.items())


def _branding_step(payload, transaction, apply):
    from backend.app.services.branding_service import branding_service as branding

    expected = branding.prepare_baseline(payload)
    current = branding.get_admin_config()["config"]
    if apply and current != expected:
        branding.update_admin_config(payload, system_actor=ACTOR, transaction=transaction)
        current = branding.get_admin_config()["config"]
    return current == expected


def _homepage_step(payload, transaction, apply):
    from backend.app.contracts.recommendation_groups import RecommendationGroups
    from backend.app.services.search_hot_keyword_service import search_hot_keyword_service as recommendations

    if not payload or set(payload) - set(HOMEPAGE_FIELDS):
        raise BaselineError("homepage must contain an items array, a groups array, or both")
    expected_groups = RecommendationGroups.model_validate(payload["groups"]).ordered() if "groups" in payload else None
    expected_items = _homepage_items(payload) if "items" in payload else None

    items_match = True
    if expected_items is not None:
        rows = recommendations.list_admin_items()
        items_match = _recommendations(rows) == expected_items
        if apply and not items_match:
            for row in rows:
                recommendations.delete_item(row["id"], system_actor=ACTOR, transaction=transaction)
            for item in expected_items:
                recommendations.create_item(item, system_actor=ACTOR, transaction=transaction)
            items_match = _recommendations(recommendations.list_admin_items()) == expected_items

    groups_match = True
    if expected_groups is not None:
        groups_match = recommendations.get_groups() == expected_groups
        if apply and not groups_match:
            recommendations.update_groups(expected_groups, system_actor=ACTOR, transaction=transaction)
            groups_match = recommendations.get_groups() == expected_groups

    return items_match and groups_match


def reconcile(groups, *, apply):
    from pydantic import ValidationError

    steps = (_rag_step, _ai_step, _branding_step, _homepage_step)
    with baseline_transaction(write=apply) as transaction:
        for group, step in zip(GROUPS, steps, strict=True):
            if group not in groups:
                continue
            try:
                if not step(groups[group], transaction, apply):
                    raise BaselineError("database configuration differs from the baseline")
            except BaselineError as error:
                raise BaselineError(f"{group}: {error}") from None
            except ValidationError as error:
                problems = {entry["type"] for entry in error.errors(include_input=False)}
                detail = "unknown field" if "extra_forbidden" in problems else "invalid field value or type"
                raise BaselineError(f"{group}: ValidationError: {detail}; check the management contract") from None
            except Exception as error:
                raise BaselineError(f"{group}: validation or storage failed ({type(error).__name__}); check the documented fields and dependencies") from None


def snapshot():
    from backend.app.contracts.ai_llm_quota import AiAskLlmStoredConfig
    from backend.app.contracts.rag_search import resolve_retrieval_mode
    from backend.app.services.branding_service import branding_service as branding
    from backend.app.services.search_hot_keyword_service import search_hot_keyword_service as recommendations
    from backend.app.services.system_management_service import system_management_service as system
    from backend.app.services.ai_credentials import lookup

    with baseline_transaction() as transaction:
        rag = _rag_config(system.get_rag_search_config())
        if rag.get("retrievalMode") == "hybrid":
            rag["requireIndexProof"] = True
        rag["retrievalMode"] = resolve_retrieval_mode(rag)
        if rag["enabled"] and rag["retrievalMode"] != "local" and not lookup("rag", rag["serviceUrl"]):
            raise BaselineError("enabled external RAG requires a saved credential for this service address")
        ai = system.get_ai_llm_daily_quota(transaction=transaction)
        if ai["enabled"] and not ai["apiKeyConfigured"]:
            raise BaselineError("enabled AI requires a saved credential for this model address")
        ai_fields = AiAskLlmStoredConfig.model_json_schema()["properties"]
        return {
            "schemaVersion": VERSION,
            "rag": rag,
            "ai": {key: ai[key] for key in ("dailyLimit", *ai_fields)},
            "branding": _brand_config(branding.prepare_baseline({})),
            "homepage": {
                "items": _recommendations(recommendations.list_admin_items()),
                "groups": recommendations.get_groups(),
            },
        }


def encode(payload):
    data = (json.dumps(payload, ensure_ascii=False, sort_keys=True, indent=2) + "\n").encode("utf-8")
    if len(data) > MAX_BYTES:
        raise BaselineError("baseline exceeds 1 MiB")
    return data


def _write_file(path, data, info=None):
    fd, name = tempfile.mkstemp(prefix=".baseline-", dir=path.parent)
    temporary = Path(name)
    try:
        with os.fdopen(fd, "wb") as file:
            if info is not None:
                current = os.fstat(file.fileno())
                if (current.st_uid, current.st_gid) != (info.st_uid, info.st_gid):
                    os.fchown(file.fileno(), info.st_uid, info.st_gid)
                os.fchmod(file.fileno(), stat.S_IMODE(info.st_mode))
            file.write(data)
            file.flush()
            os.fsync(file.fileno())
        temporary.replace(path)
        directory = os.open(path.parent, os.O_RDONLY | os.O_DIRECTORY)
        try:
            os.fsync(directory)
        finally:
            os.close(directory)
    finally:
        temporary.unlink(missing_ok=True)


def publish(path, data, reviewed_sha256):
    if hashlib.sha256(data).hexdigest() != reviewed_sha256:
        raise BaselineError("snapshot changed or digest mismatched; preview and review again")
    try:
        previous, info = _read_file(path)
    except FileNotFoundError:
        info = None
    if info is not None:
        if stat.S_IMODE(info.st_mode) & ~0o640:
            raise BaselineError("existing baseline permissions must allow at most owner read/write and group read")
        stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S.%fZ")
        _write_file(path.with_name(f"{path.name}.{stamp}.bak"), previous, info)
    _write_file(path, data, info)


def report_error(action, error):
    detail = str(error) if isinstance(error, BaselineError) else type(error).__name__
    print(f"ERROR: could not {action} server-local configuration ({detail})", file=sys.stderr)
    return 1
