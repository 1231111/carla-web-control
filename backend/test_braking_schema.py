"""Check the downloadable Draft2020-12 document against actual API messages.

The small test walker covers exactly the keywords used by this file; it is not
a runtime JSON Schema implementation or a new application dependency.
"""
from copy import deepcopy
import json
import math
from pathlib import Path
import re
import unittest

from backend.application.runtime.braking_contract import (INPUT_FIELDS, OUTPUT_FIELDS, SOURCE_FIELDS,
    make_braking_output, validate_braking_input)
from backend import test_braking_contract as fixture

SCHEMA_PATH = Path(__file__).resolve().parents[1] / "apps/sim-workstation/public/contracts/aw-hil-braking-1.0.schema.json"


def matches(value, schema, document):
    if "$ref" in schema:
        return matches(value, document["$defs"][schema["$ref"].rsplit("/", 1)[-1]], document)
    if "anyOf" in schema and not any(matches(value, child, document) for child in schema["anyOf"]): return False
    if "oneOf" in schema and sum(matches(value, child, document) for child in schema["oneOf"]) != 1: return False
    checks = {"object": lambda v: isinstance(v, dict), "array": lambda v: isinstance(v, list),
        "number": lambda v: type(v) in (int, float) and math.isfinite(v), "integer": lambda v: type(v) is int,
        "string": lambda v: isinstance(v, str), "boolean": lambda v: type(v) is bool, "null": lambda v: v is None}
    if "type" in schema:
        types = schema["type"] if isinstance(schema["type"], list) else [schema["type"]]
        if not any(checks[kind](value) for kind in types): return False
    if "const" in schema and value != schema["const"]: return False
    if type(value) in (int, float):
        if value < schema.get("minimum", -math.inf) or value > schema.get("maximum", math.inf): return False
    if isinstance(value, str):
        if not schema.get("minLength", 0) <= len(value) <= schema.get("maxLength", math.inf): return False
        if "pattern" in schema and re.search(schema["pattern"], value) is None: return False
    if isinstance(value, dict):
        properties = schema.get("properties", {})
        if not set(schema.get("required", [])) <= set(value): return False
        if schema.get("additionalProperties") is False and not set(value) <= set(properties): return False
        if not all(matches(item, properties[key], document) for key, item in value.items() if key in properties): return False
    if isinstance(value, list):
        if len(value) > schema.get("maxItems", math.inf): return False
        if schema.get("uniqueItems") and len({json.dumps(item, sort_keys=True) for item in value}) != len(value): return False
        if "items" in schema and not all(matches(item, schema["items"], document) for item in value): return False
    return True


class DownloadableBrakingSchemaTests(unittest.TestCase):
    def test_actual_messages_required_fields_nested_limits_and_both_message_choices(self):
        document = json.loads(SCHEMA_PATH.read_text(encoding="utf-8"))
        self.assertEqual(document["$schema"], "https://json-schema.org/draft/2020-12/schema")
        self.assertEqual(set(document["$defs"]["input"]["required"]), INPUT_FIELDS)
        self.assertEqual(set(document["$defs"]["output"]["required"]), OUTPUT_FIELDS)
        self.assertEqual(set(document["$defs"]["source"]["required"]), SOURCE_FIELDS)
        request = fixture.request()
        response = make_braking_output(request, .4, "obstacle-ahead", now=100.)
        for message in (request, response):
            self.assertTrue(matches(message, document, document))
            for key in message:
                missing = deepcopy(message); missing.pop(key)
                self.assertFalse(matches(missing, document, document), key)
        for name in ("input", "output", "source", "vehicle", "position", "participant", "control", "brakingConfiguration"):
            definition = document["$defs"][name]
            self.assertFalse(definition["additionalProperties"])
            self.assertEqual(set(definition["required"]), set(definition["properties"]))
        for mutate in (lambda v: v["vehicle"].update(unknown=1), lambda v: v["candidateControl"].update(brake=1.1),
                lambda v: v["source"].update(worldId="01"), lambda v: v["source"].update(worldId=str(2**64)),
                lambda v: v["participants"][0].update(lateralM=float("inf"))):
            invalid = deepcopy(request); mutate(invalid)
            self.assertFalse(matches(invalid, document, document))
        request["source"]["worldId"] = str(2**64 - 1)
        self.assertTrue(matches(request, document, document))
        validate_braking_input(request, now=100.)


if __name__ == "__main__":
    unittest.main()
