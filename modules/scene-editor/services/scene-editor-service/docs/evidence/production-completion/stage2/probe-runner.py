"""Repeatable pinned offline-player verification, never a CARLA/model test.

Run with the module virtualenv Python and --executable <pinned esmini.exe>.
The explicit repository protocol fixture is not a production vehicle or road.
The executable is real and is admitted against the repository upstream lock.
"""
from __future__ import annotations

import argparse
import asyncio
import json
import os
from pathlib import Path
import subprocess
import sys

API = Path(__file__).resolve().parents[4] / "api"
sys.path.insert(0, str(API))

from app.offline_tool_runner import run_esmini_async
from app.tool_lock import esmini_status
from app.xosc_export import export_xosc
from test_xosc_export import payload, rehash


async def exercise():
    status = await esmini_status()
    if status["status"] != "ready":
        return {"scope": "real-pinned-offline-tool-probe", "tool": status, "passed": False}
    value = payload()
    value["document"]["actors"][0]["behaviors"] = [
        {"action": "stop", "trigger": {"type": "time", "value": 5., "comparison": "at-least"}},
    ]
    raw, manifest = export_xosc(rehash(value))
    phases = []
    result = await run_esmini_async(raw, bytes.fromhex(value["roadBytes"]), phase_callback=phases.append)
    return {"scope": "real-pinned-esmini-with-explicit-protocol-fixture",
            "inputIsProductionAsset": False, "carlaContacted": False,
            "productionAccepted": False, "tool": status, "phases": phases,
            "input": {"documentSha256": manifest["documentSha256"],
                      "roadSha256": manifest["roadSha256"], "xoscSha256": manifest["members"]["scene.xosc"]},
            "result": result, "passed": result.get("passed") is True}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--executable", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    if not args.executable.is_absolute() or not args.output.is_absolute():
        parser.error("executable and output paths must be absolute")
    os.environ["ESMINI_BIN"] = str(args.executable)
    result = asyncio.run(exercise())
    revision = subprocess.run(["git", "rev-parse", "HEAD"], cwd=API, check=True,
                              text=True, capture_output=True).stdout.strip()
    result["baselineCommit"] = revision
    result["implementationIsUncommittedStage2"] = True
    args.output.write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({"passed": result["passed"], "output": str(args.output)}, ensure_ascii=True))
    return 0 if result["passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
