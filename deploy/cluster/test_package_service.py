"""Verify independent release artifacts without starting any listeners."""
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
from zipfile import ZipFile

if __package__:
    from . import package_service as package
else:
    import package_service as package


class ServicePackageTests(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(self.enterContext(TemporaryDirectory()))

    def test_isolated_python_artifacts_import_from_their_own_contents(self):
        # Import each entry under -I, with no repository on the module path.
        # The gateway persists state on import, so use private storage and
        # disable both native startup and every outbound socket in the probe.
        checks = {
            "gateway": ("application.runtime.data_client", "application.runtime.emergency_stop",
                        "application.runtime.algorithm_client", "fleet_gateway"),
            "platform-api": ("app.main", "app.carla_run_archive", "app.workstation_bridge"),
            "cloud-control": ("aw_cloud_control.cluster_api",),
            "algorithm-runtime": ("api.braking", "domain.control.braking", "application.inference.braking"),
            "ingest": ("ingestion.application",), "archive": ("cold_archive.application",),
            "replay": ("replay.api",), "replicate": ("replication.application",),
            "hil-gateway": ("api.devices", "application.devices", "infrastructure.can_transport"),
        }
        code = """
import importlib, pathlib, sys, socket
from unittest.mock import patch
root = pathlib.Path.cwd().resolve()
sys.path.insert(0, str(root))
with patch.object(socket.socket, "connect", side_effect=AssertionError("network disabled")), \
     patch.object(socket.socket, "bind", side_effect=AssertionError("listener disabled")):
    for module in ("main", *sys.argv[1:]):
        path = pathlib.Path(importlib.import_module(module).__file__).resolve()
        assert path.is_relative_to(root), path
assert "backend" not in sys.modules
if "bootstrap" in sys.modules:
    import bootstrap
    assert not bootstrap.AUTO_CONNECT_CARLA and not bootstrap.AUTO_START_CARLA
    assert "/api/engine/execution/raw-sensors/{run_id}/{kind}" in bootstrap.app.openapi()["paths"]
"""
        for service, imports in checks.items():
            with self.subTest(service=service):
                path = package.build_package(service, self.tmp / f"{service}.zip")
                extracted = self.tmp / service
                with ZipFile(path) as archive:
                    self.assertIsNone(archive.testzip())
                    names = archive.namelist()
                    self.assertEqual(names, sorted(set(names)))
                    self.assertTrue({"main.py", "config/service.env.example", "requirements.txt",
                                     "release.json"} <= set(names))
                    self.assertEqual(sum(name.endswith("requirements.txt") for name in names), 1)
                    self.assertEqual(json.loads(archive.read("release.json"))["service"], service)
                    for name in names:
                        self.assertNotRegex(name, r"(^|/)(?:test_|tests/|data/|backend/|services/|\.|__pycache__)")
                        if name.endswith(".py"):
                            compile(archive.read(name), name, "exec")
                    archive.extractall(extracted)
                env = {k: v for k, v in os.environ.items() if not k.startswith(("AW_", "AISTAR_", "CARLA_"))}
                env.update(AISTAR_DATA_DIR=str(self.tmp / "state"), CARLA_ROOT=str(self.tmp / "no-engine"),
                           AISTAR_AUTO_START_CARLA="0", AISTAR_AUTO_CONNECT_CARLA="0")
                for name in ("SCENARIO", "MANAGEMENT", "EVALUATION", "DATA_CENTER", "REPLAY"):
                    env["AW_HIL_" + name + "_DIR"] = str(self.tmp / name)
                result = subprocess.run([sys.executable, "-IB", "-X", "utf8", "-c", code, *imports], cwd=extracted,
                                        env=env, capture_output=True, encoding="utf-8", timeout=30)
                self.assertEqual(result.returncode, 0, result.stderr)

    def test_service_boundaries_and_gateway_runtime_resources(self):
        for role, (_, project) in package.PROJECTS.items():
            source = package.ROOT / project
            for name, path in package.release_inputs(role).items():
                with self.subTest(role=role, file=name):
                    shared_source = name.startswith("cluster_runtime/")
                    hosted_module = role == "platform-api" and name.startswith("modules/")
                    if hosted_module:
                        manifest = json.loads((source / "release.json").read_text(encoding="utf8"))
                        if name == "modules/__init__.py":
                            self.assertEqual(manifest["modulePackage"], name)
                        else:
                            _, owner, relative = name.split("/", 2)
                            self.assertIn(relative, manifest["moduleBundles"][owner])
                    self.assertEqual(path, (package.ROOT if shared_source else source) / name)
            if role in {"replay", "replicate"}:
                self.assertNotIn("cluster_runtime/packet_files.py", package.release_inputs(role))
            if role not in {"ingest", "archive", "gateway"}:
                self.assertNotIn("infrastructure/raw_archive_storage.py", package.release_inputs(role))
        gateway = package.release_inputs("gateway")
        for name in ("main.py", "application/runtime/actuator_models.py", "application/runtime/wasm/brake-wasm.mjs",
                     "application/runtime/wasm/brake-node-runner.mjs", "cluster_runtime/camera_wire.py"):
            self.assertIn(name, gateway)
        self.assertFalse(any(name.endswith((".onnx", "/camera_worker.py", "/yolox.py")) for name in gateway))
        algorithm = package.release_inputs("algorithm-runtime")
        for name in ("domain/perception/models/yolox_nano.onnx", "domain/perception/models/yolox_s.onnx",
                     "domain/perception/camera_worker.py", "domain/perception/yolox.py", "api/camera.py"):
            self.assertIn(name, algorithm)
        self.assertNotIn("aw_cloud_control/isolated.py", package.release_inputs("cloud-control"))
        self.assertNotIn("application/runtime/execution_kernel.py", package.release_inputs("algorithm-runtime"))
        self.assertEqual({name for name in package.release_inputs("platform-api")
                          if name.startswith("cluster_runtime/")},
                         {"cluster_runtime/__init__.py", "cluster_runtime/transport.py",
                          "cluster_runtime/exam_contracts.py", "cluster_runtime/input_catalog.py",
                          "cluster_runtime/exam_transitions.py", "cluster_runtime/safety_observation.py"})

    def test_cloud_release_contains_reservation_and_can_build_its_own_isolated_candidate(self):
        path = package.build_package("cloud-control", self.tmp/"cloud.zip")
        extracted = self.tmp/"standalone-cloud"
        with ZipFile(path) as archive:
            self.assertTrue({"aw_cloud_control/reservation.py", "tools/build_exam_candidate.py",
                             "tools/fault_exam_cloud.py"} <= set(archive.namelist()))
            archive.extractall(extracted)
        code = """
import pathlib, sys
sys.path.insert(0, str(pathlib.Path.cwd()))
import aw_cloud_control.policy as policy
import aw_cloud_control.reservation as reservation
assert policy.shared_reservation_commands is reservation.shared_reservation_commands
for name, module in tuple(sys.modules.items()):
    if name.startswith(('aw_cloud_control', 'cluster_runtime')):
        assert pathlib.Path(module.__file__).is_relative_to(pathlib.Path.cwd()), module.__file__
"""
        imported = subprocess.run([sys.executable,"-I","-B","-c",code],cwd=extracted,
                                  capture_output=True,text=True,timeout=15)
        self.assertEqual(imported.returncode,0,imported.stderr)
        bundle = self.tmp/"cloud-candidate.pyz"
        built = subprocess.run([sys.executable,"-I","-S","-B","tools/build_exam_candidate.py",
                                "--kind","cloud","--output",str(bundle)],cwd=extracted,
                               capture_output=True,text=True,timeout=10)
        self.assertEqual(built.returncode,0,built.stderr)
        from cluster_runtime.input_catalog import fixed_check_frame
        frame = fixed_check_frame('cloud_control',[{'inputId':'cloud_bsm','frequencyHz':20.,'required':True}])
        output = subprocess.run([sys.executable,"-I","-S","-B",str(bundle),"--shared-reservation"],
                                cwd=extracted,input=json.dumps(frame)+'\n',capture_output=True,text=True,timeout=10)
        self.assertEqual(output.returncode,0,output.stderr)
        response = json.loads(output.stdout)
        self.assertEqual(response['runId'],'health-fixture')
        self.assertTrue(all(command['action']=='stop' for command in response['commands']))
        blocked = subprocess.run([sys.executable,"-I","-S","-B","tools/build_exam_candidate.py",
                                  "--kind","control","--output",str(self.tmp/'control.pyz')],
                                 cwd=extracted,capture_output=True,text=True,timeout=10)
        self.assertNotEqual(blocked.returncode,0)
        self.assertIn("independent cloud releases support --kind cloud only",blocked.stderr)
        self.assertFalse((self.tmp/'control.pyz').exists())

    def test_manifest_cannot_package_private_files_or_sibling_code(self):
        role = "replay"
        project = "modules/data_storage/services/replay-service"
        directory = self.tmp / project
        original = json.loads((package.ROOT / project / "release.json").read_text(encoding="utf8"))
        shutil.copytree(package.ROOT / project, directory)
        for value in ("../gateway/main.py", "data/run.py", "config/server.key", "tests/wrong.py"):
            spec = {**original, "files": sorted([*original["files"], value])}
            (directory / "release.json").write_text(json.dumps(spec))
            with self.subTest(value=value), self.assertRaises(ValueError):
                package.release_inputs(role, root=self.tmp)

    def test_stale_cluster_runtime_stamp_is_refused(self):
        for role in package.PROJECTS:
            spec = json.loads((package.ROOT / package.PROJECTS[role][1]
                               / "release.json").read_text(encoding="utf8"))
            self.assertEqual(spec["clusterRuntime"],
                             package.cluster_runtime_stamp(spec["shared"]), role)
        directory = self.tmp / "modules/data_storage/services/replay-service"
        shutil.copytree(package.ROOT / "modules/data_storage/services/replay-service", directory)
        shutil.copytree(package.ROOT / "cluster_runtime", self.tmp / "cluster_runtime")
        spec = json.loads((directory / "release.json").read_text(encoding="utf8"))
        spec["clusterRuntime"]["sha256"]["transport"] = "0" * 64
        (directory / "release.json").write_text(json.dumps(spec))
        with self.assertRaisesRegex(ValueError, "Stale clusterRuntime stamp"):
            package.release_inputs("replay", root=self.tmp)

    def test_platform_module_manifest_rejects_private_payloads_and_parent_paths(self):
        project = self.tmp / "modules/platform/services/platform-api"
        project.mkdir(parents=True)
        files = ["README.md", "config/service.env.example", "main.py", "requirements.txt"]
        for name in files:
            target = project / name
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text("fixture", encoding="utf8")
        spec = {"service": "platform-api", "host": "S1", "entry": "main.py",
                "files": files, "shared": [],
                "clusterRuntime": {"version": None, "sha256": {}}}
        for name in ("../foreign.py", "tests/secret.py", "data/live.py", ".env", "/absolute.py"):
            (project / "release.json").write_text(json.dumps({
                **spec, "moduleBundles": {"scenarios": [name]}}), encoding="utf8")
            with self.subTest(name=name), self.assertRaisesRegex(ValueError, "Invalid module release input"):
                package.release_inputs("platform-api", root=self.tmp)
        (project / "release.json").write_text(json.dumps({
            **spec, "moduleBundles": {"../foreign": ["api.py"]}}), encoding="utf8")
        with self.assertRaisesRegex(ValueError, "Invalid module bundle identity"):
            package.release_inputs("platform-api", root=self.tmp)

    def test_nested_module_manifests_are_explicit_and_private_paths_remain_refused(self):
        project = self.tmp / "modules/platform/services/platform-api"
        project.mkdir(parents=True)
        files = ["README.md", "config/service.env.example", "main.py", "requirements.txt"]
        for name in files:
            target = project / name
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text("fixture", encoding="utf8")
        child = project / "modules/data_storage/modules/data_center/module.json"
        child.parent.mkdir(parents=True)
        child.write_text("{}", encoding="utf8")
        spec = {"service": "platform-api", "host": "S1", "entry": "main.py", "files": files,
                "shared": [], "clusterRuntime": {"version": None, "sha256": {}},
                "moduleBundles": {"data_storage": ["modules/data_center/module.json"]}}
        manifest = project / "release.json"
        manifest.write_text(json.dumps(spec), encoding="utf8")
        self.assertEqual(package.release_inputs("platform-api", root=self.tmp)[
            "modules/data_storage/modules/data_center/module.json"], child)
        for private in ("modules/data_center/tests/private.py", "modules/data_center/data/live.py",
                        "modules/../foreign.py", "modules/data_center/secrets.json"):
            manifest.write_text(json.dumps({**spec, "moduleBundles": {"data_storage": [private]}}), encoding="utf8")
            with self.subTest(private=private), self.assertRaisesRegex(ValueError, "Invalid module release input"):
                package.release_inputs("platform-api", root=self.tmp)

    def test_platform_never_loads_module_release_inputs_from_repository_root(self):
        project = self.tmp / "modules/platform/services/platform-api"
        project.mkdir(parents=True)
        files = ["README.md", "config/service.env.example", "main.py", "requirements.txt"]
        for name in files:
            target = project / name
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text("fixture", encoding="utf8")
        foreign = self.tmp / "modules/platform/api.py"
        foreign.parent.mkdir(parents=True, exist_ok=True)
        foreign.write_text("raise AssertionError('foreign root source')", encoding="utf8")
        spec = {"service": "platform-api", "host": "S1", "entry": "main.py", "files": files,
                "shared": [], "clusterRuntime": {"version": None, "sha256": {}},
                "moduleBundles": {"platform": ["api.py"]}}
        (project / "release.json").write_text(json.dumps(spec), encoding="utf8")
        with self.assertRaisesRegex(ValueError, "Missing or redirected release input"):
            package.release_inputs("platform-api", root=self.tmp)
        own = project / "modules/platform/api.py"
        own.parent.mkdir(parents=True)
        own.write_text("VALUE = 'owned'", encoding="utf8")
        self.assertEqual(package.release_inputs("platform-api", root=self.tmp)["modules/platform/api.py"], own)

    def test_platform_algorithm_example_carries_its_explicit_manifest(self):
        inputs = package.release_inputs("platform-api")
        prefix = "modules/algorithm_center/examples/example_algorithm/"
        self.assertIn(prefix + "algorithm.py", inputs)
        self.assertIn(prefix + "manifest.json", inputs)
        spec = json.loads(inputs[prefix + "manifest.json"].read_text(encoding="utf8"))
        self.assertEqual(spec["runtime"], "aw-hil.algorithm-process/1")
        self.assertEqual(spec["entry"], "algorithm.py")

    def test_reproducible_zip_and_interrupted_replace_preserves_previous_release(self):
        path = self.tmp / "service.zip"
        package.build_package("algorithm-runtime", path)
        original = path.read_bytes()
        package.build_package("algorithm-runtime", path)
        self.assertEqual(path.read_bytes(), original)
        with patch.object(shutil, "copyfileobj", side_effect=OSError("disk unavailable")):
            with self.assertRaises(OSError):
                package.build_package("algorithm-runtime", path)
        self.assertEqual(path.read_bytes(), original)
        self.assertEqual(list(self.tmp.iterdir()), [path])

    def test_refuses_missing_code_unknown_or_combined_target_and_implicit_dist(self):
        for target in ("all", "ingest,replay", "workstation", "algorithm-runtime"):
            with self.subTest(target=target), self.assertRaises(ValueError):
                package.build_package(target, self.tmp / "service.zip", root=self.tmp)
        with self.assertRaises(ValueError):
            package.release_inputs("gateway", dist=self.tmp)
        self.assertFalse((self.tmp / "service.zip").exists())

    def test_workstation_copies_only_reachable_chunks_and_verified_public_assets(self):
        root = self.tmp / "source"
        dist = self.tmp / "isolated-build"
        (dist / "assets").mkdir(parents=True)
        for name in package._PUBLIC:
            source = root / package.APP / "public" / name
            source.parent.mkdir(parents=True, exist_ok=True)
            source.write_bytes(name.encode())
            (dist / name).parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(source, dist / name)
        (dist / "index.html").write_text('<script type="module" src="/assets/index-12345678.js"></script>')
        (dist / "assets/index-12345678.js").write_text('import("./view-abcdefgh.js")')
        (dist / "assets/view-abcdefgh.js").write_text('let css = "assets/routes-abc12345.css"')
        (dist / "assets/routes-abc12345.css").write_text("body {}")
        for stray in ("assets/old-87654321.js", "assets/debug.js.map", "private.key", "state.json", ".env"):
            (dist / stray).write_bytes(b"not a release input")
        path = package.build_package("workstation", self.tmp / "workstation.zip", dist=dist, root=root)
        with ZipFile(path) as archive:
            expected = {"index.html", "assets/index-12345678.js", "assets/view-abcdefgh.js",
                        "assets/routes-abc12345.css", *package._PUBLIC}
            self.assertEqual(set(archive.namelist()), expected)
        (dist / "contracts/example-brake.wasm").write_bytes(b"damaged")
        with self.assertRaisesRegex(ValueError, "does not match"):
            package.release_inputs("workstation", dist=dist, root=root)
        (dist / "assets/view-abcdefgh.js").unlink()
        with self.assertRaisesRegex(ValueError, "Missing"):
            package.release_inputs("workstation", dist=dist, root=root)
        checkout_dist = root / package.APP / "dist"
        checkout_dist.mkdir()
        with self.assertRaisesRegex(ValueError, "checkout"):
            package.release_inputs("workstation", dist=checkout_dist, root=root)
