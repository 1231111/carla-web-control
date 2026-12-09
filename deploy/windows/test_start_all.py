import json
import os
from pathlib import Path
import subprocess
import tempfile
import unittest
from contextlib import ExitStack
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


class OneClickTests(unittest.TestCase):
    def setUp(self):
        self.stack = ExitStack()
        self.addCleanup(self.stack.close)
        self.directory = Path(self.stack.enter_context(tempfile.TemporaryDirectory()))
        self.running = {}
        self.launched = []
        self.session = {"gatewayId": "local-gateway", "connected": True,
                        "source": {"worldId": "42", "egoId": 12, "cameraId": 14}}
        self.python = app.ROOT / ".venv312/Scripts/python.exe"
        self.home = self.directory / "CARLA"
        self.key = "local-test-key" * 3
        self.mock(app.runtime, "execution_key", return_value=self.key)
        ports = {"gateway": 8001, "management": 8000, "workstation": 5173, "carla": 2000}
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
        self.mock(app.gateway, "engine_ready", side_effect=lambda version: self.running.get(2000))
        self.mock(app, "authenticated_session", side_effect=lambda *args: self.session if self.running.get(8001) == {8001} else None)
        self.mock(app, "gateway_session", return_value=None)
        self.mock(app.gateway, "choose_manifest", return_value=None)
        self.mock(app.platform, "prepare_management")
        self.mock(app.platform, "prepare_frontend")
        self.mock(app.shutil, "which", return_value=r"C:\Program Files\nodejs\node.exe")
        self.mock(app.platform, "management_ready", side_effect=lambda **kw: self.running.get(8000) == {8000})
        self.mock(app.platform, "frontend_ready", side_effect=lambda: self.running.get(5173) == {5173})
        self.routes = self.mock(app.platform, "route_problem", return_value=None)
        self.browser = self.mock(app.webbrowser, "open")

    def mock(self, obj, name, **kwargs):
        return self.stack.enter_context(patch.object(obj, name, **kwargs))

    def start(self, mode="carla"):
        app.start(mode, self.python, self.home, self.directory, True)

    def test_cold_start_then_double_click_adds_no_process(self):
        self.start()
        self.start()
        self.assertEqual([name for name, env in self.launched], ["carla", "gateway", "management", "workstation"])
        envs = dict(self.launched)
        self.assertEqual(envs["gateway"]["AW_HIL_CARLA_EXECUTION_KEY"], envs["management"]["AW_HIL_CARLA_EXECUTION_KEY"])
        self.assertEqual(envs["management"]["AW_HIL_ADAPTER"], "demo")
        self.assertEqual(envs["gateway"]["AISTAR_SESSION_CHECKPOINT_FILE"], str(self.directory / "session-resume.json"))
        self.assertEqual(envs["gateway"]["CARLA_TM_PORT"], "8100")
        self.assertEqual(Path(envs["gateway"]["PYTHONPATH"].split(os.pathsep)[0]),
                         app.client_site(app.client_python(self.directory, "1.0")))
        self.assertEqual(self.browser.call_args.args, ("http://127.0.0.1:5173/sim-workstation",))

    def test_demo_then_full_starts_only_missing_engine_and_gateway(self):
        self.start("demo")
        self.start()
        self.assertEqual([name for name, _ in self.launched], ["management", "workstation", "carla", "gateway"])

    def test_carla_only_does_not_start_management_or_browser(self):
        self.start("carla-only")
        self.assertEqual([name for name, _ in self.launched], ["carla"])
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
        self.mock(app.runtime, "get_json", return_value={"status": "idle"})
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
        self.assertEqual([name for name, _ in self.launched], ["gateway", "management", "workstation"])
        self.assertEqual(dict(self.launched)["gateway"]["AISTAR_RESUME_SESSION_FILE"], str(manifest))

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
