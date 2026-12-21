"""Load the production entry point without opening a listener or connecting to CARLA."""
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest


class GatewayBootstrapTests(unittest.TestCase):
    def test_main_wires_task_controller_and_session_checkpoint(self):
        # The gateway assembles its controllers and starts a worker at import time.
        # Keep that process and all its persistence separate from the workstation.
        with TemporaryDirectory() as directory:
            env = {k: v for k, v in os.environ.items()
                   if not k.startswith(("AISTAR_", "CARLA_", "AW_HIL_", "AW_CLOUD_"))}
            env.update(AISTAR_DATA_DIR=directory, CARLA_ROOT=directory,
                       AISTAR_SESSION_CHECKPOINT_FILE=str(Path(directory) / "session-resume.json"),
                       AISTAR_AUTO_START_CARLA="0", AISTAR_AUTO_CONNECT_CARLA="0")
            probe = """
from unittest.mock import patch
from main import app
import bootstrap
from interfaces.http import engine_session_controller, task_controller

assert "post" in app.openapi()["paths"]["/api/spawn/if-empty/verified"]
assert engine_session_controller.engine_session()["connected"] is False
checkpoint = bootstrap._launcher_checkpoint
assert checkpoint.can_publish is task_controller.spawn_is_settled
with patch.object(checkpoint, "update") as update:
    task_controller.require_task_controller_dependencies().checkpoint_session()
    update.assert_called_once_with(bootstrap.state)
"""
            result = subprocess.run([sys.executable, "-E", "-X", "utf8", "-c", probe],
                                    cwd=Path(__file__).resolve().parents[1], env=env, timeout=30,
                                    capture_output=True, encoding="utf-8", errors="replace")
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertTrue((Path(directory) / "platform_state.json").is_file())
