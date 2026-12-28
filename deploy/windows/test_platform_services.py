from functools import partial
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import threading
import unittest
from unittest.mock import patch

from deploy.windows import platform_services as services


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *_):
        pass

    def respond(self):
        body = self.rfile.read(int(self.headers.get("Content-Length", 0)))
        self.server.seen.append((self.command, self.path, json.loads(body) if body else None))
        content = self.server.replies.get(self.path)
        self.send_response(404 if content is None else 200)
        media = self.server.media.get(self.path, "text/html" if isinstance(content, str) else "application/json")
        self.send_header("Content-Type", media)
        if self.path.startswith("/engine-api/"):
            for route in self.server.proxy_headers:
                self.send_header("X-AW-Workstation-Proxy", route)
        self.end_headers()
        self.wfile.write((content if isinstance(content, str) else json.dumps(content)).encode())

    do_GET = do_POST = respond


class PlatformStartupTests(unittest.TestCase):
    def setUp(self):
        server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        thread = threading.Thread(target=partial(server.serve_forever, poll_interval=.02), daemon=True)
        thread.start()
        self.addCleanup(server.server_close)
        self.addCleanup(thread.join, 2)
        self.addCleanup(server.shutdown)
        self.server = server
        self.server.proxy_headers = ["platform-api"]
        self.server.seen = []
        self.server.replies = {}
        self.server.media = {}
        self.origin = "http://127.0.0.1:%d" % server.server_port

    def preflight(self, enabled=True):
        self.source = {"worldId": "18446744073709551615", "cameraId": 42, "egoId": 34}
        gateway = {"gatewayId": "gateway-A", "source": self.source}
        self.server.replies["/api/v1/engine/preflight"] = {"code": 0, "data": {
            "executionTarget": "carla-gateway", "binding": {"gateway": gateway},
            "checks": [{"name": name, "passed": value} for name, value in (
                ("gateway_available", True), ("gateway_connected", True), ("gateway_run_lifecycle", True),
                ("platform_execution_transport", enabled))]}}
        self.server.replies["/engine-api/engine/session"] = {
            "schemaVersion": "1.0", "engine": "carla", "connected": True, **gateway,
            "capabilities": {"runLifecycle": True, "synchronousStep": True}}

    def test_management_identity_health_and_actual_transport_mode(self):
        self.server.replies["/health"] = {"status": "ok"}
        self.assertFalse(services.management_ready(self.origin))
        self.server.replies["/api/v1/auth/ready"] = {"code": 0,
            "contract": "aw-hil.platform-session/1", "data": {
                "status": "ready", "sessionTtlSeconds": 1296000, "ssoClients": ["scene-editor"]}}
        self.server.replies["/"] = {"code": 0, "data": {"service": "aw-hil-platform-api"}}
        self.assertTrue(services.management_ready(self.origin))
        self.server.replies["/api/v1/auth/ready"]["data"]["sessionTtlSeconds"] = 900
        self.assertFalse(services.authentication_ready(self.origin))
        self.server.replies["/api/v1/auth/ready"]["data"]["sessionTtlSeconds"] = 1296000
        self.assertTrue(services.authentication_ready(self.origin))

    def test_unauthenticated_startup_only_uses_public_bootstrap_route(self):
        self.server.replies["/api/v1/auth/ready"] = {"code": 0,
            "contract": "aw-hil.platform-session/1", "data": {
                "status": "ready", "sessionTtlSeconds": 1296000, "ssoClients": ["scene-editor"]}}
        self.assertIsNone(services.startup_route_problem("carla", self.origin))
        self.server.replies["/api/v1/auth/ready"]["data"]["status"] = "unavailable"
        self.assertIn("bootstrap route", services.startup_route_problem("carla", self.origin))
        self.assertEqual(self.server.seen, [
            ("GET", "/api/v1/auth/ready", None), ("GET", "/api/v1/auth/ready", None)])

    def test_declines_an_unrelated_frontend_and_prevents_vite_port_fallback(self):
        self.server.replies["/sim-workstation"] = "<title>Different UI</title>"
        self.assertFalse(services.frontend_ready(self.origin))
        self.server.replies["/sim-workstation"] = '<title>AW-HIL Sim Workstation</title><script src="/src/main.ts?t=123"></script>'
        self.assertFalse(services.frontend_ready(self.origin))
        self.server.replies["/contracts/aw-hil-braking-1.0.schema.json"] = {"$id": "urn:aw-hil:braking:1.0"}
        self.assertTrue(services.frontend_ready(self.origin))
        args, cwd, env = services.frontend_spec(Path("root dir"), Path("node.exe"))
        self.assertIn("--strictPort", args)
        self.assertEqual(args[1], str(cwd / "node_modules/vite/bin/vite.js"))
        self.assertEqual(args[args.index("--config") + 1], "vite.platform.config.ts")
        self.assertEqual(env, {"VITE_BACKEND_URL": services.MANAGEMENT})

    def test_frontend_identity_accepts_current_entry_and_legacy_title_only_with_main_and_contract(self):
        directory = Path(__file__).resolve().parents[2] / "apps/sim-workstation"
        page = (directory / "index.html").read_text(encoding="utf-8")
        contract = "/contracts/aw-hil-braking-1.0.schema.json"
        self.server.replies[contract] = {"$id": "urn:aw-hil:braking:1.0"}
        self.server.replies["/sim-workstation"] = page
        self.assertTrue(services.frontend_ready(self.origin))
        title = "自动驾驶人工智能在环测试平台"
        self.assertIn(f"<title>{title}</title>", page)
        self.server.replies["/sim-workstation"] = page.replace(title, "AW-HIL Sim Workstation — DEMO")
        self.assertTrue(services.frontend_ready(self.origin))
        for wrong in (page.replace(title, "其他工作站"), page.replace(title, title + "副本"),
                      page.replace("/src/main.ts", "/src/other.ts")):
            self.server.replies["/sim-workstation"] = wrong
            self.assertFalse(services.frontend_ready(self.origin))
        self.server.replies["/sim-workstation"] = page
        self.server.replies[contract] = {"$id": "urn:other:braking:1.0"}
        self.assertFalse(services.frontend_ready(self.origin))

    def test_crosschecks_same_origin_routes_against_actual_gateway_and_its_world(self):
        self.preflight()
        self.assertTrue(services.verify_routes("carla", "gateway-A", self.origin))
        self.assertEqual(self.server.seen, [
            ("POST", "/api/v1/engine/preflight", {"executionTarget": "carla-gateway"}),
            ("GET", "/engine-api/engine/session", None)])
        direct = self.server.replies["/engine-api/engine/session"]
        direct["source"] = {**self.source, "egoId": 1}
        self.assertIn("identities differ", services.route_problem("carla", "gateway-A", self.origin))
        direct["capabilities"]["synchronousStep"] = False
        self.assertIn("not confirmed", services.route_problem("carla", "gateway-A", self.origin))
        self.assertIn("gateway identity differs", services.route_problem("carla", "gateway-B", self.origin))
        self.server.replies["/api/v1/engine/preflight"]["data"]["checks"][1]["passed"] = False
        self.assertIn("gateway_connected", services.route_problem("carla", "gateway-A", self.origin))

    def test_rejects_an_old_direct_proxy_even_if_the_gateway_session_matches(self):
        self.preflight()
        for values in ([], ["gateway"], ["platform-api", "platform-api"]):
            with self.subTest(headers=values):
                self.server.proxy_headers = values
                reason = services.route_problem("carla", "gateway-A", self.origin)
                self.assertIn("5173 -> 8000 -> 8001", reason)
                self.assertIn("platform-api proxy", reason)
        self.server.proxy_headers = ["platform-api"]
        self.assertTrue(services.verify_routes("carla", "gateway-A", self.origin))

    def test_both_platform_routes_must_confirm_the_native_startup_world(self):
        self.preflight()
        self.assertIsNone(services.route_problem("carla", "gateway-A", self.origin, expected_world=self.source["worldId"]))
        self.assertIn("identities differ", services.route_problem("carla", "gateway-A", self.origin, expected_world="43"))

    def test_management_targets_gateway_with_a_valid_execution_key(self):
        secret = "x" * 32
        command, _, overrides = services.management_spec(Path("repo"), Path("py"), "carla", secret)
        self.assertNotIn(secret, command)
        self.assertIn("--no-proxy-headers", command)
        self.assertEqual(overrides["AW_HIL_CARLA_EXECUTION_KEY"], secret)
        self.assertEqual(overrides["AW_HIL_ENABLE_GATEWAY_EXECUTION"], "1")
        self.assertEqual(overrides["AW_HIL_REQUIRE_PLATFORM_SESSION"], "1")
        with self.assertRaises(ValueError):
            services.management_spec(Path("repo"), Path("py"), "carla", "")

    def test_uvicorn_entry_imports_shared_contracts_without_inherited_pythonpath(self):
        # Match the launcher's service cwd and ``app.main:app`` import. A caller
        # PYTHONPATH must not conceal a missing service bootstrap dependency.
        service = Path(__file__).resolve().parents[2] / "modules/platform/services/platform-api"
        code = ("import app.main; import cluster_runtime.transport; "
                "assert '/api/v1/exam/input-catalog' in app.main.app.openapi()['paths']; "
                "print('platform-import-ok')")
        environment = dict(os.environ)
        environment.pop("PYTHONPATH", None)
        with tempfile.TemporaryDirectory() as data:
            for name in ("MANAGEMENT", "SCENARIO", "REPLAY", "EVALUATION", "DATA_CENTER",
                         "ACTOR_ASSET", "MODEL_STUDIO", "ALGORITHM_CENTER"):
                environment["AW_HIL_" + name + "_DIR"] = str(Path(data) / name.lower())
            result = subprocess.run([sys.executable, "-B", "-c", code], cwd=service,
                                    env=environment, capture_output=True, text=True,
                                    timeout=30)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("platform-import-ok", result.stdout)

    def test_platform_bootstrap_prefers_bundled_contracts_and_does_not_search_release_ancestors(self):
        source = Path(__file__).resolve().parents[2] / "modules/platform/services/platform-api"
        environment = dict(os.environ)
        environment.pop("PYTHONPATH", None)
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            service = root / "modules/platform/services/platform-api"
            for name in ("app", "modules/_shared", "cluster_runtime"):
                (service / name).mkdir(parents=True)
            shutil.copyfile(source / "app/__init__.py", service / "app/__init__.py")
            shutil.copyfile(source / "modules/_shared/locations.py", service / "modules/_shared/locations.py")
            (service / "run.sh").touch()
            (root / "PRODUCT_SPEC.md").touch()
            (root / "cluster_runtime").mkdir()
            (root / "cluster_runtime/__init__.py").write_text("raise AssertionError('ancestor borrowed')")
            (service / "cluster_runtime/__init__.py").write_text("bundled = True")
            code = ("import app, cluster_runtime, sys; assert cluster_runtime.bundled; "
                    "assert str(app.SOURCE_ROOT) not in sys.path")
            result = subprocess.run([sys.executable, "-B", "-c", code], cwd=service,
                                    env=environment, capture_output=True, text=True, timeout=10)
            self.assertEqual(result.returncode, 0, result.stderr)

            # A release missing its packaged contracts cannot borrow a copy
            # from a coincidentally matching parent directory.
            (root / "PRODUCT_SPEC.md").unlink()
            (service / "cluster_runtime/__init__.py").unlink()
            (service / "cluster_runtime").rmdir()
            code = ("import app, importlib.util; assert app.SOURCE_ROOT is None; "
                    "assert importlib.util.find_spec('cluster_runtime') is None")
            result = subprocess.run([sys.executable, "-B", "-c", code], cwd=service,
                                    env=environment, capture_output=True, text=True, timeout=10)
            self.assertEqual(result.returncode, 0, result.stderr)

    def test_empty_engine_checks_proxy_identity_without_claiming_ego_bound_run(self):
        self.preflight()
        report = self.server.replies["/api/v1/engine/preflight"]["data"]
        report["binding"]["gateway"] = None
        report["checks"][1]["passed"] = False
        session = self.server.replies["/engine-api/engine/session"]
        session.update(connected=False, source={"worldId": None, "egoId": None, "cameraId": None})
        self.server.replies["/api/v1/engine/gateway"] = {"code": 0, "data": {"status": "available", "session": session}}
        self.assertFalse(services.verify_routes("carla", "gateway-A", self.origin))
        self.assertTrue(services.verify_routes("carla", "gateway-A", self.origin, require_ego=False))
        self.assertFalse(services.verify_routes("carla", "other", self.origin, require_ego=False))
        session["source"]["egoId"] = 34
        self.assertFalse(services.verify_routes("carla", "gateway-A", self.origin, require_ego=False))

    def test_dependency_prepare_installs_from_lock_only_when_needed(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            node = root / "installed/node.exe"
            npm = node.parent / "node_modules/npm/bin/npm-cli.js"
            npm.parent.mkdir(parents=True)
            npm.touch()
            assets = root / "apps/sim-workstation"
            assets.mkdir(parents=True)
            with patch.object(services.subprocess, "run") as run:
                services.prepare_frontend(root, node)
                cmd = run.call_args.args[0]
                self.assertEqual(cmd[:3], [str(node), str(npm), "ci"])
                self.assertIn("--include=dev", cmd)
                self.assertEqual(run.call_args.kwargs["cwd"], assets)
                self.assertTrue(run.call_args.kwargs["check"])
                run.reset_mock()
                for name in ["node_modules/vite/bin/vite.js", "node_modules/@vitejs/plugin-vue/package.json"]:
                    path = assets / name
                    path.parent.mkdir(parents=True)
                    path.touch()
                services.prepare_frontend(root, node)
                run.assert_not_called()

    def test_static_text_probe_rejects_html_missing_and_oversized_assets(self):
        for path, media, content in (("/entry.js", "text/javascript", "export {};"),
                                     ("/legacy.js", "application/javascript", "export {};"),
                                     ("/entry.css", "text/css", "body{}")):
            self.server.replies[path] = content
            self.server.media[path] = media
            self.assertEqual(services._request(self.origin, path, text=True), content)
            self.assertIsNone(services._request(self.origin, path, text=True, limit=2))
        self.server.replies["/fallback.js"] = "<html>wrong route</html>"
        self.assertIsNone(services._request(self.origin, "/fallback.js", text=True))
        self.assertIsNone(services._request(self.origin, "/missing.js", text=True))


if __name__ == "__main__":
    unittest.main()
