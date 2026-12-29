"""Build one relocatable service ZIP. This command never starts a service."""
from __future__ import annotations

import argparse
import filecmp
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
from tempfile import NamedTemporaryFile
from zipfile import ZIP_DEFLATED, ZipFile, ZipInfo


ROOT = Path(__file__).resolve().parents[2]
APP = "apps/sim-workstation"
# Service-local manifests own release inputs. The builder knows only the locator
# and permitted shared dependencies, never the private modules of another role.
PROJECTS = {
    "gateway": ("S1", "modules/simulation/services/simulation-service"),
    "platform-api": ("S1", "modules/platform/services/platform-api"),
    "algorithm-runtime": ("I1", "modules/algorithm_center/services/algorithm-service"),
    "cloud-control": ("I1", "modules/cloud_control/services/cloud-control-service"),
    "ingest": ("C1", "modules/data_storage/services/ingestion-service"),
    "replay": ("C1", "modules/data_storage/services/replay-service"),
    "replicate": ("C1", "modules/data_storage/services/replication-service"),
    "archive": ("L1", "modules/data_storage/services/archive-service"),
    "hil-gateway": ("I1", "modules/hil_gateway/services/hil-gateway"),
}
SERVICES = (*PROJECTS, "workstation")
_SHARED = {"camera_profiles", "camera_geometry", "camera_ipc", "camera_wire",
           "__init__", "transport", "raw_contracts", "raw", "data_http", "packet_files",
           "archive_reader", "braking_contract", "braking_policy",
           "frame_channel_pb2", "frame_channel_pb2_grpc", "grpc_frame", "exam_contracts", "input_catalog", "exam_transitions", "hil_evidence", "safety_observation", "native_map_geometry"}
_PUBLIC = """
    backgrounds/factory-assembly.jpg.b64 backgrounds/factory-panorama.jpg.b64 backgrounds/SOURCE.md
    contracts/aw-hil-braking-1.0.schema.json contracts/brake-trial.worker.mjs contracts/brake-wasm.mjs
    contracts/example-brake.c contracts/example-brake.wasm models/concept-sedan/concept-sedan.glb.b64.part1
    models/concept-sedan/concept-sedan.glb.b64.part2 models/concept-sedan/SOURCE.md
    models/research-suv/ego-research-suv.glb models/research-suv/LICENSE models/research-suv/NOTICE
    models/research-suv/SOURCE.md models/research-suv/source.json
""".split()
_CHUNK = re.compile(rb"(?<![A-Za-z0-9_.-])([A-Za-z0-9_.-]+-[A-Za-z0-9_-]{8}\.(?:js|css))\b")


def cluster_runtime_stamp(shared, root=ROOT):
    """Contract version plus per-module SHA-256 for the shared code a package carries.

    Each host upgrades independently, so release.json records exactly which
    cluster_runtime bytes were packaged; packaging refuses a stale stamp.
    """
    root = Path(root).resolve(strict=True)
    hashes = {}
    for module in shared:
        path = _regular(root, f"cluster_runtime/{module}.py")
        with path.open("rb") as stream:
            hashes[module] = hashlib.file_digest(stream, "sha256").hexdigest()
    version = None
    if "transport" in shared:
        match = re.search(r'^VERSION = "([^"]+)"$',
                          _regular(root, "cluster_runtime/transport.py").read_text(encoding="utf8"),
                          re.MULTILINE)
        if not match:
            raise ValueError("cluster_runtime transport version not found")
        version = match.group(1)
    return {"version": version, "sha256": hashes}


def _regular(root, relative):
    path = root / relative
    if not path.is_file() or path.resolve(strict=True) != path:
        raise ValueError(f"Missing or redirected release input: {relative}")
    return path


def _workstation(root, dist):
    if not dist:
        raise ValueError("workstation requires --dist from an isolated Vite platform build")
    directory = Path(dist).resolve(strict=True)
    if directory == (root / APP / "dist").resolve():
        raise ValueError("Do not package the checkout's existing dist")
    # vite.platform.config.ts uses Vite's default /assets paths. Include only
    # chunks reachable from this build, including lazy routes and their CSS.
    inputs = {"index.html": _regular(directory, "index.html")}
    html = inputs["index.html"].read_bytes()
    if not re.search(rb'\bsrc="/assets/index-[A-Za-z0-9_-]{8}\.js"', html):
        raise ValueError("Missing Vite platform entry")
    pending = set(_CHUNK.findall(html))
    while pending:
        name = "assets/" + pending.pop().decode("ascii")
        if name not in inputs:
            inputs[name] = _regular(directory, name)
            pending.update(_CHUNK.findall(inputs[name].read_bytes()))
    for name in _PUBLIC:
        inputs[name] = _regular(directory, name)
        if not filecmp.cmp(inputs[name], _regular(root, f"{APP}/public/{name}"), shallow=False):
            raise ValueError(f"Built public asset does not match the release source: {name}")
    return inputs


def release_inputs(service, *, dist=None, root=ROOT):
    root = Path(root).resolve(strict=True)
    if service == "workstation":
        return _workstation(root, dist)
    if dist is not None:
        raise ValueError("--dist is only valid for workstation")
    if service not in PROJECTS:
        raise ValueError(f"Unknown service: {service}")
    host, name = PROJECTS[service]
    project = root / name
    manifest = _regular(project, "release.json")
    spec = json.loads(manifest.read_text(encoding="utf8"))
    if (spec.get("service"), spec.get("host"), spec.get("entry")) != (service, host, "main.py"):
        raise ValueError("Service manifest identity mismatch")
    files, shared = spec["files"], spec["shared"]
    if (files != sorted(set(files)) or shared != sorted(set(shared)) or not set(shared) <= _SHARED
            or not {"main.py", "requirements.txt", "config/service.env.example"} <= set(files)
            or not {"README.md", "DEPLOY.md"}.intersection(files)):
        raise ValueError("Invalid service release manifest")
    if spec.get("clusterRuntime") != cluster_runtime_stamp(shared, root):
        raise ValueError("Stale clusterRuntime stamp in release.json; regenerate it with "
                         "package_service.cluster_runtime_stamp(shared)")
    inputs = {"release.json": manifest}
    for path in files:
        segments = path.split("/")
        if (not re.fullmatch(r"[a-zA-Z0-9_./-]+", path)
                or any(not part or part.startswith((".", "test_")) or part in
                       ("tests", "data", "__pycache__", "cluster_runtime") for part in segments)
                or path not in {"requirements.txt", "README.md", "DEPLOY.md", "module.json", "config/service.env.example"}
                and not path.endswith((".py", ".onnx", ".mjs"))
                and not re.fullmatch(r"contracts/[a-zA-Z0-9_-]+\.md", path)):
            raise ValueError(f"Invalid service input: {path}")
        inputs[path] = _regular(project, path)
    for module in shared:
        path = f"cluster_runtime/{module}.py"
        inputs[path] = _regular(root, path)
    # Platform-hosted modules own their source manifests. Include only the
    # explicitly reviewed module files, never fixtures, live data or siblings.
    bundles = spec.get("moduleBundles", {})
    if bundles and service != "platform-api":
        raise ValueError("Only platform-api may assemble platform-hosted modules")
    if spec.get("modulePackage") is not None:
        if not bundles or spec["modulePackage"] != "modules/__init__.py":
            raise ValueError("Invalid root module package marker")
        inputs["modules/__init__.py"] = _regular(project, "modules/__init__.py")
    for module, paths in bundles.items():
        if not re.fullmatch(r"[a-z][a-z0-9_]*|_shared", module):
            raise ValueError("Invalid module bundle identity")
        if not isinstance(paths, list) or paths != sorted(set(paths)):
            raise ValueError("Module bundle files must be sorted and unique")
        for path in paths:
            segments = path.split("/")
            if (not re.fullmatch(r"[a-zA-Z0-9_./-]+", path)
                    or any(not part or part.startswith((".", "test_")) or part in
                           ("tests", "data", "__pycache__") for part in segments)
                    or not (path.endswith(".py") or path == "module.json"
                            or re.fullmatch(r"modules/[a-z][a-z0-9_]*/module\.json", path)
                            or module == "algorithm_center"
                            and re.fullmatch(r"examples/[a-zA-Z0-9_-]+/manifest\.json", path))):
                raise ValueError(f"Invalid module release input: {module}/{path}")
            name = f"modules/{module}/{path}"
            inputs[name] = _regular(project, name)
    return inputs


def build_package(service, output, *, dist=None, root=ROOT):
    inputs = release_inputs(service, dist=dist, root=root)
    target = Path(output).absolute()
    if target.suffix.lower() != ".zip" or target.is_symlink():
        raise ValueError("--output must be a ZIP file path")
    target.parent.mkdir(parents=True, exist_ok=True)
    with NamedTemporaryFile(dir=target.parent, prefix=".service-", delete=False) as temporary:
        pending = Path(temporary.name)
    try:
        with ZipFile(pending, "w") as archive:
            for name, source in sorted(inputs.items()):
                # Fixed timestamps and modes make identical inputs reproducible.
                info = ZipInfo(name)
                info.create_system = 3
                info.external_attr = 0o100644 << 16
                info.compress_type = ZIP_DEFLATED
                with source.open("rb") as src, archive.open(info, "w") as dst:
                    shutil.copyfileobj(src, dst, 1024 * 1024)
        with ZipFile(pending) as archive:
            if archive.testzip() is not None or set(archive.namelist()) != inputs.keys():
                raise ValueError("Incomplete service ZIP")
        os.replace(pending, target)
    finally:
        pending.unlink(missing_ok=True)
    return target


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("service", choices=SERVICES)
    parser.add_argument("--output", required=True, type=Path)
    parser.add_argument("--dist", type=Path, help="Isolated platform build directory for workstation")
    args = parser.parse_args()
    try:
        result = build_package(args.service, args.output, dist=args.dist)
    except (OSError, ValueError) as error:
        parser.error(str(error))
    with result.open("rb") as stream:
        print(f"{result}  SHA-256 {hashlib.file_digest(stream, 'sha256').hexdigest()}")
