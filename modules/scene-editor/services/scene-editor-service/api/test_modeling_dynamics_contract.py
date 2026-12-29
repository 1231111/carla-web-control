"""Model authoring mirrors the published platform parameter contract offline."""
from copy import deepcopy
import importlib.util
from pathlib import Path

import pytest

from app.modeling_dynamics import (DynamicsConfigError, build_snapshot, canonical_hash,
    default_dynamics, specs_payload, validate_dynamics)


ROOT = next(parent for parent in Path(__file__).resolve().parents if (parent / "PRODUCT_SPEC.md").is_file())
LOCATION = ROOT / "modules/platform/services/platform-api/modules/platform/modules/resource_library/contracts/dynamics_contract.py"
SPEC = importlib.util.spec_from_file_location("_modeling_platform_dynamics_contract", LOCATION)
PLATFORM = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(PLATFORM)

PARAMS = {
    "idleRpm": 700., "engineBrakeEffect": .75, "revDownRate": 700.,
    "differentialType": 1, "frontRearSplit": .6, "changeUpRpm": 5000.,
    "changeDownRpm": 1500., "transmissionEfficiency": .92,
    "chassisWidthM": 1.9, "chassisHeightM": 1.45, "downforceCoefficient": .4,
    "dragAreaM2": 2.6, "inertiaTensorScale": {"x": 1.1, "y": 1.2, "z": .9},
    "sleepThresholdMps": .15, "sleepSlopeLimit": .8,
}
GEOMETRY = {"length": 4.7, "width": 1.9, "height": 1.48, "wheelbase": 2.8,
            "track": 1.6, "wheelRadius": .33, "wheelWidth": .23}


def config(params, target="1.0"):
    return {"targetCarlaVersion": target, "source": "software contract fixture, not calibration", "params": params}


def platform_profile(params, target):
    return {"model": "tesla-model3", "nativePhysics": {"schemaVersion": PLATFORM.DYNAMICS_SCHEMA,
        "blueprintId": "vehicle.tesla.model3", "targetCarlaVersion": target,
        "source": "software contract fixture, not calibration", "params": params}}


def test_modeling_specs_match_all_platform_parameter_keys_units_and_version_statuses():
    specs = specs_payload()
    expected = {field["key"]: field for field in PLATFORM.capability_matrix()["parameters"]}
    actual = {field["key"]: field for field in specs["fields"]}
    assert actual.keys() == expected.keys()
    for key, field in actual.items():
        assert (field["labelZh"], field["unit"]) == (expected[key]["labelZh"], expected[key]["unit"])
        assert field["versions"] == {version: row["status"] for version, row in expected[key]["versions"].items()}
    assert actual["inertiaTensorScale"]["kind"] == "vector"
    assert actual["differentialType"]["options"] == [
        {"value": 0, "labelZh": "未定义（原生值）"}, {"value": 1, "labelZh": "四轮驱动"},
        {"value": 2, "labelZh": "前轮驱动"}, {"value": 3, "labelZh": "后轮驱动"}]
    legacy = next(row for row in specs["readonlyFields"] if row["key"] == "frontalAreaM2")
    assert legacy["status"] == "readonly" and "dragAreaM2" in legacy["detail"]
    assert specs["effectiveness"] == "configured_not_applied" and specs["productionAccepted"] is False


@pytest.mark.parametrize("key", PARAMS)
def test_new_fields_accept_1_0_and_reject_unverified_0_9_in_both_contracts(key):
    params = {key: PARAMS[key]}
    assert validate_dynamics(config(params))["params"] == params
    PLATFORM.validate_profile(platform_profile(params, "1.0"))
    with pytest.raises(DynamicsConfigError):
        validate_dynamics(config(params, "0.9.16"))
    with pytest.raises(ValueError):
        PLATFORM.validate_profile(platform_profile(params, "0.9.16"))


@pytest.mark.parametrize("params", [
    {"differentialType": True}, {"differentialType": 1.0}, {"differentialType": 4},
    {"idleRpm": -1}, {"engineBrakeEffect": 101}, {"revDownRate": 100001},
    {"frontRearSplit": 1.01}, {"changeUpRpm": 30001}, {"changeDownRpm": -1},
    {"transmissionEfficiency": -.01}, {"chassisWidthM": 0}, {"chassisHeightM": 21},
    {"downforceCoefficient": 11}, {"dragAreaM2": float("inf")},
    {"sleepThresholdMps": 11}, {"sleepSlopeLimit": 1.01},
    {"inertiaTensorScale": {"x": 1., "y": 1.}},
    {"inertiaTensorScale": {"x": 1., "y": 1., "z": 0.}},
    {"idleRpm": 5000., "maxRpm": 5000.},
    {"changeDownRpm": 2000., "changeUpRpm": 1500.},
    {"changeUpRpm": 6000., "maxRpm": 5000.},
    {"changeDownRpm": 6000., "maxRpm": 5000.},
    {"frontalAreaM2": 2.6}, {"inertiaTensor": {"x": 100, "y": 100, "z": 100}},
])
def test_rejected_values_remain_rejected_by_both_contracts(params):
    with pytest.raises(DynamicsConfigError):
        validate_dynamics(config(params))
    with pytest.raises(ValueError):
        PLATFORM.validate_profile(platform_profile(params, "1.0"))


def test_new_values_freeze_without_mutating_input_or_claiming_engine_effectiveness():
    original = config(deepcopy(PARAMS))
    before = deepcopy(original)
    result = build_snapshot(model_id="software-model", version=2, geometry=GEOMETRY,
                            dynamics=original, frozen_at="2026-12-28T00:00:00Z")
    assert original == before and result["params"] == PARAMS
    assert result["effectiveness"] == "configured_not_applied"
    assert result["engineVerified"] is result["productionAccepted"] is False
    assert result["sha256"] == canonical_hash({key: value for key, value in result.items()
                                               if key not in {"sha256", "frozenAt"}})
    result["params"]["inertiaTensorScale"]["x"] = 99
    assert original == before
    assert validate_dynamics(None) == default_dynamics()
    assert validate_dynamics(config({"massKg": 1800.}))["params"] == {"massKg": 1800.}
