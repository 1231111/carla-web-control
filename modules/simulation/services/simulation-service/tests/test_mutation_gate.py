"""Actual admission wrappers and isolated legacy paths; never import bootstrap."""
from __future__ import annotations

import ast
from copy import deepcopy
import inspect
import logging
from pathlib import Path
import queue
import sys
import threading
import time
import uuid
from types import SimpleNamespace as NS
import unittest
from unittest.mock import Mock

ROOT = Path(__file__).resolve().parents[5] / "modules/simulation/services/simulation-service"
sys.path.insert(0, str(ROOT))
from application.runtime.mutation_gate import MutationDenied, MutationGate
from application.ego_vehicle_control_service import EgoVehicleControlService
from domain.simulation_entity.models import ManualEgoVehicleControlCommand
from interfaces.http import ego_vehicle_controller, task_controller


def load(names, namespace):
    tree = ast.parse((ROOT / "bootstrap.py").read_text(encoding="utf-8-sig"))
    nodes = [node for node in tree.body if isinstance(node, ast.FunctionDef) and node.name in names]
    for node in nodes:
        node.decorator_list = [item for item in node.decorator_list if not
            (isinstance(item, ast.Call) and isinstance(item.func, ast.Attribute)
             and isinstance(item.func.value, ast.Name) and item.func.value.id == "app")]
    exec(compile(ast.Module(body=nodes, type_ignores=[]), "isolated-production-writes", "exec"), namespace)
    return namespace


class GateTests(unittest.TestCase):
    def setUp(self):
        self.identity, self.now = ["world", 34, 42, 3], [10.]
        self.control, self.safety = [False], [False]
        self.gate = MutationGate(lambda: self.identity,
            persistent_control=lambda: self.control[0], safety_state=lambda: self.safety[0],
            monotonic=lambda: self.now[0])

    def denied(self, callback, code=None):
        with self.assertRaises(MutationDenied) as caught:
            callback()
        if code:
            self.assertEqual(caught.exception.code, code)

    def test_real_legacy_nested_context_counts_once_and_blocks_claim_until_native_finishes(self):
        with self.gate.legacy():
            self.assertEqual(self.gate.snapshot()["legacyInFlight"], 1)
            with self.gate.legacy():
                self.assertEqual(self.gate.snapshot()["legacyInFlight"], 1)
                self.denied(lambda: self.gate.claim("run"), "mutation_busy")
        self.assertEqual(self.gate.snapshot()["legacyInFlight"], 0)
        self.gate.release(self.gate.claim("run"))

    def test_owner_excludes_actual_decorated_legacy_execution_and_release_waits_for_native(self):
        writes = []
        @self.gate.protect
        def legacy():
            writes.append("legacy")
        owner = self.gate.claim("platform-run")
        self.denied(legacy, "mutation_busy")
        with self.gate.execution(owner):
            self.assertEqual(self.gate.snapshot()["executionInFlight"], 1)
            self.denied(lambda: self.gate.release(owner), "mutation_busy")
            self.denied(legacy)
            with self.gate.execution(owner):
                self.assertEqual(self.gate.snapshot()["executionInFlight"], 1)
        self.assertEqual(writes, [])
        self.gate.release(owner)
        self.denied(lambda: self.gate.check(owner), "invalid_owner")
        legacy(); self.assertEqual(writes, ["legacy"])

    def test_blocked_native_thread_retains_admission_even_if_its_caller_stops_waiting(self):
        entered, finish = threading.Event(), threading.Event()
        def native():
            with self.gate.legacy():
                entered.set(); finish.wait(1)
        worker = threading.Thread(target=native)
        worker.start(); self.assertTrue(entered.wait(1))
        try:
            self.denied(lambda: self.gate.claim("run"), "mutation_busy")
        finally:
            finish.set(); worker.join(1)
        self.assertFalse(worker.is_alive())
        self.gate.release(self.gate.claim("run"))

    def test_queue_revalidates_epoch_world_and_monotonic_deadline_at_execution(self):
        ticket = self.gate.reserve()
        owner = self.gate.claim("run"); self.gate.release(owner)
        self.denied(lambda: self.gate.queued(ticket).__enter__(), "queued_source_changed")
        ticket = self.gate.reserve(); self.identity[1] = 35
        self.denied(lambda: self.gate.queued(ticket).__enter__(), "queued_source_changed")
        ticket = self.gate.reserve(); self.now[0] += 6
        self.denied(lambda: self.gate.queued(ticket).__enter__(), "queued_expired")

    def test_queue_context_holds_real_legacy_slot_and_cannot_cross_ownership(self):
        ticket = self.gate.reserve()
        with self.gate.queued(ticket):
            self.assertEqual(self.gate.snapshot()["legacyInFlight"], 1)
            self.denied(lambda: self.gate.claim("run"))
        owner = self.gate.claim("run")
        self.denied(self.gate.reserve)
        self.denied(lambda: self.gate.legacy().__enter__())
        self.gate.release(owner)
        foreign = MutationGate(lambda: self.identity).reserve()
        self.denied(lambda: self.gate.queued(foreign).__enter__(), "queued_source_changed")

    def test_exclusive_queued_camera_change_blocks_concurrent_legacy_mutation(self):
        ticket = self.gate.reserve()
        failures = []

        def competing_mutation():
            try:
                with self.gate.legacy():
                    pass
            except MutationDenied as exc:
                failures.append(exc.code)

        with self.gate.queued(ticket, exclusive=True):
            worker = threading.Thread(target=competing_mutation)
            worker.start(); worker.join(1)
            self.assertFalse(worker.is_alive())
            self.assertEqual(failures, ["mutation_busy"])
        with self.gate.legacy():
            pass

    def test_persistent_control_and_safety_require_confirmed_stop_and_reset_before_claim(self):
        self.control[0] = True
        self.denied(lambda: self.gate.claim("run"), "persistent_control")
        self.control[0] = False
        self.safety[0] = True
        self.denied(lambda: self.gate.claim("run"), "safety_latched")
        self.safety[0] = False
        with self.gate.safety(self.gate.source()):
            pass
        self.denied(lambda: self.gate.claim("run"), "safety_latched")
        self.denied(self.gate.clear_safety, "reset_required")
        with self.gate.legacy(allow_safety=True):
            self.gate.clear_safety()
        self.gate.release(self.gate.claim("run"))

    def test_old_collision_identity_is_rejected_and_current_safety_invalidates_provider_guard(self):
        old = self.gate.source(); self.identity[1] = 999
        self.denied(lambda: self.gate.safety(old).__enter__(), "safety_source_changed")
        owner = self.gate.claim("run")
        with self.gate.execution(owner):
            with self.gate.safety(self.gate.source()):
                pass
            self.denied(lambda: self.gate.check(owner))
        self.assertTrue(self.gate.snapshot()["safetyLatched"])

    def test_source_change_invalidates_legacy_response_and_old_queued_work(self):
        queued = self.gate.reserve()
        with self.gate.legacy() as ticket:
            self.identity[1] += 1
            self.denied(lambda: self.gate.check_legacy(ticket), "source_changed")
        self.denied(lambda: self.gate.queued(queued).__enter__(), "queued_source_changed")

    def test_decorator_keeps_evaluated_request_signature_for_fastapi_route_registration(self):
        @self.gate.protect
        def write(command: int = 1):
            return command
        self.assertIs(inspect.signature(write).parameters["command"].annotation, int)
        self.assertEqual(write(2), 2)


class ProductionWiringTests(unittest.TestCase):
    def setUp(self):
        self.gate = MutationGate(lambda: (9, 34, 42, 3))

    def test_bootstrap_mutating_functions_have_definition_time_gate_before_body_and_config_changes(self):
        names = {"configure_stream_value", "configure_sensor_value", "connect", "spawn_camera",
            "apply_sensor_configuration", "attach_ego_collision_sensor", "cleanup_actor", "cleanup_camera",
            "cleanup_sensor_actor", "cleanup_sensor_actors", "cleanup_all", "cleanup_scenario_actors",
            "start_carla_runtime", "stop_carla_runtime", "restart_carla_runtime", "load_map_sync",
            "spawn_actor_safe", "run_parameterized_scenario", "run_single_scenario_entity",
            "remove_scenario_actor_by_id", "spawn_vehicle", "create_legacy_standard_road_scenario", "control_vehicle",
            "autopilot", "autopilot_v2", "set_weather", "set_weather_value", "configure_stream",
            "reset_world", "reset_world_value", "apply_ai_control_command", "start_ai_closed_loop",
            "get_traffic_manager_from_adapter", "resume_existing_session"}
        tree = ast.parse((ROOT / "bootstrap.py").read_text(encoding="utf-8-sig"))
        nodes = [node for node in tree.body if isinstance(node, ast.FunctionDef) and node.name in names]
        self.assertEqual({node.name for node in nodes}, names)
        owner = self.gate.claim("run")
        for node in nodes:
            with self.subTest(function=node.name):
                gate_decorators = [item for item in node.decorator_list if "mutation_gate.protect" in ast.unparse(item)]
                self.assertEqual(len(gate_decorators), 1)
                # Keep actual decorator and actual body; fake arguments may be
                # nonsensical because admission MUST reject before body access.
                node.decorator_list = gate_decorators
                node.returns = None
                for arg in node.args.args + node.args.kwonlyargs:
                    arg.annotation = None
                namespace = {"mutation_gate": self.gate}
                exec(compile(ast.Module(body=[node], type_ignores=[]), "actual-gated-legacy", "exec"), namespace)
                function = namespace[node.name]
                args = [None] * len(node.args.args)
                with self.assertRaises(MutationDenied):
                    function(*args)
        self.gate.release(owner)

    def test_modular_task_controller_registered_endpoints_use_same_real_gate(self):
        previous = task_controller.task_controller_dependencies
        task_controller.task_controller_dependencies = NS(mutation_gate=self.gate)
        owner = self.gate.claim("run")
        try:
            for path in ("/api/spawn", "/api/scenario/standard-road"):
                endpoint = next(route.endpoint for route in task_controller.router.routes if route.path == path)
                with self.assertRaises(MutationDenied):
                    endpoint(None)
        finally:
            self.gate.release(owner)
            task_controller.task_controller_dependencies = previous

    def service(self, emergency=lambda: {"active": False}):
        ego = NS(set_autopilot=Mock(), apply_control=Mock())
        service = EgoVehicleControlService(lambda: object(), lambda: 8100, lambda: ego,
            lambda enabled: None, lambda: False, emergency, mutation_gate=self.gate,
            enforce_emergency_stop=Mock())
        return service, ego

    def test_http_ws_ai_and_legacy_share_actual_vehicle_service_gate(self):
        service, ego = self.service()
        owner = self.gate.claim("run")
        try:
            for method in (service.enable_ego_vehicle_autopilot, service.disable_ego_vehicle_autopilot,
                lambda: service.apply_manual_ego_vehicle_control(ManualEgoVehicleControlCommand(0, 0, 0), object())):
                with self.assertRaises(MutationDenied):
                    method()
            ego.apply_control.assert_not_called(); ego.set_autopilot.assert_not_called()
        finally:
            self.gate.release(owner)

    def test_manual_and_disable_safety_paths_do_not_apply_throttle_or_reference_undefined_module(self):
        service, ego = self.service(lambda: {"active": True, "reason": "collision"})
        result = service.apply_manual_ego_vehicle_control(ManualEgoVehicleControlCommand(1, 0, 0), object())
        self.assertFalse(result.ok)
        self.assertFalse(service.disable_ego_vehicle_autopilot().ok)
        self.assertEqual(service._enforce_emergency_stop.call_count, 2)
        ego.apply_control.assert_not_called()

    def test_manual_and_disable_use_the_owned_tm_port_instead_of_carla_default_8000(self):
        service, ego = self.service()
        service._get_autopilot_state = lambda: True
        self.assertTrue(service.disable_ego_vehicle_autopilot().ok)
        ego.set_autopilot.assert_called_once_with(False, 8100)
        ego.set_autopilot.reset_mock()
        module = NS(VehicleControl=lambda **values: values)
        result = service.apply_manual_ego_vehicle_control(ManualEgoVehicleControlCommand(.1, 0., 0.), module)
        self.assertTrue(result.ok)
        ego.set_autopilot.assert_called_once_with(False, 8100)
        ego.apply_control.assert_called_once()

    def test_http_vehicle_controller_propagates_gate_conflict_before_native_write(self):
        previous = ego_vehicle_controller.ego_vehicle_controller_dependencies
        service, ego = self.service()
        ego_vehicle_controller.ego_vehicle_controller_dependencies = NS(
            ego_vehicle_control_service=service, get_ego_vehicle=lambda: ego, get_carla_module=lambda: object())
        owner = self.gate.claim("run")
        try:
            with self.assertRaises(MutationDenied):
                ego_vehicle_controller.control_ego_vehicle_manually(ego_vehicle_controller.ManualEgoVehicleControlRequest())
        finally:
            self.gate.release(owner)
            ego_vehicle_controller.ego_vehicle_controller_dependencies = previous

    def test_camera_observation_get_retains_stream_if_camera_exists_but_cannot_auto_spawn_under_lease(self):
        state = NS(world=object(), camera=object())
        namespace = load({"ensure_camera_operation"}, {"state": state, "mutation_gate": self.gate,
            "submit_carla_operation": Mock()})
        owner = self.gate.claim("run")
        try:
            namespace["ensure_camera_operation"]()
            namespace["submit_carla_operation"].assert_not_called()
            state.camera = None
            with self.assertRaises(MutationDenied):
                namespace["ensure_camera_operation"]()
        finally:
            self.gate.release(owner)

    def test_collision_callback_binds_actual_ego_sensor_source_and_ignores_replaced_sensor(self):
        state = NS(world=NS(id=9), ego=NS(id=34, set_autopilot=Mock(), apply_control=Mock()),
            collision_sensor=object(), collision_generation=object(), autopilot_enabled=False, emergency_stop_active=False,
            collision_release_actor=None, emergency_stop_reason="")
        namespace = load({"collision_source", "apply_ego_emergency_brake", "ego_collision_callback"}, {
            "state": state, "mutation_gate": self.gate, "carla": NS(VehicleControl=lambda **kw: kw),
            "collision_evidence": NS(observe=lambda _event, _source: False),
            "COLLISION_STOP_PREFIX": "安全停车：被测车辆发生碰撞，目标=",
            "keyboard_control": NS(is_controlling=lambda: False),
            "record_event": Mock(), "actor_snapshot": lambda ego: {}, "logger": logging.getLogger("test"),
            "log_backend_exception": Mock()})
        old = namespace["collision_source"]()
        state.collision_sensor = object()
        namespace["ego_collision_callback"](NS(other_actor=NS(type_id="walker")), old)
        state.ego.apply_control.assert_not_called()
        source = namespace["collision_source"]()
        namespace["ego_collision_callback"](NS(other_actor=NS(type_id="walker")), source)
        self.assertTrue(state.emergency_stop_active)
        state.ego.apply_control.assert_called_once()
        self.assertTrue(self.gate.snapshot()["safetyLatched"])

    def test_ai_stop_during_rest_wait_keeps_legacy_ticket_and_never_applies_returned_command(self):
        entered, finish = threading.Event(), threading.Event()
        state = NS(ego=object(), ai_loop={"enabled": True, "protocol": "REST", "endpoint": "fixture", "hz": 5},
            ai_loop_stop_event=threading.Event())
        applied = Mock()
        def request(*args):
            entered.set(); finish.wait(1); return {"throttle": 1}
        namespace = load({"ai_closed_loop_worker", "stop_ai_closed_loop"}, {
            "state": state, "mutation_gate": self.gate, "time": time, "request_ai_control_command": request,
            "build_ai_loop_payload": lambda: {}, "apply_ai_control_command": applied,
            "record_event": Mock(), "log_backend_exception": Mock(), "logger": logging.getLogger("test"),
            "urllib": NS(error=NS(URLError=OSError)), "json": NS(JSONDecodeError=ValueError)})
        worker = threading.Thread(target=namespace["ai_closed_loop_worker"])
        worker.start(); self.assertTrue(entered.wait(1))
        try:
            namespace["stop_ai_closed_loop"]()
            self.assertEqual(self.gate.snapshot()["legacyInFlight"], 1)
            with self.assertRaises(MutationDenied):
                self.gate.claim("run")
        finally:
            finish.set(); worker.join(1)
        applied.assert_not_called()
        self.assertFalse(worker.is_alive())

    def test_production_queue_worker_cancels_old_ticket_without_invoking_native_callback(self):
        state = NS(state_lock=threading.RLock(), operation_queue=[], operation=None, operation_history=[], last_error=None)
        class OneOperation:
            def __init__(self):
                self.items = queue.Queue()
                self.first = True
            def put(self, value):
                self.items.put(value)
            def get(self):
                if not self.first:
                    raise StopIteration("Isolated worker finished its only item")
                self.first = False
                return self.items.get_nowait()
            def task_done(self):
                self.items.task_done()
        work = OneOperation()
        namespace = load({"submit_carla_operation", "operation_queue_snapshot", "carla_worker_loop"}, {
            "state": state, "mutation_gate": self.gate, "MutationDenied": MutationDenied,
            "time": time, "uuid": uuid, "Callable": object, "carla_queue": work,
            "set_phase": Mock(), "log_backend_exception": Mock()})
        callback = Mock(return_value={"ok": True})
        submitted = namespace["submit_carla_operation"]("map", "isolated map", callback)
        self.assertTrue(submitted["accepted"])
        owner = self.gate.claim("run"); self.gate.release(owner)
        with self.assertRaises(StopIteration):
            namespace["carla_worker_loop"]()
        callback.assert_not_called()
        self.assertEqual(state.operation_history[0]["status"], "cancelled")
        self.assertEqual(state.operation_history[0]["result"]["code"], "queued_source_changed")

    def test_owned_config_requests_leave_prior_config_unchanged_before_queue_admission(self):
        state = NS(stream_config={"width": 2560}, sensors={"camera": {"fault": "none"}})
        namespace = load({"configure_stream_value", "configure_sensor_value"}, {
            "state": state, "mutation_gate": self.gate})
        before = deepcopy(vars(state))
        owner = self.gate.claim("run")
        try:
            with self.assertRaises(MutationDenied):
                namespace["configure_stream_value"]("fast")
            with self.assertRaises(MutationDenied):
                namespace["configure_sensor_value"]({"sensor_type": "camera", "fault": "blocked"})
            self.assertEqual(vars(state), before)
        finally:
            self.gate.release(owner)


if __name__ == "__main__":
    unittest.main()
