import unittest
import os
from contextlib import ExitStack
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
from copy import deepcopy

import carla_version_switch as switch


class BatchSwitchPlanTests(unittest.TestCase):
    def setUp(self):
        self.folder = self.enterContext(TemporaryDirectory())
        self.root = Path(self.folder).resolve()
        self.state = self.root / "runtime"
        self.python = self.state / "carla-python/0.9/Scripts/python.exe"
        self.python.parent.mkdir(parents=True)
        self.python.touch()
        self.ports = {2000: {11}, 8001: {12}}
        self.engine = switch.runtime.ProcessIdentity(11, 701)
        self.process = switch.runtime.ProcessIdentity(12, 702)
        self.packages = {"0.9": self.root / "old", "1.0": self.root / "target"}
        self.native = {"worldId": "18446744073709551000", "async": True, "synchronousMode": False, "actorCount": 18}
        self.session = {"engine": "carla", "schemaVersion": "1.0", "gatewayId": "gateway-source",
            "source": {"worldId": self.native["worldId"], "egoId": None, "cameraId": None},
            "sensors": [], "capabilities": {}, "connected": False}
        self.data = {
            "status": {"platform": {"data_file": str(self.root / "modules/simulation/services/simulation-service/data/platform_state.json"), "tasks": []},
                "operation_queue": {"pending_count": 0, "current": None, "waiting": []}, "operation": None,
                "ai_loop": {"enabled": False}, "autopilot_enabled": False, "safety": {"emergency_stop": False}},
            "runtime/status": {"carla_root": str(self.packages["0.9"]), "host": "127.0.0.1", "port": 2000},
            "engine/session": self.session,
            "engine/execution/status": {"enabled": True, "inFlight": False, "lease": None,
                "mutationGate": {"owned": False, "ownerId": None, "safetyLatched": False, "executionInFlight": 0, "legacyInFlight": 0}},
            "manual-driving/traffic-review": {"active": False},
        }
        def mock(obj, name, **kwargs):
            return self.enterContext(patch.object(obj, name, **kwargs))
        self.mock = mock
        self.enterContext(patch.dict(os.environ, {"AISTAR_DATA_DIR": "", "AW_HIL_CARLA_EXECUTION_KEY": "x" * 32}))
        mock(switch.runtime, "port_owners", side_effect=lambda p: set(self.ports[p]))
        mock(switch, "discover_carla_installations", side_effect=lambda: dict(self.packages))
        self.identity = mock(switch, "_engine_identity", side_effect=lambda *_: ("0.9", self.engine))
        mock(switch.runtime, "gateway_process", side_effect=lambda *_: self.process)
        self.reads = mock(switch.runtime, "get_json", side_effect=lambda url, **_: deepcopy(self.data[url.rsplit("/api/", 1)[1]]))
        self.probe = mock(switch.gateway, "probe_native", side_effect=lambda *_, **__: dict(self.native))
        self.key = mock(switch.runtime, "_read_key_bytes", return_value=b"x" * 32)
        self.reserve = mock(switch, "_reserve", side_effect=AssertionError("prepare/verify cannot reserve"))
        self.stop = mock(switch.runtime, "stop_gateway", side_effect=AssertionError("prepare/verify cannot stop"))
        self.spawn = mock(switch.runtime, "spawn_service", side_effect=AssertionError("prepare/verify cannot spawn"))
        self.old = mock(switch, "stop_previous", side_effect=AssertionError("cannot delegate"))
        self.drain = {"status": "idle", "reservation": {"status": "reserved", "ownerId": None}}
        mock(switch.gateway, "_read", side_effect=lambda *_: deepcopy(self.drain))

    def prepare(self):
        return switch.prepare_batch_switch("1.0", self.state, self.root)

    def reserve_plan(self, plan):
        owner = "version-switch/" + str(__import__("uuid").uuid4())
        plan["reservationOwner"] = owner
        self.data["engine/execution/status"]["mutationGate"]["ownerId"] = owner
        self.data["engine/execution/status"]["mutationGate"]["owned"] = True
        self.drain["reservation"]["ownerId"] = owner
        return plan

    def test_readonly_plan_pins_exact_process_birth_world_source_and_no_secret_or_writes(self):
        before = sorted(p.relative_to(self.root).as_posix() for p in self.root.rglob("*"))
        plan = self.prepare()
        self.assertTrue(plan["requiresSwitch"])
        self.assertEqual(plan["engine"], {"pid": 11, "created": 701})
        self.assertEqual(plan["gateway"], {"pid": 12, "created": 702})
        self.assertEqual(plan["worldId"], self.native["worldId"])
        self.assertEqual((plan["fromVersion"], plan["targetVersion"]), ("0.9", "1.0"))
        self.assertIsNone(plan["restoreBlueprint"])
        self.assertEqual(plan["gatewaySource"], self.session["source"])
        self.assertEqual(sorted(p.relative_to(self.root).as_posix() for p in self.root.rglob("*")), before)
        self.assertNotIn("x" * 32, __import__("json").dumps(plan))
        self.probe.assert_called_once_with(self.state, "0.9", persist=False)
        for call in (self.reserve, self.stop, self.spawn, self.old): call.assert_not_called()

    def test_cold_or_same_family_never_grants_switch_or_touches_native_and_gateway(self):
        self.ports = {2000: set(), 8001: set()}
        self.assertFalse(self.prepare()["requiresSwitch"])
        self.ports = {2000: {11}, 8001: {12}}
        same = switch.prepare_batch_switch("0.9.16", self.state, self.root)
        self.assertFalse(same["requiresSwitch"])
        self.assertEqual(same["fromVersion"], "0.9")
        self.probe.assert_not_called()
        self.reads.assert_not_called()

    def test_missing_target_sdk_pair_ambiguous_ownership_and_missing_gateway_fail_closed(self):
        for ports, target in [({2000: {11, 13}, 8001: {12}}, True),
                              ({2000: set(), 8001: {12}}, True),
                              ({2000: {11}, 8001: set()}, True),
                              ({2000: {11}, 8001: {12}}, False)]:
            with self.subTest(ports=ports, target=target):
                self.ports = ports
                if not target:self.packages.pop("1.0")
                with self.assertRaises(RuntimeError):self.prepare()
        self.stop.assert_not_called()

    def test_foreign_gateway_source_data_or_unknown_ego_cannot_be_used_as_ownership(self):
        original = deepcopy(self.data)
        for fault in ("world", "data", "package", "ego", "blueprint", "sync"):
            self.data = deepcopy(original)
            self.native["async"], self.native["synchronousMode"] = True, False
            if fault == "world":self.data["engine/session"]["source"]["worldId"] = "another"
            if fault == "data":self.data["status"]["platform"]["data_file"] = str(self.root / "foreign.json")
            if fault == "package":self.data["runtime/status"]["carla_root"] = str(self.root / "foreign")
            if fault in {"ego", "blueprint"}:
                self.data["engine/session"].update(connected=True)
                self.data["engine/session"]["source"]["egoId"] = 17
                self.data["status"]["ego"] = {"id": 18 if fault == "ego" else 17, "type": "vehicle.unknown"}
            if fault == "sync":self.native["async"], self.native["synchronousMode"] = False, True
            with self.subTest(fault=fault), self.assertRaises(RuntimeError):self.prepare()
        self.stop.assert_not_called()

    def test_only_verified_supported_owned_ego_is_recorded_for_restore(self):
        blueprint = next(iter(switch.SUPPORTED_BLUEPRINTS))
        self.data["engine/session"].update(connected=True)
        self.data["engine/session"]["source"]["egoId"] = 17
        self.data["status"]["ego"] = {"id": 17, "type": blueprint}
        self.assertEqual(self.prepare()["restoreBlueprint"], blueprint)

    def test_active_run_queue_controller_safety_or_owner_blocks_preparation(self):
        original = deepcopy(self.data)
        for fault in ("lease", "run", "queue", "waiting", "task", "autopilot", "ai", "safety", "owner", "legacy", "owned", "gate-list", "manual", "manual-missing"):
            self.data = deepcopy(original)
            status = self.data["status"];execution = self.data["engine/execution/status"]
            if fault == "lease":execution["lease"] = {"id": "active"}
            if fault == "run":execution["inFlight"] = True
            if fault == "queue":status["operation_queue"]["pending_count"] = 1
            if fault == "waiting":status["operation_queue"]["waiting"] = [{"status": "queued"}]
            if fault == "task":status["platform"]["tasks"] = [{"status": "running"}]
            if fault == "autopilot":status["autopilot_enabled"] = True
            if fault == "ai":status["ai_loop"]["enabled"] = True
            if fault == "safety":execution["mutationGate"]["safetyLatched"] = True
            if fault == "owner":execution["mutationGate"]["ownerId"] = "someone"
            if fault == "legacy":execution["mutationGate"]["legacyInFlight"] = 1
            if fault == "owned":execution["mutationGate"]["owned"] = True
            if fault == "gate-list":execution["mutationGate"] = []
            if fault == "manual":self.data["manual-driving/traffic-review"]["active"] = True
            if fault == "manual-missing":self.data["manual-driving/traffic-review"] = {}
            with self.subTest(fault=fault), self.assertRaises(RuntimeError):self.prepare()

    def test_before_stop_rechecks_reserved_owner_source_and_pid_birth(self):
        plan = self.prepare()
        with self.assertRaises(ValueError):switch.verify_batch_switch(plan, "before-stop", self.state, self.root)
        self.reserve_plan(plan)
        self.assertTrue(switch.verify_batch_switch(plan, "before-stop", self.state, self.root))
        self.data["engine/execution/status"]["mutationGate"]["owned"] = False
        with self.assertRaises(RuntimeError):switch.verify_batch_switch(plan, "before-stop", self.state, self.root)
        self.data["engine/execution/status"]["mutationGate"]["owned"] = True
        self.data["engine/execution/status"]["mutationGate"]["ownerId"] = "changed"
        with self.assertRaises(RuntimeError):switch.verify_batch_switch(plan, "before-stop", self.state, self.root)

    def test_after_gateway_stop_checks_original_engine_and_world_without_gateway_http(self):
        plan = self.reserve_plan(self.prepare());self.reads.reset_mock();self.ports[8001] = set()
        self.assertTrue(switch.verify_batch_switch(plan, "after-gateway-stop", self.state, self.root))
        self.reads.assert_not_called()
        self.probe.assert_called_with(self.state, "0.9", persist=False)
        for fault in ("newgateway", "newengine", "birth", "world", "sync", "target_missing"):
            self.ports = {2000: {11}, 8001: set()};self.engine = switch.runtime.ProcessIdentity(11, 701)
            self.native["worldId"] = plan["worldId"]
            self.native["async"], self.native["synchronousMode"] = True, False
            self.packages["1.0"] = self.root / "target"
            if fault == "newgateway":self.ports[8001] = {99}
            if fault == "newengine":self.ports[2000] = {99}
            if fault == "birth":self.engine = switch.runtime.ProcessIdentity(11, 799)
            if fault == "world":self.native["worldId"] = "20"
            if fault == "sync":self.native["async"], self.native["synchronousMode"] = False, True
            if fault == "target_missing":self.packages.pop("1.0")
            with self.subTest(fault=fault), self.assertRaises(RuntimeError):
                switch.verify_batch_switch(plan, "after-gateway-stop", self.state, self.root)

    def test_plan_scope_types_and_phase_do_not_grant_process_control(self):
        plan = self.reserve_plan(self.prepare())
        for fault in ("root", "state", "required", "pid", "created", "phase"):
            value = deepcopy(plan);phase = "after-gateway-stop"
            if fault == "root":value["root"] = str(self.root / "other")
            if fault == "state":value["state"] = str(self.state / "other")
            if fault == "required":value["requiresSwitch"] = False
            if fault == "pid":value["engine"]["pid"] = True
            if fault == "created":value["engine"]["created"] = "701"
            if fault == "phase":phase = "kill"
            with self.subTest(fault=fault), self.assertRaises(ValueError):
                switch.verify_batch_switch(value, phase, self.state, self.root)

    def test_both_phases_require_nonempty_canonical_reserved_owner_and_same_drain_receipt(self):
        original = self.prepare()
        for phase in ("before-stop", "after-gateway-stop"):
            for owner in (None, "", "version-switch/no-uuid", "someone/" + str(__import__("uuid").uuid4())):
                plan = {**original, "reservationOwner": owner}
                with self.subTest(phase=phase, owner=owner), self.assertRaises(ValueError):
                    switch.verify_batch_switch(plan, phase, self.state, self.root)
        plan = self.reserve_plan(original)
        for phase in ("before-stop", "after-gateway-stop"):
            for fault in ("unconfirmed", "missing", "mismatch", "not_reserved"):
                saved = deepcopy(self.drain)
                if fault == "unconfirmed":self.drain["status"] = "forced-unconfirmed"
                if fault == "missing":self.drain.pop("reservation")
                if fault == "mismatch":self.drain["reservation"]["ownerId"] = "version-switch/" + str(__import__("uuid").uuid4())
                if fault == "not_reserved":self.drain["reservation"]["status"] = "forced-unconfirmed"
                with self.subTest(phase=phase, fault=fault), self.assertRaises(RuntimeError):
                    switch.verify_batch_switch(plan, phase, self.state, self.root)
                self.drain = saved


class SwitchOwnershipTests(unittest.TestCase):
    def setUp(self):
        self.root = Path.cwd().resolve()
        self.home = self.root / ".test-state"
        self.enterContext(patch.dict(os.environ, {"AISTAR_DATA_DIR": ""}))

    def perform(self):
        switch.stop_previous("1.0", self.home, self.root)

    def test_live_installation_wins_both_directions_before_loading_sdk(self):
        for live, saved in [("0.9", "1.0"), ("1.0", "0.9")]:
            with self.subTest(live=live), patch.object(switch.runtime, "port_owners", return_value={20}), patch.object(
                switch, "discover_carla_installations", return_value={live: self.root}
            ), patch.object(switch, "_engine_identity", return_value=(live, object())), patch.object(
                switch.gateway, "selected_carla_version", return_value=saved
            ) as preference, patch.object(switch.runtime, "stop_gateway") as stop:
                self.assertEqual(switch.select_version(self.home), live)
                self.assertEqual(switch.select_version(self.home, live), live)
                with self.assertRaisesRegex(RuntimeError, "与所选 CARLA .* 不一致"):
                    switch.select_version(self.home, saved)
                self.assertEqual(switch.select_version(self.home, saved, switch=True), saved)
                stop.assert_not_called()
                preference.assert_not_called()

    def test_cold_start_follows_preference_or_only_installed_package(self):
        with patch.object(switch.runtime, "port_owners", return_value=set()), patch.object(
            switch, "discover_carla_installations", return_value={"0.9": self.root}
        ) as packages, patch.object(switch.gateway, "selected_carla_version", return_value="1.0"):
            self.assertEqual(switch.select_version(self.home), "0.9")
            self.assertEqual(switch.select_version(self.home, "1.0"), "1.0")
            packages.return_value["1.0"] = self.home
            self.assertEqual(switch.select_version(self.home), "1.0")

    def test_ambiguous_or_unknown_owner_blocks_all_automatic_startup(self):
        with patch.object(switch.runtime, "port_owners", side_effect=[{11, 12}, {11}]), patch.object(
            switch, "discover_carla_installations", return_value={}
        ), patch.object(switch, "_engine_identity", side_effect=RuntimeError("unknown")):
            with self.assertRaisesRegex(RuntimeError, "Ambiguous"):
                switch.select_version(self.home)
            with self.assertRaisesRegex(RuntimeError, "unknown"):
                switch.select_version(self.home)

    def test_offline_requires_no_stop(self):
        with patch.object(switch.runtime, "port_owners", return_value=set()), patch.object(switch.runtime, "stop_gateway") as stop:
            self.perform()
        stop.assert_not_called()

    def test_multiple_owners_and_engine_without_gateway_are_preserved(self):
        for engines, gateways in [({1, 2}, {3}), (set(), {2}), ({1}, set())]:
            with self.subTest(engines=engines, gateways=gateways), patch.object(
                switch.runtime, "port_owners", side_effect=[engines, gateways]
            ), patch.object(switch, "discover_carla_installations", return_value={}), patch.object(
                switch, "_engine_identity", return_value=("0.9", object())
            ), patch.object(switch.runtime, "stop_gateway") as stop:
                with self.assertRaises(RuntimeError):
                    self.perform()
                stop.assert_not_called()

    def test_same_version_does_not_stop_processes(self):
        with patch.object(switch.runtime, "port_owners", side_effect=[{9}, {10}]), patch.object(
            switch, "discover_carla_installations", return_value={}
        ), patch.object(switch, "_engine_identity", return_value=("1.0", object())), patch.object(
            switch.runtime, "stop_gateway"
        ) as stop:
            self.perform()
        stop.assert_not_called()

    def test_verified_switch_rechecks_gate_engine_and_ports_before_each_stop(self):
        for active in ("lease", "queued", "owner_changed", "old_data", "external_data", None):
            with self.subTest(active=active), TemporaryDirectory() as folder, ExitStack() as stack:
                root = Path(folder)
                state = root / "state"
                python = state / "carla-python/0.9/Scripts/python.exe"
                python.parent.mkdir(parents=True)
                python.touch()
                ports = {2000: {11}, 8001: {12}}
                engine = switch.runtime.ProcessIdentity(11, 701)
                gateway = switch.runtime.ProcessIdentity(12, 702)
                owner = "version-switch/reservation"
                prefix = "http://127.0.0.1:8001/api/"
                data = {
                    "status": {"platform": {"data_file": str(root / "modules/simulation/services/simulation-service/data/platform_state.json"), "tasks": []},
                               "operation_queue": {"pending_count": 1 if active == "queued" else 0}},
                    "runtime/status": {"carla_root": str(root / "0.9"), "host": "127.0.0.1", "port": 2000},
                    "engine/session": {"gatewayId": "expected"},
                    "engine/execution/status": {"enabled": True, "inFlight": False,
                        "lease": {} if active == "lease" else None, "mutationGate": {
                            "ownerId": "other" if active == "owner_changed" else owner, "safetyLatched": False,
                            "executionInFlight": 0, "legacyInFlight": 0}},
                }
                def mock(obj, name, **kwargs):
                    return stack.enter_context(patch.object(obj, name, **kwargs))
                if active == "old_data":
                    data["status"]["platform"]["data_file"] = str(root / "services/simulation-service/data/platform_state.json")
                elif active == "external_data":
                    external = root / "explicit-data"
                    stack.enter_context(patch.dict(os.environ, {"AISTAR_DATA_DIR": str(external)}))
                    data["status"]["platform"]["data_file"] = str(external / "platform_state.json")
                mock(switch.runtime, "port_owners", side_effect=lambda p: ports[p])
                mock(switch, "discover_carla_installations", return_value={"0.9": root / "0.9"})
                mock(switch, "_engine_identity", return_value=("0.9", engine))
                mock(switch.runtime, "gateway_process", return_value=gateway)
                mock(switch.runtime, "get_json", side_effect=lambda url, **kwargs: data[url.removeprefix(prefix)])
                mock(switch.gateway, "gateway_is_ours", return_value=True)
                mock(switch.runtime, "execution_key", return_value="test-only")
                reserved = mock(switch, "_reserve", return_value=owner)
                stopped = []
                def stop(identity, still_safe):
                    if not still_safe():
                        raise RuntimeError("owner changed")
                    stopped.append(identity.pid)
                    ports[8001 if identity == gateway else 2000] = set()
                mock(switch.runtime, "stop_gateway", side_effect=stop)
                if active and active != "external_data":
                    with self.assertRaises(RuntimeError):
                        switch.stop_previous("1.0", state, root)
                    self.assertEqual(stopped, [])
                    if active != "owner_changed":
                        reserved.assert_not_called()
                else:
                    switch.stop_previous("1.0", state, root)
                    self.assertEqual(stopped, [12, 11])
