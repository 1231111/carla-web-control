"""Algorithm CRUD contract checks with isolated memory and mocked persistence."""

# The tests belong to this module; process cwd and fixture paths retain their
# original platform location so relocation never selects a different data root.
from pathlib import Path as _ModulePath
import sys as _module_sys
_REPOSITORY_ROOT = next(parent for parent in _ModulePath(__file__).resolve().parents if (parent / 'modules/platform/services/platform-api/run.sh').is_file())
_LEGACY_FILE = str(_REPOSITORY_ROOT / "modules/platform/services/platform-api" / "test_braking_plugin_contract.py")
for _search in (_REPOSITORY_ROOT, _REPOSITORY_ROOT / "modules/platform/services/platform-api"):
    if str(_search) not in _module_sys.path:
        _module_sys.path.insert(0, str(_search))

from copy import deepcopy
from contextlib import ExitStack
import base64
import hashlib
import unittest
from unittest.mock import patch

from app import main
from app.braking_plugin_contract import braking_contract, validate_braking_registration
from app.models import AlgorithmCreate, AlgorithmUpdate
from fastapi import HTTPException
import test_gateway_execution_chain as chain_fixture


def config():
    return {"name": "制动插件", "type": "control", "protocol": "none", "contract": braking_contract(),
        "params": {"runtime": "carla-pid-baseline/v1", "targetSpeedKmh": 5, "lookaheadM": 4, "maxSteps": 40,
            "braking": {"enabled": True, "minimumDistanceM": 12, "reactionTimeSec": 1, "comfortableDecelMps2": 3, "lateralMarginM": 2, "brakeStrength": .5},
            "brakePlugin": {"contractVersion": "aw-hil.braking/1.0", "transport": "rest", "endpoint": "http://127.0.0.1:9000/brake"}},
        "environment": {"runtime": "carla-python-api", "controlSource": "map-ground-truth-baseline"}}


def wasm_plugin(*, padded=False, raw=None):
    # A minimal inert module with alloc(i32)->i32 and brake(i32,i32)->i64,
    # a private clang-style table (1,1), and bounded memory (2,16).
    if raw is None:
        raw = bytes.fromhex("0061736d01000000 010c0260017f017f60027f7f017e 0303020001 "
            "04050170010101 050401010210 071a03066d656d6f7279020005616c6c6f630000056272616b650001 "
            "0a0b02040041000b040042000b")
    if padded:
        remaining = 24 * 1024 - len(raw) - 4
        raw += bytes([0, (remaining & 127) | 128, ((remaining >> 7) & 127) | 128, remaining >> 14]) + bytes(remaining)
    return {"contractVersion": "aw-hil.braking/1.0", "transport": "wasm", "abi": "aw-hil.brake-wasm/1",
            "sha256": hashlib.sha256(raw).hexdigest(), "moduleBase64": base64.b64encode(raw).decode("ascii")}


class BrakingRegistrationTests(unittest.TestCase):
    def test_wasm_static_upload_requires_canonical_hash_and_valid_bounded_abi(self):
        record = config()
        plugin = record["params"]["brakePlugin"] = wasm_plugin()
        validate_braking_registration(record)
        source = base64.b64decode(plugin["moduleBase64"])
        for bad in [dict(plugin, sha256="0"*64), dict(plugin, endpoint="http://test"), dict(plugin, abi="other"),
                    dict(plugin, moduleBase64=plugin["moduleBase64"]+" "), wasm_plugin(raw=b"not wasm"),
                    wasm_plugin(raw=source.replace(b"alloc", b"alloX")),
                    wasm_plugin(raw=source.replace(bytes.fromhex("050401010210"), bytes.fromhex("050401010211"))),
                    wasm_plugin(raw=source.replace(bytes.fromhex("0303020001"), bytes.fromhex("0303020000"))),
                    wasm_plugin(raw=source.replace(bytes.fromhex("0303020001"), bytes.fromhex("0201010303020001"))),
                    wasm_plugin(raw=source[:-1]), wasm_plugin(raw=source + bytes(24576))]:
            record["params"]["brakePlugin"] = bad
            with self.assertRaises(ValueError):
                validate_braking_registration(record)

    def test_complete_standard_fields_units_and_legacy_compatible(self):
        validate_braking_registration(config())
        value = config(); value["params"].pop("brakePlugin")
        validate_braking_registration(value)
        validate_braking_registration({"params": {"runtime": "carla-pid-baseline/v1", "targetSpeedKmh": 5}})
        self.assertEqual(braking_contract()["output"]["brake"]["unit"], "normalized")
        self.assertIn("source", braking_contract()["input"])
        self.assertTrue(all(row["passed"] for row in main._check_algorithm_contract(config())))

    def test_old_driver_declaration_unknown_transport_version_endpoint_and_invalid_params_rejected(self):
        mutations = [lambda v: v.update(contract={"input": {"vehicleState": {"type": "object"}}, "output": {"control": {"type": "object"}}}),
            lambda v: v["params"]["brakePlugin"].update(contractVersion="other"),
            lambda v: v["params"]["brakePlugin"].update(transport="ros"),
            lambda v: v["params"]["brakePlugin"].update(endpoint="http://user:secret@localhost:9000/brake"),
            lambda v: v["params"]["brakePlugin"].update(endpoint="http://localhost:9000/brake?secret=yes"),
            lambda v: v["params"]["brakePlugin"].update(endpoint="http://localhost:9000/brake#part"),
            lambda v: v["params"]["brakePlugin"].update(endpoint="file:///local"),
            lambda v: v["params"]["braking"].update(enabled=1),
            lambda v: v["params"].update(maxSteps=True), lambda v: v["params"].update(unknown=1)]
        for mutate in mutations:
            value = config(); mutate(value)
            with self.assertRaises(ValueError): validate_braking_registration(value)


class BrakingCRUDTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.stack = ExitStack()
        self.stack.enter_context(patch.object(main, "algorithms", {}))
        self.stack.enter_context(patch.object(main, "_require_perm", return_value="admin"))
        self.persist = self.stack.enter_context(patch.object(main, "_mgmt_persist"))
        self.audit = self.stack.enter_context(patch.object(main, "_audit"))

    async def asyncTearDown(self):
        self.stack.close()

    async def test_wasm_version_file_only_in_detail_and_immutable_binding(self):
        data = config()
        first = data["params"]["brakePlugin"] = wasm_plugin()
        saved = (await main.create_algorithm(None, AlgorithmCreate(**data)))["data"]
        second = data["params"]["brakePlugin"] = wasm_plugin(padded=True)
        updated = (await main.update_algorithm(None, saved["id"], AlgorithmUpdate(params=data["params"], expectedVersion=1)))["data"]
        self.assertEqual((saved["version"], updated["version"]), (1, 2))
        self.assertEqual(updated["params"]["brakePlugin"], second)
        listed = (await main.list_algorithms())["data"]["algorithms"][0]
        for row in (listed, listed["history"][0], updated["history"][0]):
            self.assertNotIn("moduleBase64", row["params"]["brakePlugin"])
        self.assertEqual((await main.get_algorithm(saved["id"]))["data"]["params"]["brakePlugin"], second)
        self.assertEqual(main._resolve_algorithm_version(saved["id"]+"@v1")[0]["params"]["brakePlugin"], first)
        stale = await main.update_algorithm(None, saved["id"], AlgorithmUpdate(params=saved["params"], expectedVersion=1))
        self.assertEqual(stale.status_code, 409)
        self.assertEqual(main.algorithms[saved["id"]]["version"], 2)

    async def test_create_then_update_freezes_complete_previous_standard_contract(self):
        created = (await main.create_algorithm(None, AlgorithmCreate(**config())))["data"]
        old = deepcopy(created)
        params = deepcopy(created["params"]); params["brakePlugin"]["endpoint"] = "http://127.0.0.1:9000/brake/v2"
        result = (await main.update_algorithm(None, created["id"], AlgorithmUpdate(params=params)))["data"]
        self.assertEqual(result["version"], 2)
        self.assertEqual(result["history"][0]["params"], old["params"])
        self.assertEqual(result["history"][0]["contract"], old["contract"])
        self.assertEqual(self.persist.call_count, 2)

    async def test_invalid_create_or_partial_update_does_not_mutate_or_persist(self):
        bad = config(); bad["contract"]["output"]["brake"]["maximum"] = 2
        response = await main.create_algorithm(None, AlgorithmCreate(**bad))
        self.assertEqual(response.status_code, 400)
        self.assertEqual(main.algorithms, {})
        self.persist.assert_not_called()
        created = (await main.create_algorithm(None, AlgorithmCreate(**config())))["data"]
        before = deepcopy(created); self.persist.reset_mock()
        response = await main.update_algorithm(None, created["id"], AlgorithmUpdate(protocol="http"))
        self.assertEqual(response.status_code, 400)
        self.assertEqual(main.algorithms[created["id"]], before)
        self.persist.assert_not_called()


class BrakingPreflightChainTests(chain_fixture.ActualGatewayChainTests):
    async def test_max_size_module_delivered_and_oversized_scene_combination_rejected_before_lease(self):
        value = config()
        plugin = value["params"]["brakePlugin"] = wasm_plugin(padded=True)
        with patch.object(main, "_require_perm", return_value="admin"), patch.object(main, "_mgmt_persist"), patch.object(main, "_audit"):
            created = (await main.create_algorithm(None, AlgorithmCreate(**value)))["data"]
        self.cfg["algorithmVersionId"] = created["id"] + "@v1"
        record = await self.manager.create_run(self.cfg)
        await self.manager.gateway_action("initialize", record_id=record["id"])
        command = next(c[2] for c in self.wire.calls if c[1].endswith("/command"))
        self.assertEqual(command["payload"]["algorithmSnapshot"]["params"]["brakePlugin"], plugin)
        await self.manager.stop_run()
        await self.manager.release_gateway(record["id"])
        # A large name inside this isolated immutable scene pushes the same
        # module past the transport limit. No lease may be left behind.
        self.version["snapshot"]["metadata"]["name"] = "x"*40000
        record = await self.manager.create_run(self.cfg)
        start = len(self.wire.calls)
        with self.assertRaises(HTTPException):
            await self.manager.gateway_action("initialize", record_id=record["id"])
        self.assertFalse(any(call[0] == "POST" for call in self.wire.calls[start:]))
        self.assertIsNone(record["gatewayExecution"]["lease"])
        self.assertIsNone(record["gatewayExecution"]["pending"])

    async def test_registered_standard_contract_health_preflight_then_initialize(self):
        with patch.object(main, "_require_perm", return_value="admin"), patch.object(main, "_mgmt_persist"), patch.object(main, "_audit"):
            created = (await main.create_algorithm(None, AlgorithmCreate(**config())))["data"]
            health = (await main.health_check_algorithm(None, created["id"]))["data"]
        self.assertTrue(all(row["passed"] for row in health["checks"]))
        self.cfg["algorithmVersionId"] = created["id"] + "@v1"
        report = await self.manager.execution_preflight(self.cfg)
        self.assertTrue({row["name"]: row["passed"] for row in report["checks"]}["algorithm_contract"])
        record = await self.manager.create_run(self.cfg)
        await self.manager.gateway_action("initialize", record_id=record["id"])
        self.assertEqual(record["state"], "READY")
        self.assertEqual(record["executionBinding"]["algorithm"]["snapshot"]["contract"], braking_contract())
        self.assertEqual(self.provider_calls, ["initialize"])
        await self.manager.stop_run(); await self.manager.release_gateway(record["id"])

    async def test_arbitrary_list_types_or_corrupt_standard_contract_fail_without_500_or_writes(self):
        for bad_type in (["number", "null"], {"type": "number"}):
            value = config(); value["contract"]["output"]["brake"]["type"] = bad_type
            self.algorithm.update(value)
            checks = main._check_algorithm_contract(self.algorithm)
            self.assertTrue(any(not row["passed"] for row in checks))
            report = await self.manager.execution_preflight(self.cfg)
            self.assertFalse({row["name"]: row["passed"] for row in report["checks"]}["algorithm_contract"])
            record = await self.manager.create_run(self.cfg)
            with self.assertRaises(HTTPException): await self.manager.gateway_action("initialize", record_id=record["id"])
        self.assertEqual(self.provider_calls, [])


for _name in list(vars(chain_fixture.ActualGatewayChainTests)):
    if _name.startswith("test_"): setattr(BrakingPreflightChainTests, _name, None)


if __name__ == "__main__":
    unittest.main()
