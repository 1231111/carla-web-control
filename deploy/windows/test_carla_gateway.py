"""Exercise startup and scene handoff without starting or mutating a real world."""
import json
from io import StringIO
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
import carla_version_switch as versions
import platform_services
import exam_services as batch_exam_services
import launcher_runtime as batch_runtime


class BatchCarlaHelperTests(TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()
        self.state = self.root / "runtime"
        self.base_python = self.root / "venv/Scripts/python.exe"
        self.original_path = sys.path[:]
        self.addCleanup(lambda: sys.path.__setitem__(slice(None), self.original_path))

    def package(self, family="1.0"):
        package = self.root / ("Carla-1.0-Win64-Shipping" if family == "1.0" else "WindowsNoEditor")
        dist = package / "PythonAPI/carla/dist"
        dist.mkdir(parents=True)
        (package / ("CarlaUnreal.exe" if family == "1.0" else "CarlaUE4.exe")).touch()
        release = "1.0.0" if family == "1.0" else "0.9.16"
        tag = f"cp{sys.version_info.major}{sys.version_info.minor}"
        wheel = dist / f"carla-{release}-{tag}-{tag}-{config.sysconfig.get_platform().replace('-', '_')}.whl"
        wheel.touch()
        return package, wheel, release

    def isolated(self, family="1.0"):
        python = gateway.client_python(self.state, family)
        python.parent.mkdir(parents=True, exist_ok=True)
        python.touch()
        return python

    def descriptor_config(self, family="1.0"):
        return {"root": str(self.root), "state": str(self.state), "version": family,
                "serverPython": str(self.base_python),
                "clientPython": str(gateway.client_python(self.state, family)),
                "selectedRoot": str(self.root / "CARLA package")}

    def test_exam_descriptor_is_public_scoped_and_atomically_written_without_native_or_process_access(self):
        secret = "execution-fixture-must-stay-in-memory-" * 65
        consumers = {"AW_HIL_EXAM_ARCHIVE_TOKEN_FILE": str(self.state / "archive-writer.token"),
                     "AW_HIL_EXAM_SHADOW_TOKEN_FILE": str(self.state / "shadow.token"),
                     "AW_HIL_LOCAL_EXAM_REVISION": "b" * 64}
        config_value = self.descriptor_config()
        original = json.loads(json.dumps(config_value))
        with patch.object(batch_exam_services, "_execution_key", return_value=secret), \
                patch.object(batch_exam_services, "consumer_environment", return_value=consumers) as consume, \
                patch.object(gateway, "choose_manifest", side_effect=AssertionError("Exam must not observe/adopt actors")), \
                patch.object(gateway.subprocess, "Popen", side_effect=AssertionError("BAT owns service start")), \
                patch.object(gateway.subprocess, "run", side_effect=AssertionError("Descriptor must not run probes")), \
                patch.object(batch_runtime, "spawn_service", side_effect=AssertionError("BAT owns service start")), \
                patch.dict(os.environ, {"AISTAR_DATA_DIR": str(self.root / "external data"), "PYTHONPATH": "must-not-inherit"}):
            path = gateway.write_batch_descriptor(self.root, self.base_python, self.state, config_value)
            first = path.read_bytes()
            self.assertEqual(gateway.write_batch_descriptor(self.root, self.base_python, self.state, config_value), path)
        value = json.loads(first)
        self.assertEqual(first, path.read_bytes())
        self.assertEqual(config_value, original)
        self.assertEqual(path, self.state / "batch-launch/gateway.json")
        consume.assert_called_with("gateway", self.state)
        self.assertEqual(value["python"], config_value["clientPython"])
        self.assertEqual(value["project"], str(self.root / "modules/simulation/services/simulation-service"))
        self.assertEqual(value["argv"], ["-u", str(self.root / "modules/simulation/services/simulation-service/main.py")])
        environment = value["environment"]
        self.assertNotIn(secret, first.decode("utf8"))
        self.assertNotIn("AW_HIL_CARLA_EXECUTION_KEY", environment)
        self.assertEqual(value["secretEnvironmentFiles"], {"AW_HIL_CARLA_EXECUTION_KEY": str(self.state / "execution-key.txt")})
        self.assertEqual(environment["AISTAR_AUTO_START_CARLA"], "0")
        self.assertEqual(environment["AISTAR_AUTO_CONNECT_CARLA"], "0")
        self.assertEqual(environment["AISTAR_RESUME_SESSION_FILE"], "")
        self.assertEqual(environment["AISTAR_ENABLE_RUN_EXECUTION"], "1")
        self.assertEqual(environment["AISTAR_DATA_DIR"], str(self.root / "external data"))
        self.assertEqual(environment["AISTAR_SESSION_CHECKPOINT_FILE"], str(self.state / "session-resume.json"))
        self.assertEqual(environment["PYTHONPATH"].split(os.pathsep), [
            str(gateway.client_site(gateway.client_python(self.state, "1.0"))), str(gateway.client_site(self.base_python))])
        self.assertEqual(environment["AW_HIL_EXAM_ARCHIVE_TOKEN_FILE"], consumers["AW_HIL_EXAM_ARCHIVE_TOKEN_FILE"])
        self.assertEqual(environment["PYTHONNOUSERSITE"], "1")
        self.assertFalse(value["productionAccepted"])
        self.assertFalse(list(path.parent.glob("*.pending")))

    def test_workstation_descriptor_uses_validated_manifest_and_preserves_prior_on_rejection(self):
        config_value = self.descriptor_config("0.9")
        manifest = self.state / "session-resume.json"
        with patch.object(batch_exam_services, "_execution_key", return_value="x" * 64), \
                patch.object(batch_exam_services, "consumer_environment", return_value={}), \
                patch.object(gateway, "choose_manifest", return_value=manifest) as choose, \
                patch.dict(os.environ, {"AISTAR_DATA_DIR": ""}):
            path = gateway.write_batch_descriptor(self.root, self.base_python, self.state, config_value, exam_mode=False)
            first = path.read_bytes()
            choose.assert_called_once_with(self.root, self.state, version="0.9")
            value = json.loads(first)
            self.assertEqual(value["environment"]["AISTAR_RESUME_SESSION_FILE"], str(manifest))
            self.assertEqual(value["environment"]["AISTAR_AUTO_START_CARLA"], "0")
            self.assertEqual(value["environment"]["AISTAR_AUTO_CONNECT_CARLA"], "0")
            self.assertEqual(value["environment"]["AISTAR_DATA_DIR"], str(self.root / "modules/simulation/services/simulation-service/data"))
            with patch.object(gateway, "choose_manifest", side_effect=RuntimeError("native handoff unknown")):
                with self.assertRaisesRegex(RuntimeError, "native handoff unknown"):
                    gateway.write_batch_descriptor(self.root, self.base_python, self.state, config_value, exam_mode=False)
            self.assertEqual(path.read_bytes(), first)

    def test_gateway_descriptor_rejects_detached_configuration_before_key_or_launch_export(self):
        original = self.descriptor_config()
        for changes in ({"root": str(self.root / "other")}, {"state": str(self.state / "other")},
                        {"clientPython": str(self.base_python)}, {"version": "unsupported"},
                        {"serverPython": str(self.root / "other-python.exe")}, {"serverPython": ""}):
            with self.subTest(changes=changes), patch.object(batch_exam_services, "_execution_key") as key, \
                    patch.object(batch_exam_services, "consumer_environment") as consumer:
                with self.assertRaises(ValueError):
                    gateway.write_batch_descriptor(self.root, self.base_python, self.state, {**original, **changes})
                key.assert_not_called()
                consumer.assert_not_called()
        self.assertFalse((self.state / "batch-launch/gateway.json").exists())

    def test_missing_or_invalid_descriptor_key_never_provisions_or_replaces_existing_inputs(self):
        destination = self.state / "batch-launch/gateway.json"
        with patch.object(batch_runtime, "execution_key", side_effect=AssertionError("No credential provisioning")), \
                patch.object(batch_exam_services, "consumer_environment") as consumer:
            with self.assertRaises(FileNotFoundError):
                gateway.write_batch_descriptor(self.root, self.base_python, self.state, self.descriptor_config())
            self.assertFalse(self.state.exists())
            destination.parent.mkdir(parents=True)
            destination.write_bytes(b'{"prior":"preserve"}')
            credential = self.state / "execution-key.txt"
            credential.write_bytes(b"invalid-key")
            with self.assertRaises(ValueError):
                gateway.write_batch_descriptor(self.root, self.base_python, self.state, self.descriptor_config())
            self.assertEqual(credential.read_bytes(), b"invalid-key")
            self.assertEqual(destination.read_bytes(), b'{"prior":"preserve"}')
            consumer.assert_not_called()

    def test_prepare_reuses_exact_sdk_and_keeps_existing_client_path_without_starting_service(self):
        package, wheel, release = self.package()
        isolated = self.isolated()
        with patch.object(gateway, "installed_carla_version", return_value=release) as installed, \
                patch.object(gateway.subprocess, "run") as run, patch.object(platform_services, "pip_install") as pip:
            self.assertEqual(gateway.prepare_client(self.base_python, package, self.state, "1.0", full=False), isolated)
        installed.assert_called_once_with(isolated)
        run.assert_not_called()
        pip.assert_not_called()
        self.assertEqual(sys.path[0], str(isolated.parents[1] / "Lib/site-packages"))

    def test_prepare_creates_only_venv_installs_release_and_full_dependencies_then_rechecks(self):
        package, wheel, release = self.package("0.9")
        isolated = gateway.client_python(self.state, "0.9")
        with patch.object(gateway, "installed_carla_version", side_effect=["1.0.0", release]) as installed, \
                patch.object(gateway.subprocess, "run", side_effect=[NS(returncode=0), NS(returncode=1)]) as run, \
                patch.object(platform_services, "pip_install") as pip, \
                patch.object(platform_services, "check_requirements") as check:
            self.assertEqual(gateway.prepare_client(self.base_python, package, self.state, "0.9.16"), isolated)
        self.assertEqual(installed.call_count, 2)
        self.assertEqual(run.call_args_list[0].args[0], [str(self.base_python), "-m", "venv", str(isolated.parents[1])])
        self.assertEqual(run.call_args_list[1].args[0][0:2], [str(self.base_python), "-c"])
        self.assertIn("from pydantic import field_validator", run.call_args_list[1].args[0][2])
        self.assertEqual(pip.call_args_list[0].args, (isolated, "--no-deps", str(wheel)))
        requirements = gateway.ROOT / "deploy/windows/requirements.txt"
        check.assert_called_once_with(requirements)
        self.assertEqual(pip.call_args_list[1].args, (self.base_python, "-r", str(requirements)))

    def test_prepare_rejects_missing_wheel_and_failed_exact_install_verification(self):
        with patch.object(gateway.subprocess, "run") as run:
            with self.assertRaisesRegex(RuntimeError, "SDK wheel"):
                gateway.prepare_client(self.base_python, self.root, self.state, "1.0", full=False)
        run.assert_not_called()
        package, _, _ = self.package()
        self.isolated()
        with patch.object(gateway, "installed_carla_version", return_value="0.9.16"), \
                patch.object(platform_services, "pip_install") as pip:
            with self.assertRaisesRegex(RuntimeError, "Could not verify"):
                gateway.prepare_client(self.base_python, package, self.state, "1.0", full=False)
        self.assertEqual(pip.call_count, 1)

    def test_batch_configuration_uses_readonly_existing_family_selector_and_public_render_metadata(self):
        package, wheel, release = self.package("0.9")
        with patch.object(versions, "select_version", return_value="0.9") as select, \
                patch.object(gateway, "resolve_carla_root", return_value=package), \
                patch.dict(os.environ, {"AW_HIL_CARLA_EXECUTION_KEY": "must-not-leak", "CARLA_RENDER_PROFILE": "high",
                                        "CARLA_RENDER_RES": "1600x900", "CARLA_RENDER_FPS": "20", "CARLA_ENGINE_LOG": "0"}):
            value = gateway.batch_configuration(self.root, self.state, None)
        select.assert_called_once_with(self.state, requested=None, switch=False)
        self.assertEqual(value["version"], "0.9")
        self.assertEqual(value["sdkVersion"], release)
        self.assertEqual(value["sdkWheel"], str(wheel))
        self.assertEqual(value["engineCwd"], str(package))
        self.assertEqual(value["clientPython"], str(gateway.client_python(self.state, "0.9")))
        self.assertIn("-ResX=1600", value["engineArgs"])
        self.assertIn("-quality-level=High", value["engineArgs"])
        self.assertEqual(value["renderProfile"]["fps"], 20)
        self.assertEqual(value["engineCommand"], [value["engineExe"], *value["engineArgs"]])
        self.assertEqual(value["engineArguments"], gateway.subprocess.list2cmdline(value["engineArgs"]))
        self.assertNotIn("must-not-leak", json.dumps(value))
        self.assertFalse(self.state.exists())

    def test_batch_configuration_does_not_override_running_family_or_accept_wrong_package(self):
        with patch.object(versions, "select_version", side_effect=RuntimeError("running family differs")) as select:
            with self.assertRaisesRegex(RuntimeError, "running family differs"):
                gateway.batch_configuration(self.root, self.state, "0.9.16")
        select.assert_called_once_with(self.state, requested="0.9", switch=False)
        package, _, _ = self.package("0.9")
        with patch.object(versions, "select_version", return_value="1.0"), \
                patch.object(gateway, "resolve_carla_root", return_value=package):
            with self.assertRaisesRegex(RuntimeError, "requires CarlaUnreal.exe"):
                gateway.batch_configuration(self.root, self.state, "1.0")

    def run_probe_script(self, family, *, server=None, sync=False, changed=False):
        sdk = "1.0.0" if family == "1.0" else "0.9.16"
        worlds = [NS(id=18446744073709551000, get_settings=lambda: NS(synchronous_mode=sync),
                     get_actors=lambda: [NS(), NS()])]
        client = NS(set_timeout=lambda value: None, get_client_version=lambda: sdk,
                    get_server_version=lambda: server or sdk, get_world=lambda: worlds[0])
        if changed:
            calls = iter([worlds[0], NS(id=22)])
            client.get_world = lambda: next(calls)
        output = StringIO()
        module = NS(Client=lambda host, port: client)
        with patch.dict(sys.modules, {"carla": module}), patch.object(sys, "argv", ["-c", family]), \
                patch.object(sys, "stdout", output):
            exec(gateway._NATIVE_PROBE, {})
        return NS(returncode=0, stdout=output.getvalue())

    def test_probe_single_isolated_python_readonly_script_records_current_world_for_both_families(self):
        for family in ("1.0", "0.9"):
            with self.subTest(family=family):
                python = self.isolated(family)
                # The fake native objects intentionally expose no tick/spawn/apply settings methods.
                with patch.object(gateway.subprocess, "run", side_effect=lambda *a, **k: self.run_probe_script(family)) as run:
                    value = gateway.probe_native(self.state, family)
                run.assert_called_once()
                self.assertEqual(run.call_args.args[0], [str(python), "-I", "-c", gateway._NATIVE_PROBE, family])
                self.assertEqual(value["worldId"], "18446744073709551000")
                self.assertEqual(value["actorCount"], 2)
                self.assertTrue(value["async"])
                self.assertEqual(json.loads((self.state / "carla-native-probe.json").read_bytes()), value)

    def test_probe_native_mismatch_or_world_change_has_no_success_receipt(self):
        for options in ({"server": "0.9.16"}, {"changed": True}):
            with self.subTest(options=options):
                with self.assertRaises(RuntimeError):
                    self.run_probe_script("1.0", **options)
        self.isolated()
        destination = self.state / "carla-native-probe.json"
        destination.write_text('{"ready":true,"worldId":"old"}')
        for result in (NS(returncode=1, stdout=""), NS(returncode=0, stdout="not json")):
            with self.subTest(result=result), patch.object(gateway.subprocess, "run", return_value=result):
                with self.assertRaisesRegex(RuntimeError, "No world settings or actors changed"):
                    gateway.probe_native(self.state, "1.0")
                record = json.loads(destination.read_bytes())
                self.assertFalse(record["ready"])
                self.assertNotIn("worldId", record)

    def test_probe_retains_synchronous_owner_and_rejects_extra_or_invalid_metadata(self):
        self.isolated()
        with patch.object(gateway.subprocess, "run", return_value=self.run_probe_script("1.0", sync=True)):
            value = gateway.probe_native(self.state, "1.0")
        self.assertTrue(value["synchronousMode"])
        self.assertFalse(value["async"])
        for patch_data in ({"actorCount": True}, {"worldId": "-1"}, {"extra": "not-public"}, {"async": True}):
            invalid = {**value, **patch_data}
            with self.subTest(patch_data=patch_data), patch.object(gateway.subprocess, "run", return_value=NS(
                    returncode=0, stdout=json.dumps(invalid))):
                with self.assertRaises(RuntimeError):
                    gateway.probe_native(self.state, "1.0")
                record = json.loads((self.state / "carla-native-probe.json").read_bytes())
                self.assertFalse(record["ready"])
                self.assertNotIn("extra", record)

    def test_probe_missing_interpreter_fails_before_any_subprocess_or_world_access(self):
        with patch.object(gateway.subprocess, "run") as run:
            with self.assertRaises(RuntimeError):
                gateway.probe_native(self.state, "1.0")
        run.assert_not_called()
        self.assertFalse(json.loads((self.state / "carla-native-probe.json").read_bytes())["ready"])

    def test_check_probe_never_creates_or_replaces_diagnostic_records_on_success_or_failure(self):
        with patch.object(gateway.subprocess, "run") as run:
            with self.assertRaises(RuntimeError):
                gateway.probe_native(self.state, "1.0", persist=False)
            self.assertFalse(self.state.exists())
            run.assert_not_called()
        self.isolated()
        destination = self.state / "carla-native-probe.json"
        with patch.object(gateway.subprocess, "run", return_value=self.run_probe_script("1.0")):
            value = gateway.probe_native(self.state, "1.0", persist=False)
        self.assertTrue(value["ready"])
        self.assertFalse(destination.exists())
        destination.write_bytes(b'{"prior":"preserve"}')
        for result in (self.run_probe_script("1.0"), NS(returncode=1, stdout=""),
                       NS(returncode=0, stdout="not json")):
            with self.subTest(returncode=result.returncode, stdout=result.stdout), \
                    patch.object(gateway.subprocess, "run", return_value=result):
                if result.returncode == 0 and result.stdout != "not json":
                    self.assertTrue(gateway.probe_native(self.state, "1.0", persist=False)["ready"])
                else:
                    with self.assertRaises(RuntimeError):
                        gateway.probe_native(self.state, "1.0", persist=False)
                self.assertEqual(destination.read_bytes(), b'{"prior":"preserve"}')
        with self.assertRaises(ValueError):
            gateway.probe_native(self.state, "1.0", persist="false")
        self.assertEqual(destination.read_bytes(), b'{"prior":"preserve"}')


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
