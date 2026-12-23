"""Real pinned offline-player re-read of six retained roadgen originals.

Actor/OSC data is an explicit software fixture. No CARLA, production vehicle,
route-following, contact friction or native traffic-signal claim is made.
"""
import asyncio
from copy import deepcopy
from hashlib import sha256
import json
import os
from pathlib import Path
import sys
from io import BytesIO
from zipfile import ZipFile

API = Path(__file__).resolve().parents[4] / "api"
sys.path.insert(0, str(API))
from app.offline_tool_runner import run_esmini_async
from app.road_friction import actual_surface, derive_surface
from app.schemas import FrictionSegment
from app.xosc_export import export_bundle
from app.authoring_import import validate_import_bundle
from test_xosc_export import payload, rehash

EVIDENCE = Path(__file__).parent
FACTS = json.loads((EVIDENCE / "road-facts.json").read_text(encoding="utf-8"))
SOURCE = Path(FACTS["output"])
os.environ["ESMINI_BIN"] = "C:/Users/abc/.codex/scene-authoring-program/tools/esmini-3.13.0-pinned/bin/esmini.exe"


async def exercise():
    reports = []
    for name in ("straight", "curve", "cross", "t-junction", "roundabout", "merge", "straight-segmented"):
        original = SOURCE / (("straight" if name.endswith("segmented") else name) + ".xodr")
        raw = original.read_bytes()
        road, _, _ = actual_surface(raw)
        if name.endswith("segmented"):
            raw, road, _, _ = derive_surface(raw, road, .8,
                [FrictionSegment(roadId="0", startM=10.0, endM=30.0, roadMu=.3)])
        value = payload(); reference = road.model_dump(mode="json", exclude_none=True)
        value.update(road=reference, roadBytes=raw.hex()); value["document"]["road"] = deepcopy(reference)
        value["document"]["durationS"] = 1.0
        actor = value["document"]["actors"][0]
        actor.update(speedMps=0.0, route=[], behaviors=[])
        # A software fixture at its explicit ENU pose; do not claim route
        # tracking or physical interaction with these generated road records.
        bundle, manifest = export_bundle(rehash(value)); admitted = validate_import_bundle(bundle)
        with ZipFile(BytesIO(bundle)) as archive:
            xosc = archive.read("scene.xosc"); assert archive.read("road.xodr") == raw
        result = await run_esmini_async(xosc, raw)
        reports.append({"template": name, "originalSha256": sha256(raw).hexdigest(), "documentSha256": manifest["documentSha256"],
            "xoscSha256": manifest["members"]["scene.xosc"], "bundleRecompilePassed": admitted["status"] == "validated-offline",
            "result": result, "nativeSignalVerified": False, "materialPhysicalEffectVerified": False})
        (EVIDENCE / "road-esmini.json").write_text(json.dumps({"scope": "real pinned offline player and synthetic OSC protocol fixture",
            "productionAccepted": False, "carlaContacted": False, "templates": reports}, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        print(name, result.get("status"), result.get("passed"), result.get("recordValidation", {}).get("frames"), flush=True)
    return all(row["result"].get("passed") is True for row in reports)


if __name__ == "__main__": raise SystemExit(0 if asyncio.run(exercise()) else 1)
