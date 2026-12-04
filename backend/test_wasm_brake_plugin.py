"""Uploaded WASM bytes execute in supervised real Node; no CARLA world access."""
from __future__ import annotations

import base64
from copy import deepcopy
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import time
import uuid
from types import SimpleNamespace as NS
import unittest
from unittest.mock import patch

from backend.application.runtime.braking_contract import CONTRACT_VERSION
from backend.application.runtime.pid_baseline import CarlaPIDBaseline
from backend.application.runtime.wasm_brake_plugin import (ABI, WasmBrakeInvalid, WasmBrakePlugin,
    WasmBrakeTimeout, validate_wasm_configuration)
from backend import test_braking_contract as contract_fixture
from backend import test_pid_baseline as pid_fixture
from backend import test_pid_baseline_chain as chain_fixture
from backend.application.runtime.native_scene import _hash

ROOT = Path(__file__).resolve().parents[1]
EXAMPLE = ROOT / "apps/sim-workstation/public/contracts/example-brake.wasm"


def uint(value):
    result = bytearray()
    while True:
        byte = value & 127; value >>= 7
        result.append(byte | (128 if value else 0))
        if not value: return bytes(result)


def section(identifier, payload):
    return bytes([identifier]) + uint(len(payload)) + payload


def string(value):
    encoded = value.encode(); return uint(len(encoded)) + encoded


def signed(value):
    result = bytearray()
    while True:
        byte = value & 127; value >>= 7
        done = value == 0 and not byte & 64 or value == -1 and byte & 64
        result.append(byte | (0 if done else 128))
        if done: return bytes(result)


def minimal_module(*, infinite=False, maximum=16, imports=False, start=False, table_max=None, wrong_signature=False, output_pointer=0, output=None):
    # alloc(length)->0, brake(ptr,len)->i64(0), or a genuine infinite WASM loop.
    types = b"\x02\x60\x01\x7f\x01\x7f\x60\x02\x7f\x7f\x01" + (b"\x7f" if wrong_signature else b"\x7e")
    result = b"\0asm\x01\0\0\0" + section(1, types)
    if imports: result += section(2, b"\x01" + string("wasi_snapshot_preview1") + string("fd_write") + b"\x00\x00")
    result += section(3, b"\x02\x00\x01")
    if table_max is not None: result += section(4, b"\x01\x70\x01\x01" + uint(table_max))
    result += section(5, b"\x01" + (b"\x00\x02" if maximum is None else b"\x01\x02" + uint(maximum)))
    result += section(7, b"\x03" + string("memory") + b"\x02\x00" + string("alloc") + b"\x00\x00" + string("brake") + b"\x00\x01")
    if start: result += section(8, b"\x00")
    alloc = b"\x00\x41\x00\x0b"
    brake = b"\x00\x03\x40\x0c\x00\x0b\x42\x00\x0b" if infinite else b"\x00\x42" + signed((output_pointer << 32) | (len(output) if output is not None else 0)) + b"\x0b"
    result += section(10, b"\x02" + uint(len(alloc)) + alloc + uint(len(brake)) + brake)
    if output is not None: result += section(11, b"\x01\x00\x41" + signed(output_pointer) + b"\x0b" + uint(len(output)) + output)
    return result


def plugin_configuration(raw=None):
    raw = EXAMPLE.read_bytes() if raw is None else raw
    return {"contractVersion": CONTRACT_VERSION, "transport": "wasm", "abi": ABI,
        "sha256": hashlib.sha256(raw).hexdigest(), "moduleBase64": base64.b64encode(raw).decode()}


def request(speed=2., seconds=.05):
    value = contract_fixture.request(now=time.time())
    value["vehicle"]["speedMps"] = speed
    value["deadlineAt"] = value["observedAt"] + seconds
    return value


@unittest.skipUnless(shutil.which("node"), "installed Node is required")
class WasmBrakeProcessTests(unittest.TestCase):
    def test_actual_uploaded_example_changes_brake_reuses_process_and_closes(self):
        plugin = WasmBrakePlugin(plugin_configuration())
        self.addCleanup(plugin.close)
        process = plugin._process
        pid = plugin.process_id
        for speed, expected in ((0., 0), (2., .35), (1., 0), (3., .35)):
            value = request(speed)
            result = plugin(value)
            self.assertEqual(result["brake"], expected)
            self.assertEqual(result["requestId"], value["requestId"])
            self.assertEqual(result["source"], value["source"])
            self.assertEqual(plugin.process_id, pid)
        value = request(); value["mandatoryBrake"] = True
        self.assertEqual(plugin(value)["brake"], 1)
        plugin.close()
        self.assertIsNotNone(process.poll())
        self.assertFalse(plugin._read_thread.is_alive()); self.assertFalse(plugin._write_thread.is_alive())
        with self.assertRaises(WasmBrakeInvalid): plugin(request())

    def test_real_infinite_module_is_killed_at_deadline_and_cannot_restart_itself(self):
        plugin = WasmBrakePlugin(plugin_configuration(minimal_module(infinite=True)))
        self.addCleanup(plugin.close)
        process = plugin._process
        started = time.monotonic()
        with self.assertRaises(WasmBrakeTimeout): plugin(request())
        self.assertLess(time.monotonic() - started, .5)
        self.assertIsNotNone(process.poll())
        with self.assertRaises(WasmBrakeInvalid): plugin(request())

    def test_invalid_memory_start_imports_table_and_abi_fail_during_prepare(self):
        for raw in (minimal_module(maximum=None), minimal_module(maximum=17), minimal_module(start=True),
                minimal_module(imports=True), minimal_module(table_max=257), minimal_module(wrong_signature=True)):
            with self.assertRaises(WasmBrakeInvalid): WasmBrakePlugin(plugin_configuration(raw))
        # A bounded compiler-generated table is accepted, but this deliberately
        # empty implementation still cannot produce a valid JSON output.
        plugin = WasmBrakePlugin(plugin_configuration(minimal_module(table_max=1)))
        self.addCleanup(plugin.close)
        with self.assertRaises(WasmBrakeInvalid): plugin(request())
        self.assertIsNotNone(plugin._process.poll())

    def test_node_environment_injection_is_removed_and_missing_node_is_explicit(self):
        with patch.dict(os.environ, {"NODE_OPTIONS": "--import=does-not-exist", "NODE_PATH": "does-not-exist"}):
            plugin = WasmBrakePlugin(plugin_configuration())
            self.addCleanup(plugin.close)
            self.assertEqual(plugin(request(2.))["brake"], .35)
        with patch.dict(os.environ, {"AW_HIL_NODE_BINARY": "relative/node.exe"}):
            with self.assertRaises(WasmBrakeInvalid): WasmBrakePlugin(plugin_configuration())

    def test_duplicate_escaped_output_keys_and_out_of_bounds_are_rejected_and_reaped(self):
        for raw in (minimal_module(output_pointer=1024, output=b'{"brake":0,"\\u0062rake":1}'),
                minimal_module(output_pointer=2000000)):
            plugin = WasmBrakePlugin(plugin_configuration(raw)); self.addCleanup(plugin.close)
            with self.assertRaises(WasmBrakeInvalid): plugin(request())
            self.assertIsNotNone(plugin._process.poll())
            self.assertFalse(plugin._read_thread.is_alive()); self.assertFalse(plugin._write_thread.is_alive())

    def test_real_pid_calls_uploaded_module_and_preserves_mandatory_protection(self):
        fixture = pid_fixture.BaselineTests(); fixture.setUp()
        plugin = WasmBrakePlugin(plugin_configuration()); self.addCleanup(plugin.close)
        config = pid_fixture.configuration(); config["params"]["maxSteps"] = 3
        config["params"]["brakePlugin"] = plugin_configuration()
        baseline = CarlaPIDBaseline(fixture.world, fixture.ego, config, controller_factory=fixture.factory, brake_plugin=plugin)
        source = request()["source"]
        baseline.bind_execution_context({**source, "source": source, "algorithmVersionId": "wasm@v1"})
        actor = fixture.world.get_snapshot().find(fixture.ego.id)
        actor.get_velocity = lambda: NS(x=2., y=0., z=0.)
        fixture.world.get_snapshot = lambda: NS(frame=100, timestamp=NS(elapsed_seconds=25.), find=lambda _: actor)
        decision = baseline.step()
        self.assertEqual(decision["control"]["brake"], .35)
        self.assertEqual(decision["control"]["throttle"], 0.)
        self.assertEqual(decision["observation"]["brakePluginPolicy"]["state"], "ok")
        fixture.actors = [NS(id=88, type_id="walker.pedestrian.0001", get_location=lambda: NS(x=4., y=2., z=.2))]
        self.assertEqual(baseline.step()["control"]["brake"], 1.)
        baseline.close(); self.assertIsNotNone(plugin._process.poll())


class WasmConfigurationTests(unittest.TestCase):
    def test_hash_base64_size_and_unknown_fields_rejected_without_process(self):
        config = plugin_configuration()
        self.assertEqual(validate_wasm_configuration(config), EXAMPLE.read_bytes())
        for bad in ({**config, "sha256": "0" * 64}, {**config, "moduleBase64": config["moduleBase64"] + "\n"},
                {**config, "abi": "unknown"}, {**config, "extra": 1}, plugin_configuration(b"\0asm\x01\0\0\0" + b"\0" * 24576)):
            with self.assertRaises(WasmBrakeInvalid): validate_wasm_configuration(bad)


@unittest.skipUnless(shutil.which("node"), "installed Node is required")
class WasmProviderLifecycleTests(unittest.IsolatedAsyncioTestCase):
    async def chain(self):
        fixture, service, provider, read_session = chain_fixture.make_chain()
        plugins = []
        def build(world, ego, algorithm):
            plugin = WasmBrakePlugin.from_snapshot(algorithm); plugins.append(plugin)
            self.addCleanup(plugin.close)
            return CarlaPIDBaseline(world, ego, algorithm, controller_factory=lambda *args, **kwargs: NS(run_step=lambda *args: NS(throttle=.2, steer=.01, brake=0.)), brake_plugin=plugin)
        provider._baseline_factory = build
        identity = {key: read_session()[key] for key in ("gatewayId", "source", "sensors")}
        scene = service.capture({"sceneId": str(uuid.uuid4()), "name": "WASM isolated native lifecycle", "expectedGateway": identity})["snapshot"]
        algorithm = {"id": "wasm", "version": 1, **pid_fixture.configuration()}
        algorithm["params"]["brakePlugin"] = plugin_configuration()
        binding = {"runRecordId": "wasm-record", "runId": "wasm-run", "scenarioVersionId": "native-version", "sceneSnapshotHash": _hash(scene),
            "algorithmVersionId": "wasm@v1", "algorithmSnapshotHash": _hash(algorithm), **identity}
        claim = service.lease({"requestId": str(uuid.uuid4()), "binding": binding, "ttl": 30.})
        lease = claim["lease"]
        async def command(action, payload=None):
            return await service.command({"commandId": str(uuid.uuid4()), "leaseId": lease["leaseId"], "fence": lease["fence"], "binding": binding,
                "action": action, "expectedState": service.status()["lease"]["phase"], "deadlineAt": time.time() + 3., "payload": payload or {}})
        initialize = {"mode": "bind-existing", "snapshot": scene, "snapshotHash": _hash(scene), "algorithmSnapshot": algorithm, "controlPolicy": "external-step"}
        return fixture, provider, plugins, command, initialize

    async def test_stop_reaps_real_child_after_confirmed_owned_step(self):
        fixture, provider, plugins, command, initialize = await self.chain()
        self.assertEqual((await command("initialize", initialize))["status"], "succeeded")
        process = plugins[0]._process
        self.assertIsNone(process.poll())
        self.assertEqual((await command("start"))["status"], "succeeded")
        stepped = await command("advance")
        self.assertEqual(stepped["status"], "succeeded", stepped)
        self.assertEqual(stepped["result"]["algorithmStep"]["observation"]["brakePluginPolicy"]["state"], "ok")
        self.assertEqual((await command("stop"))["status"], "succeeded")
        self.assertIsNotNone(process.poll())
        self.assertFalse(provider.has_active_settings)
        self.assertEqual(fixture.world.ticks, 1)

    async def test_failed_initialize_reaps_real_child_without_native_write(self):
        fixture, provider, plugins, command, initialize = await self.chain()
        fixture.world.settings.synchronous_mode = True
        result = await command("initialize", initialize)
        self.assertEqual(result["status"], "rejected", result)
        self.assertEqual(result["code"], "foreign_synchronous_owner")
        self.assertEqual(len(plugins), 1)
        self.assertIsNotNone(plugins[0]._process.poll())
        self.assertFalse(provider.has_active_settings)
        self.assertEqual(fixture.world.ticks, 0)


if __name__ == "__main__":
    unittest.main()
