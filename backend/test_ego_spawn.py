"""Exercise the production gate and bootstrap rollback without touching a CARLA server."""
import asyncio
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace as NS
from unittest import TestCase
from unittest.mock import Mock, patch
from urllib.parse import urlencode
from uuid import uuid4
import sys

from fastapi import FastAPI, HTTPException
from pydantic import ValidationError

from backend.test_lidar_lifecycle import load_functions

sys.path.insert(0, str(Path(__file__).resolve().parent))
from application.runtime.carla_runtime_provider import sensor_listener_state
from application.runtime.mutation_gate import MutationGate, MutationDenied
from interfaces.http import task_controller as api
from infrastructure.carla.ego_preference import preferred_blueprint, remember_blueprint
from infrastructure.carla.existing_session import SessionCheckpoint


TESLA = "vehicle.tesla.model3"
PATROL = "vehicle.nissan.patrol"


class EgoCreation(TestCase):
    def setUp(self):
        self.events = []
        self.attempts = []
        self.actors = {}
        self.blueprint = NS(id=PATROL, has_attribute=lambda name: name == "role_name",
                            set_attribute=lambda k, v: self.events.append((k, v)))
        self.world = NS(id=10810360700293057947,
            get_actors=lambda: NS(filter=lambda query: [
                a for a in self.actors.values() if a.type_id.startswith(query[:-1])]),
            get_actor=self.actors.get, get_map=lambda: NS(get_spawn_points=lambda: [1, 2]),
            get_blueprint_library=lambda: NS(filter=lambda _: [self.blueprint]),
            try_spawn_actor=self.spawn)
        self.state = NS(world=self.world, ego=None, connected_at=124.5, autopilot_enabled=False,
            ai_loop={}, camera=None, camera_anchor=None, collision_sensor=None, collision_generation=None,
            sensor_actors={}, actors=[], sensors={"imu": {"enabled": True}})
        self.gate = MutationGate(lambda: self.state.world.id)
        self.ns = {"state": self.state, "cleanup_actor": self.remove, "cleanup_camera": self.clear_camera,
                   "cleanup_sensor_actors": self.clear_sensors, "set_ego_vehicle": self.set_ego,
                   "checkpoint_session": lambda: None, "spawn_camera": self.camera,
                   "sensor_listener_state": sensor_listener_state,
                   "sensor_blueprint_id": lambda k: "sensor.other." + k}
        load_functions((Path(__file__).resolve().parents[1] / "services/simulation-service/bootstrap.py"),
                       {"rollback_ego_spawn", "read_ego_spawn_state"}, self.ns)
        self.deps = NS(mutation_gate=self.gate, get_ego_vehicle=lambda: self.state.ego,
            current_world=lambda: self.state.world, set_ego_vehicle=self.set_ego,
            append_actor=self.state.actors.append, set_autopilot_enabled=lambda flag: self.events.append(("auto", flag)),
            attach_ego_collision_sensor=self.collision, reattach_runtime_sensors=self.imu,
            spawn_camera=self.camera, build_actor_snapshot=lambda actor: {"id": actor.id, "type": actor.type_id},
            record_event=lambda name, text, item: self.events.append((name, item["state"])),
            read_spawn_state=self.ns["read_ego_spawn_state"], rollback_spawn=self.ns["rollback_ego_spawn"],
            set_last_error=lambda message: None, checkpoint_session=lambda: None)
        self.request = api.VerifiedSpawnRequest(operation_id=uuid4(), expected_world_id=str(self.world.id),
            expected_connected_at=self.state.connected_at, blueprint_filter=PATROL)
        self.enterContext(patch.object(api, "task_controller_dependencies", self.deps))
        self.enterContext(patch.dict(api._receipts, clear=True))
        self.enterContext(patch.object(api.logger, "exception"))

    def add(self, actor_id, type_id, parent=None):
        actor = NS(id=actor_id, type_id=type_id, is_alive=True, parent=parent, is_listening=True,
                   attributes={"role_name": "hero"})
        self.actors[actor_id] = actor
        return actor

    def remove(self, actor):
        if actor:
            self.actors.pop(actor.id, None)

    def clear_sensors(self):
        for sensor in self.state.sensor_actors.values():
            self.remove(sensor)
        self.state.sensor_actors.clear()

    def clear_camera(self):
        self.remove(self.state.camera)
        self.remove(self.state.camera_anchor)
        self.state.camera = self.state.camera_anchor = None

    def set_ego(self, actor):
        self.state.ego = actor

    def spawn(self, bp, point):
        self.attempts.append((bp.id, point))
        return self.add(100, bp.id)

    def collision(self):
        self.state.collision_sensor = self.add(101, "sensor.other.collision", self.state.ego)
        return True

    def imu(self):
        self.state.sensor_actors["imu"] = self.add(102, "sensor.other.imu", self.state.ego)

    def camera(self, attached):
        self.clear_camera()
        if not attached:
            self.state.camera_anchor = self.add(104, "sensor.other.gnss")
        self.state.camera = self.add(103, "sensor.camera.rgb", self.state.ego or self.state.camera_anchor)
        return True

    def test_preview_gate_and_exact_native_readback(self):
        preview = api.check_empty_spawn(PATROL, str(self.world.id), self.state.connected_at)
        self.assertEqual(preview["blueprint"], PATROL)
        self.assertEqual(self.attempts, [])
        self.assertEqual(self.events, [])
        result = api.spawn_verified(self.request)
        self.assertTrue(result["ok"])
        self.assertEqual(result["ego"], {"type": PATROL, "id": 100})
        self.assertEqual(result["worldId"], "10810360700293057947")
        self.assertEqual(result["sensors"].keys(), preview["sensors"].keys())
        self.assertTrue(all(item["parentId"] == 100 for item in result["sensors"].values()))
        self.assertIn(("auto", False), self.events)
        self.assertEqual(self.events[-1], ("ego_spawn", "committed"))
        self.assertEqual(api.spawn_receipt(self.request.operation_id), result)
        with self.assertRaises(HTTPException):
            api.spawn_verified(self.request)
        self.assertEqual(self.attempts, [(PATROL, 1)])

    def enable_checkpoints(self):
        root = Path(self.enterContext(TemporaryDirectory()))
        self.state.stream_config = {"width": 1280, "height": 720, "fps": 20, "fov": 86}
        checkpoint = SessionCheckpoint(str(root / "session-resume.json"), can_publish=api.spawn_is_settled)
        self.ns.update(_launcher_checkpoint=checkpoint, logger=Mock())
        load_functions((Path(__file__).resolve().parents[1] / "services/simulation-service/bootstrap.py"), {"checkpoint_session"}, self.ns)
        self.deps.checkpoint_session = self.ns["checkpoint_session"]

        def camera(attached):
            self.camera(attached)
            self.state.camera.attributes.update(image_size_x="1280", image_size_y="720",
                                                fov="86", sensor_tick="0.05")
            self.deps.checkpoint_session()
            return True

        self.ns["spawn_camera"] = self.deps.spawn_camera = camera
        return root

    def test_verified_spawn_records_preference_after_native_readback(self):
        root = self.enable_checkpoints()
        pending = []
        def snapshot(actor):
            pending.append(list(root.iterdir()))
            return {"id": actor.id, "type": actor.type_id}
        self.deps.build_actor_snapshot = snapshot
        self.assertEqual(api.spawn_verified(self.request)["state"], "committed")
        self.assertEqual(pending, [[]])
        self.assertEqual(preferred_blueprint(root), PATROL)
        self.assertEqual(json.loads((root / "session-resume.json").read_bytes())["ego"]["id"], 100)
        self.assertEqual(json.loads((root / "last-ego.json").read_bytes()),
                         {"version": 1, "blueprint": PATROL})

    def test_failed_native_readback_preserves_spectator_and_last_confirmed_model(self):
        root = self.enable_checkpoints()
        remember_blueprint(root, TESLA)
        self.deps.spawn_camera(False)
        self.deps.build_actor_snapshot = lambda _: None
        self.assertEqual(api.spawn_verified(self.request)["state"], "rolledBack")
        self.assertEqual(preferred_blueprint(root), TESLA)
        self.assertEqual(json.loads((root / "session-resume.json").read_bytes())["mode"], "spectator")

    def test_unresolved_rollback_never_becomes_a_resume_point(self):
        root = self.enable_checkpoints()
        self.deps.build_actor_snapshot = lambda _: None
        self.deps.rollback_spawn = lambda *_: None
        self.assertEqual(api.spawn_verified(self.request)["state"], "unknown")
        self.deps.checkpoint_session()
        self.assertEqual(list(root.iterdir()), [])

    def test_failed_checkpoint_does_not_publish_preference(self):
        root = self.enable_checkpoints()
        with patch("infrastructure.carla.existing_session.save_manifest", side_effect=OSError("disk full")):
            self.assertEqual(api.spawn_verified(self.request)["state"], "committed")
        self.ns["logger"].warning.assert_called_once()
        self.assertEqual(api.spawn_receipt(self.request.operation_id)["state"], "committed")
        self.assertEqual(list(root.iterdir()), [])

    def test_preference_failure_does_not_break_checkpoint(self):
        root = self.enable_checkpoints()
        with self.assertLogs("infrastructure.carla.existing_session", level="WARNING"), patch(
                "infrastructure.carla.ego_preference.os.fsync", side_effect=OSError("disk full")):
            self.assertEqual(api.spawn_verified(self.request)["state"], "committed")
        self.assertFalse((root / "last-ego.json").exists())
        self.assertEqual(preferred_blueprint(root), PATROL)

    def test_verified_http_contract_rejects_missing_fields_and_returns_read_only_receipt(self):
        app = FastAPI()
        app.include_router(api.router)

        async def request(method, path, payload=None, query=None):
            output = []
            async def receive():
                body = json.dumps(payload).encode() if payload is not None else b""
                return {"type": "http.request", "body": body, "more_body": False}
            async def send(message):
                output.append(message)
            await app({"type": "http", "asgi": {"version": "3.0"}, "http_version": "1.1",
                "method": method, "scheme": "http", "path": "/api/spawn/if-empty/" + path,
                "query_string": urlencode(query or {}).encode(),
                "headers": [(b"content-type", b"application/json")]}, receive, send)
            return output[0]["status"], json.loads(output[1]["body"])

        payload = self.request.model_dump(mode="json")
        preview = dict(payload)
        operation = preview.pop("operation_id")
        status, result = asyncio.run(request("GET", "check", query=preview))
        self.assertEqual(status, 200)
        self.assertEqual(result["blueprint"], PATROL)
        self.assertEqual(asyncio.run(request("POST", "verified", preview))[0], 422)
        self.assertEqual(self.attempts, [])
        status, result = asyncio.run(request("POST", "verified", payload))
        self.assertEqual(status, 200)
        self.assertEqual(result["state"], "committed")
        self.assertEqual(asyncio.run(request("POST", "verified", payload))[0], 409)
        self.assertEqual(asyncio.run(request("GET", "operations/" + operation)), (200, result))
        self.assertEqual(self.attempts, [(PATROL, 1)])

    def test_legacy_address_defaults_to_exact_tesla(self):
        request = api.SpawnInEmptyWorldRequest(expected_world_id=str(self.world.id))
        with self.assertRaises(HTTPException):
            api.spawn_in_empty_world(request)
        self.assertEqual(self.attempts, [])
        self.blueprint.id = TESLA
        self.assertEqual(api.spawn_in_empty_world(request)["ego"]["type"], TESLA)

    def test_wildcard_unknown_and_ignored_alias_are_rejected(self):
        for extra in ({"blueprint_filter": "vehicle.*"}, {"blueprint_filter": PATROL + "_2021"},
                      {"blueprint": PATROL}, {"expected_connected_at": float("nan")}):
            with self.assertRaises(ValidationError):
                api.SpawnInEmptyWorldRequest(expected_world_id=str(self.world.id), **extra)
        with self.assertRaises(ValidationError):
            api.VerifiedSpawnRequest(expected_world_id=str(self.world.id))

    def test_wrong_world_connection_owner_safety_or_occupied(self):
        for overrides in ({"expected_world_id": "1"}, {"expected_connected_at": 42}):
            with self.assertRaises(HTTPException):
                api.spawn_verified(self.request.model_copy(update=overrides))
        owner = self.gate.claim("run")
        with self.assertRaises(MutationDenied):
            api.spawn_verified(self.request)
        self.gate.release(owner)
        self.add(99, TESLA).attributes["role_name"] = "traffic"
        with self.assertRaises(HTTPException):
            api.spawn_verified(self.request)
        self.deps.mutation_gate = MutationGate(lambda: 1, safety_state=lambda: True)
        for fn in (api.spawn_verified, api.spawn_ego_vehicle):
            with self.assertRaises(MutationDenied):
                fn(self.request)
        self.assertEqual(self.attempts, [])

    def test_camera_failure_recovers_spectator_and_leaves_unrelated_actor(self):
        self.add(97, "walker.pedestrian.0007")
        self.camera(False)
        def failed_camera(_):
            self.clear_camera()
            return False
        self.deps.spawn_camera = failed_camera
        result = api.spawn_verified(self.request)
        self.assertEqual(result["state"], "rolledBack")
        self.assertEqual(self.events[-1], ("ego_spawn", "rolledBack"))
        self.assertEqual(set(self.actors), {97, 103, 104})
        self.assertIs(self.state.camera.parent, self.state.camera_anchor)
        self.assertIsNone(self.state.ego)
        self.assertEqual(self.state.sensor_actors, {})

    def test_missing_collision_or_silent_listener_rejected(self):
        self.deps.attach_ego_collision_sensor = lambda: False
        self.assertEqual(api.spawn_verified(self.request)["state"], "rolledBack")
        self.deps.attach_ego_collision_sensor = self.collision
        def silent():
            self.imu()
            self.state.sensor_actors["imu"].is_listening = False
        self.deps.reattach_runtime_sensors = silent
        self.assertEqual(api.spawn_verified(self.request.model_copy(update={"operation_id": uuid4()}))["state"],
                         "rolledBack")
        self.assertFalse(self.actors)

    def check_imu_listener(self, answer, expected):
        listener = Mock(side_effect=answer if isinstance(answer, Exception) else None, return_value=answer)

        def attach():
            self.imu()
            self.state.sensor_actors["imu"].is_listening = listener

        self.deps.reattach_runtime_sensors = attach
        result = api.spawn_verified(self.request)
        self.assertEqual(result["state"], expected)
        listener.assert_called_once_with()
        if expected == "rolledBack":
            self.assertFalse(self.actors)

    def test_native_listener_method_must_be_invoked_before_commit(self):
        self.check_imu_listener(True, "committed")

    def test_false_native_listener_rolls_back(self):
        self.check_imu_listener(False, "rolledBack")

    def test_unknown_native_listener_rolls_back(self):
        self.check_imu_listener(None, "rolledBack")

    def test_numeric_native_listener_rolls_back(self):
        self.check_imu_listener(1, "rolledBack")

    def test_string_native_listener_rolls_back(self):
        self.check_imu_listener("true", "rolledBack")

    def test_native_listener_error_rolls_back(self):
        self.check_imu_listener(RuntimeError("listener unavailable"), "rolledBack")

    def test_unconfirmed_spectator_listener_blocks_rollback_and_checkpoint(self):
        self.camera(False)

        def fail_attached(_):
            self.clear_camera()
            return False

        listener = Mock(return_value=False)

        def spectator(attached):
            self.camera(attached)
            self.state.camera.is_listening = listener
            return True

        self.deps.spawn_camera = fail_attached
        self.deps.checkpoint_session = Mock()
        self.ns["checkpoint_session"] = self.deps.checkpoint_session
        self.ns["spawn_camera"] = spectator
        receipt = api.spawn_verified(self.request)
        self.assertEqual(receipt["state"], "unknown")
        listener.assert_called_once_with()
        self.deps.checkpoint_session.assert_not_called()
        self.assertFalse(api.spawn_is_settled(self.world))
        self.assertEqual(api.spawn_receipt(self.request.operation_id), receipt)

    def test_timeout_never_reposts_even_when_world_still_appears_empty(self):
        def timeout(bp, point):
            self.attempts.append((bp.id, point))
            raise TimeoutError("RPC")
        self.world.try_spawn_actor = timeout
        result = api.spawn_verified(self.request)
        self.assertEqual(result["state"], "unknown")
        with self.assertRaises(HTTPException):
            api.spawn_verified(self.request.model_copy(update={"operation_id": uuid4()}))
        self.deps.ensure_world = self.deps.current_world
        self.deps.get_carla_module = lambda: object()
        for route in (api.spawn_ego_vehicle, api.create_standard_road_test_scenario):
            with self.assertRaises(HTTPException):
                route(self.request)
        self.assertEqual(api.spawn_receipt(self.request.operation_id), result)
        self.assertEqual(self.attempts, [(PATROL, 1)])

    def test_ego_role_or_snapshot_mismatch_recovers_without_false_success(self):
        def foreign_role(bp, point):
            actor = self.spawn(bp, point)
            actor.attributes["role_name"] = "autopilot"
            return actor
        self.world.try_spawn_actor = foreign_role
        self.assertEqual(api.spawn_verified(self.request)["state"], "rolledBack")
        self.assertFalse(self.actors)
        self.world.try_spawn_actor = self.spawn
        self.deps.build_actor_snapshot = lambda actor: {"id": actor.id, "type": TESLA}
        request = self.request.model_copy(update={"operation_id": uuid4()})
        self.assertEqual(api.spawn_verified(request)["state"], "rolledBack")
        self.assertFalse(self.actors)

    def test_failed_native_cleanup_blocks_instead_of_claiming_rollback(self):
        self.deps.spawn_camera = lambda _: False
        self.ns["cleanup_actor"] = lambda _: None
        result = api.spawn_verified(self.request)
        self.assertFalse(result["ok"])
        self.assertEqual(result["state"], "unknown")
        self.assertIn("未确认", result["error"])
        self.assertIn(100, self.actors)
