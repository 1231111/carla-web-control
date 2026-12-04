"""Exercise startup and scene handoff without starting or mutating a real world."""
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from types import SimpleNamespace as NS
from unittest import TestCase
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent))
import carla_gateway as gateway
from infrastructure.carla.existing_session import SessionCheckpoint, resolve_existing_session


class ActorList(list):
    def filter(self, kind):
        return [actor for actor in self if actor.type_id == kind]


def actor(actor_id, kind, parent=None, **attributes):
    return NS(id=actor_id, type_id=kind, attributes=attributes, is_alive=True, parent=parent)


class LauncherGatewayTests(TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.run = self.root / "runtime"
        self.path = self.run / "session-resume.json"
        self.world = NS(id=18446744073709551000)
        self.ego = actor(1, "vehicle.test")
        self.anchor = actor(29, "sensor.other.gnss")
        self.camera = actor(3, "sensor.camera.rgb", self.ego,
                            image_size_x="2560", image_size_y="1440", fov="90", sensor_tick="0.05")
        self.lidar = actor(4, "sensor.lidar.ray_cast", self.ego)
        self.collision = actor(5, "sensor.other.collision", self.ego)
        self.actors = ActorList([self.ego, self.camera, self.lidar, self.collision])
        self.world.get_actor = lambda identity: next((a for a in self.actors if a.id == identity), None)
        self.world.get_actors = lambda: self.actors
        self.world.get_settings = lambda: NS(synchronous_mode=False)
        self.client = NS(get_world=lambda: self.world)
        self.addCleanup(patch.stopall)
        patch.object(gateway, "_client", return_value=self.client).start()
        patch.dict(gateway.os.environ, {"AISTAR_RESUME_SESSION_FILE": "", "AISTAR_DATA_DIR": ""}).start()
        self.config = {"camera": {"enabled": True}, "lidar": {"enabled": True}}
        self.stream = {"preset": "2k", "width": 2560, "height": 1440, "fps": 20, "fov": 90, "quality": 90}
        self.status = {"connected": True, "ego": {"id": 1}, "camera_geometry": {"camera_id": 3},
                       "platform": {"data_file": str(self.root / "backend/data/platform_state.json")},
                       "operation": None, "operation_queue": {"current": None, "waiting": [], "pending_count": 0},
                       "ai_loop": {"enabled": False}, "autopilot_enabled": False, "safety": {"emergency_stop": False}}
        self.session = {"engine": "carla", "schemaVersion": "1.0", "gatewayId": "example",
                        "source": {"worldId": str(self.world.id), "egoId": 1, "cameraId": 3}, "connected": True,
                        "sensors": [{"kind": "camera", "sensorId": 3, "parentId": 1},
                                    {"kind": "lidar", "sensorId": 4, "parentId": 1}],
                        "capabilities": {"observe": True, "runLifecycle": False, "synchronousStep": False, "algorithmExecution": False}}
        self.state = NS(world=self.world, ego=self.ego, camera=self.camera, camera_anchor=None,
                        collision_sensor=self.collision, sensor_actors={"lidar": self.lidar},
                        stream_config=self.stream, sensors=self.config)
        self.checkpoint = SessionCheckpoint(self.path)
        data_file = Path(self.status["platform"]["data_file"])
        data_file.parent.mkdir(parents=True)
        data_file.write_text(json.dumps({"sensors": self.config, "stream_config": self.stream}), encoding="utf-8")

    def test_cold_engine_ignores_old_world_only_when_clean(self):
        self.checkpoint.update(self.state)
        self.world.id = 21
        with self.assertRaisesRegex(RuntimeError, "Actors without"):
            gateway.choose_manifest(self.root, self.run)
        self.actors.clear()
        self.actors.append(actor(2, "traffic.traffic_light"))
        self.assertIsNone(gateway.choose_manifest(self.root, self.run))
        env = gateway.gateway_environment(self.root, "key", None)
        self.assertEqual((env["AISTAR_AUTO_START_CARLA"], env["AISTAR_RESUME_SESSION_FILE"]), ("1", ""))

    def test_exact_manifest_frozen_and_accepted_by_existing_gateway_resolver(self):
        self.checkpoint.update(self.state)
        first = self.path.read_bytes()
        with patch("infrastructure.carla.existing_session.save_manifest") as publish:
            self.checkpoint.update(self.state)
            publish.assert_not_called()
        self.assertEqual(gateway.choose_manifest(self.root, self.run, self.session), self.path)
        self.assertTrue(gateway.same_source(self.session, self.path))
        manifest = json.loads(first)
        self.assertEqual(manifest["world_id"], self.world.id)
        recovered = resolve_existing_session(self.world, manifest, sensor_configs=self.config, stream_config=self.stream)
        self.assertIs(recovered["collision"], self.collision)
        env = gateway.gateway_environment(self.root, "key", self.path)
        self.assertEqual((env["AISTAR_AUTO_CONNECT_CARLA"], env["AISTAR_RESUME_SESSION_FILE"]), ("0", str(self.path)))
        self.session["sensors"][1]["sensorId"] = 123
        self.assertFalse(gateway.same_source(self.session, self.path))
        self.camera.attributes["image_size_x"] = "1280"
        with self.assertRaisesRegex(RuntimeError, "Actors without"):
            gateway.choose_manifest(self.root, self.run)
        self.assertEqual(self.path.read_bytes(), first)

    def test_atomic_checkpoint_ignores_incomplete_and_follows_new_camera(self):
        self.checkpoint.update(self.state)
        first = self.path.read_bytes()
        self.state.sensor_actors = {}
        with self.assertRaisesRegex(ValueError, "missing"):
            self.checkpoint.update(self.state)
        self.assertEqual(self.path.read_bytes(), first)
        self.state.sensor_actors = {"lidar": self.lidar}
        self.camera.id = 66
        self.checkpoint.update(self.state)
        self.assertEqual(json.loads(self.path.read_text())["camera"]["id"], 66)

    def test_spectator_only_restarts_with_same_owned_anchor_and_camera(self):
        self.actors[:] = [self.anchor, self.camera]
        self.camera.parent = self.anchor
        self.state.ego = self.state.collision_sensor = None
        self.state.camera_anchor, self.state.sensor_actors = self.anchor, {}
        self.checkpoint.update(self.state)
        manifest = json.loads(self.path.read_text())
        self.session.update(connected=False, sensors=[])
        self.session["source"]["egoId"] = None
        self.assertEqual(gateway.choose_manifest(self.root, self.run, self.session), self.path)
        self.assertEqual(manifest["camera_anchor"]["id"], 29)
        recovered = resolve_existing_session(self.world, manifest, sensor_configs=self.config, stream_config=self.stream)
        self.assertIsNone(recovered["ego"])
        self.assertIs(recovered["camera_anchor"], self.anchor)
        manifest["collision"] = {"id": self.collision.id}
        with self.assertRaisesRegex(ValueError, "Spectator"):
            resolve_existing_session(self.world, manifest, sensor_configs=self.config, stream_config=self.stream)

    def test_observer_requires_exact_project_source_and_no_inflight_controls(self):
        check = lambda st: gateway.legacy_recoverable(self.session, st, self.root, 22, 22)
        self.assertTrue(check(self.status))
        for field, invalid in [("operation", {"status": "running"}), ("platform", {"data_file": "unknown"}),
                               ("ai_loop", {"enabled": True}), ("safety", {"emergency_stop": True}),
                               ("operation_queue", {}), ("autopilot_enabled", True), ("ego", {"id": 44})]:
            self.assertFalse(check({**self.status, field: invalid}))
        self.assertFalse(gateway.legacy_recoverable(self.session, self.status, self.root, 22, 33))
        self.assertFalse(gateway.gateway_ready(self.session))
        self.session["capabilities"].update(runLifecycle=True, synchronousStep=True)
        self.assertTrue(gateway.gateway_ready(self.session))
        self.assertFalse(check(self.status))

    def test_foreign_sync_owner_and_unidentified_collision_sensor_are_preserved(self):
        with self.assertRaisesRegex(RuntimeError, "collision listener"):
            gateway.choose_manifest(self.root, self.run, self.session)
        self.world.get_settings = lambda: NS(synchronous_mode=True)
        with self.assertRaisesRegex(RuntimeError, "synchronous owner"):
            gateway.choose_manifest(self.root, self.run)
        self.assertFalse(self.path.exists())

    def test_engine_executable_layout_and_rpc_probe(self):
        engine = self.root / "WindowsNoEditor/CarlaUE4.exe"
        engine.parent.mkdir()
        engine.touch()
        argv = gateway.engine_command(self.root)
        self.assertEqual(argv[0], str(engine))
        self.assertIn("-quality-level=Epic", argv)
        self.assertTrue(gateway.engine_ready())
        with patch.object(gateway, "_client", side_effect=RuntimeError("RPC timeout")):
            self.assertFalse(gateway.engine_ready())
