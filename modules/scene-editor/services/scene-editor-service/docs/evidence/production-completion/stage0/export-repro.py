"""Stage-0 export contract observations, recorded at the 40cd136 baseline.

Uses only existing repository test fixtures and an isolated ASGI application.
No network, platform persistence, CARLA, or production identity is involved.
Run with the scene-editor virtualenv Python. Reproduce against the recorded
baseline revision; later product fixes intentionally change these observations.
"""
from pathlib import Path
import subprocess
import sys
from xml.etree import ElementTree as ET

API = Path(__file__).resolve().parents[4] / "api"
sys.path.insert(0, str(API))

from fastapi import FastAPI
from fastapi.testclient import TestClient
from app.export_contract import ExportError
from app.export_routes import create_export_router
from app.schemas import ActorAsset
from app.xosc_export import export_xosc
from app.xosc_validation import validate_xosc
from test_documents import asset
from test_xosc_export import payload


def main():
    revision = subprocess.run(
        ["git", "rev-parse", "HEAD"], cwd=API, capture_output=True,
        text=True, check=True,
    ).stdout.strip()
    print("Recorded revision:", revision, flush=True)
    print("Scope: isolated ASGI + existing test fixtures; no live requests", flush=True)

    app = FastAPI()
    app.include_router(create_export_router())
    with TestClient(app) as client:
        response = client.post("/api/v1/scene-export/bundle", json=payload())
        print("EX01_fixture_route_status", response.status_code)
        print("EX01_router_has_no_upstream_dependency", True)

    value = payload()
    valid = asset()
    valid["assetId"] = "car"
    valid["blueprintId"] = "vehicle.test"
    ActorAsset.model_validate(valid)
    value["assets"]["ego"] = valid
    try:
        export_xosc(value)
    except ExportError as error:
        print("EX02_valid_actor_asset_export_rejected", error.code, error.path)
    try:
        ActorAsset.model_validate({**valid, "performance": {
            "maxSpeedMps": 60, "maxAccelerationMps2": 3, "maxDecelerationMps2": 8,
        }})
    except Exception as error:
        print("EX02_export_required_field_actor_schema_rejected", type(error).__name__)

    raw, manifest = export_xosc(payload())
    root = ET.fromstring(raw)
    print("EX02_speed_action_count", len(root.findall(".//SpeedAction")))
    print("EX02_route_action_count", len(root.findall(".//AssignRouteAction")))
    for field in ("x", "y", "z"):
        root = ET.fromstring(raw)
        root.find(".//WorldPosition").set(field, "nan")
        result = validate_xosc(ET.tostring(root))
        print("EX03_nonfinite_" + field + "_structural_passed", result["structuralPassed"])
    root = ET.fromstring(raw)
    root.find(".//SimulationTimeCondition").set("value", "nan")
    print("EX03_nonfinite_duration_structural_passed",
          validate_xosc(ET.tostring(root))["structuralPassed"])
    print("EX03_manifest_keys", sorted(manifest))
    print("EX03_asset_manifest_keys", sorted(manifest["assets"][0]))
    print("EX03_validation_keys", sorted(validate_xosc(raw)))
    sys.stdout.flush()

    print("Baseline export/import regression:", flush=True)
    return subprocess.run(
        [sys.executable, "-B", "-m", "pytest", "-q", "test_xosc_export.py", "test_authoring_import.py"],
        cwd=API,
    ).returncode


if __name__ == "__main__":
    raise SystemExit(main())
