"""Collect or run canonical tests with private stores and no inherited identities."""
from __future__ import annotations

import contextlib
import io
import json
import os
from pathlib import Path
import re
import sys
import tempfile


ROOT = Path(__file__).resolve().parents[3]
PLATFORM = ROOT / "modules/platform/services/platform-api"
OUTPUT = Path(__file__).resolve().parent
DIRECTORIES = (
    "SCENARIO", "REPLAY", "MANAGEMENT", "EVALUATION", "DATA_CENTER",
    "ALGORITHM_CENTER", "ACTOR_ASSET", "MODEL_STUDIO", "RUN_REPOSITORY", "FLEET", "RUN",
)


def run(label):
    if not re.fullmatch(r"[a-z0-9-]+", label):
        raise ValueError("Use a simple output label")
    for name in list(os.environ):
        if name.startswith(("AW_HIL_", "AISTAR_", "AW_CLOUD_", "PG")):
            os.environ.pop(name)
    with tempfile.TemporaryDirectory(prefix="aistar-cleanup-") as directory:
        for name in DIRECTORIES:
            os.environ["AW_HIL_" + name + "_DIR"] = str(Path(directory) / name.lower())
        os.environ.update(AW_HIL_REQUIRE_PLATFORM_SESSION="0", AW_HIL_ENABLE_GATEWAY_EXECUTION="0",
                          AW_HIL_RUN_IDENTITIES="", AW_HIL_CARLA_GATEWAY_URL="http://127.0.0.1:1")
        sys.path[:0] = [str(PLATFORM), str(ROOT), str(ROOT / "modules/simulation/services/simulation-service")]
        os.chdir(PLATFORM)
        # Cross-service fixtures use this package; load it before pytest creates
        # a package with the same generic name for a nested test directory.
        import tests  # noqa: F401
        import pytest

        arguments = ["modules", "-p", "no:cacheprovider", "--import-mode=importlib", "-q"]
        arguments += (["--collect-only"] if "collect" in label else
                      ["--junitxml=" + str(OUTPUT / (label + ".xml"))])
        captured = io.StringIO()
        with contextlib.redirect_stdout(captured), contextlib.redirect_stderr(captured):
            status = pytest.main(arguments)
        (OUTPUT / (label + ".txt")).write_text(captured.getvalue(), encoding="utf-8")
        host = sys.modules.get("app.main")
        if host is not None:
            host.algorithm_catalog.repository.close()
        print(json.dumps({"label": label, "exitCode": int(status), "log": str(OUTPUT / (label + ".txt"))}))
        return int(status)


if __name__ == "__main__":
    raise SystemExit(run(sys.argv[1]))
