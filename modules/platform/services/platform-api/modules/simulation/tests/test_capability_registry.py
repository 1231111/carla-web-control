"""Registry API, rule provenance, evidence isolation and export compatibility."""

# The tests belong to this module; process cwd and fixture paths retain their
# original platform location so relocation never selects a different data root.
from pathlib import Path as _ModulePath
import sys as _module_sys
_REPOSITORY_ROOT = next(parent for parent in _ModulePath(__file__).resolve().parents if (parent / 'modules/platform/services/platform-api/run.sh').is_file())
_LEGACY_FILE = str(_REPOSITORY_ROOT / "modules/platform/services/platform-api" / "test_capability_registry.py")
for _search in (_REPOSITORY_ROOT, _REPOSITORY_ROOT / "modules/platform/services/platform-api"):
    if str(_search) not in _module_sys.path:
        _module_sys.path.insert(0, str(_search))

import copy
import json
import unittest
from unittest.mock import AsyncMock, patch

from fastapi import HTTPException, Response

from app import main
from app.capability_registry import registry_snapshot
from app.data_center import build_export
from app.execution_preflight import content_hash
from app.simulation_snapshot import build_snapshot, freeze_evaluation


class CapabilityRegistryTests(unittest.IsolatedAsyncioTestCase):
    async def test_read_only_versioned_api_and_mode_denials(self):
        response = Response()
        first = (await main.capability_registry(response))["data"]
        self.assertEqual(response.headers["cache-control"], "no-store")
        self.assertEqual(first["sha256"], content_hash({k: v for k, v in first.items() if k != "sha256"}))
        self.assertEqual({m["id"]: m["status"] for m in first["modes"]},
                         {"single-ai": "partial", "multi-vut": "blocked", "hil": "blocked"})
        ids = {entry["id"] for entry in first["capabilities"]}
        self.assertEqual(len(ids), len(first["capabilities"]))
        self.assertTrue({f"B{i}" for i in [*range(1134, 1141), 1153, 1236, 1237, 1238]} <= ids)
        for entry in first["capabilities"]:
            self.assertIn(entry["status"], ("supported", "partial", "blocked", "unsupported"))
            for key in ("version", "productPath", "clause", "engineApplication", "readback", "evidenceLevel"):
                self.assertTrue(entry[key])
            if entry["status"] != "supported":
                self.assertTrue(entry["limitations"])
        first["capabilities"].clear()
        self.assertTrue(registry_snapshot()["capabilities"])

    def freeze(self):
        rule = {"id": "immutable-rule", "version": "v99", "metrics": ["safety.collisions"],
                "required": ["safety.collisions"]}
        defs = {"safety.collisions": {"version": 12, "threshold": 0, "rule": "le"}}
        return build_snapshot({}, {}, None, [], freeze_evaluation({}, rule, defs))

    async def test_auto_report_uses_frozen_rule_and_original_registry_after_restart(self):
        snapshot = self.freeze()
        original = copy.deepcopy(snapshot)
        replay = {"simulationSnapshot": snapshot, "recording": {"simulationSnapshotHash": snapshot["sha256"]}}
        sources = {"runId": "run-a", "carlaNative": True, "replay": replay}
        with (patch.object(main, "_gather_evaluation_sources", AsyncMock(return_value=sources)),
              patch.object(main, "evaluations", {}), patch.object(main, "_eval_persist"),
              patch.object(main, "_latest_rule", side_effect=AssertionError("live rule consulted")),
              patch.object(main, "metric_latest", {})):
            result = await main._execute_evaluation("run-a", "system")
        self.assertEqual(result["ruleVersion"], "v99")
        self.assertEqual(result["metrics"][0]["metricVersion"], 12)
        self.assertEqual(result["required"], ["safety.collisions"])
        self.assertEqual(result["capabilityEvidence"]["registry"], original["capabilityRegistry"])
        self.assertEqual(snapshot, original)
        ctx = {"evaluations": {result["id"]: result}}
        data = json.loads(build_export({"runId": "run-a"}, "json", ctx, "trace")[2])
        self.assertEqual(data["runs"][0]["evaluations"][0]["capabilityEvidence"]["registry"],
                         original["capabilityRegistry"])
        pdf = build_export({"runId": "run-a"}, "pdf", ctx, "trace")[2]
        self.assertIn(snapshot["sha256"].encode(), pdf)
        self.assertIn(b"productionAccepted=False", pdf)
        self.assertIn(b"B1138 | partial", pdf)
        snapshot["capabilityRegistry"]["capabilities"].clear()
        self.assertEqual(result["capabilityEvidence"]["registry"], original["capabilityRegistry"])

    async def test_legacy_unbound_evidence_and_changed_snapshot(self):
        self.assertIsNone(main._report_snapshot({"replay": {"recording": {}}}))
        snapshot = self.freeze()
        for value, expected in ((None, snapshot["sha256"]), (snapshot, "0" * 64),
                                ({**snapshot, "productionAccepted": True}, snapshot["sha256"])):
            with self.assertRaises(HTTPException) as caught:
                main._report_snapshot({"replay": {"simulationSnapshot": value,
                    "recording": {"simulationSnapshotHash": expected}}})
            self.assertEqual(caught.exception.status_code, 409)
