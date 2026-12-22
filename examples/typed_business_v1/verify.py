"""Check the synthetic profile, its cross-message bindings and deliberate faults offline."""

import hashlib
import json
import math
import unicodedata
from copy import deepcopy
from datetime import datetime
from pathlib import Path

from jsonschema import Draft202012Validator, FormatChecker

ROOT = Path(__file__).resolve().parent


def canonical(value):
    return json.dumps(value, sort_keys=True, ensure_ascii=False, separators=(",", ":"), allow_nan=False)


def digest(value):
    return hashlib.sha256(canonical(value).encode()).hexdigest()


def require(condition):
    if not condition:
        raise ValueError("invalid exchange")


def load(raw):
    def unique(pairs):
        value = dict(pairs)
        require(len(value) == len(pairs))
        return value

    return json.loads(raw.decode("utf-8"), object_pairs_hook=unique)


def check_values(value, field=None):
    if isinstance(value, dict):
        for key, child in value.items():
            check_values(child, key)
    elif isinstance(value, list):
        for child in value:
            check_values(child)
    elif isinstance(value, str):
        require(value.strip() == value and bool(value))
        require(not any(unicodedata.category(c) in {"Cc", "Cs"} for c in value))
    elif isinstance(value, float):
        require(field == "score" and math.isfinite(value))


def verify(exchange, schema):
    require(set(exchange) == {"projection", "confirmation", "publication", "search", "result", "empty", "error"})
    check_values(exchange)
    for key, record in exchange.items():
        require(record["kind"] == ("result" if key == "empty" else key) and schema.is_valid(record))
    source = exchange["projection"]
    approval, receipt, request = (exchange[key] for key in ("confirmation", "publication", "search"))
    binding = source["binding"]
    kind = binding["entityType"]
    require(request["entityTypes"] == [kind])
    duration = datetime.fromisoformat(binding["expiresAt"]) - datetime.fromisoformat(binding["issuedAt"])
    require(0 < duration.total_seconds() <= 300)
    for key in ("binding", "coverageByType", "entityCount"):
        require(approval[key] == source[key] == receipt[key])
    require(receipt["indexGeneration"] == digest({k: v for k, v in receipt.items() if k != "indexGeneration"}))
    # Each example intentionally contains one entity and one full-evidence hit.
    item, = source["items"]
    require(source["entityCount"] == 1 and source["coverageByType"] == {kind: "complete"})
    require(item["ref"]["entityType"] == kind and item["ref"]["catalogId"] == binding["catalogId"])
    if kind == "api":
        require(item["parentRef"]["catalogId"] == binding["catalogId"])
    require(item["sourceVersion"] == digest({k: v for k, v in item.items() if k != "sourceVersion"}))
    require(binding["dataRevision"] == digest([
        source["protocol"], kind, binding["catalogId"], binding["scopeId"], binding["policyRevision"],
        source["coverageByType"], [item["sourceVersion"]],
    ]))
    result = exchange["result"]
    require(exchange["empty"] == dict(result, results=[]))
    require(result["indexGeneration"] == receipt["indexGeneration"] and not result["truncated"])
    require(result["coverageByType"] == source["coverageByType"])
    hit, = result["results"]
    require(hit["rank"] == 1 and all(hit[k] == item[k] for k in ("ref", "parentRef", "sourceVersion")))
    parts = {"main": canonical({k: item[k] for k in ("code", "name")})}
    if item["summary"] is not None:
        parts["summary"] = item["summary"]
    require(receipt["chunkCount"] == len(hit["matchedChunks"]) == len(parts))
    for proof in hit["matchedChunks"]:
        role = proof["chunkType"]
        require(role in parts and proof["ordinal"] == 0)
        identity = digest([receipt["templateVersion"], item["ref"], role, 0])
        require(identity == proof["chunkId"])
        require(proof["contentHash"] == digest([identity, item["sourceVersion"], parts.pop(role)]))


FAULTS = (
    ("projection.items.0.privateField", "unapproved"),
    ("projection.items.0.name", "changed"),
    ("projection.items.0.ref.entityId", 42),
    ("confirmation.binding.grantId", "0" * 32),
    ("publication.artifactDigest", "0" * 64),
    ("search.entityTypes.0", "indicator"),
    ("search.topK", 21),
    ("search.topK", 5.0),
    ("search.query", "\n"),
    ("result.results.0.score", float("inf")),
    ("result.results.0.matchedChunks.0.ordinal", 0.0),
    ("search.scopeId", "0" * 64),
    ("result.results.0.ref.entityId", "07d7d202-ebde-4527-9446-1782d94afd3a"),
    ("result.results.0.matchedChunks.0.contentHash", "0" * 64),
    ("result.results.0.rank", 2),
    ("result.results.0.name", "injected"),
    ("empty.indexGeneration", "0" * 64),
)


def main():
    schema = load((ROOT / "schema.json").read_bytes())
    try:
        load(b'{"topK":1,"topK":2}')
    except ValueError:
        pass
    else:
        raise RuntimeError("accepted duplicate key")
    Draft202012Validator.check_schema(schema)
    validator = Draft202012Validator(schema, format_checker=FormatChecker())
    for kind in ("report", "report-minimal", "api", "root", "root-minimal", "code_table"):
        exchange = load((ROOT / f"{kind}.json").read_bytes())
        verify(exchange, validator)
        faults = list(FAULTS)
        if kind == "api":
            faults.extend([
                ("projection.items.0.parentRef", None),
                ("projection.items.0.parentRef.catalogId", "other"),
                ("projection.items.0.parentRef.entityType", "api"),
                ("projection.items.0.parentRef.name", "unapproved"),
                ("projection.items.0.path", "unapproved"),
                ("result.results.0.parentRef.entityId", "07d7d202-ebde-4527-9446-1782d94afd3a"),
                ("result.results.0.parentRef", None),
                ("search.entityTypes.0", "system"),
            ])
        if kind in {"root", "root-minimal"}:
            faults.extend([
                ("projection.items.0.parentRef", exchange["projection"]["items"][0]["ref"]),
                ("projection.items.0.category", "unapproved"),
                ("projection.items.0.example", "unapproved"),
                ("projection.items.0.code", "LUNA"),
                ("projection.items.0.code", "l_1"),
                ("projection.items.0.code", "a" * 65),
                ("search.entityTypes.0", "term"),
            ])
        if kind == "code_table":
            faults.extend([
                ("projection.items.0.parentRef", exchange["projection"]["items"][0]["ref"]),
                ("projection.items.0.summary", "not permitted"),
                ("projection.items.0.values", []),
                ("projection.items.0.remark", "excluded"),
                ("projection.items.0.code", "C"),
                ("projection.items.0.code", "CT-PHASE"),
                ("projection.items.0.code", "ct_phase"),
                ("result.results.0.matchedChunks.0.chunkType", "summary"),
                ("search.entityTypes.0", "code_value"),
            ])
        for path, value in faults:
            initial = node = deepcopy(exchange)
            *chain, key = path.split(".")
            for part in chain:
                node = node[int(part) if part.isdigit() else part]
            node[int(key) if key.isdigit() else key] = value
            try:
                verify(initial, validator)
            except ValueError:
                continue
            raise RuntimeError(f"accepted {path}")
        print(f"{kind}: {len(exchange)} messages, {len(faults)} rejected mutations")


if __name__ == "__main__":
    main()
