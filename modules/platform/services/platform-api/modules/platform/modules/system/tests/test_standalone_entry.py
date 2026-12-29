"""Verify the standalone platform entry with private data and no real listener."""

# The tests belong to this module; process cwd and fixture paths retain their
# original platform location so relocation never selects a different data root.
from pathlib import Path as _ModulePath
import sys as _module_sys
_REPOSITORY_ROOT = next(parent for parent in _ModulePath(__file__).resolve().parents if (parent / 'modules/platform/services/platform-api/run.sh').is_file())
_LEGACY_FILE = str(_REPOSITORY_ROOT / "modules/platform/services/platform-api" / "test_standalone_entry.py")
for _search in (_REPOSITORY_ROOT, _REPOSITORY_ROOT / "modules/platform/services/platform-api"):
    if str(_search) not in _module_sys.path:
        _module_sys.path.insert(0, str(_search))

import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from app import carla_versions
from modules.algorithm_center.domain import process_contract as algorithms


class PlatformEntryTests(unittest.TestCase):
    def test_default_persistent_directories_belong_to_this_service(self):
        from modules._shared.locations import DATA_SERVICE_DIR, SERVICE_DIR
        from app import storage, management_store, evaluation_store, data_center_store, replay_store
        owned = _REPOSITORY_ROOT / "modules/platform/services/platform-api"
        self.assertEqual(SERVICE_DIR, owned)
        self.assertEqual(DATA_SERVICE_DIR, owned)
        defaults = (
            (storage.default_scenario_dir, "AW_HIL_SCENARIO_DIR", owned / "data/scenarios"),
            (management_store.default_management_dir, "AW_HIL_MANAGEMENT_DIR", owned / "data/management"),
            (evaluation_store.default_evaluation_dir, "AW_HIL_EVALUATION_DIR", owned / "app/data/evaluations"),
            (data_center_store.default_data_center_dir, "AW_HIL_DATA_CENTER_DIR", owned / "data/data-center"),
            (replay_store.default_replay_dir, "AW_HIL_REPLAY_DIR", owned / "data/replays"),
        )
        for locator, variable, expected in defaults:
            with self.subTest(variable=variable), patch.dict(os.environ, {variable: ""}):
                self.assertEqual(locator(), expected)
            configured = owned / "explicit-state" / variable
            with self.subTest(override=variable), patch.dict(os.environ, {variable: str(configured)}):
                self.assertEqual(locator(), configured)

    def test_source_checkout_preserves_example_and_windows_launcher_resolution(self):
        source = _REPOSITORY_ROOT
        with patch.dict(os.environ, {"AW_HIL_ALGORITHM_PACKAGES": ""}):
            self.assertEqual(algorithms._package_root(), source / "modules/platform/services/platform-api/modules/algorithm_center/examples")
        self.assertEqual(carla_versions.ROOT, source)

    def test_flat_release_only_loads_its_own_code_and_never_uses_parent_launcher(self):
        root = Path(self.enterContext(TemporaryDirectory())).resolve()
        # Even a release nested in a directory resembling a checkout is isolated.
        package = root / "modules/platform/services/platform-api"
        (package / "app").mkdir(parents=True)
        source = Path(_LEGACY_FILE).resolve().parent
        shutil.copyfile(source / "main.py", package / "main.py")
        for module in (source / "app").glob("*.py"):
            shutil.copyfile(module, package / "app" / module.name)
        # The isolated release carries the exact public modules declared by its
        # current release manifest; it cannot borrow checkout parents at runtime.
        (package / "cluster_runtime").mkdir()
        shared = json.loads((source / "release.json").read_text(encoding="utf-8"))["shared"]
        for name in shared:
            shutil.copyfile(_REPOSITORY_ROOT / "cluster_runtime" / (name + ".py"),
                            package / "cluster_runtime" / (name + ".py"))
        module_root = package / "modules/algorithm_center"
        module_root.mkdir(parents=True)
        source_module = Path(_LEGACY_FILE).resolve().parent / "modules/algorithm_center"
        for source_file in source_module.rglob("*.py"):
            if "tests" in source_file.parts or "data" in source_file.parts or "__pycache__" in source_file.parts:
                continue
            target = module_root / source_file.relative_to(source_module)
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(source_file, target)
        shutil.copyfile(source / "modules/__init__.py", package / "modules/__init__.py")
        for owned_module in (source / "modules").iterdir():
            if not owned_module.is_dir() or owned_module.name in {"scene-editor", "algorithm_center", "__pycache__"}:
                continue
            for source_file in owned_module.rglob("*.py"):
                if any(part in {"tests", "data", "__pycache__"} for part in source_file.relative_to(owned_module).parts):
                    continue
                target = package / "modules" / source_file.relative_to(source / "modules")
                target.parent.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(source_file, target)
        (root / "modules/algorithm_center/examples/foreign").mkdir(parents=True)
        (root / "start_all.bat").write_text("@echo off\necho fixture root BAT")
        script = """
import os, pathlib, sys
from unittest.mock import patch
from fastapi import HTTPException
root = pathlib.Path.cwd().resolve()
sys.path.insert(0, str(root))
import main
assert 'app.main' not in sys.modules
from modules.algorithm_center.domain import process_contract as algorithms
from app import carla_versions
assert carla_versions.ROOT is None
from modules._shared.locations import DATA_SERVICE_DIR, SERVICE_DIR
from app import storage, management_store, evaluation_store, data_center_store, replay_store
assert DATA_SERVICE_DIR == SERVICE_DIR == root
for locator, relative in (
    (storage.default_scenario_dir, 'data/scenarios'),
    (management_store.default_management_dir, 'data/management'),
    (evaluation_store.default_evaluation_dir, 'app/data/evaluations'),
    (data_center_store.default_data_center_dir, 'data/data-center'),
    (replay_store.default_replay_dir, 'data/replays'),
):
    assert locator() == root / relative, (locator.__name__, locator())
try:
    carla_versions._manifest()
except HTTPException as error:
    assert error.status_code == 503
else:
    raise AssertionError('standalone launcher enabled')
try:
    algorithms.resolve_package('foreign')
except ValueError:
    pass
else:
    raise AssertionError('loaded package from parent')
allowed = root / 'approved'
(allowed / 'permitted').mkdir(parents=True)
os.environ['AW_HIL_ALGORITHM_PACKAGES'] = str(allowed)
assert algorithms.resolve_package('permitted') == allowed / 'permitted'
for invalid in ('..', '../foreign', 'unknown'):
    try:
        algorithms.resolve_package(invalid)
    except ValueError:
        continue
    raise AssertionError('unexpected algorithm package')
with patch('uvicorn.run') as start:
    main.main()
    from app.main import app
    start.assert_called_once_with(app, host='127.0.0.1', port=8000, workers=1,
                                  proxy_headers=False, server_header=False)
    assert any(getattr(route, 'path', None) == '/health' for route in app.routes)
assert 'backend' not in sys.modules
"""
        env = {k: v for k, v in os.environ.items()
               if not k.upper().startswith(("AW_HIL_", "AISTAR_", "AW_CLOUD_", "PYTHON"))}
        env.update(AW_HIL_CARLA_GATEWAY_URL="http://127.0.0.1:1")
        result = subprocess.run([sys.executable, "-IB", "-c", script], cwd=package, env=env,
                                capture_output=True, timeout=30)
        self.assertEqual(result.returncode, 0, result.stderr.decode(errors="replace"))
