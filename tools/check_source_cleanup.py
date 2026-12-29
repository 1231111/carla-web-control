"""Read-only cleanup gate: tracked source references, manifests and changed-source lint."""
from __future__ import annotations

import argparse
import ast
from collections import defaultdict
from importlib.util import resolve_name
import json
from pathlib import Path
import subprocess
import sys
import tokenize

sys.path.insert(0, str(Path(__file__).resolve().parent))
from check_center_boundaries import baseline_source, frontend_discovery_errors, inspect_sources, python_lint
from verify_module_boundaries import validate_tree


ROOT = Path(__file__).resolve().parents[1]
BASE = "6a36e1dd082b2f10d552a97353d07c2804f00318"
SOURCE_SUFFIXES = {".py", ".ts", ".tsx", ".vue", ".js", ".mjs", ".cjs", ".css", ".bat"}
ARTIFACT_PARTS = {"data", "dist", "node_modules", ".module-builds", "__pycache__", "vendor"}
APPROVED_ARTIFACT_PATHS = (
    "frontend", "apps/sim-workstation/dist", "apps/sim-workstation/.module-builds",
    ".local-cache/submit-tree-check", ".local-cache/submit-tree-check-final",
    ".local-cache/submit-tree-check.zip", ".local-cache/submit-tree-check-final.zip",
    "backend", ".venv314_backup_20260622_143947",
)


def git_paths(root, *arguments):
    result = subprocess.run(["git", "-C", str(root), *arguments], capture_output=True, check=True)
    return sorted(part.decode("utf-8") for part in result.stdout.split(b"\0") if part)


def source_path(path):
    parts = Path(path).parts
    return (Path(path).suffix in SOURCE_SUFFIXES and not any(
        part in ARTIFACT_PARTS or part.startswith((".venv", "dist-")) for part in parts)
        and not path.startswith(("docs/", ".local-cache/")) and "/docs/" not in path)


def artifact_status(root, tracked):
    return [{"path": path, "existsLocally": (root / path).exists(),
             "survivingTrackedFiles": sum(item == path or item.startswith(path + "/") for item in tracked),
             "approvalMeansDeletionExecuted": False}
            for path in APPROVED_ARTIFACT_PATHS]


def protected_deletions(deleted):
    errors = []
    for path in deleted:
        approved = any(path == allowed or path.startswith(allowed + "/") for allowed in APPROVED_ARTIFACT_PATHS)
        sensitive = ("data" in Path(path).parts or path.startswith("docs/") or "/docs/" in path
                     or any(part in {".venv", ".venv312", "node_modules", "vendor"} for part in Path(path).parts))
        if sensitive and not approved:
            errors.append(f"unapproved protected deletion (data/evidence/environment/dependency): {path}")
    return errors


def python_roots(root):
    registry = json.loads((root / "modules/processes.json").read_text(encoding="utf-8"))
    projects = [row["project"] for row in registry["processes"] if row["kind"] != "web-app"]
    projects.append("modules/scene-editor/services/scene-editor-service/api")
    return sorted(set(projects + [""]), key=len, reverse=True)


def module_location(path, roots):
    for project in roots:
        if not project or path.startswith(project + "/"):
            relative = Path(path[len(project) + 1:] if project else path)
            parts = list(relative.with_suffix("").parts)
            if parts[-1] == "__init__":
                parts.pop()
            return project, ".".join(parts)
    raise ValueError("cannot locate Python source: " + path)


def imported_names(tree, qualifier, is_package):
    package = qualifier if is_package else qualifier.rpartition(".")[0]
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                yield node.lineno, alias.name
        elif isinstance(node, ast.ImportFrom):
            name = node.module or ""
            if node.level:
                try:
                    name = resolve_name("." * node.level + name, package)
                except (ImportError, ValueError):
                    continue  # Existing process boundary lint owns malformed relative imports.
            yield node.lineno, name
            for alias in node.names:
                if alias.name != "*":
                    yield node.lineno, name + "." + alias.name
        elif isinstance(node, ast.Call):
            function = node.func.id if isinstance(node.func, ast.Name) else getattr(node.func, "attr", "")
            index = 1 if function == "alias_legacy" else 0
            if function in {"import_module", "__import__", "alias_legacy"} and len(node.args) > index:
                argument = node.args[index]
                if isinstance(argument, ast.Constant) and isinstance(argument.value, str):
                    yield node.lineno, argument.value


def python_deleted_imports(root, sources, deleted, roots):
    removed = defaultdict(dict)
    for path in deleted:
        if path.endswith(".py"):
            project, qualifier = module_location(path, roots)
            removed[project][qualifier] = path
    errors = []
    for path in sources:
        if not path.endswith(".py") or not source_path(path):
            continue
        project, qualifier = module_location(path, roots)
        try:
            with tokenize.open(root / path) as stream:
                tree = ast.parse(stream.read(), filename=path)
        except (OSError, SyntaxError, UnicodeError) as error:
            errors.append(f"{path}: cannot parse surviving Python source: {error}")
            continue
        candidates = {**removed[""], **removed[project]}
        for line, name in imported_names(tree, qualifier, Path(path).name == "__init__.py"):
            for missing, target in candidates.items():
                if name == missing or name.startswith(missing + "."):
                    errors.append(f"{path}:{line}: import references deleted Python source {target}")
    return sorted(set(errors))


def manifest_errors(root, tracked):
    errors = validate_tree(root)
    frontend = [path for path in tracked if path.startswith("apps/sim-workstation/src/modules/")
                and path.endswith("/module.json")]
    errors.extend(frontend_discovery_errors(root, frontend))
    errors.extend(declared_entries_errors(root, tracked))
    return errors


def declared_entries_errors(root, tracked):
    errors = []
    roots = python_roots(root) if (root / "modules/processes.json").is_file() else [""]
    for path in tracked:
        if not path.endswith("module.json") or not (root / path).is_file():
            continue
        document = json.loads((root / path).read_text(encoding="utf-8"))
        for key in ("checkEntry", "packageEntry", "configuration"):
            if key in document and not (root / path).parent.joinpath(document[key]).is_file():
                errors.append(f"{path}: missing declared {key}: {document[key]}")
        project, _ = module_location(path, roots)
        for name in document.get("importModules", []):
            target = root / project / name.replace(".", "/")
            if not target.with_suffix(".py").is_file() and not (target / "__init__.py").is_file():
                errors.append(f"{path}: missing declared importModules source: {name}")
    return errors


def baseline_test_aliases(root, base):
    project = "modules/platform/services/platform-api/"
    aliases = {}
    for path in git_paths(root, "ls-tree", "-r", "--name-only", "-z", base, "--", project):
        name = Path(path).stem
        if Path(path).parent.as_posix() != project.rstrip("/") or not (name.startswith("test_") or name == "native_run_test_fixture"):
            continue
        source = baseline_source(root, base, path)
        for node in ast.walk(ast.parse(source)):
            if not isinstance(node, ast.Call) or not node.args:
                continue
            function = node.func.id if isinstance(node.func, ast.Name) else getattr(node.func, "attr", "")
            value = node.args[0]
            if function == "_import_module" and isinstance(value, ast.Constant) and isinstance(value.value, str) and ".tests." in value.value:
                aliases[name] = value.value
    return aliases


def canonical_test_baseline(source, aliases):
    tree = ast.parse(source)
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                alias.name = aliases.get(alias.name, alias.name)
        elif isinstance(node, ast.ImportFrom) and node.level == 0:
            node.module = aliases.get(node.module, node.module)
    return ast.unparse(tree)


def changed_lint(root, base, checked, deleted):
    python = [path for path in checked if path.endswith(".py")]
    errors = inspect_sources(root, base, [path for path in checked if path not in python], deleted)
    aliases = baseline_test_aliases(root, base)
    for path in python:
        with tokenize.open(root / path) as stream:
            source = stream.read()
        if len(source.splitlines()) > 800:
            errors.append(f"{path}: file has {len(source.splitlines())} lines (max 800)")
        baseline = baseline_source(root, base, path)
        if baseline and "/tests/" in path:
            baseline = canonical_test_baseline(baseline, aliases)
        errors.extend(python_lint(path, source, baseline))
    return errors, aliases


def release_errors(root):
    sys.path.insert(0, str(root))
    from deploy.cluster.package_service import PROJECTS, release_inputs
    errors, releases = [], {}
    for service in PROJECTS:
        try:
            releases[service] = len(release_inputs(service, root=root))
        except (OSError, ValueError, KeyError) as error:
            errors.append(f"release {service}: {error}")
    editor = root / "modules/scene-editor/services/scene-editor-service/tools/editor.py"
    tree = ast.parse(editor.read_text(encoding="utf-8-sig"))
    constants = {}
    for node in tree.body:
        if not isinstance(node, ast.Assign) or len(node.targets) != 1 or not isinstance(node.targets[0], ast.Name):
            continue
        name = node.targets[0].id
        if name in {"FOUNDATION", "COMMON", "SOURCE"}:
            constants[name] = manifest_literal(node.value, constants)
        if name in {"COMMON", "SOURCE"}:
            for relative in constants[name]:
                if not (editor.parents[1] / relative).is_file():
                    errors.append(f"editor source release: missing declared source {relative}")
    return errors, releases


def manifest_literal(node, constants):
    if isinstance(node, ast.Name) and node.id in constants:
        return constants[node.id]
    if isinstance(node, (ast.Tuple, ast.List)):
        return [manifest_literal(item, constants) for item in node.elts]
    if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Add):
        return manifest_literal(node.left, constants) + manifest_literal(node.right, constants)
    return ast.literal_eval(node)


def check(root, base):
    tracked = git_paths(root, "ls-files", "-z")
    untracked = git_paths(root, "ls-files", "--others", "--exclude-standard", "-z")
    current = sorted({path for path in tracked + untracked if (root / path).is_file()})
    deleted = git_paths(root, "diff", "--name-only", "-z", "--diff-filter=D", base)
    changed = git_paths(root, "diff", "--name-only", "-z", "--diff-filter=ACMR", base)
    changed += untracked
    checked = sorted({path for path in changed if source_path(path)})
    references = python_deleted_imports(root, current, deleted, python_roots(root))
    errors, aliases = changed_lint(root, base, checked, deleted)
    errors.extend(references)
    errors.extend(protected_deletions(deleted))
    errors.extend(manifest_errors(root, current))
    release_failures, releases = release_errors(root)
    errors.extend(release_failures)
    return {"base": base, "checked": checked, "deleted": deleted,
            "pythonReferenceSources": sum(path.endswith(".py") and source_path(path) for path in current),
            "releaseInputs": releases, "approvedArtifactPaths": artifact_status(root, current),
            "baselineTestShimAliases": aliases,
            "errors": sorted(set(errors)),
            "limits": ["literal static imports; computed module paths need review",
                       "ignored/local data, environments and build artifacts are not source scanned",
                       "no service imports, listeners, builds, package writes or runtime verification"]}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=ROOT)
    parser.add_argument("--base", default=BASE)
    args = parser.parse_args(argv)
    try:
        report = check(args.root.resolve(), args.base)
        print(json.dumps(report, ensure_ascii=False, indent=2))
        return int(bool(report["errors"]))
    except (OSError, ValueError, KeyError, subprocess.CalledProcessError) as error:
        print(json.dumps({"error": str(error)}, ensure_ascii=False))
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
