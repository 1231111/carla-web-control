"""Exercise startup and scene handoff without starting or mutating a real world."""
import json
import os
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from types import SimpleNamespace as NS
from unittest import TestCase
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent))
import carla_gateway as gateway
from infrastructure.carla.existing_session import SessionCheckpoint, resolve_existing_session
from shared import config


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
                       "platform": {"data_file": str(self.root / "modules/simulation/services/simulation-service/data/platform_state.json")},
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

    def test_checkpoint_tracks_a_stop_and_explicit_release_on_the_same_ego(self):
        self.checkpoint.update(self.state)
        self.state.emergency_stop_active = True
        self.state.emergency_stop_reason = "collision"
        self.state.emergency_stop_actor = 17
        self.checkpoint.update(self.state)
        manifest = json.loads(self.path.read_bytes())
        self.assertEqual(manifest["safety_stop"], {"reason": "collision", "actor_id": 17})
        manifest["safety_stop"]["actor_id"] = False
        with self.assertRaisesRegex(ValueError, "safety stop"):
            resolve_existing_session(self.world, manifest, sensor_configs=self.config, stream_config=self.stream)
        self.state.emergency_stop_active = False
        self.checkpoint.update(self.state)
        self.assertNotIn("safety_stop", json.loads(self.path.read_bytes()))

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
        for old in ("services/simulation-service/data", "backend/data"):
            self.assertFalse(check({**self.status, "platform": {
                "data_file": str(self.root / old / "platform_state.json")}}))
        for field, invalid in [("operation", {"status": "running"}), ("platform", {"data_file": "unknown"}),
                               ("ai_loop", {"enabled": True}), ("safety", {"emergency_stop": True}),
                               ("operation_queue", {}), ("autopilot_enabled", True), ("ego", {"id": 44})]:
            self.assertFalse(check({**self.status, field: invalid}))
        self.assertFalse(gateway.legacy_recoverable(self.session, self.status, self.root, 22, 33))
        self.assertFalse(gateway.gateway_ready(self.session))
        self.session["capabilities"].update(runLifecycle=True, synchronousStep=True)
        self.assertTrue(gateway.gateway_ready(self.session))
        self.assertFalse(check(self.status))

    def test_explicit_data_root_is_used_for_handoff_and_gateway_identity(self):
        external = self.root / "explicit-state"
        external.mkdir()
        source = Path(self.status["platform"]["data_file"])
        destination = external / "platform_state.json"
        destination.write_bytes(source.read_bytes())
        source.unlink()
        self.status["platform"]["data_file"] = str(destination)
        self.checkpoint.update(self.state)
        with patch.dict(os.environ, {"AISTAR_DATA_DIR": str(external)}):
            self.assertEqual(gateway.gateway_data_dir(self.root), external.resolve())
            self.assertTrue(gateway.legacy_recoverable(self.session, self.status, self.root, 22, 22))
            self.assertEqual(gateway.choose_manifest(self.root, self.run, self.session), self.path)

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
        # Windows may hand back an 8.3 short path for the temp directory, so compare
        # resolved paths rather than the literal string.
        self.assertEqual(Path(argv[0]).resolve(), engine.resolve())
        # The quality level comes from the configured default profile, not a literal.
        self.assertIn(f"-quality-level={gateway.render_profile().quality_level}", argv)
        self.assertTrue(gateway.engine_ready())
        with patch.object(gateway, "_client", side_effect=RuntimeError("RPC timeout")):
            self.assertFalse(gateway.engine_ready())

    def test_engine_executable_layout_for_carla_1_0(self):
        # CARLA 1.0 extracts to Carla-1.0-Win64-Shipping and ships CarlaUnreal.exe;
        # CARLA_ROOT may point at the package folder itself or at its parent.
        package = self.root / "Carla-1.0-Win64-Shipping"
        package.mkdir()
        (package / "CarlaUnreal.exe").touch()
        for root in (self.root, package):
            argv = gateway.engine_command(root)
            self.assertEqual(Path(argv[0]).name, "CarlaUnreal.exe")
            self.assertTrue(Path(argv[0]).is_file())
            self.assertIn(f"-quality-level={gateway.render_profile().quality_level}", argv)

    def test_missing_engine_names_the_expected_executable(self):
        with self.assertRaisesRegex(RuntimeError, "CarlaUnreal.exe"):
            gateway.engine_command(self.root)

    def test_discovery_groups_deployments_by_binary_and_packaged_client(self):
        current = self.root / config.PACKAGE_1_0
        previous = self.root / "CARLA_0.9.16" / "WindowsNoEditor"
        for package, name, version in [(previous, "CarlaUE4.exe", "0.9.16"), (current, "CarlaUnreal.exe", "1.0")]:
            dist = package / "PythonAPI/carla/dist"
            dist.mkdir(parents=True)
            (package / name).touch()
            tag = f"cp{sys.version_info.major}{sys.version_info.minor}"
            platform_tag = config.sysconfig.get_platform().replace("-", "_")
            (dist / f"carla-{version}-{tag}-{tag}-{platform_tag}.whl").touch()
        with patch.dict(os.environ, {}, clear=True), patch.object(
            config, "windows_install_candidates", return_value=[previous.parent, current]
        ):
            self.assertEqual(config.discover_carla_installations(), {"0.9": previous.resolve(), "1.0": current.resolve()})
            self.assertEqual(config.resolve_carla_root(), current.resolve())
            self.assertEqual(config.resolve_carla_root(version="0.9"), previous.resolve())
            (current / "CarlaUnreal.exe").unlink()
            self.assertNotIn("1.0", config.discover_carla_installations())
            self.assertNotEqual(config.resolve_carla_root(), previous.resolve())
            with patch.dict(os.environ, {"CARLA_ROOT": str(previous.parent)}):
                self.assertEqual(config.resolve_carla_root(), previous.resolve())

    def test_selected_version_and_rpc_use_the_requested_family(self):
        self.assertEqual(config.selected_carla_version(self.root), "1.0")
        (self.root / "carla-version.json").write_text('{"version":"0.9"}')
        self.assertEqual(config.selected_carla_version(self.root), "0.9")
        self.client.get_server_version = lambda: "0.9.16"
        self.client.get_client_version = lambda: "0.9.16"
        self.assertTrue(gateway.engine_ready("0.9"))
        self.assertFalse(gateway.engine_ready("1.0"))
        self.client.get_server_version = lambda: "0.9.15"
        self.assertFalse(gateway.engine_ready("0.9"))
        self.client.get_client_version = lambda: "1.0"
        self.assertFalse(gateway.engine_ready("0.9"))

    def test_render_profile_drives_engine_quality_and_resolution(self):
        package = self.root / "Carla-1.0-Win64-Shipping"
        package.mkdir()
        (package / "CarlaUnreal.exe").touch()

        def argv(**env):
            # Force the log switch to a known value first: the default must stay off
            # (it opens a blank console window and writes nothing on shipping builds).
            with patch.dict(os.environ, {"CARLA_ENGINE_LOG": "0", **env}, clear=False):
                return gateway.engine_command(package)

        # No override: whatever DEFAULT_RENDER_PROFILE currently is, the command must
        # match it exactly (medium is the shipped default after the 2026-12-05 OOM).
        default_profile = gateway.render_profile()
        default = argv()
        self.assertIn(f"-quality-level={default_profile.quality_level}", default)
        self.assertIn(f"-ResX={default_profile.width}", default)
        self.assertIn(f"-ResY={default_profile.height}", default)

        medium = argv(CARLA_RENDER_PROFILE="medium")
        self.assertIn("-quality-level=Medium", medium)
        self.assertIn("-ResX=960", medium)
        self.assertIn("-ResY=540", medium)

        # -log only opens a blank ConsoleWindowClass window on shipping builds and
        # leaves carla.log at 0 bytes (measured 2026-12-06), so it is opt-in.
        self.assertNotIn("-log", default)
        self.assertIn("-log", argv(CARLA_ENGINE_LOG="1"))

        # 档位只改一组默认值，单项覆盖不应被档位反过来覆盖。
        override = argv(CARLA_RENDER_PROFILE="low", CARLA_QUALITY_LEVEL="high", CARLA_RENDER_RES="1920x1080",
                        CARLA_RENDER_FPS="15")
        self.assertIn("-quality-level=High", override)
        self.assertIn("-ResX=1920", override)
        self.assertIn("-ResY=1080", override)
        self.assertIn("-fps=15", override)

    def test_invalid_render_profile_is_rejected_instead_of_silently_downgraded(self):
        package = self.root / "Carla-1.0-Win64-Shipping"
        package.mkdir()
        (package / "CarlaUnreal.exe").touch()
        for env in ({"CARLA_RENDER_PROFILE": "ultra"}, {"CARLA_QUALITY_LEVEL": "Ultra"},
                    {"CARLA_RENDER_RES": "1600"}, {"CARLA_RENDER_FPS": "0"}):
            with self.subTest(env=env), patch.dict(os.environ, env, clear=False):
                with self.assertRaises(ValueError):
                    gateway.engine_command(package)

    def test_gateway_environment_inherits_render_profile_for_engine_restarts(self):
        with patch.dict(os.environ, {"CARLA_RENDER_PROFILE": "medium", "CARLA_RENDER_RES": "1024x600"},
                        clear=False):
            env = gateway.gateway_environment(self.root, "key", None)
        self.assertEqual(env["CARLA_RENDER_PROFILE"], "medium")
        self.assertEqual(env["CARLA_RENDER_RES"], "1024x600")
