"""Offline known-answer checks for the synthetic single-page exchange, not a server."""
import hashlib
import json
from copy import deepcopy
from pathlib import Path

from jsonschema import Draft202012Validator, FormatChecker

HERE = Path(__file__).resolve().parent


def read(name):
    return json.loads((HERE / name).read_text(encoding="utf-8"))


def canonical(value):
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"), sort_keys=True, allow_nan=False)


def digest(value):
    return hashlib.sha256(canonical(value).encode()).hexdigest()


def require(ok, reason):
    if not ok:
        raise ValueError(reason)


def without(obj, key):
    return {k: v for k, v in obj.items() if k != key}


def verify_exchange(x):
    page, manifest, pub = (x[k] for k in ("page", "manifest", "publication"))
    binding = x["grant"]["binding"]
    entity, = page["items"]
    require(all(m["binding"] == binding for m in (page, manifest, pub)), "binding")
    require(page["observedAt"] == manifest["observedAt"] and
            x["grant"]["expiresAt"] == manifest["expiresAt"] == page["expiresAt"], "capture")
    require(manifest["entityCount"] == pub["entityCount"] == 1, "manifest-count")
    require(entity["sourceVersion"] == digest(without(entity, "sourceVersion")), "source-version")
    require(binding["dataRevision"] == digest([binding[k] for k in (
        "catalogId", "scopeId", "policyRevision", "projectionVersion")] + [
        manifest["coverageByType"], [entity["sourceVersion"]]]), "revision")
    result = x["result"]
    require(result["coverageByType"] == manifest["coverageByType"] == pub["coverageByType"], "coverage")
    require(result["indexGeneration"] == x["requestHeaders"]["If-Index-Generation"] ==
            pub["indexGeneration"] == digest(without(pub, "indexGeneration")), "generation")
    main = {k: entity[k] for k in ("name", "code")}
    parts = {}
    for field in ("definition", "businessScope", "formula"):
        text = entity[field]
        if text is None:
            continue
        if len(text) <= 256:
            main[field] = text
        elif field == "formula":
            parts[field, 0] = text
        else:
            for pos in range(0, len(text), 256):
                parts[field, pos // 256] = text[pos:pos + 256]
    parts["main", 0] = canonical(main)
    require(pub["chunkCount"] == len(parts), "chunk-count")
    hits = result["results"]
    require(len(hits) <= x["request"]["topK"], "top-k")
    require(len({canonical(hit["ref"]) for hit in hits}) == len(hits), "duplicate-ref")
    for rank, hit in enumerate(hits, 1):
        require(hit["rank"] == rank, "rank")
        require(hit["ref"] == entity["ref"] and hit["ref"]["catalogId"] == binding["catalogId"], "entity-identity")
        require(hit["sourceVersion"] == entity["sourceVersion"], "source-version")
        chunks = hit["matchedChunks"]
        require(len({c["chunkId"] for c in chunks}) == len(chunks), "duplicate-chunk")
        for chunk in chunks:
            role, ordinal = chunk["chunkType"], chunk["ordinal"]
            key = digest([pub["templateVersion"], entity["ref"], role, ordinal])
            require((role, ordinal) in parts and chunk["chunkId"] == key and chunk["contentHash"] ==
                    digest([key, entity["sourceVersion"], parts[role, ordinal]]), "chunk-proof")


def navigate(obj, path):
    for key in path:
        obj = obj[key]
    return obj


def change(obj, path, value):
    parent, key = navigate(obj, path[:-1]), path[-1]
    if isinstance(value, dict) and "copyFrom" in value:
        value = deepcopy(navigate(obj, value["copyFrom"]))
    if isinstance(parent, list) and key == len(parent):
        parent.append(value)
    else:
        parent[key] = value


def main():
    schema, x, cases = (read(f) for f in ("schema.json", "exchange.json", "cases.json"))
    Draft202012Validator.check_schema(schema)
    validator = Draft202012Validator(schema, format_checker=FormatChecker())
    def validate_messages(exchange):
        for k, msg in exchange.items():
            if k != "requestHeaders":
                validator.validate(msg)
    validate_messages(x)
    verify_exchange(x)
    for label, key, path, value, valid in cases["schemaCases"]:
        msg = deepcopy(x[key])
        change(msg, path, value)
        require(validator.is_valid(msg) == valid, label)
    for label, path, value, expected in cases["exchangeCases"]:
        candidate = deepcopy(x)
        change(candidate, path, value)
        validate_messages(candidate)
        try:
            verify_exchange(candidate)
        except ValueError as exc:
            require(str(exc) == expected, label)
        else:
            raise ValueError(label)
    print(f"Exchange OK; {len(cases['schemaCases'])} schema and {len(cases['exchangeCases'])} contextual cases passed")


if __name__ == "__main__":
    main()
