"""Run selected existing baselines in temporary stores, without services or sockets."""
from __future__ import annotations

import json
import os
from pathlib import Path
import socket
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch


ROOT = Path(__file__).resolve().parents[3]
PLATFORM = ROOT / "modules/platform/services/platform-api"
TESTS = (
    "test_actor_assets",
    "test_actor_asset_frames",
    "test_actor_asset_bundles",
    "test_actor_asset_cache",
    "test_actor_asset_reviews",
    "test_authoring_execution",
    "test_authoring_lifecycle",
    "test_authoring_contract.AuthoringContractTests",
    "test_scenario_persistence.TestStorage",
    "test_scenario_persistence.TestUnknownKeys",
)
ISOLATED_DIRECTORIES = (
    "AW_HIL_SCENARIO_DIR", "AW_HIL_REPLAY_DIR", "AW_HIL_MANAGEMENT_DIR",
    "AW_HIL_EVALUATION_DIR", "AW_HIL_DATA_CENTER_DIR", "AW_HIL_ALGORITHM_CENTER_DIR",
    "AW_HIL_ACTOR_ASSET_DIR", "AW_HIL_MODEL_STUDIO_DIR", "AW_HIL_RUN_REPOSITORY_DIR",
)
SOCKETPAIR = socket.socketpair
CONNECT = socket.socket.connect
BIND = socket.socket.bind


def forbidden(*args, **kwargs):
    raise RuntimeError("stage1 baseline forbids network and external processes")


def wakeup_socketpair(*args, **kwargs):
    # CPython on Windows uses a private loopback socketpair for asyncio wakeups.
    # Allow only that synchronous stdlib construction, never application sockets.
    with patch.object(socket.socket, "connect", CONNECT), patch.object(socket.socket, "bind", BIND):
        return SOCKETPAIR(*args, **kwargs)


def run():
    for directory in (ROOT, PLATFORM):
        sys.path.insert(0, str(directory))
    report = Path(tempfile.gettempdir()) / "aistar-stage1-backend-baseline.txt"
    with tempfile.TemporaryDirectory(prefix="aistar-stage1-") as temporary:
        isolated = {key: str(Path(temporary) / key.lower()) for key in ISOLATED_DIRECTORIES}
        isolated.update(AW_HIL_REQUIRE_PLATFORM_SESSION="0", AW_HIL_ENABLE_GATEWAY_EXECUTION="0",
                        AW_HIL_ALGORITHM_CENTER_TOKEN_FILE="", AW_HIL_ALGORITHM_CENTER_TOKEN="",
                        AW_HIL_RUN_IDENTITIES="", AW_HIL_CARLA_GATEWAY_URL="")
        with patch.dict(os.environ, isolated), patch.object(socket.socket, "connect", forbidden), \
                patch.object(socket.socket, "bind", forbidden), patch.object(socket, "socketpair", wakeup_socketpair), \
                patch.object(subprocess, "Popen", forbidden):
            suite = unittest.defaultTestLoader.loadTestsFromNames(TESTS)
            with report.open("w", encoding="utf-8") as stream:
                result = unittest.TextTestRunner(stream=stream, verbosity=2).run(suite)
            host = sys.modules.get("app.main")
            if host is not None:
                host.algorithm_catalog.repository.close()
    summary = {"testsRun": result.testsRun, "failures": len(result.failures),
               "errors": len(result.errors), "skipped": len(result.skipped), "report": str(report),
               "failedTests": [str(test) for test, _ in result.failures + result.errors]}
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    return int(not result.wasSuccessful())


if __name__ == "__main__":
    raise SystemExit(run())
