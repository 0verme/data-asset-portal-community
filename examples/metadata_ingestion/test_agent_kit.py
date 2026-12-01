"""Offline contracts for both model profiles, their decoder and the server DTOs."""

import json
import unittest

from jsonschema import Draft202012Validator, ValidationError

from backend.app.contracts.metadata_ingestion import (
    AssetMetadataIngestionRequest,
    LineageMetadataIngestionRequest,
)
from examples.metadata_ingestion.agent_payload import DIRECTORY, prepare, schema_for
from examples.metadata_ingestion.generate_schemas import render_schema, schemas, strict_schema


def fixture(filename):
    return json.loads((DIRECTORY / filename).read_text(encoding="utf-8"))


class AgentKitTests(unittest.TestCase):
    def test_checked_in_profiles_use_the_documented_strict_subset(self):
        for filename, canonical in schemas().items():
            with self.subTest(filename=filename):
                profile_name = filename.replace(".schema", ".openai-strict.schema")
                profile = fixture(profile_name)
                self.assertEqual(render_schema(strict_schema(canonical)), (DIRECTORY / profile_name).read_text())
                Draft202012Validator.check_schema(canonical)
                Draft202012Validator.check_schema(profile)
                self.assertEqual("object", profile["type"])
                self.assertNotIn("anyOf", profile)
                nodes = {}
                for root in (profile, *profile["$defs"].values()):
                    self.check_profile_node(root, profile["$defs"], depth=0, nodes=nodes)
                self.assertLessEqual(sum(len(n.get("properties", {})) for n in nodes.values()), 5000)
                enums = [n["enum"] for n in nodes.values() if "enum" in n]
                self.assertLessEqual(sum(map(len, enums)), 1000)
                for enum in enums:
                    if len(enum) > 250:
                        self.assertLessEqual(sum(len(v) for v in enum if isinstance(v, str)), 15000)
                # The serialized length is an upper bound on all names and enum strings.
                self.assertLessEqual(len(json.dumps(profile)), 120000)

    def check_profile_node(self, node, definitions, depth, nodes):
        nodes[id(node)] = node
        # Independent allowlist for the deliberately small subset used by the Kit.
        self.assertLessEqual(depth, 10)
        allowed = {"type", "description", "enum", "properties", "required", "additionalProperties",
                   "items", "anyOf", "$ref", "$defs"}
        self.assertLessEqual(node.keys(), allowed)
        if "$ref" in node:
            self.assertEqual({"$ref"}, node.keys())
            self.assertTrue(node["$ref"].startswith("#/$defs/"))
            reference = definitions[node["$ref"].removeprefix("#/$defs/")]
            self.check_profile_node(reference, definitions, depth, nodes)
        elif "anyOf" in node:
            self.assertEqual({"anyOf"}, node.keys())
            for choice in node["anyOf"]:
                self.check_profile_node(choice, definitions, depth, nodes)
        elif node["type"] == "object":
            self.assertIs(False, node["additionalProperties"])
            self.assertEqual(list(node["properties"]), node["required"])
            for child in node["properties"].values():
                self.check_profile_node(child, definitions, depth + 1, nodes)
        elif node["type"] == "array":
            self.check_profile_node(node["items"], definitions, depth + 1, nodes)
        else:
            self.assertIn(node["type"], {"string", "number", "integer", "boolean", "null"})

    def test_existing_canonical_examples_and_converted_results_match_server_dtos(self):
        for kind, example, dto in (
            ("assets", "assets.example.json", AssetMetadataIngestionRequest),
            ("lineage", "sample-lineage.json", LineageMetadataIngestionRequest),
        ):
            with self.subTest(kind=kind):
                canonical = prepare(kind, fixture(example))
                converted = prepare(kind, fixture(f"{kind}.strict.example.json"), from_strict=True)
                for payload in (canonical, converted):
                    Draft202012Validator(schema_for(kind)).validate(payload)
                    self.assertEqual("1.0", dto.model_validate(payload).contract_version)

    def test_omitted_explicit_null_and_values_survive_conversion(self):
        model = fixture("assets.strict.example.json")
        asset = model["assets"][0]
        asset["description"] = {"setNull": True}
        field = asset["fields"][0]
        field["description"] = ""
        result = prepare("assets", model, from_strict=True)
        converted = result["assets"][0]
        self.assertNotIn("database", converted)
        self.assertIn("description", converted)
        self.assertIsNone(converted["description"])
        self.assertIs(False, converted["fields"][0]["nullable"])
        self.assertEqual("", converted["fields"][0]["description"])
        self.assertNotIn("partitionKey", converted["fields"][0])
        dto = AssetMetadataIngestionRequest.model_validate(result).assets[0]
        self.assertIn("description", dto.model_fields_set)
        self.assertNotIn("database", dto.model_fields_set)

    def test_strict_requires_every_key_and_rejects_extras_and_misplaced_markers(self):
        for update in ({"extra": None}, {"primaryKey": {"setNull": True}}, {"description": {"setNull": False}}):
            with self.subTest(update=update), self.assertRaises(ValidationError):
                model = fixture("assets.strict.example.json")
                model["assets"][0]["fields"][0].update(update)
                prepare("assets", model, from_strict=True)
        model = fixture("assets.strict.example.json")
        del model["source"]["instance"]
        with self.assertRaises(ValidationError):
            prepare("assets", model, from_strict=True)

    def test_lineage_keeps_arbitrary_nested_json_values(self):
        model = fixture("lineage.strict.example.json")
        attributes = {"setNull": True, "tags": [None, {"keep": False}], "count": 0}
        model["nodes"][0]["attributes"] = json.dumps(attributes)
        result = prepare("lineage", model, from_strict=True)
        self.assertEqual(attributes, result["nodes"][0]["attributes"])
        self.assertNotIn("attributes", result["nodes"][1])
        self.assertEqual([{"reviewed": True}], result["edges"][0]["diagnostics"])

    def test_canonical_and_reference_checks_reject_invalid_model_results(self):
        for index, key, value in (
            ("nodes", "attributes", "not json"),
            ("nodes", "attributes", "[]"),
            ("nodes", "externalId", None),
            ("edges", "confidence", 1.1),
            ("edges", "sourceId", "missing"),
            ("edges", "diagnostics", ["null"]),
        ):
            with self.subTest(key=key, value=value):
                model = fixture("lineage.strict.example.json")
                model[index][0][key] = value
                Draft202012Validator(schema_for("lineage.openai-strict")).validate(model)
                with self.assertRaises((ValueError, ValidationError)):
                    prepare("lineage", model, from_strict=True)
        model = fixture("lineage.strict.example.json")
        model["snapshot"]["generatedAt"] = "2026-08-22T10:00:00"
        with self.assertRaises(ValidationError):
            prepare("lineage", model, from_strict=True)
