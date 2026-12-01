"""Export canonical Contract v1 schemas and their OpenAI Structured Outputs profiles."""

from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Any

from backend.app.contracts.metadata_ingestion import (
    AssetMetadataIngestionRequest,
    LineageMetadataIngestionRequest,
    MAX_ASSETS_PER_REQUEST,
    MAX_FIELDS_PER_ASSET,
    MAX_LINEAGE_EDGES,
    MAX_LINEAGE_NODES,
)

DIRECTORY = Path(__file__).resolve().parent


def require_nonblank_identity(model: dict[str, Any], *fields: str) -> None:
    # Pydantic's model-level validators and whitespace stripping do not appear in its schema.
    model["anyOf"] = [
        {
            "required": [field],
            "properties": {field: {"type": "string", "pattern": r"\S"}},
        }
        for field in fields
    ]


def schemas() -> dict[str, dict[str, Any]]:
    # Serialization aliases select the canonical camelCase names even when the API accepts
    # several inbound aliases. Keep defaults optional, following the request DTOs.
    assets = AssetMetadataIngestionRequest.model_json_schema(mode="serialization")
    lineage = LineageMetadataIngestionRequest.model_json_schema(mode="serialization")
    for schema in (assets, lineage):
        schema["$schema"] = "https://json-schema.org/draft/2020-12/schema"
        schema["properties"]["contractVersion"]["const"] = "1.0"

    assets["required"].append("assets")
    assets["properties"]["assets"]["maxItems"] = MAX_ASSETS_PER_REQUEST
    asset = assets["$defs"]["MetadataAsset"]
    asset["properties"]["fields"]["maxItems"] = MAX_FIELDS_PER_ASSET
    require_nonblank_identity(asset, "name", "qualifiedName")

    lineage["required"].extend(("nodes", "edges"))
    lineage["properties"]["nodes"]["maxItems"] = MAX_LINEAGE_NODES
    lineage["properties"]["edges"]["maxItems"] = MAX_LINEAGE_EDGES
    lineage["$defs"]["LineageEdge"]["allOf"] = [{
        "if": {"properties": {"type": {"const": "business_fact_v1"}}},
        "then": {
            "required": ["externalId"],
            "properties": {
                "externalId": {"type": "string", "pattern": r"\S"},
                "evidence": {
                    "required": ["sourceRecordId"],
                    "properties": {
                        "type": {"const": "business_fact_program"},
                        "sourceRecordId": {"type": "string", "pattern": r"\S"},
                    },
                },
            },
        },
    }]
    snapshot = lineage["$defs"]["LineageSnapshot"]
    snapshot["properties"]["mode"]["const"] = "replace"
    require_nonblank_identity(snapshot, "externalSnapshotId", "importId")
    require_nonblank_identity(lineage["$defs"]["LineageNode"], "externalId", "qualifiedName")
    lineage["$defs"]["LineageEdge"]["properties"]["confidence"]["anyOf"] = [
        {"enum": ["low", "medium", "high", "unknown"]},
        {"type": "number", "minimum": 0, "maximum": 1},
    ]

    return {"assets.schema.json": assets, "lineage.schema.json": lineage}


def strict_node(node: dict[str, Any]) -> dict[str, Any]:
    """Project the Contract v1 shapes onto a small Structured Outputs keyword subset."""
    if "$ref" in node:
        return {"$ref": node["$ref"]}
    if "properties" in node:
        properties = {}
        for name, field in node["properties"].items():
            shape = strict_node(field)
            if name not in node.get("required", []):
                # Model null means omit. Explicit canonical null requires an intentional marker.
                choices = shape.get("anyOf", [shape])
                if {"type": "null"} in choices:
                    choices = [*choices, {"$ref": "#/$defs/ExplicitNull"}]
                else:
                    choices = [*choices, {"type": "null"}]
                shape = {"anyOf": choices}
            properties[name] = shape
        return {
            "type": "object",
            "properties": properties,
            "required": sorted(properties),
            "additionalProperties": False,
        }
    if node.get("additionalProperties") is True:
        return {"type": "string", "description": "A JSON-encoded object; preserve its keys and values."}
    if "items" in node:
        return {"type": "array", "items": strict_node(node["items"])}
    if "anyOf" in node:
        return {"anyOf": [strict_node(choice) for choice in node["anyOf"]]}
    if "const" in node:
        return {"type": node["type"], "enum": [node["const"]]}
    if "enum" in node:
        # The canonical confidence labels are a string enum without an explicit type.
        return {"type": node.get("type", "string"), "enum": node["enum"]}
    return {"type": node["type"]}


def strict_schema(canonical: dict[str, Any]) -> dict[str, Any]:
    profile = strict_node(canonical)
    profile["description"] = (
        "For optional fields, null means omit the key. Use the setNull object only "
        "when the source explicitly supplies a null value."
    )
    profile["$defs"] = {name: strict_node(node) for name, node in canonical["$defs"].items()}
    profile["$defs"]["ExplicitNull"] = {
        "type": "object",
        "properties": {"setNull": {"type": "boolean", "enum": [True]}},
        "required": ["setNull"],
        "additionalProperties": False,
    }
    return profile


def render_schema(schema: dict[str, Any]) -> str:
    return json.dumps(schema, ensure_ascii=False, indent=2, sort_keys=True) + "\n"


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true", help="fail if a checked-in schema differs")
    args = parser.parse_args()
    stale = []
    generated = schemas()
    for name, canonical in list(generated.items()):
        generated[name.replace(".schema", ".openai-strict.schema")] = strict_schema(canonical)
    for filename, schema in generated.items():
        path = DIRECTORY / filename
        rendered = render_schema(schema)
        if args.check:
            if not path.is_file() or path.read_text(encoding="utf-8") != rendered:
                stale.append(filename)
        else:
            path.write_text(rendered, encoding="utf-8")
    if stale:
        parser.exit(1, "Regenerate metadata ingestion schemas: " + ", ".join(stale) + "\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
