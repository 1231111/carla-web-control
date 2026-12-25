"""Verify the deployment entry, without starting a gateway or connecting to CARLA."""
import os
import importlib.util
from pathlib import Path
import subprocess
import shutil
import sys
from tempfile import TemporaryDirectory
import unittest


class SimulationEntryTests(unittest.TestCase):
    def test_default_state_belongs_to_its_source_or_flat_release_service(self):
        project = Path(__file__).resolve().parents[1]
        def load_layout(file):
            spec = importlib.util.spec_from_file_location("_test_gateway_state_layout", file)
            layout = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(layout)
            return layout
        layout = load_layout(project / "source_layout.py")
        self.assertEqual(layout.default_data_dir(), project / "data")
        with TemporaryDirectory() as folder:
            release = Path(folder) / "gateway"
            release.mkdir()
            shutil.copyfile(project / "source_layout.py", release / "source_layout.py")
            flat = load_layout(release / "source_layout.py")
            self.assertIsNone(flat.checkout_root())
            self.assertEqual(flat.default_data_dir(), release / "data")
            self.assertFalse(flat.default_data_dir().exists())

    def test_gateway_uses_only_service_code_and_private_state(self):
        project = Path(__file__).resolve().parents[1]
        with TemporaryDirectory() as temp:
            env = {k: v for k, v in os.environ.items()
                   if not k.startswith(("AISTAR_", "AW_", "CARLA_"))}
            env.update(AISTAR_DATA_DIR=temp, CARLA_ROOT=temp, AISTAR_AUTO_START_CARLA="0",
                       AISTAR_AUTO_CONNECT_CARLA="0")
            code = """
from pathlib import Path
from unittest.mock import patch
import socket
import sys
sys.path.insert(0, str(Path.cwd()))
with patch.object(socket.socket, 'connect', side_effect=AssertionError('network disabled')):
    import main, bootstrap
    assert Path(bootstrap.__file__).parent == Path.cwd()
    assert bootstrap.DATA_DIR == Path(sys.argv[1]).resolve()
    assert not bootstrap.AUTO_START_CARLA and not bootstrap.AUTO_CONNECT_CARLA
    assert 'backend' not in sys.modules
    assert 'get' in main.app.openapi()['paths']['/api/engine/execution/raw-sensors/{run_id}/{kind}']
    bootstrap.state.scenarios = [{'id': 'private-state-fixture', 'name': 'Persistence fixture'}]
    bootstrap.save_persistent_state()
"""
            result = subprocess.run([sys.executable, "-IB", "-X", "utf8", "-c", code, temp],
                                    cwd=project, env=env, timeout=30, capture_output=True, encoding="utf-8")
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertTrue((Path(temp) / "platform_state.json").is_file())
            reload_code = """
from pathlib import Path
from unittest.mock import patch
import socket
import sys
sys.path.insert(0, str(Path.cwd()))
with patch.object(socket.socket, 'connect', side_effect=AssertionError('network disabled')):
    import bootstrap
    assert bootstrap.DATA_DIR == Path(sys.argv[1]).resolve()
    assert bootstrap.state.scenarios == [{'id': 'private-state-fixture', 'name': 'Persistence fixture'}]
"""
            reopened = subprocess.run([sys.executable, "-IB", "-X", "utf8", "-c", reload_code, temp],
                                      cwd=project, env=env, timeout=30, capture_output=True, encoding="utf-8")
            self.assertEqual(reopened.returncode, 0, reopened.stderr)
