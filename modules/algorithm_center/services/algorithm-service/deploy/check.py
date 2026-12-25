"""Check this service's own source/release boundary, without importing its app."""
from __future__ import annotations

import argparse
import ast
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys

PROJECT = Path(__file__).resolve().parents[1]

def _layout():
    import importlib.util
    spec = importlib.util.spec_from_file_location("_aw_deploy_layout", PROJECT / "source_layout.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _local(relative):
    if not isinstance(relative, str) or not relative:
        raise ValueError("Invalid module path")
    path = PROJECT / relative
    if path.is_symlink():
        raise ValueError("Invalid module path")
    path = path.resolve(strict=True)
    if not path.is_relative_to(PROJECT):
        raise ValueError("Module path escapes its service")
    return path


def check():
    module = json.loads((PROJECT / "module.json").read_text(encoding="utf8"))
    if module["kind"] != "service":
        raise ValueError("Expected a service module")
    runtime_release = (PROJECT / "cluster_runtime").is_dir()
    for key in ("api", "business", "contracts", "tests", "deploy"):
        # Test sources are deliberately excluded from runtime ZIPs, but are
        # required in the source module to prevent an empty test declaration.
        if key != "tests" or not runtime_release:
            _local(module[key])
    release = json.loads((PROJECT / "release.json").read_text(encoding="utf8"))
    for relative in release["files"]:
        path = _local(relative)
        if path.suffix == ".py":
            ast.parse(path.read_text(encoding="utf-8-sig"), filename=str(path))
    shared_root = PROJECT / "cluster_runtime"
    if not shared_root.is_dir():
        shared_root = _layout().shared_root()
    for name, expected in release["clusterRuntime"]["sha256"].items():
        path = shared_root / (name + ".py")
        if path.is_symlink() or hashlib.sha256(path.read_bytes()).hexdigest() != expected:
            raise ValueError("Shared contract stamp mismatch: " + name)
    return {"module": module["name"], "service": release["service"],
            "files": len(release["files"]), "sharedContracts": len(release["shared"])}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--test", action="append", default=[], metavar="PATTERN",
                        help="Run only this local unittest filename pattern; repeat as needed")
    parser.add_argument("--runner", choices=("unittest", "pytest"), default="unittest",
                        help="Use pytest for function-style contract tests")
    args = parser.parse_args()
    try:
        print(json.dumps(check(), sort_keys=True), flush=True)
        for pattern in args.test:
            if Path(pattern).name != pattern or not pattern.startswith("test_") or not pattern.endswith(".py"):
                raise ValueError("--test must name a local test filename pattern")
            if not (PROJECT / "tests").is_dir():
                raise ValueError("Tests belong to the source module and are not included in a runtime ZIP")
            if not any((PROJECT / "tests").glob(pattern)):
                raise ValueError("No local tests match: " + pattern)
            env = dict(os.environ)
            # Source checkout imports the locked shared library by the existing path.
            paths = [str(PROJECT), str(_layout().shared_root().parent)]
            env["PYTHONPATH"] = os.pathsep.join(paths)
            if args.runner == "pytest":
                command = [sys.executable, "-B", "-m", "pytest", "-q",
                           *[str(path.relative_to(PROJECT)) for path in sorted((PROJECT / "tests").glob(pattern))]]
            else:
                probe = ("import sys,unittest; "
                         "suite=unittest.defaultTestLoader.discover('tests',pattern=sys.argv[1]); "
                         "suite.countTestCases() or sys.exit('No unittest cases found; use --runner pytest'); "
                         "result=unittest.TextTestRunner(verbosity=2).run(suite); "
                         "sys.exit(0 if result.wasSuccessful() else 1)")
                command = [sys.executable, "-B", "-c", probe, pattern]
            result = subprocess.run(command, cwd=PROJECT, env=env)
            if result.returncode:
                return result.returncode
    except (OSError, ValueError, KeyError, SyntaxError) as exc:
        parser.exit(1, str(exc) + "\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
