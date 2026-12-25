import unittest
import os
from contextlib import ExitStack
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

import carla_version_switch as switch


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
