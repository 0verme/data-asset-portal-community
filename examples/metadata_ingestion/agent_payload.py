"""Validate a canonical Agent Kit payload, or convert one strict model result offline."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any

from jsonschema import Draft202012Validator, FormatChecker, ValidationError

DIRECTORY = Path(__file__).resolve().parent


def reject_constant(value: str):
    raise ValueError(f"Invalid JSON constant: {value}")


def load_json(text: str) -> Any:
    return json.loads(text, parse_constant=reject_constant)


def schema_for(name: str) -> dict:
    return json.loads((DIRECTORY / f"{name}.schema.json").read_text(encoding="utf-8"))


def decode(value: Any, schema: dict, definitions: dict) -> Any:
    if "$ref" in schema:
        return decode(value, definitions[schema["$ref"].split("/")[-1]], definitions)
    if "properties" in schema:
        # Strict validation has already rejected missing / unexpected keys and marker misuse.
        return {
            key: decode(item, schema["properties"][key], definitions)
            for key, item in value.items()
            if item is not None or key in schema.get("required", [])
        }
    if "items" in schema:
        return [decode(item, schema["items"], definitions) for item in value]
    if schema.get("additionalProperties") is True:
        return load_json(value)
    if value == {"setNull": True}:
        return None
    return value


def prepare(kind: str, payload: Any, *, from_strict: bool = False) -> dict:
    canonical = schema_for(kind)
    if from_strict:
        Draft202012Validator(schema_for(f"{kind}.openai-strict")).validate(payload)
        payload = decode(payload, canonical, canonical["$defs"])

    # Constructing a checker for this specific format also catches a missing optional
    # RFC 3339 dependency instead of silently accepting an invalid generatedAt.
    validator = Draft202012Validator(canonical, format_checker=FormatChecker(["date-time"]))
    validator.validate(payload)
    if kind == "lineage":
        node_ids = {
            (node.get("externalId") or "").strip() or (node.get("qualifiedName") or "").strip()
            for node in payload["nodes"]
        }
        for index, edge in enumerate(payload["edges"]):
            for key in ("sourceId", "targetId"):
                if edge[key].strip() not in node_ids:
                    raise ValueError(f"edges[{index}].{key} does not resolve to a node in this snapshot")
    return payload


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("kind", choices=("assets", "lineage"))
    parser.add_argument("file", type=Path)
    parser.add_argument(
        "--from-strict", metavar="OUTPUT", type=Path,
        help="decode a strict result and write its validated canonical payload",
    )
    args = parser.parse_args()
    try:
        payload = load_json(args.file.read_text(encoding="utf-8"))
        payload = prepare(args.kind, payload, from_strict=args.from_strict is not None)
        if args.from_strict:
            args.from_strict.write_text(
                json.dumps(payload, ensure_ascii=False, indent=2, allow_nan=False) + "\n", encoding="utf-8"
            )
    except ValidationError as error:
        parser.exit(1, f"{error.json_path}: {error.message}\n")
    except (OSError, ValueError) as error:
        parser.exit(1, f"{error}\n")
    print(f"Validated {args.kind}: {args.from_strict or args.file}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
