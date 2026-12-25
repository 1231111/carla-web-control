"""Module-local deployment commands for the existing platform host."""
from __future__ import annotations

import argparse
import compileall
import json
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory


def source_root(module_file):
    parents = Path(module_file).resolve().parents
    root = next((path for path in parents
                 if (path / "app/main.py").is_file()
                 and (path / "modules/_shared").is_dir()), None)
    if root is None:
        raise ValueError("Module must belong to its own platform process source or release")
    if str(root) not in sys.path:
        sys.path.insert(0, str(root))
    return root


def _private_environment(root, directory):
    env = {key: value for key, value in os.environ.items()
           if not key.startswith(("AW_HIL_", "AISTAR_", "AW_CLOUD_"))}
    for name in ("SCENARIO", "MANAGEMENT", "EVALUATION", "DATA_CENTER", "REPLAY",
                 "ACTOR_ASSET", "MODEL_STUDIO", "FLEET", "RUN"):
        env["AW_HIL_" + name + "_DIR"] = str(Path(directory) / name.lower())
    # A catalog derives its private writer root from each management root.
    env["AW_HIL_CARLA_GATEWAY_URL"] = "http://127.0.0.1:1"
    env["NO_PROXY"] = env["no_proxy"] = "127.0.0.1,localhost,::1"
    env["PYTHONPATH"] = str(root)
    return env


def check(module_file):
    root = source_root(module_file)
    directory = Path(module_file).resolve().parents[1]
    parser = argparse.ArgumentParser(description="Check this module without starting a service")
    parser.add_argument("--list-tests", action="store_true")
    parser.add_argument("--import", dest="import_sources", action="store_true")
    parser.add_argument("--test", action="store_true", help="Run this module's canonical unittest modules")
    parser.add_argument("--runner", choices=("unittest", "pytest"), default="unittest")
    args = parser.parse_args()
    spec = json.loads((directory / "module.json").read_text(encoding="utf8"))
    # A top-level feature owns all of its nested module tests; individual
    # submodule commands retain their narrower scope.
    tests = sorted(".".join(path.relative_to(root).with_suffix("").parts)
                   for path in directory.rglob("test_*.py")
                   if "tests" in path.relative_to(directory).parts
                   and "__pycache__" not in path.parts)
    if args.list_tests:
        print("\n".join(tests))
        return 0
    if not compileall.compile_dir(str(directory), quiet=1):
        return 1
    if args.import_sources:
        imports = spec.get("importModules", [])
        if imports:
            with TemporaryDirectory(prefix="aw-hil-module-import-") as private:
                env = _private_environment(root, private)
                code = "import importlib; " + "; ".join("importlib.import_module(" + repr(name) + ")" for name in imports)
                result = subprocess.run([sys.executable, "-B", "-c", code], cwd=root, env=env, check=False)
                if result.returncode:
                    return result.returncode
    if args.test:
        if not tests:
            parser.error("No module tests found")
        # Importing the platform loads its repositories. Test commands must
        # never select the checkout's real data or inherited runtime secrets.
        with TemporaryDirectory(prefix="aw-hil-module-tests-") as directory:
            env = _private_environment(root, directory)
            if args.runner == "pytest":
                test_files = [str(root.joinpath(*name.split(".")).with_suffix(".py")) for name in tests]
                command = [sys.executable, "-B", "-m", "pytest", *test_files]
            else:
                # unittest can return success for a file containing only pytest
                # functions. Require actual discovered cases before execution.
                code = ("import sys,unittest; suite=unittest.defaultTestLoader.loadTestsFromNames(sys.argv[1:]); "
                        "count=suite.countTestCases(); "
                        "print('discovered cases:',count); "
                        "result=unittest.TextTestRunner().run(suite) if count else None; "
                        "sys.exit(0 if result is not None and result.wasSuccessful() else 1)")
                command = [sys.executable, "-B", "-c", code, *tests]
            return subprocess.run(command, cwd=root, env=env, check=False).returncode
    print(json.dumps({"module": spec["name"], "syntax": "passed", "tests": len(tests),
                      "host": "platform-api", "serviceStarted": False}, ensure_ascii=False))
    return 0


def package(module_file):
    service_root = source_root(module_file)
    parser = argparse.ArgumentParser(description="Package the existing platform host with this module")
    parser.add_argument("--output", required=True, type=Path)
    args = parser.parse_args()
    root = next((parent for parent in service_root.parents
                 if service_root == parent / "modules/platform/services/platform-api"
                 and (parent / "PRODUCT_SPEC.md").is_file()
                 and (service_root / "run.sh").is_file()), None)
    if root is None or not (root / "deploy/cluster/package_service.py").is_file():
        parser.error("Packaging requires the source checkout; the extracted runtime is already a release")
    if str(root) not in sys.path:
        sys.path.insert(0, str(root))
    from deploy.cluster.package_service import build_package
    result = build_package("platform-api", args.output, root=root)
    print(result)
    return 0
