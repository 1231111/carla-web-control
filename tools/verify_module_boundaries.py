"""Validate process-owned source trees and their internal module boundaries."""
from __future__ import annotations

import argparse
import ast
import json
import tokenize
from importlib.util import resolve_name
from pathlib import Path
from typing import Iterable


ROOT = Path(__file__).resolve().parents[1]
REQUIRED = ("api", "business", "contracts", "tests", "deploy")
MANIFEST_NAME = "module.json"
PROCESS_SCHEMA = "aw-hil.processes/1"
PROCESS_KINDS = {"http-service", "worker", "web-app"}
ARTIFACTS = {"node_modules", "dist", ".venv", ".pytest_cache", "__pycache__", "data", ".modeling"}
SOURCE_SUFFIXES = {".py", ".ts", ".tsx", ".vue", ".js", ".jsx", ".mjs", ".cjs"}


def _is_artifact(path: Path) -> bool:
    return any(part in ARTIFACTS or part.startswith((".venv", "dist-")) for part in path.parts)


def _iter_manifests(root: Path) -> Iterable[Path]:
    if not root.is_dir():
        return
    for path in root.rglob(MANIFEST_NAME):
        if not _is_artifact(path.relative_to(root)):
            yield path


def _inside(base: Path, candidate: Path) -> bool:
    try:
        candidate.relative_to(base)
    except ValueError:
        return False
    return True


def _owned_path(base: Path, value: object) -> Path | None:
    if not isinstance(value, str) or not value.strip():
        return None
    relative = Path(value)
    if relative.is_absolute() or any(part == ".." for part in relative.parts):
        return None
    target = base / relative
    if not _inside(base.resolve(), target.resolve()):
        return None
    return target


def validate_manifest(path: Path) -> list[str]:
    errors: list[str] = []
    try:
        document = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        return [f"{path}: invalid JSON: {exc}"]
    if not isinstance(document, dict):
        return [f"{path}: manifest must be an object"]
    if not isinstance(document.get("name"), str) or not document["name"].strip():
        errors.append(f"{path}: name must be a non-empty string")
    if document.get("kind") not in {"backend", "frontend", "service", "tool"}:
        errors.append(f"{path}: kind must be backend, frontend, service or tool")
    for field in REQUIRED:
        value = document.get(field)
        target = _owned_path(path.parent, value)
        if not isinstance(value, str) or not value.strip():
            errors.append(f"{path}: {field} must be a relative path")
        elif target is None:
            errors.append(f"{path}: {field} escapes module root: {value}")
        elif field != "tests" and any(part in {"tests", "data"} for part in Path(value).parts):
            errors.append(f"{path}: {field} must not be owned by tests or live data")
        elif not target.exists():
            errors.append(f"{path}: {field} does not exist: {value}")
    return errors


def load_processes(root: Path) -> tuple[list[dict], list[str]]:
    path = root / "modules/processes.json"
    try:
        document = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        return [], [f"{path}: process registry unavailable: {exc}"]
    if (not isinstance(document, dict) or document.get("schemaVersion") != PROCESS_SCHEMA
            or not isinstance(document.get("processes"), list) or not document["processes"]):
        return [], [f"{path}: invalid process registry"]
    errors: list[str] = []
    processes: list[dict] = []
    identities: set[str] = set()
    projects: set[str] = set()
    for row in document["processes"]:
        if not isinstance(row, dict):
            errors.append(f"{path}: each process must be an object")
            continue
        identity = row.get("id")
        if not isinstance(identity, str) or not identity or identity in identities:
            errors.append(f"{path}: process id must be non-empty and unique: {identity}")
        else:
            identities.add(identity)
        kind = row.get("kind")
        if kind not in PROCESS_KINDS:
            errors.append(f"{path}: invalid process kind for {identity}: {kind}")
        project = _owned_path(root, row.get("project"))
        if project is None or not project.is_dir():
            errors.append(f"{path}: missing or escaping project for {identity}: {row.get('project')}")
            continue
        relative = project.relative_to(root)
        if kind == "web-app":
            correct = len(relative.parts) == 2 and relative.parts[0] == "apps"
        else:
            correct = (len(relative.parts) == 4 and relative.parts[0] == "modules"
                       and relative.parts[2] == "services"
                       and row.get("feature") == relative.parts[1])
        if not correct:
            errors.append(f"{path}: {identity} must be an independent service inside its owning feature module")
        if str(relative) in projects:
            errors.append(f"{path}: project belongs to more than one deployment unit: {relative}")
        projects.add(str(relative))
        for field in ("entry", "moduleManifest"):
            target = _owned_path(project, row.get(field))
            if target is None or not target.is_file():
                errors.append(f"{path}: {identity} {field} missing or outside project: {row.get(field)}")
            elif field == "moduleManifest":
                errors.extend(validate_manifest(target))
        processes.append(row)
    return processes, errors


def validate_legacy_module_sources(root: Path) -> list[str]:
    """Old root services may retain data/environments, never a second source tree."""
    errors: list[str] = []
    legacy = root / "services"
    if not legacy.is_dir():
        return errors
    for source in legacy.rglob("*"):
        if not source.is_file():
            continue
        relative = source.relative_to(legacy)
        if _is_artifact(relative):
            continue
        if source.name == MANIFEST_NAME or source.suffix in SOURCE_SUFFIXES:
            errors.append(f"{source}: service source must be moved inside its owning feature module")
    return errors


def _service_projects(root: Path) -> list[Path]:
    return sorted(path for path in (root / "modules").glob("*/services/*") if path.is_dir())


def _production_sources(project: Path) -> Iterable[Path]:
    for path in project.rglob("*.py"):
        relative = path.relative_to(project)
        if (_is_artifact(relative) or any(part in {"tests", "tools", "deploy", "docs", "examples", "vendor", "model-sources"}
                                        for part in relative.parts)
                or path.name.startswith("test_") or path.name == "testing.py"):
            continue
        yield path


def _module_packages(project: Path) -> dict[str, Path]:
    packages = {}
    for manifest in _iter_manifests(project):
        relative = manifest.parent.relative_to(project)
        if relative.parts and all(part.isidentifier() for part in relative.parts):
            packages[".".join(relative.parts)] = manifest.parent
    return packages


def validate_source_boundaries(root: Path) -> list[str]:
    """Check nearest module ownership inside each canonical process source tree."""
    errors: list[str] = []
    for project in _service_projects(root):
        packages = _module_packages(project)
        owners = sorted(packages, key=len, reverse=True)
        for source in _production_sources(project):
            relative = source.relative_to(project)
            qualified = ".".join(relative.with_suffix("").parts)
            owner = next((name for name in owners if qualified.startswith(name + ".")), None)
            if "_shared" in relative.parts:
                continue
            try:
                # Match Python's own encoding handling, including existing
                # UTF-8 BOM files and explicit coding declarations.
                with tokenize.open(source) as stream:
                    tree = ast.parse(stream.read(), filename=str(source))
            except (OSError, SyntaxError, UnicodeError) as exc:
                errors.append(f"{source}: cannot inspect source: {exc}")
                continue
            for node in ast.walk(tree):
                imports: list[str] = []
                if isinstance(node, ast.Import):
                    imports = [alias.name for alias in node.names]
                elif isinstance(node, ast.ImportFrom):
                    imported = node.module or ""
                    if node.level:
                        # A service-root main.py can be imported as a package
                        # by its checkout launcher. Give that local root a
                        # sentinel package so `from .api` stays process-local.
                        package = ".".join(("_owned_process", *relative.parent.parts))
                        try:
                            imported = resolve_name("." * node.level + imported, package)
                            if imported.startswith("_owned_process."):
                                imported = imported[len("_owned_process."):]
                        except (ImportError, ValueError):
                            errors.append(f"{source}:{node.lineno}: relative import escapes the process package")
                            continue
                    imports = [imported + "." + alias.name for alias in node.names if alias.name != "*"] or [imported]
                for imported in imports:
                    feature = project.parent.parent.name
                    process_package = "modules." + feature + ".services." + project.name
                    if imported.startswith("services.") or ".services." in imported and imported.startswith("modules."):
                        if imported != process_package and not imported.startswith(process_package + "."):
                            errors.append(f"{source}:{node.lineno}: cross-process private source import: {imported}")
                    if ((imported == "modules" or imported.startswith("modules."))
                            and ".services." not in imported):
                        local_modules = project / "modules"
                        if not local_modules.is_dir():
                            errors.append(f"{source}:{node.lineno}: modules import must resolve inside this process project")
                    target_owner = next((name for name in owners if imported.startswith(name + ".")), None)
                    if owner is None or target_owner is None or target_owner == owner:
                        continue
                    layer = imported[len(target_owner) + 1:].split(".")[0]
                    if layer in {"domain", "application", "infrastructure"}:
                        errors.append(f"{source}:{node.lineno}: use {target_owner}'s public API or contract")
    return errors


def validate_tree(root: Path = ROOT) -> list[str]:
    processes, errors = load_processes(root)
    manifests = sorted(_iter_manifests(root / "modules"))
    manifests += sorted(_iter_manifests(root / "apps"))
    for manifest in manifests:
        errors.extend(validate_manifest(manifest))
    errors.extend(validate_legacy_module_sources(root))
    errors.extend(validate_source_boundaries(root))
    registered = {row.get("project") for row in processes}
    for directory in _service_projects(root):
        if (directory / MANIFEST_NAME).is_file():
            relative = directory.relative_to(root).as_posix()
            if relative not in registered:
                errors.append(f"{directory}: service source has no independent process registration")
    return errors


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=ROOT)
    args = parser.parse_args(argv)
    errors = validate_tree(args.root.resolve())
    if errors:
        print("\n".join(errors))
        return 1
    print("process and module boundaries: ok")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
