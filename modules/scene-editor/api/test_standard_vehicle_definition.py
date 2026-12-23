import copy
import hashlib

import pytest
from pydantic import ValidationError

from app.schemas import ASSET_CONTRACT, STANDARD_VEHICLE_DEFINITION_CONTRACT, ActorAsset

SHA = hashlib.sha256(b"vehicle-model").hexdigest()


def definition(model_sha=SHA):
    source = {"kind": "blender-report", "reference": "stage4 report / frameChecks", "sourceSha256": SHA}
    return {
        "schemaVersion": STANDARD_VEHICLE_DEFINITION_CONTRACT,
        "modelSha256": model_sha,
        "vehicleCategory": "car",
        "referenceFrame": {"unit": "m", "handedness": "right", "forward": "+X", "left": "+Y", "up": "+Z",
                            "origin": "asset origin at documented ground reference"},
        "modelToVehicle": {"translationM": {"x": 0, "y": 0, "z": 0},
                            "rotationDeg": {"x": 0, "y": 0, "z": 0}, "rotationOrder": "XYZ"},
        "boundingBox": {"center": {"x": 0, "y": 0, "z": .75},
                        "dimensions": {"lengthM": 4.3, "widthM": 1.9, "heightM": 1.5}},
        "axles": {
            "front": {"positionX": 1.35, "positionZ": .32, "trackWidth": 1.6, "wheelDiameter": .7,
                      "maxSteeringRad": .55},
            "rear": {"positionX": -1.35, "positionZ": .32, "trackWidth": 1.6, "wheelDiameter": .7,
                     "maxSteeringRad": 0},
        },
        "performance": {"maxSpeedMps": 44, "maxAccelerationMps2": 4, "maxDecelerationMps2": 8},
        "sources": {"coordinates": source, "boundingBox": source, "axles": source, "performance": {
            "kind": "manufacturer", "reference": "manufacturer vehicle specification v1",
            "sourceSha256": "b" * 64}},
    }


def asset(kind="vehicle", standard=None):
    result = {"schemaVersion": ASSET_CONTRACT, "assetId": "vehicle-fixture", "version": 1,
              "kind": kind, "blueprintId": "vehicle.tesla.model3", "name": "标准车辆夹具",
              "dimensions": {"lengthM": 4.3, "widthM": 1.9, "heightM": 1.5},
              "collision": {"shape": "box", "dimensions": {"lengthM": 4.3, "widthM": 1.9, "heightM": 1.5},
                            "center": {"x": 0, "y": 0, "z": .75}},
              "physics": [{"key": key, "value": None, "unit": "未接入", "source": "fixture",
                           "effect": "unavailable", "reason": "夹具未接入原生值"}
                          for key in ("wheelWidthM", "corneringStiffness", "springRate", "suspensionDampingRatio")],
              "license": {"name": "测试许可", "reference": "fixture/LICENSE"},
              "source": {"fileName": "vehicle.glb", "sha256": SHA, "origin": "fixture"}}
    if standard is not None:
        result["standardDefinition"] = standard
    return result


def test_valid_definition_is_bound_and_round_trips():
    row = ActorAsset.model_validate(asset(standard=definition()))
    dumped = row.model_dump(mode="json")
    assert dumped["standardDefinition"]["modelSha256"] == SHA
    assert dumped["standardDefinition"]["axles"]["front"]["maxSteeringRad"] == .55
    assert dumped["standardDefinition"]["modelToVehicle"]["rotationOrder"] == "XYZ"


def test_old_asset_omits_optional_definition_without_changing_shape():
    row = ActorAsset.model_validate(asset())
    dumped = row.model_dump(mode="json")
    assert "standardDefinition" not in dumped


@pytest.mark.parametrize("mutate", [
    lambda value: value.update(modelSha256="c" * 64),
    lambda value: value["axles"].update(front={**value["axles"]["front"], "positionX": -2}),
    lambda value: value["axles"].update(rear={**value["axles"]["rear"], "positionX": 2}),
    lambda value: value["performance"].update(maxAccelerationMps2=0),
    lambda value: value["referenceFrame"].update(forward="+Y"),
    lambda value: value["modelToVehicle"].update(rotationOrder="ZYX"),
])
def test_definition_rejects_tampering_and_missing_physical_bounds(mutate):
    value = definition()
    mutate(value)
    with pytest.raises(ValidationError):
        ActorAsset.model_validate(asset(standard=value))


def test_definition_rejects_non_vehicle_and_extra_fields():
    with pytest.raises(ValidationError, match="标准车辆定义"):
        ActorAsset.model_validate(asset(kind="obstacle", standard=definition()))
    value = definition(); value["unexpected"] = 1
    with pytest.raises(ValidationError):
        ActorAsset.model_validate(asset(standard=value))
