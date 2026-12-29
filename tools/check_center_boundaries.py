"""Stage 1 changed-source lint: syntax, public imports and 800/80 limits."""
from __future__ import annotations

import argparse
import ast
from collections import Counter
from importlib.util import resolve_name
import json
from pathlib import Path
import subprocess
import tokenize


ROOT = Path(__file__).resolve().parents[1]
BASE = "20006271c9ba52e6a44b27418afe8ee9af5518c3"
FRONTEND = "apps/sim-workstation/"
PLATFORM = "modules/platform/services/platform-api/"
SCOPES = (
    FRONTEND + "src/modules/scene-assets/",
    FRONTEND + "src/app/layout/",
    FRONTEND + "src/app/router.test.ts",
    FRONTEND + "src/app/sceneEditorEntry.ts",
    FRONTEND + "src/app/scene-editor-redirect.test.ts",
    FRONTEND + "src/app/views.test.ts",
    FRONTEND + "src/app/scene-assets-host.test.ts",
    FRONTEND + "src/app/live-runtime.test.ts",
    FRONTEND + "src/app/views/SceneEditorEntry.vue",
    FRONTEND + "src/router.ts",
    FRONTEND + "src/shared/theme/",
    FRONTEND + "src/modules/scenarios/api/",
    FRONTEND + "src/modules/scenarios/views/ScenariosView.vue",
    FRONTEND + "src/modules/scenarios/views/scenario-page.test.ts",
    FRONTEND + "src/modules/resource-library/api/",
    FRONTEND + "src/modules/resource-library/views/vehicle-physics-detail.test.ts",
    FRONTEND + "src/modules/service-consoles/models/services.ts",
    FRONTEND + "src/modules/service-consoles/models/navigation.test.ts",
    FRONTEND + "src/modules/algorithms/views/AlgorithmsView.vue",
    FRONTEND + "src/modules/dashboard/views/BenchTaskComposer.vue",
    FRONTEND + "src/modules/dashboard/views/bench-task-composer.css",
    FRONTEND + "src/modules/dashboard/views/benchTaskRoute.test.ts",
    FRONTEND + "src/modules/closed-loop/views/pages.test.ts",
    FRONTEND + "src/modules/requirements/views/TenderRequirementsView.vue",
    FRONTEND + "src/modules/requirements/views/TenderRequirementsView.test.ts",
    FRONTEND + "src/modules/requirements/views/CapabilityEvidence.vue",
    "modules/scene-editor/services/scene-editor-service/api/app/site.py",
    "modules/scene-editor/services/scene-editor-service/api/test_site.py",
    "modules/scene-editor/services/scene-editor-service/web/src/sceneEntry.ts",
    "modules/scene-editor/services/scene-editor-service/web/src/sceneEntry.test.ts",
    "start_all.bat",
    "deploy/windows/platform_services.py",
    "deploy/windows/test_platform_services.py",
    "deploy/windows/test_start_all.py",
    PLATFORM + "modules/platform/modules/scene_assets/",
    PLATFORM + "modules/platform/modules/scenarios/api/catalog_port.py",
    PLATFORM + "modules/platform/modules/resource_library/api/catalog_port.py",
    PLATFORM + "modules/platform/modules/resource_library/domain/modeling_binding.py",
    PLATFORM + "modules/platform/modules/resource_library/application/handlers.py",
    PLATFORM + "modules/platform/modules/resource_library/tests/test_dynamics_report_boundary.py",
    PLATFORM + "modules/platform/modules/resource_library/tests/test_catalog_read_port.py",
    PLATFORM + "modules/platform/modules/tasks/api/",
    PLATFORM + "modules/platform/modules/tasks/tests/test_modeling_candidate_boundary.py",
    PLATFORM + "modules/platform/modules/tasks/domain/modeling_candidates.py",
    PLATFORM + "modules/platform/modules/evaluation/api/",
    PLATFORM + "modules/platform/modules/evaluation/tests/test_dynamics_report_boundary.py",
    PLATFORM + "modules/platform/api/router.py",
    "docs/verification/six-center-stage1/run_baseline.py",
    "tools/check_center_boundaries",
    "tools/test_check_center_boundaries",
)
SUFFIXES = {".py", ".ts", ".tsx", ".vue", ".js", ".mjs", ".cjs", ".css", ".bat"}


def git(root, *arguments, required=True):
    result = subprocess.run(["git", "-C", str(root), *arguments], capture_output=True)
    if required and result.returncode:
        raise ValueError(result.stderr.decode("utf-8", errors="replace").strip())
    return result


def changed_sources(root, base):
    tracked = git(root, "diff", "--name-only", "-z", "--diff-filter=ACMR", base).stdout
    untracked = git(root, "ls-files", "--others", "--exclude-standard", "-z").stdout
    paths = {part.decode("utf-8") for part in (tracked + untracked).split(b"\0") if part}
    return sorted(path for path in paths if Path(path).suffix in SUFFIXES)


def deleted_sources(root, base):
    result = git(root, "diff", "--name-only", "-z", "--diff-filter=D", base)
    return sorted(part.decode("utf-8") for part in result.stdout.split(b"\0") if part)


def frontend_discovery_errors(root, paths):
    modules = FRONTEND + "src/modules/"
    owners = {path[len(modules):].split("/")[0] for path in paths if path.startswith(modules)}
    errors = []
    for owner in sorted(owners):
        directory = root / modules / owner
        manifest = directory / "module.json"
        if not manifest.is_file():
            errors.append(f"{manifest.relative_to(root)}: surviving module needs its manifest")
            continue
        document = json.loads(manifest.read_text(encoding="utf-8"))
        for relative in document.get("businessDirectories", []):
            target = directory / relative
            if not target.is_dir() or not any(path.is_file() for path in target.rglob("*")):
                errors.append(f"{manifest.relative_to(root)}: business directory has no surviving tracked content: {relative}")
        discovery = document.get("testDiscovery")
        if not isinstance(discovery, dict):
            errors.append(f"{manifest.relative_to(root)}: testDiscovery must be an object")
            continue
        patterns = discovery.get("include", [])
        host = discovery.get("hostIntegration", [])
        if not isinstance(patterns, list) or not patterns or not all(isinstance(pattern, str) and pattern for pattern in patterns):
            errors.append(f"{manifest.relative_to(root)}: testDiscovery.include must be non-empty")
            continue
        local = any(path.is_file() for pattern in patterns for path in directory.glob(pattern))
        if not isinstance(host, list) or not all(isinstance(pattern, str) and pattern for pattern in host):
            errors.append(f"{manifest.relative_to(root)}: hostIntegration must be an array of test patterns")
            continue
        external = any(path.is_file() for pattern in host for path in (root / FRONTEND).glob(pattern))
        if not local and not external:
            errors.append(f"{manifest.relative_to(root)}: testDiscovery has no surviving behavior tests")
    return errors


def in_scope(path):
    return any(path.startswith(scope) if scope.endswith("/") else path == scope
               or scope.startswith("tools/") and path.startswith(scope) for scope in SCOPES)


def baseline_source(root, base, path):
    result = git(root, "show", f"{base}:{path}", required=False)
    return result.stdout.decode("utf-8-sig") if result.returncode == 0 else None


def python_imports(tree, relative):
    package = ".".join(Path(relative).parent.parts)
    for node in ast.walk(tree):
        names = []
        if isinstance(node, ast.Import):
            names = [alias.name for alias in node.names]
        elif isinstance(node, ast.ImportFrom):
            imported = node.module or ""
            if node.level:
                imported = resolve_name("." * node.level + imported, package)
            names = [imported + "." + alias.name for alias in node.names]
        for name in names:
            yield node.lineno, name


def python_owner(name):
    parts = name.split(".")
    if len(parts) > 3 and parts[:3] == ["modules", "platform", "modules"]:
        return ".".join(parts[:4])
    return None


def python_lint(path, source, baseline):
    errors = []
    try:
        tree = ast.parse(source, filename=path)
    except SyntaxError as error:
        return [f"{path}:{error.lineno}: syntax: {error.msg}"]
    for node in ast.walk(tree):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            start = min([node.lineno, *(d.lineno for d in node.decorator_list)])
            count = node.end_lineno - start + 1
            if count > 80:
                errors.append(f"{path}:{start}: function {node.name} has {count} lines (max 80)")
        if (isinstance(node, ast.Call) and isinstance(node.func, ast.Name)
                and node.func.id == "breakpoint"):
            errors.append(f"{path}:{node.lineno}: debugger breakpoint is forbidden")
    if not path.startswith(PLATFORM):
        return errors
    relative = path[len(PLATFORM):]
    owner = python_owner(".".join(Path(relative).with_suffix("").parts))
    try:
        old = Counter(name for _, name in python_imports(ast.parse(baseline), relative)) if baseline else Counter()
        for line, name in python_imports(tree, relative):
            if old[name]:
                old[name] -= 1
                continue
            target = python_owner(name)
            if owner and target and owner != target:
                layer = name[len(target) + 1:].split(".")[0]
                if layer not in {"api", "contracts"}:
                    errors.append(f"{path}:{line}: use {target}'s public api or contracts: {name}")
    except (ImportError, ValueError, SyntaxError) as error:
        errors.append(f"{path}: cannot inspect import boundary: {error}")
    return errors


def inspect_sources(root, base, paths, deleted=()):
    errors, frontend = [], []
    for path in paths:
        target = root / path
        if not target.resolve().is_relative_to(root.resolve()) or not target.is_file():
            errors.append(f"{path}: source missing or outside workspace")
            continue
        with tokenize.open(target) as stream:
            source = stream.read()
        if len(source.splitlines()) > 800:
            errors.append(f"{path}: file has {len(source.splitlines())} lines (max 800)")
        baseline = baseline_source(root, base, path)
        if target.suffix == ".py":
            errors.extend(python_lint(path, source, baseline))
        elif target.suffix != ".bat":
            frontend.append({"path": path, "source": source, "baseline": baseline})
    if frontend or deleted:
        result = subprocess.run(["node", str(ROOT / "tools/check_center_boundaries.mjs")],
                                input=json.dumps({"root": str(root), "files": frontend, "deleted": list(deleted)}),
                                text=True, capture_output=True, encoding="utf-8")
        if result.returncode:
            errors.append("frontend checker failed: " + result.stderr.strip())
        else:
            errors.extend(json.loads(result.stdout)["errors"])
    return errors


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=ROOT)
    parser.add_argument("--base", default=BASE)
    parser.add_argument("--paths", nargs="+", help="Explicit stage 1 source paths; rejects paths outside scope")
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args(argv)
    root = args.root.resolve()
    try:
        changed = args.paths or changed_sources(root, args.base)
        deleted = deleted_sources(root, args.base)
        selected = [path for path in changed if in_scope(path)]
        errors = [f"{path}: explicit path outside stage 1 scope" for path in args.paths or [] if not in_scope(path)]
        errors.extend(inspect_sources(root, args.base, selected, deleted))
        errors.extend(frontend_discovery_errors(root, selected + deleted))
        report = {"base": args.base, "checked": selected,
                  "deletedSources": deleted,
                  "outsideStage1Scope": [path for path in changed if not in_scope(path)], "errors": errors}
        print(json.dumps(report, ensure_ascii=False, indent=2) if args.json else
              "\n".join(errors or [f"stage 1 source lint: {len(selected)} files passed (scoped; not whole repository)"]))
        return int(bool(errors))
    except (OSError, UnicodeError, ValueError) as error:
        print(f"stage 1 source lint failed: {error}")
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
