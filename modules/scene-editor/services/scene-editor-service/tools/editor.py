"""Build and verify the self-contained scene editor with Python 3.12."""
from __future__ import annotations

import argparse
import base64
import hashlib
import importlib.util
import json
import os
from pathlib import Path, PureWindowsPath
import shutil
import subprocess
import sys
import tempfile
import venv
import zipfile

ROOT = Path(__file__).resolve().parents[1]
WEB = ROOT / "web"
API = ROOT / "api"
PYTHON = ROOT / ".venv" / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
if not PYTHON.is_file():
    _spec = importlib.util.spec_from_file_location("scene_editor_local_paths", API / "app/local_paths.py")
    _paths = importlib.util.module_from_spec(_spec)
    _spec.loader.exec_module(_paths)
    _legacy = _paths.legacy_checkout_root(ROOT)
    if _legacy is not None:
        _prior = _legacy / ".venv" / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
        if _prior.is_file():
            PYTHON = _prior
FORMAT = "aw-hil.scene-editor.release/1"
MANIFEST = "MANIFEST.json"
FOUNDATION = "vendor/aw-hil-editor-foundation-1.0.0.tgz"
COMMON = (
    "README.md", "DEPLOY.md", "module.json", "main.py", "requirements.txt", "config/service.env.example",
    "deploy/start_scene_editor.sh", "deploy/start_scene_editor.bat", "deploy/check.py", "deploy/package.py",
    "api/requirements.lock", "api/app/site.py", "api/app/main.py", "tools/editor.py",
    "contracts/xosc-1.0.xsd", "contracts/xosc-1.0.lock.json",
    "tools/configure.py", "tools/carla_import_verify.py", "tools/modeling_import.py",
    "tools/content_pack/pipeline.py",
    "tools/content_pack/executor.py", "tools/content_pack/cli.py",
    "tools/content_pack/prepare_blender.py", "tools/content_pack/ue_adapter.py", "tools/content_pack/ue_inspect.py",
    "tools/content_pack/log_driver.py", "tools/content_pack/upstream-lock.json",
    "tools/esmini/install.py", "tools/esmini/upstream-lock.json", "tools/esmini/LICENSE.md",
    FOUNDATION, FOUNDATION + ".json",
    "tools/roadgen/generate.py", "tools/roadgen/install.py",
    "tools/roadgen/runner.cjs", "tools/roadgen/package.json",
    "tools/roadgen/package-lock.json", "tools/roadgen/upstream-lock.json",
    "tools/blender/run.py", "tools/blender/export_pipeline.py",
    "tools/blender/modeling.py", "tools/blender/awhil_modeling_addon.py",
    "tools/blender/prepare_person.py", "tools/blender/profiles/rocketbox-workbench.json",
    "tools/blender/install.py", "tools/blender/upstream-lock.json",
    "tools/blender/geometry.py", "tools/blender/rigging.py",
    "tools/blender/materials.py", "tools/blender/fbx_materials.py",
    "tools/blender/gltf_materials.py", "tools/blender/preparation.py",
    "tools/blender/frames.py",
    "tools/esmini/authoring-3.9.0.lock.json",
    "tools/blender/blender-lock.json", "tools/blender/profiles/vehicle.json",
    "tools/blender/profiles/pedestrian.json", "tools/blender/profiles/traffic-light.json",
)
SOURCE = (
    "tools/build-foundation.py", "tools/publish-contract.py",
    "tools/blender/test_modeling_readback.py", "tools/blender/test_awhil_modeling_addon.py",
    "model-sources/traffic-light/create_traffic_light_design.py",
    "model-sources/traffic-light/aw-hil-traffic-light-design.blend",
    "model-sources/rocketbox/README.md",
    "model-sources/rocketbox/convert_rocketbox.py",
    "model-sources/rocketbox/encode_preview_textures.py",
    "api/requirements.txt", "api/requirements-dev.lock", "deploy/Dockerfile",
    "deploy/Dockerfile.dockerignore", "deploy/docker-compose.yml",
    "web/package-lock.json", "web/package.json", "web/index.html",
    "web/tsconfig.json", "web/vite.config.ts", "web/vitest.config.ts", "web/src/main.ts",
)
RUNTIME = ("web/dist/index.html",)
ASSETS = {".glb", ".gltf", ".bin", ".png", ".webp", ".jpg", ".jpeg", ".svg", ".md", ".txt", ".json", ".woff2"}


def require(condition, message):
    if not condition:
        raise ValueError(message)


def sha(data):
    return hashlib.sha256(data).hexdigest()


def check_foundation():
    meta = json.loads((ROOT / (FOUNDATION + ".json")).read_bytes())
    file = ROOT / FOUNDATION
    require(meta["file"] == file.name and meta["sha256"] == sha(file.read_bytes()),
            f"Foundation checksum mismatch: {file}")
    if (WEB / "package.json").exists():
        lock = json.loads((WEB / "package-lock.json").read_bytes())
        dep = lock["packages"]["node_modules/@aw-hil/editor-foundation"]
        integrity = base64.b64encode(hashlib.sha512(file.read_bytes()).digest()).decode()
        require(dep["resolved"] == f"file:../{FOUNDATION}" and dep["integrity"] == "sha512-" + integrity,
                "web/package-lock.json foundation mismatch")


def npm(*args):
    exe = shutil.which("npm.cmd" if os.name == "nt" else "npm")
    require(exe, "Install Node.js 24 and npm")
    return [exe, *args]


def run(command, cwd, check=True):
    print("+", *command, f"(cwd={cwd})", flush=True)
    return subprocess.run(command, cwd=cwd, check=check, timeout=1800).returncode


def install(args):
    global PYTHON
    check_foundation()
    dev = args.dev or (WEB / "package.json").is_file()
    lock = "requirements-dev.lock" if dev else "requirements.lock"
    require((API / lock).is_file(), f"Missing api/{lock}")
    if dev:
        require((WEB / "package-lock.json").is_file(), "Missing web/package-lock.json")
    else:
        require((WEB / "dist/index.html").is_file(), "Missing web/dist/index.html")
    # Installation creates this service's own environment; the old interpreter
    # is a checkout-only compatibility fallback, never a relocated virtualenv.
    PYTHON = ROOT / ".venv" / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
    if not PYTHON.exists():
        venv.EnvBuilder(with_pip=True).create(ROOT / ".venv")
    run([PYTHON, "-I", "-m", "pip", "install", "--disable-pip-version-check", "-r", lock], API)
    run([PYTHON, "-I", "-m", "pip", "check"], API)
    if dev:
        run(npm("ci", "--include=dev", "--no-audit", "--no-fund"), WEB)


def test():
    require(PYTHON.is_file(), "Run install first")
    web = run(npm("test"), WEB, check=False)
    targets = [".", "../tests"] if (ROOT / "tests").is_dir() else ["."]
    api = run([PYTHON, "-B", "-m", "pytest", "-ra", *targets], API, check=False)
    require(web == api == 0, f"Tests failed: web={web}, api={api}")


def files(kind):
    check_foundation()
    names = set(COMMON)
    trees = {"api/app": {".py"}, "contracts": {".md", ".json", ".xsd"}, "docs": {".md"}}
    if kind == "runtime":
        names.update(RUNTIME)
        trees["web/dist"] = ASSETS | {".css", ".js"}
        # A JS-only copy can boot while every source model returns 404. Reject
        # incomplete build output before it becomes an independently valid ZIP.
        for public in (ROOT / "web/public").rglob("*"):
            if (not public.is_file() or any(part.startswith(".") for part in public.relative_to(ROOT).parts)
                    or not (public.suffix in ASSETS or public.name in {"LICENSE", "NOTICE"})):
                continue
            built = ROOT / "web/dist" / public.relative_to(ROOT / "web/public")
            require(built.is_file() and sha(built.read_bytes()) == sha(public.read_bytes()),
                    "Runtime public asset missing or changed: " + public.relative_to(ROOT / "web/public").as_posix())
    else:
        names.update(SOURCE)
        trees.update({"web/src": {".vue", ".ts", ".css"}, "web/public": ASSETS,
                      "tests": {".py", ".mjs", ".ts", ".md"}})
        # Every tool, including top-level helpers, is explicitly reviewed in
        # COMMON/SOURCE. Local scripts and installed dependencies never join.
        for pattern in ("api/test_*.py", "api/README.md", "web/README.md", "web/.gitignore"):
            names.update(path.relative_to(ROOT).as_posix() for path in ROOT.glob(pattern))
    for folder, suffixes in trees.items():
        for path in (ROOT / folder).rglob("*"):
            if any(part.startswith(".") for part in path.relative_to(ROOT).parts):
                continue
            if path.is_file() and (path.suffix in suffixes or path.name in {"LICENSE", "NOTICE"}):
                names.add(path.relative_to(ROOT).as_posix())
    for name in sorted(names):
        path = ROOT / name
        require(path.is_file() and path.resolve() == path, f"Missing or redirected file: {name}")
        yield name, path.read_bytes()


def package(args):
    output = args.output.absolute()
    checksum = Path(str(output) + ".sha256")
    listing = Path(str(output) + ".files.json")
    require(not any(p.exists() for p in (output, listing, checksum)), "Output already exists")
    output.parent.mkdir(parents=True, exist_ok=True)
    entries = []
    with tempfile.TemporaryDirectory(dir=output.parent) as work:
        staged = Path(work) / "release.zip"
        with zipfile.ZipFile(staged, "x") as archive:
            for name, data in files(args.kind):
                entries.append({"path": name, "size": len(data), "sha256": sha(data)})
                archive.writestr(zipfile.ZipInfo(name), data, compress_type=zipfile.ZIP_DEFLATED)
            manifest = {"format": FORMAT, "kind": args.kind, "files": entries}
            raw = (json.dumps(manifest, sort_keys=True, indent=2) + "\n").encode()
            archive.writestr(zipfile.ZipInfo(MANIFEST), raw)
        digest = sha(staged.read_bytes())
        staged.rename(output)
    listing.write_bytes(raw)
    checksum.write_text(f"{digest}  {output.name}\n", encoding="utf-8")
    print(f"package={output}\nsha256={digest}\nfiles={len(entries)}")


def parse_manifest(raw, *, historical=False):
    manifest = json.loads(raw)
    require(manifest["format"] == FORMAT and manifest["kind"] in ("source", "runtime"),
            "Unsupported editor release")
    seen = {MANIFEST.casefold()}
    entries = manifest["files"]
    for entry in entries:
        name = entry["path"]
        require(not any(c in name for c in "\\:\x00") and name.casefold() not in seen
                and all(part and (not part.startswith(".") or name == "web/.gitignore") and part == part.rstrip(" .")
                        and not PureWindowsPath(part).is_reserved() for part in name.split("/")),
                f"Invalid or duplicate release path: {name}")
        seen.add(name.casefold())
    required = COMMON + (RUNTIME if manifest["kind"] == "runtime" else SOURCE)
    if not historical:
        allowed_tools = {name.casefold() for name in required if name.startswith("tools/")}
        require(all(not entry["path"].casefold().startswith("tools/")
                    or entry["path"].casefold() in allowed_tools for entry in entries),
                "Unreviewed release tool")
        require(all(name.casefold() in seen for name in required), "Incomplete editor release")
    return entries


def verify_dir(root, expected_manifest=None, *, historical=False):
    if historical:
        require(type(expected_manifest) is str and len(expected_manifest) == 64
                and all(c in "0123456789abcdef" for c in expected_manifest),
                "Historical release needs its previously admitted manifest SHA-256")
    raw = (root / MANIFEST).read_bytes()
    require(not expected_manifest or sha(raw) == expected_manifest, "Release manifest changed")
    entries = parse_manifest(raw, historical=historical)
    for entry in entries:
        path = root / entry["path"]
        require(path.resolve() == path and path.is_file() and path.stat().st_size == entry["size"]
                and sha(path.read_bytes()) == entry["sha256"], f"Deployed file mismatch: {path}")
    print(f"verified={root} files={len(entries)}")
    return sha(raw)


def verify_archive(path, expected, target=None):
    with path.open("rb") as stream:
        digest = hashlib.file_digest(stream, "sha256").hexdigest()
        require(expected and digest == expected.lower(), "Archive SHA-256 mismatch")
        stream.seek(0)
        with zipfile.ZipFile(stream) as archive:
            raw = archive.read(MANIFEST)
            entries = parse_manifest(raw)
            require(sorted(archive.namelist()) == sorted([MANIFEST, *(e["path"] for e in entries)]),
                    "Unexpected or missing archive members")
            for entry in entries:
                name = entry["path"]
                info = archive.getinfo(name)
                require((info.external_attr >> 16) & 0o170000 in (0, 0o100000),
                        f"Disallowed file type: {name}")
                data = archive.read(name)
                require(len(data) == entry["size"] and sha(data) == entry["sha256"],
                        f"Archive content mismatch: {name}")
                if target:
                    out = target / name
                    out.parent.mkdir(parents=True, exist_ok=True)
                    with out.open("xb") as dest:
                        dest.write(data)
            if target:
                (target / MANIFEST).write_bytes(raw)
                verify_dir(target, sha(raw))
    print(f"verified={path} sha256={digest} files={len(entries)}")


def extract(args):
    dest = args.destination.absolute()
    require(not dest.exists() and not dest.is_symlink(), f"Target already exists: {dest}")
    dest.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=dest.parent) as work:
        stage = Path(work).resolve() / "unpacked"
        stage.mkdir()
        verify_archive(args.archive, args.sha256, stage)
        stage.rename(dest)
    print(f"extracted={dest}")


def select_release(args):
    # This records the next foreground launch only. Never kill a service or touch user data.
    state = args.state.resolve()
    state.mkdir(parents=True, exist_ok=True)
    pointer = state / "active.json"
    old = json.loads(pointer.read_bytes()) if pointer.exists() else {}
    if args.command == "rollback":
        require(old.get("previous"), "No previous release")
        root = Path(old["previous"])
        expected = old["previousManifest"]
    else:
        root = args.release.resolve(strict=True)
        expected = old.get("currentManifest") if old.get("current") == str(root) else None
    # A prior admission pinned the exact old manifest. Re-check every listed
    # file, but do not impose this release's newly added tools on that release.
    digest = verify_dir(root, expected, historical=expected is not None)
    if old.get("current") != str(root):
        new = {"current": str(root), "currentManifest": digest,
               "previous": old.get("current"), "previousManifest": old.get("currentManifest")}
        with tempfile.TemporaryDirectory(dir=state) as work:
            staged = Path(work) / "active.json"
            staged.write_text(json.dumps(new, indent=2) + "\n", encoding="utf-8")
            staged.replace(pointer)
    print(f"selected={root}")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("install").add_argument("--dev", action="store_true", help="Require source package")
    sub.add_parser("build")
    sub.add_parser("test")
    for kind in ("source", "runtime"):
        p = sub.add_parser("pack-" + kind)
        p.set_defaults(kind=kind)
        p.add_argument("output", type=Path)
    p = sub.add_parser("extract")
    p.add_argument("archive", type=Path)
    p.add_argument("destination", type=Path)
    p.add_argument("--sha256", required=True)
    p = sub.add_parser("verify")
    p.add_argument("path", type=Path)
    p.add_argument("--sha256", help="Required for ZIP. For directories pass the manifest SHA-256.")
    p = sub.add_parser("activate")
    p.add_argument("release", type=Path)
    p.add_argument("--state", type=Path, required=True)
    sub.add_parser("rollback").add_argument("--state", type=Path, required=True)
    args = parser.parse_args()
    match args.command:
        case "install":
            install(args)
        case "build":
            check_foundation()
            run(npm("run", "build"), WEB)
        case "test":
            test()
        case "pack-source" | "pack-runtime":
            package(args)
        case "extract":
            extract(args)
        case "verify":
            if args.path.is_dir():
                verify_dir(args.path.resolve(), args.sha256)
            else:
                verify_archive(args.path, args.sha256)
        case "activate" | "rollback":
            select_release(args)


if __name__ == "__main__":
    try:
        main()
    except (ValueError, OSError, KeyError, TypeError, subprocess.SubprocessError, zipfile.BadZipFile) as error:
        sys.exit(f"editor: {error}")
