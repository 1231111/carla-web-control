"""Read-only existing-world capture/preparation verification. Never runs a Run."""
from __future__ import annotations

import json
from pathlib import Path
import sys
import urllib.request
import uuid

import carla

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT))
from backend.application.runtime.carla_runtime_provider import CarlaRuntimeProvider
from backend.application.runtime.mutation_gate import MutationGate
from backend.application.runtime.scene_preparation import compile_existing_scene
from backend.application.runtime.native_scene import validate_native_snapshot


def read_session():
    with urllib.request.urlopen("http://127.0.0.1:8001/api/engine/session", timeout=2) as response:
        return json.load(response)


def main():
    output = Path(__file__).resolve().parent
    client = carla.Client("127.0.0.1", 2000)
    client.set_timeout(2.)
    world, session = client.get_world(), read_session()
    if str(world.id) != session["source"]["worldId"]:
        raise RuntimeError("Gateway/world identity mismatch")
    ego = world.get_actor(session["source"]["egoId"])
    sensors = {row["kind"]: world.get_actor(row["sensorId"])
               for row in session["sensors"] if row["sensorId"] is not None}
    settings_before = str(world.get_settings())
    gate = MutationGate(lambda: session["source"])
    provider = CarlaRuntimeProvider(lambda: {"world": world, "ego": ego, "sensors": sensors},
        read_session, gate, lambda: None, control_factory=carla.VehicleControl, settings_factory=carla.WorldSettings)
    with gate.legacy():
        captured = provider.capture_scene(str(uuid.uuid4()), "Existing Town10 native read-only verification")
        profile = provider.collect_profile(captured["snapshot"]["identity"])
    issues = validate_native_snapshot(captured["snapshot"])
    preparation = compile_existing_scene(captured["snapshot"], profile, captured["snapshot"]["identity"])
    copied_settings = provider._copy_settings(world.get_settings())
    if str(world.get_settings()) != settings_before:
        raise RuntimeError("Native world settings changed externally during read-only verification")
    captured["verification"] = {"readOnly": True, "writesAttempted": 0, "schemaIssues": issues,
        "worldSettingsUnchanged": True, "nativeSettingsLocalCloneVerified": copied_settings is not None,
        "deployedEndpointUsed": False}
    (output / "r02d-live-native-capture.json").write_text(json.dumps(captured, ensure_ascii=False, indent=2), encoding="utf-8")
    (output / "r02d-live-native-preparation.json").write_text(json.dumps({"verification": captured["verification"],
        "preparation": preparation, "profile": profile}, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps({"readOnly": True, "worldId": str(world.id), "map": captured["snapshot"]["map"],
        "nativeSensors": len(sensors), "schemaIssues": issues, "preparationReady": preparation["preparationReady"],
        "preparationChecks": len(preparation["checks"]), "writesAttempted": 0}))
    if issues or not preparation["preparationReady"]:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
