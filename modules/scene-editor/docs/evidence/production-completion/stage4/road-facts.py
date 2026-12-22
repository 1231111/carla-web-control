"""Stage-4 read-only source audit and real pinned offline roadgen probes.

Generated files are evidence only, never a platform store or engine result.
Run with the existing module venv and SCENE_EDITOR_ROADGEN_HOME configured.
"""
from collections import Counter
from copy import deepcopy
from hashlib import sha256
import json
import math
from pathlib import Path
import sys
import tempfile
import time
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[6]
API = ROOT / "modules/scene-editor/api"
sys.path.insert(0, str(API))

from app.export_contract import ExportError
from app.road_friction import actual_surface, derive_surface
from app.road_routes import _prepare, _templates
from app.roadgen_engine import generate
from app.roadgen_validate import inspect_xodr, parse, read_roads
from app.schemas import FrictionSegment, RoadParameters, RoadReference
from app.tool_routes import _roadgen_status
from app.xosc_export import export_bundle
from test_road_routes import RAW, ROAD
from test_xosc_export import payload, rehash


def export_road(raw, road):
    value = payload()
    value["document"]["road"] = road
    value["road"] = road
    value["roadBytes"] = raw.hex()
    try:
        bundle, manifest = export_bundle(rehash(value))
        return {"exported": True, "bundleBytes": len(bundle), "xsdPassed": manifest["validation"]["xsdPassed"]}
    except ExportError as exc:
        return {"exported": False, "code": exc.code, "path": exc.path, "message": str(exc)}


outside = Path(tempfile.mkdtemp(prefix="stage4-road-facts-", dir="C:/Users/abc/.codex/scene-authoring-program"))
report = {"scope": "real pinned offline generation/readback only; not CARLA or production verification", "output": str(outside),
          "templates": [], "productionAccepted": False}
for entry in _templates():
    values = {**entry["defaults"]["parameters"], "lanesPerDirection": 3, "marking": "broken", "shoulderWidthM": 1.0, "sidewalkWidthM": 1.5}
    started = time.monotonic()
    initial = generate(RoadParameters.model_validate(values))
    first = next(road for road in initial["preview"]["roads"] if road["junctionId"] == "-1")
    center = first["centerline"][len(first["centerline"]) // 2]
    values["signals"] = [{"x": float(center[0]), "y": float(center[1]), "z": 4.0, "yawDeg": 90.0}]
    result = generate(RoadParameters.model_validate(values))
    raw = result["xodr"].encode("utf-8"); road = RoadReference.model_validate(result["road"])
    validation, preview = inspect_xodr(raw, road)
    response = _prepare("export", {"xodr": result["xodr"], "road": result["road"]})
    assert response.body == raw
    parsed = parse(raw); roads = read_roads(parsed); turns = Counter()
    for node in parsed.findall("junction/connection"):
        link = roads[node.get("connectingRoad")]
        if next(iter(link.lanes.values())).kind != "driving": continue
        before, after = link.geometry[0].pose(0), link.geometry[-1].pose(1)
        delta = math.remainder(after[2] - before[2], math.tau)
        turns["straight" if abs(delta) < 1e-5 else "left" if delta > 0 else "right"] += 1
    target = outside / (entry["id"] + ".xodr"); target.write_bytes(raw)
    (outside / (entry["id"] + "-source-1.7.xodr")).write_text(result["sourceXodr"], encoding="utf-8", newline="")
    report["templates"].append({"id": entry["id"], "elapsedSeconds": round(time.monotonic() - started, 3), "bytes": len(raw),
        "sha256": sha256(raw).hexdigest(), "sourceSha256": result["sourceXodrSha256"], "tool": result["sourceToolVersion"],
        "validation": validation, "turns": dict(turns), "signals": preview["signals"],
        "throughLaneTypes": [lane["type"] for lane in first["lanes"]], "roadExportByteExact": response.body == raw,
        "sceneExport": export_road(raw, result["road"])})

uniform, _, _ = actual_surface(RAW)
segmented, reference, _, _ = derive_surface(RAW, RoadReference.model_validate(ROAD), .8,
    [FrictionSegment(roadId="0", startM=10.0, endM=30.0, roadMu=.3)])
report["uniformLoaded"] = {"segments": [row.model_dump() for row in uniform.segments], "sceneExport": export_road(RAW, uniform.model_dump(exclude_none=True))}
report["varyingSurface"] = {"segments": [row.model_dump() for row in reference.segments], "roadValidationPassed": inspect_xodr(segmented, reference)[0]["passed"],
    "sceneExport": export_road(segmented, reference.model_dump(exclude_none=True))}
bad = RAW.replace(b'length="120"', b'length="121"', 1)
try: inspect_xodr(bad)
except ValueError as exc: report["externalBrokenGeometry"] = {"rejected": True, "message": str(exc)}
else: report["externalBrokenGeometry"] = {"rejected": False}
with patch("app.tool_routes.shutil.which", return_value="C:/not-an-installed-node.exe"):
    report["statusWithNonexistentNodePath"] = _roadgen_status()
from app.road_templates import generate_road
old = generate_road("cross", {})
report["legacyCross"] = {key: old[key] for key in ("contract", "roads", "connections", "note", "validation")}
text = json.dumps(report, ensure_ascii=False, indent=2) + "\n"
(Path(__file__).parent / "road-facts.json").write_text(text, encoding="utf-8")
print(text)
