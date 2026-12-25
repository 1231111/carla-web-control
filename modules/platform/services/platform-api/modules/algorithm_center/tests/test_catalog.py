"""Independent algorithm-center catalog, version and migration tests."""
from __future__ import annotations

import json
from contextlib import ExitStack
import tempfile
import unittest
from pathlib import Path

from modules.algorithm_center.application.catalog import AlgorithmCatalog, AlgorithmCatalogError
from modules.algorithm_center.infrastructure.json_store import JsonAlgorithmRepository


def record(name="controller", protocol="none"):
    return {"name": name, "type": "control", "protocol": protocol,
            "contract": {"input": {"state": {"type": "object"}},
                         "output": {"control": {"type": "object"}}},
            "params": {}, "environment": {}}


class AlgorithmCatalogTests(unittest.TestCase):
    def test_registration_version_history_and_immutable_resolution(self):
        with tempfile.TemporaryDirectory() as directory, ExitStack() as leases:
            catalog = AlgorithmCatalog(JsonAlgorithmRepository(Path(directory) / "center"))
            leases.callback(catalog.repository.close)
            created = catalog.create(record())
            self.assertEqual(created["version"], 1)
            self.assertEqual(created["health"], "not_connected")
            update = {**record("controller v2"), "params": {"targetSpeed": 8}, "expectedVersion": 1}
            current, _, changed = catalog.update(created["id"], update)
            self.assertTrue(changed)
            self.assertEqual(current["version"], 2)
            old = catalog.resolve_version(created["id"] + "@v1")
            self.assertEqual(old["snapshot"]["params"], {})
            self.assertEqual(old["snapshotHash"], catalog.resolve_version(created["id"] + "@v1")["snapshotHash"])
            with self.assertRaises(AlgorithmCatalogError) as conflict:
                catalog.update(created["id"], {**record("stale"), "expectedVersion": 1})
            self.assertEqual(conflict.exception.status, 409)

    def test_health_check_labels_contract_valid_without_claiming_connection(self):
        with tempfile.TemporaryDirectory() as directory, ExitStack() as leases:
            catalog = AlgorithmCatalog(JsonAlgorithmRepository(directory))
            leases.callback(catalog.repository.close)
            created = catalog.create(record(protocol="http"))
            checked, checks, _ = catalog.health_check(created["id"])
            self.assertTrue(all(row["passed"] for row in checks))
            self.assertEqual(checked["health"], "contract_valid")
            self.assertIn("not a live connection", next(row["detail"] for row in checks if row["name"] == "protocol"))

    def test_legacy_copy_is_idempotent_and_legacy_mutation_is_detected(self):
        with tempfile.TemporaryDirectory() as directory, ExitStack() as leases:
            root = Path(directory)
            legacy, owned = root / "legacy" / "algorithms", root / "center" / "algorithms"
            legacy.mkdir(parents=True)
            old = {"id": "old", "version": 1, **record(), "health": "unverified", "history": []}
            envelope = {"format": "aw-hil-management-file", "formatVersion": 1,
                        "kind": "algorithms", "record": old}
            (legacy / "old.json").write_text(json.dumps(envelope), encoding="utf-8")
            catalog = AlgorithmCatalog(JsonAlgorithmRepository(owned, legacy_directory=legacy))
            leases.callback(catalog.repository.close)
            self.assertEqual(catalog.get("old")["id"], "old")
            catalog.update("old", {**record("new"), "params": {"targetSpeed": 8}, "expectedVersion": 1})
            catalog.repository.close()
            reloaded = AlgorithmCatalog(JsonAlgorithmRepository(owned, legacy_directory=legacy))
            leases.callback(reloaded.repository.close)
            self.assertEqual(reloaded.get("old")["version"], 2)
            (legacy / "late.json").write_text(json.dumps({**envelope, "record": {**old, "id": "late"}}), encoding="utf-8")
            reloaded.repository.close()
            with self.assertRaisesRegex(ValueError, "changed after"):
                JsonAlgorithmRepository(owned, legacy_directory=legacy)


if __name__ == "__main__":
    unittest.main()
