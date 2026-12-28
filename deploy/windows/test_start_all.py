import json
import os
from pathlib import Path
import subprocess
import tempfile
import unittest
from contextlib import ExitStack
from urllib.error import HTTPError
from unittest.mock import patch

import start_all as app


class PackagedClients(unittest.TestCase):
    def test_wheel_requires_target_version_interpreter_and_platform(self):
        with tempfile.TemporaryDirectory() as directory:
            package = Path(directory)
            dist = package / "PythonAPI/carla/dist"
            dist.mkdir(parents=True)
            tag = "cp" + "".join(map(str, app.sys.version_info[:2]))
            platform_tag = app.sysconfig.get_platform().replace("-", "_")
            for wheel in [f"carla-0.9.16-{tag}-{tag}-{platform_tag}.whl", "carla-1.0-cp310-cp310-win_amd64.whl",
                          f"carla-1.0-{tag}-{tag}-manylinux_fake.whl"]:
                (dist / wheel).touch()
            self.assertIsNone(app.carla_client_wheel(package, "1.0"))
            expected = dist / f"carla-1.0-{tag}-{tag}-{platform_tag}.whl"
            expected.touch()
            self.assertEqual(app.carla_client_wheel(package, "1.0"), expected)
            self.assertTrue(app.carla_client_wheel(package, "0.9").name.startswith("carla-0.9.16"))


class VersionChoiceTests(unittest.TestCase):
    def test_normalize_aliases_and_chinese_error(self):
        for value, family in (("1", "1.0"), ("1.0", "1.0"), ("2", "0.9"), ("0.9", "0.9"), ("0.9.16", "0.9")):
            self.assertEqual(app.normalize_carla_version(value), family)
        with self.assertRaisesRegex(RuntimeError, "可选 1.*或 2"):
            app.normalize_carla_version("0.10")

    def test_prompt_default_choice_and_retry(self):
        installed = {"1.0": Path("D:/CARLA/Carla-1.0"), "0.9": Path("D:/CARLA/CARLA_0.9.16")}
        self.assertEqual(app.prompt_carla_version(lambda _: "", installed), "1.0")
        self.assertEqual(app.prompt_carla_version(lambda _: "2", installed), "0.9")
        answers = iter(["x", "1"])
        self.assertEqual(app.prompt_carla_version(lambda _: next(answers), installed), "1.0")
        def eof(_):
            raise EOFError
        self.assertEqual(app.prompt_carla_version(eof, installed), "1.0")

    def test_cli_and_env_skip_prompt_default_follows_existing(self):
        def forbidden(_):
            raise AssertionError("不应弹选择")
        self.assertEqual(app.resolve_requested_version("0.9.16", {}, True, forbidden), ("0.9", True))
        self.assertEqual(app.resolve_requested_version(None, {"CARLA_VERSION": "2"}, True, forbidden), ("0.9", True))
        self.assertEqual(app.resolve_requested_version("1.0", {"CARLA_VERSION": "0.9.16"}, True, forbidden), ("1.0", True))
        self.assertEqual(app.resolve_requested_version(None, {}, False, forbidden), (None, False))
        with self.assertRaisesRegex(RuntimeError, "环境变量 CARLA_VERSION无效"):
            app.resolve_requested_version(None, {"CARLA_VERSION": "3"}, True, forbidden)

    def test_missing_installation_chinese_error_and_env_apply(self):
        with self.assertRaisesRegex(RuntimeError, "未找到 CARLA 0.9.16 安装包.*CARLA_ROOT_0_9"):
            app.validate_carla_installation("0.9", {"1.0": Path("D:/CARLA/Carla-1.0")})
        env = {}
        app.apply_version_environment("0.9", Path("D:/CARLA/CARLA_0.9.16"), env)
        self.assertEqual(env["CARLA_VERSION"], "0.9.16")
        self.assertEqual(env["CARLA_ROOT"], str(Path("D:/CARLA/CARLA_0.9.16")))
        self.assertEqual(env["CARLA_ROOT_0_9"], str(Path("D:/CARLA/CARLA_0.9.16")))
        self.assertEqual(env["CARLA_PORT"], "2000")


class OneClickTests(unittest.TestCase):
    def setUp(self):
        self.stack = ExitStack()
        self.addCleanup(self.stack.close)
        self.directory = Path(self.stack.enter_context(tempfile.TemporaryDirectory()))
        self.stack.enter_context(patch.dict(os.environ, {"AISTAR_DATA_DIR": ""}))
        self.running = {}
        self.launched = []
        self.session = {"gatewayId": "local-gateway", "connected": True,
                        "source": {"worldId": "42", "egoId": 12, "cameraId": 14}}
        self.python = app.ROOT / ".venv312/Scripts/python.exe"
        self.home = self.directory / "CARLA"
        self.key = "local-test-key" * 3
        self.mock(app.runtime, "execution_key", return_value=self.key)
        ports = {"gateway": 8001, "management": 8000, "workstation": 5173, "scene-editor": 8010, "carla": 2000}
        self.mock(app.runtime, "port_owners", side_effect=lambda port: self.running.get(port, set()))
        def spawn(name, args, cwd, env, log_dir):
            self.launched.append((name, env))
            self.running[ports[name]] = {ports[name]}
            return subprocess.CompletedProcess(args, 0)
        self.mock(app.runtime, "spawn_service", side_effect=spawn)
        def check_ready(name, probe, *args):
            result = probe()
            self.assertTrue(result, name)
            return result
        self.mock(app, "wait_until", side_effect=check_ready)
        self.mock(app, "prepare_carla", return_value=app.client_python(self.directory, "1.0"))
        self.mock(app.gateway, "engine_command", return_value=[str(self.home / "CarlaUnreal.exe")])
        self.mock(app.gateway, "engine_world_id", side_effect=lambda version, **kw: "42" if self.running.get(2000) else None)
        self.mock(app, "gateway_family", return_value="1.0")
        self.mock(app, "gateway_idle", return_value=True)
        self.mock(app, "verify_vehicle")
        self.mock(app.runtime, "get_json", return_value={"serverVersion": "1.0"})
        self.authenticated_session = app.authenticated_session
        self.mock(app, "authenticated_session", side_effect=lambda *args: self.session if self.running.get(8001) == {8001} else None)
        self.mock(app, "gateway_session", return_value=None)
        self.mock(app.gateway, "choose_manifest", return_value=None)
        self.mock(app.platform, "prepare_management")
        self.mock(app.auth_redis, "ensure")
        self.mock(app.auth_redis, "ready", return_value=True)
        self.exam_start = self.mock(app.exam_services, "start", return_value={"ready": True})
        self.mock(app.exam_services, "consumer_environment", return_value={"AW_HIL_LOCAL_EXAM_REVISION": "test-revision"})
        self.mock(app.exam_services, "check", return_value={"services": {role:{"role":role,"port":port,"ready":True}
            for role,port in (("algorithm",18101),("cloud",18102),("archive",18106),("hil",18107))}})
        self.mock(app.platform, "prepare_frontend")
        self.editor_prepare = self.mock(app.scene_editor, "prepare")
        self.mock(app.scene_editor, "ready", side_effect=lambda **kw: self.running.get(8010) == {8010})
        self.mock(app.shutil, "which", return_value=r"C:\Program Files\nodejs\node.exe")
        self.mock(app.platform, "management_ready", side_effect=lambda **kw: self.running.get(8000) == {8000})
        self.mock(app.platform, "frontend_ready", side_effect=lambda: self.running.get(5173) == {5173})
        self.routes = self.mock(app.platform, "startup_route_problem", return_value=None)
        self.browser = self.mock(app.webbrowser, "open")

    def mock(self, obj, name, **kwargs):
        return self.stack.enter_context(patch.object(obj, name, **kwargs))

    def start(self, mode="carla", **options):
        options.setdefault("exam_mode", False)
        app.start(mode, self.python, self.home, self.directory, True, **options)

    def test_cold_start_then_double_click_adds_no_process(self):
        self.start()
        self.start()
        self.assertEqual([name for name, env in self.launched], ["carla", "gateway", "management", "workstation", "scene-editor"])
        envs = dict(self.launched)
        self.assertEqual(envs["gateway"]["AW_HIL_CARLA_EXECUTION_KEY"], envs["management"]["AW_HIL_CARLA_EXECUTION_KEY"])
        self.assertEqual(envs["management"]["AW_HIL_CARLA_GATEWAY_URL"], app.platform.GATEWAY)
        self.assertEqual(envs["gateway"]["AISTAR_SESSION_CHECKPOINT_FILE"], str(self.directory / "session-resume.json"))
        self.assertEqual(envs["gateway"]["CARLA_TM_PORT"], "8100")
        self.assertEqual(Path(envs["gateway"]["AISTAR_DATA_DIR"]),
                         app.ROOT / "modules/simulation/services/simulation-service/data")
        self.assertEqual(Path(envs["gateway"]["PYTHONPATH"].split(os.pathsep)[0]),
                         app.client_site(app.client_python(self.directory, "1.0")))
        self.assertEqual(self.browser.call_args.args, ("http://127.0.0.1:5173/sim-workstation",))

    def test_gateway_uses_module_state_without_copying_old_host_data(self):
        project = self.directory / "checkout"
        old = project / "backend/data/platform_state.json"
        old.parent.mkdir(parents=True)
        old.write_text('{"source":"old-host-fixture"}', encoding="utf-8")
        self.mock(app, "ROOT", new=project)
        self.start()
        data_dir = project / "modules/simulation/services/simulation-service/data"
        self.assertEqual(Path(dict(self.launched)["gateway"]["AISTAR_DATA_DIR"]), data_dir)
        self.assertFalse(data_dir.exists())
        self.assertEqual(old.read_text(encoding="utf-8"), '{"source":"old-host-fixture"}')

    def test_gateway_preserves_explicit_data_directory(self):
        external = self.directory / "explicit-state"
        with patch.dict(os.environ, {"AISTAR_DATA_DIR": str(external)}):
            self.start()
        self.assertEqual(Path(dict(self.launched)["gateway"]["AISTAR_DATA_DIR"]), external.resolve())

    def test_carla_only_does_not_start_management_or_browser(self):
        self.start("carla-only")
        self.assertEqual([name for name, _ in self.launched], ["carla"])
        self.browser.assert_not_called()
        self.editor_prepare.assert_not_called()
        app.auth_redis.ensure.assert_not_called()
        self.exam_start.assert_not_called()

    def test_exam_start_leaves_native_world_idle_and_opens_exam_only_after_services(self):
        observed=[]
        self.exam_start.side_effect=lambda *args:observed.append("independent-services-ready")
        descriptor={"startupMode":"exam","worldId":"42","ready":True,"worldIdle":True}
        self.mock(app,"exam_gateway_ready",side_effect=lambda *args:descriptor if self.running.get(8001) else None)
        self.mock(app,"exam_management_ready",side_effect=lambda *args:self.running.get(8000)=={8000})
        restore=self.mock(app,"ready_vehicle")
        self.start(exam_mode=True)
        envs=dict(self.launched)
        self.assertEqual(observed,["independent-services-ready"])
        self.assertEqual(envs["gateway"]["AISTAR_AUTO_CONNECT_CARLA"],"0")
        self.assertEqual(envs["gateway"]["AISTAR_AUTO_START_CARLA"],"0")
        self.assertEqual(envs["gateway"]["AISTAR_RESUME_SESSION_FILE"],"")
        self.assertEqual(envs["gateway"]["AW_HIL_LOCAL_EXAM_REVISION"],envs["management"]["AW_HIL_LOCAL_EXAM_REVISION"])
        restore.assert_not_called()
        self.assertEqual(self.browser.call_args.args,("http://127.0.0.1:5173/ai-exam",))

    def test_exam_dependency_failure_cannot_start_a_partial_stack_or_open_browser(self):
        self.exam_start.side_effect=RuntimeError("archive mTLS readiness failed")
        with self.assertRaisesRegex(RuntimeError,"archive mTLS"):
            self.start(exam_mode=True)
        self.assertEqual(self.launched,[])
        self.browser.assert_not_called()

    def test_exam_foreign_gateway_or_old_configuration_is_retained_without_false_ready(self):
        self.running[8001]={1234}
        self.mock(app,"exam_gateway_ready",return_value=None)
        self.mock(app,"exam_management_ready",side_effect=lambda *args:self.running.get(8000)=={8000})
        with self.assertRaisesRegex(RuntimeError,"8001"):
            self.start(exam_mode=True)
        self.assertEqual(self.running[8001],{1234})
        self.browser.assert_not_called()

    def test_exam_check_adds_four_role_ports_without_provisioning_services(self):
        (self.directory / "execution-key.txt").write_text(self.key, encoding="ascii")
        self.mock(app.gateway,"engine_world_id",return_value="42")
        self.mock(app,"exam_gateway_ready",return_value={"startupMode":"exam","worldId":"42","ready":True,"worldIdle":True})
        self.mock(app,"exam_management_ready",return_value=True)
        self.mock(app.exam_services,"check",return_value={"ready":True,"services":{
            "algorithm":{"role":"algorithm","port":18101,"ready":True},
            "cloud":{"role":"cloud","port":18102,"ready":True},
            "archive":{"role":"archive","port":18106,"ready":False,"reason":"source drift"},
            "hil":{"role":"hil","port":18107,"ready":True}}})
        self.mock(app.platform,"frontend_ready",return_value=True)
        self.mock(app.scene_editor,"ready",return_value=True)
        self.mock(app.auth_redis,"ready",return_value=True)
        self.mock(app,"workstation_route_problem",return_value=None)
        self.assertEqual(app.check("carla",self.directory,"1.0",exam_mode=True),1)
        self.exam_start.assert_not_called()
        self.assertFalse(self.running)
        self.browser.assert_not_called()

    def test_editor_rebuild_is_explicit_even_when_process_is_already_healthy(self):
        self.start()
        self.editor_prepare.reset_mock()
        self.start(rebuild_scene_editor=True)
        self.editor_prepare.assert_called_once_with(app.ROOT, self.python, self.directory, rebuild=True)
        self.assertEqual(sum(name == "scene-editor" for name, _ in self.launched), 1)

    def test_editor_build_failure_does_not_claim_ready_or_open_browser(self):
        self.editor_prepare.side_effect = RuntimeError("frontend build failed")
        with self.assertRaisesRegex(RuntimeError, "Scene editor: frontend build failed"):
            self.start()
        self.browser.assert_not_called()
        self.assertNotIn(8010, self.running)
        self.assertIn(5173, self.running)

    def test_editor_foreign_listener_is_retained_and_not_reported_as_ready(self):
        self.running[8010] = {1234}
        with self.assertRaisesRegex(RuntimeError, "scene-editor: port 8010 is occupied"):
            self.start()
        self.assertEqual(self.running[8010], {1234})
        self.browser.assert_not_called()

    def test_foreign_listener_never_stopped_and_no_false_browser_success(self):
        self.running[8001] = {1234}
        stop = self.mock(app.runtime, "stop_gateway")
        with self.assertRaisesRegex(RuntimeError, "8001"):
            self.start()
        stop.assert_not_called()
        self.browser.assert_not_called()
        self.assertEqual(self.running[8001], {1234})
        self.assertIn(8000, self.running)

    def test_known_observer_migration_snapshots_live_identity_before_stop(self):
        self.running.update({8001: {99}, 8000: {99}, 2000: {55}})
        manifest = self.directory / "session-resume.json"
        self.mock(app, "gateway_session", return_value=self.session)
        self.mock(app, "disabled_execution", return_value=True)
        self.mock(app.runtime, "get_json", return_value={"status": "idle", "serverVersion": "1.0"})
        self.mock(app.gateway, "legacy_recoverable", return_value=True)
        self.mock(app.runtime, "gateway_process", return_value="known-handle")
        def capture(*args):
            manifest.write_text(json.dumps(self.session), encoding="utf8")
            return manifest
        self.mock(app.gateway, "choose_manifest", side_effect=capture)
        self.mock(app.gateway, "same_source", side_effect=lambda session, file: session == json.loads(file.read_text(encoding="utf8")))
        def stop(identity, idle):
            self.assertEqual(identity, "known-handle")
            self.assertTrue(manifest.is_file())
            self.assertTrue(idle())
            del self.running[8001], self.running[8000]
        self.mock(app.runtime, "stop_gateway", side_effect=stop)
        self.start()
        self.assertEqual([name for name, _ in self.launched], ["gateway", "management", "workstation", "scene-editor"])
        self.assertEqual(dict(self.launched)["gateway"]["AISTAR_RESUME_SESSION_FILE"], str(manifest))

    def test_engine_recovery_waits_for_current_world_without_replacing_gateway(self):
        self.running.update({8001: {8001}, 8000: {8000}, 5173: {5173}, 8010: {8010}})
        stale = {**self.session, "source": {**self.session["source"], "worldId": "41"}}
        self.mock(app, "gateway_session", side_effect=[stale, stale, stale, stale, self.session])
        self.mock(app.gateway, "gateway_ready", return_value=True)
        self.mock(app, "authenticated_session", side_effect=self.authenticated_session)
        self.mock(app, "execution_status", return_value={"enabled": True, "providerCapabilities": {"runLifecycle": True}})
        migrated = self.mock(app, "migrate_observer")

        def wait_for_current_source(name, probe, *args):
            if name == "existing execution gateway reconnection":
                self.assertIsNone(probe())
            result = probe()
            self.assertTrue(result, name)
            return result

        self.mock(app, "wait_until", side_effect=wait_for_current_source)
        self.start()
        self.assertEqual([name for name, _ in self.launched], ["carla"])
        migrated.assert_not_called()
        self.routes.assert_called_once_with("carla")

    def test_existing_execution_gateway_with_wrong_key_is_never_replaced(self):
        self.running.update({2000: {2000}, 8001: {8001}})
        self.mock(app, "gateway_session", return_value=self.session)
        self.mock(app.gateway, "gateway_ready", return_value=True)
        self.mock(app, "authenticated_session", return_value=None)
        self.mock(app, "execution_status", side_effect=HTTPError(app.EXECUTION, 401, "unauthorized", {}, None))
        migrated = self.mock(app, "migrate_observer")
        with self.assertRaisesRegex(RuntimeError, "could not be authenticated"):
            self.start()
        migrated.assert_not_called()
        self.assertEqual(self.running[8001], {8001})

    def test_reconnection_wait_does_not_accept_a_different_gateway_instance(self):
        self.running.update({2000: {2000}, 8001: {8001}, 8000: {8000}, 5173: {5173}, 8010: {8010}})
        replacement = {**self.session, "gatewayId": "replacement-gateway"}
        self.mock(app, "gateway_session", return_value=self.session)
        self.mock(app.gateway, "gateway_ready", return_value=True)
        self.mock(app, "authenticated_session", side_effect=[None, replacement])
        self.mock(app, "execution_status", return_value={"enabled": True, "providerCapabilities": {"runLifecycle": True}})
        stop = self.mock(app.runtime, "stop_gateway")

        def expire(name, probe, *args):
            self.assertEqual(name, "existing execution gateway reconnection")
            self.assertIsNone(probe())
            raise RuntimeError("existing execution gateway reconnection timed out")

        self.mock(app, "wait_until", side_effect=expire)
        with self.assertRaisesRegex(RuntimeError, "reconnection timed out"):
            self.start()
        self.assertEqual(self.launched, [])
        self.browser.assert_not_called()
        stop.assert_not_called()

    def test_final_proxy_check_rejects_old_world_after_native_replacement(self):
        self.running.update({2000: {2000}, 8001: {8001}, 8000: {8000}, 5173: {5173}, 8010: {8010}})
        native_world = self.mock(app.gateway, "engine_world_id", side_effect=["42", "43"])

        def expire(name, probe, *args):
            self.assertEqual(name, "workstation proxy routes")
            self.assertFalse(probe())
            raise RuntimeError("proxy readiness timed out")

        self.mock(app, "wait_until", side_effect=expire)
        with self.assertRaisesRegex(RuntimeError, "native CARLA world changed"):
            self.start()
        self.assertEqual(native_world.call_count, 2)
        self.browser.assert_not_called()

    def test_check_reports_missing_client_when_execution_key_exists(self):
        (self.directory / "execution-key.txt").write_text(self.key, encoding="ascii")
        self.mock(app.gateway, "engine_world_id", side_effect=ImportError("missing carla"))
        self.assertEqual(app.check("carla", self.directory), 1)
        app.authenticated_session.assert_not_called()
        self.editor_prepare.assert_not_called()
        app.scene_editor.ready.assert_called_once()

    def test_reconnect_exited_gateway_requires_idle_and_stable_world(self):
        for idle, world, allowed in [(False, "42", False), (True, "43", False), (True, "42", True)]:
            with self.subTest(idle=idle, world=world), patch.object(
                app.runtime, "port_owners", side_effect=[{81}, set()]
            ), patch.object(app, "gateway_idle", return_value=idle), patch.object(
                app.gateway, "engine_world_id", return_value=world
            ), patch.object(app, "wait_until", side_effect=lambda name, probe, seconds: probe()):
                if allowed:
                    self.assertIsNone(app.wait_for_gateway(self.session, self.key, "42", "1.0"))
                else:
                    with self.assertRaisesRegex(RuntimeError, "exited without"):
                        app.wait_for_gateway(self.session, self.key, "42", "1.0")

    def test_reconnect_rejects_rebound_port(self):
        self.mock(app.runtime, "port_owners", side_effect=[{81}, {88}])
        with self.assertRaisesRegex(RuntimeError, "listener changed"):
            app.wait_for_gateway(self.session, self.key, "42", "1.0")

    def test_cross_version_gateway_replaced_only_after_world_validation(self):
        self.running.update({2000: {2000}, 8001: {8001}})
        self.mock(app, "gateway_family", side_effect=["0.9", "1.0"])
        def replace(version, state_dir, root, **kw):
            self.assertEqual(kw["stale_gateway"], ("0.9", self.session["gatewayId"], "42"))
            app.gateway.choose_manifest.assert_called_once()
            del self.running[8001]
        self.mock(app, "stop_previous", side_effect=replace)
        self.start()
        self.assertEqual([name for name, _ in self.launched], ["gateway", "management", "workstation", "scene-editor"])

    def test_spectator_requires_explicit_model_or_known_history(self):
        self.running[2000] = {2000}
        empty = {**self.session, "connected": False, "source": {**self.session["source"], "egoId": None}}
        restore = self.mock(app, "restore_ego", return_value=(self.session, {"camera": {}}))
        def ready(mode=None, carry=None):
            return app.ready_vehicle(empty, self.directory, self.key, "1.0", mode, carry)
        self.assertEqual(ready(), empty)
        with self.assertRaisesRegex(RuntimeError, "No confirmed vehicle history"):
            ready("last")
        restore.assert_not_called()
        self.assertEqual(ready("patrol"), self.session)
        restore.assert_called_with(empty, self.key, "vehicle.nissan.patrol", self.directory)
        restore.reset_mock()
        self.assertEqual(ready(), self.session)
        restore.assert_called_once_with(empty, self.key, "vehicle.nissan.patrol", self.directory)
        self.assertEqual(ready("last"), self.session)
        restore.assert_called_with(empty, self.key, "vehicle.nissan.patrol", self.directory)
        self.assertEqual(ready(carry="vehicle.tesla.model3"), self.session)
        restore.assert_called_with(empty, self.key, "vehicle.tesla.model3", self.directory)
        app.verify_vehicle.assert_called_with(self.session, {"camera": {}})

    def test_spectator_prevents_restore_even_when_carrying_a_confirmed_vehicle(self):
        empty = {**self.session, "connected": False, "source": {**self.session["source"], "egoId": None}}
        app.remember_blueprint(self.directory, "vehicle.tesla.model3")
        restore = self.mock(app, "restore_ego")
        for current in (empty, self.session):
            result = app.ready_vehicle(current, self.directory, self.key, "0.9", "spectator", "vehicle.nissan.patrol")
            self.assertEqual(current, result)
            app.verify_vehicle.assert_called_with(current, None)
        restore.assert_not_called()
        self.assertEqual(app.preferred_blueprint(self.directory), "vehicle.tesla.model3")

    def test_no_auto_model_guess_and_unconfirmed_restore_never_repeats(self):
        empty = {**self.session, "connected": False, "source": {**self.session["source"], "egoId": None}}
        restore = self.mock(app, "restore_ego")
        self.assertEqual(app.ready_vehicle(empty, self.directory, self.key, "0.9", None, None), empty)
        (self.directory / "ego-restore-42.json").write_text("{}", encoding="utf-8")
        for mode in (None, "spectator", "model3"):
            with self.subTest(mode=mode), self.assertRaisesRegex(RuntimeError, "Unresolved ego restore journal"):
                app.ready_vehicle(empty, self.directory, self.key, "0.9", mode, None)
        restore.assert_not_called()

    def test_default_reuses_model_across_families_and_rechecks_routes(self):
        self.running[2000] = {2000}
        empty = {**self.session, "connected": False, "source": {**self.session["source"], "egoId": None}}
        app.remember_blueprint(self.directory, "vehicle.tesla.model3")
        restore = self.mock(app, "restore_ego", return_value=(self.session, {"camera": {}}))
        for family, rpc in (("0.9", "0.9.16"), ("1.0", "1.0")):
            with self.subTest(version=family):
                app.gateway_family.return_value = family
                app.runtime.get_json.return_value = {"serverVersion": rpc}
                restore.reset_mock()
                result = app.ready_vehicle(empty, self.directory, self.key, family, None, None)
                self.assertEqual(result, self.session)
                app.ready_vehicle(result, self.directory, self.key, family, None, None)
                restore.assert_called_once_with(empty, self.key, "vehicle.tesla.model3", self.directory)
                self.routes.assert_called_with("carla")

    def test_auto_restore_only_skips_verified_prewrite_block_not_uncertain_write_or_explicit_failure(self):
        empty = {**self.session, "connected": False, "source": {**self.session["source"], "egoId": None}}
        app.remember_blueprint(self.directory, "vehicle.tesla.model3")
        restore = self.mock(app, "restore_ego", side_effect=app.EgoRestoreBlocked("Safety lock"))
        self.assertEqual(app.ready_vehicle(empty, self.directory, self.key, "0.9", None, None), empty)
        with self.assertRaisesRegex(RuntimeError, "Safety lock"):
            app.ready_vehicle(empty, self.directory, self.key, "0.9", "last", None)
        restore.side_effect = RuntimeError("Unknown outcome")
        with self.assertRaisesRegex(RuntimeError, "Unknown outcome"):
            app.ready_vehicle(empty, self.directory, self.key, "0.9", None, None)
        self.assertEqual(app.preferred_blueprint(self.directory), "vehicle.tesla.model3")

    def test_spectator_and_restore_cli_are_exclusive_and_never_write_on_check(self):
        self.mock(app, "start")
        self.mock(app, "check")
        for flags in (["--spectator", "--restore-ego"], ["--spectator", "--check"], ["carla-only", "--spectator"],
                      ["--rebuild-scene-editor", "--check"], ["carla-only", "--rebuild-scene-editor"]):
            with self.subTest(flags=flags), patch.object(app.sys, "argv", ["start_all.py", *flags]), self.assertRaises(SystemExit):
                app.main()
        app.start.assert_not_called()
        app.check.assert_not_called()

    def test_other_engine_uses_own_sdk_and_preserves_existing_ego(self):
        self.mock(app.gateway, "engine_command", return_value=[str(self.home / "CarlaUE4.exe")])
        self.mock(app, "gateway_family", return_value="0.9")
        self.mock(app.runtime, "get_json", return_value={"serverVersion": "0.9.16"})
        client = app.client_python(self.directory, "0.9")
        self.mock(app, "prepare_carla", return_value=client)
        restore = self.mock(app, "restore_ego")
        app.start("carla", self.python, self.home, self.directory, False, "0.9", restore="model3", exam_mode=False)
        app.prepare_carla.assert_called_once_with(self.python, self.home, True, self.directory, "0.9")
        gateway = dict(self.launched)["gateway"]
        self.assertEqual(Path(gateway["PYTHONPATH"].split(os.pathsep)[0]), app.client_site(client))
        restore.assert_not_called()
        app.verify_vehicle.assert_called_once_with(self.session, None)

    def test_transient_execution_status_error_does_not_cancel_reconnection(self):
        self.running.update({2000: {2000}, 8001: {8001}, 8000: {8000}, 5173: {5173}, 8010: {8010}})
        self.mock(app, "gateway_session", return_value=self.session)
        self.mock(app.gateway, "gateway_ready", return_value=True)
        self.mock(app, "authenticated_session", side_effect=[None, self.session])
        self.mock(app, "execution_status", side_effect=TimeoutError())
        self.start()
        self.assertEqual(self.launched, [])

    def test_failing_proxy_is_reported_and_no_browser_opened(self):
        self.mock(app, "wait_for_routes", return_value="5173 -> 8000: wrong gateway")
        with self.assertRaisesRegex(RuntimeError, "wrong gateway"):
            self.start()
        self.browser.assert_not_called()

    @unittest.skipUnless(os.name == "nt", "requires cmd.exe")
    def test_batch_entrypoint_from_another_directory(self):
        result = subprocess.run(["cmd.exe", "/d", "/c", "call", str(app.ROOT / "start_all.bat"), "--help"],
                                cwd=self.directory, capture_output=True, text=True, timeout=12)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("--no-browser", result.stdout)
