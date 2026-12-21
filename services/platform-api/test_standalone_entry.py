"""Verify the standalone platform entry with private data and no real listener."""
import os
from pathlib import Path
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from app import algorithm_process_contract as algorithms, carla_versions


class PlatformEntryTests(unittest.TestCase):
    def test_source_checkout_preserves_example_and_windows_launcher_resolution(self):
        source = Path(__file__).resolve().parents[2]
        with patch.dict(os.environ, {"AW_HIL_ALGORITHM_PACKAGES": ""}):
            self.assertEqual(algorithms._package_root(), source / "services/platform-api/examples")
        self.assertEqual(carla_versions.ROOT, source)

    def test_flat_release_only_loads_its_own_code_and_never_uses_parent_launcher(self):
        root = Path(self.enterContext(TemporaryDirectory())).resolve()
        # Even a release nested in a directory resembling a checkout is isolated.
        package = root / "services/platform-api"
        (package / "app").mkdir(parents=True)
        source = Path(__file__).resolve().parent
        shutil.copyfile(source / "main.py", package / "main.py")
        for module in (source / "app").glob("*.py"):
            shutil.copyfile(module, package / "app" / module.name)
        (root / "services/platform-api/examples/foreign").mkdir(parents=True)
        (root / "deploy/windows").mkdir(parents=True)
        (root / "deploy/windows/start_all.py").write_text("raise AssertionError('launcher invoked')")
        script = """
import os, pathlib, sys
from unittest.mock import patch
from fastapi import HTTPException
root = pathlib.Path.cwd().resolve()
sys.path.insert(0, str(root))
import main
assert 'app.main' not in sys.modules
from app import algorithm_process_contract as algorithms, carla_versions
assert carla_versions.ROOT is None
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
