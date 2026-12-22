"""Pure execution-boundary fixtures, not weather or vehicle calibration evidence.

No runtime package, CARLA SDK, service or production review is contacted here.
The explicit review/hash rows exercise wire consistency only.
"""
from copy import deepcopy
from hashlib import sha256
import json
import math

import pytest

from app.authoring_run_contract import AUTHORING_SUPPORT, plan_hash, validate_authoring_plan
from app.schemas import ActorAsset, Environment, SceneDocument


def document_hash(value):
    return sha256(json.dumps(value, ensure_ascii=False, allow_nan=False, sort_keys=True,
                             separators=(",", ":")).encode("utf-8")).hexdigest()


def native_weather():
    return {"source": "显式协议夹具，非实测天气", "targetCarlaVersion": "1.0", "parameters": {
        "precipitation": 0., "fog_density": 0., "sun_altitude_angle": 0.,
        "sun_azimuth_angle": 0., "wetness": 0., "cloudiness": 0., "wind_intensity": 0.}}


def make_plan():
    reference = {"resourceId": "dyn-fixture", "resourceVersion": 1, "resourceType": "vehicle"}
    config = {"model": "tesla-model3", "nativePhysics": {"schemaVersion": "aw-hil.native-dynamics/2",
        "blueprintId": "vehicle.tesla.model3", "targetCarlaVersion": "1.0",
        "source": "显式协议夹具，非标定", "params": {"massKg": 1600.}}}
    size = {"lengthM": 4., "widthM": 2., "heightM": 1.5}
    asset = ActorAsset.model_validate({"schemaVersion": "aw-hil.actor-asset/1", "assetId": "car-fixture",
        "version": 1, "kind": "vehicle", "blueprintId": "vehicle.tesla.model3", "name": "协议测试车辆",
        "dimensions": size, "collision": {"shape": "box", "dimensions": size,
            "center": {"x": 0., "y": 0., "z": .75}},
        "physics": [{"key": key, "source": "隔离测试", "effect": "unavailable",
            "reason": "未接入", "unit": "未接入"} for key in
            ("wheelWidthM", "corneringStiffness", "springRate", "suspensionDampingRatio")],
        "license": {"name": "仅协议测试", "reference": "test_authoring_run_contract.py"},
        "source": {"fileName": "fixture.glb", "sha256": "2" * 64, "origin": "显式协议夹具"},
        "dynamicsProfile": reference}).model_dump(mode="json", exclude_none=True)
    basis = {"forward": [1., 0., 0.], "left": [0., 1., 0.], "up": [0., 0., 1.], "origin": [0., 0., 0.]}
    doc = SceneDocument.model_validate({"schemaVersion": "aw-hil.scene-document/1", "name": "协议测试场景",
        "road": {"source": "opendrive", "sourceFileId": "1" * 64, "fileSha256": "1" * 64, "roadMu": .4},
        "actors": [{"id": "ego", "role": "ego", "kind": "vehicle", "name": "协议测试主车",
            "assetId": "car-fixture", "assetVersion": 1, "blueprintId": "vehicle.tesla.model3",
            "dynamicsProfile": reference, "pose": {"x": 1., "y": 2., "z": .5, "yawDeg": 30.}, "speedMps": 0.}],
        "durationS": 5., "provenance": {"source": "显式协议夹具，非仿真证据"},
        "environment": {"weather": "clear", "nativeWeather": native_weather()}}).model_dump(mode="json", exclude_none=True)
    return {"schemaVersion": "aw-hil.authoring-plan/1", "scenarioId": "scene-fixture",
        "scenarioVersionId": "version-fixture", "sceneSnapshotHash": "3" * 64,
        "documentSha256": document_hash(doc), "document": doc,
        "road": {"source": "opendrive", "sourceFileId": "1" * 64, "fileSha256": "1" * 64,
            "semanticSha256": "4" * 64, "bytes": 100, "roadMu": .4, "segments": []},
        "assets": [{"assetId": "car-fixture", "version": 1, "config": asset,
            "sourceSha256": "2" * 64, "assetSha256": document_hash(asset),
            "frameDeclaration": {"schemaVersion": "aw-hil.actor-frame/1", "glbSha256": "2" * 64,
                "unit": "m", "handedness": "right", "glb": deepcopy(basis), "collision": deepcopy(basis),
                "engineVerified": False, "source": {"method": "manual-review",
                    "reference": "显式协议夹具，非实际模型审核"}},
            "engineAssetBinding": {"sourceSha256": "2" * 64, "blueprintId": "vehicle.tesla.model3",
                "targetCarlaVersion": "1.0", "reviewState": "approved", "evidenceSha256": "9" * 64}}],
        "dynamics": [{"resourceId": "dyn-fixture", "resourceVersion": 1,
            "configSha256": plan_hash(config), "config": config}],
        "actorBindings": [{"actorId": "ego", "assetId": "car-fixture", "assetVersion": 1, "dynamicsRef": reference}],
        "support": deepcopy(AUTHORING_SUPPORT), "productionAccepted": False}


def refresh_hashes(plan):
    plan["documentSha256"] = document_hash(plan["document"])
    for row in plan["dynamics"]:
        row["configSha256"] = plan_hash(row["config"])
    return plan


def test_native_environment_is_preserved_without_synthesized_defaults_or_mutation():
    plan = make_plan()
    before = deepcopy(plan)
    checked = validate_authoring_plan(plan)
    assert checked == before == plan
    checked["document"]["environment"]["nativeWeather"]["parameters"]["wetness"] = 25.
    assert plan == before


@pytest.mark.parametrize("field,native_field", [("rain", "precipitation"), ("fog", "fog_density")])
def test_explicit_normalized_weather_uses_only_percent_mapping(field, native_field):
    plan = make_plan()
    env = plan["document"]["environment"]
    env.update(weather="rain" if field == "rain" else "fog", **{field: .57})
    env["nativeWeather"]["parameters"][native_field] = 57.
    assert .57 * 100 != 57.  # Decimal multiplication may differ by one binary ULP.
    assert validate_authoring_plan(refresh_hashes(plan)) == plan


@pytest.mark.parametrize("field,native_field", [("rain", "precipitation"), ("fog", "fog_density")])
@pytest.mark.parametrize("normalized,native", [(.4, .4), (.4, 41.), (0., 1e-14), (.01, 0.)])
def test_explicit_weather_mismatch_rejects_instead_of_ignoring_field(field, native_field, normalized, native):
    plan = make_plan()
    env = plan["document"]["environment"]
    env.update(weather="night", **{field: normalized})
    env["nativeWeather"]["parameters"].update(sun_altitude_angle=-1., **{native_field: native})
    with pytest.raises(ValueError, match="environment\\." + field):
        validate_authoring_plan(refresh_hashes(plan))


@pytest.mark.parametrize("weather,parameters", [
    ("clear", {}), ("cloudy", {"cloudiness": .000001}),
    ("rain", {"precipitation": .000001}), ("fog", {"fog_density": .000001}),
    ("night", {"sun_altitude_angle": -.000001}),
    ("rain", {"precipitation": 20., "fog_density": 10., "cloudiness": 30.}),
    ("night", {"sun_altitude_angle": -10., "precipitation": 20., "fog_density": 10.}),
])
def test_explicit_supported_labels_need_no_guessed_classification_threshold(weather, parameters):
    plan = make_plan()
    env = plan["document"]["environment"]
    env["weather"] = weather
    env["nativeWeather"]["parameters"].update(parameters)
    assert validate_authoring_plan(refresh_hashes(plan)) == plan


@pytest.mark.parametrize("weather,parameters", [
    ("clear", {"precipitation": .000001}), ("clear", {"fog_density": .000001}),
    ("clear", {"cloudiness": .000001}), ("cloudy", {}),
    ("cloudy", {"cloudiness": 10., "precipitation": 1.}),
    ("cloudy", {"cloudiness": 10., "fog_density": 1.}),
    ("rain", {}), ("fog", {}), ("night", {"sun_altitude_angle": 0.}),
    ("night", {"sun_altitude_angle": 1.}),
])
def test_weather_label_cannot_contradict_exact_native_fields(weather, parameters):
    plan = make_plan()
    env = plan["document"]["environment"]
    env["weather"] = weather
    env["nativeWeather"]["parameters"].update(parameters)
    with pytest.raises(ValueError, match="environment.weather"):
        validate_authoring_plan(refresh_hashes(plan))


@pytest.mark.parametrize("weather", ["dawn", "dusk", "snow", "dust"])
def test_undefined_native_weather_semantics_fail_closed(weather):
    plan = make_plan()
    plan["document"]["environment"]["weather"] = weather
    with pytest.raises(ValueError, match="environment.weather"):
        validate_authoring_plan(refresh_hashes(plan))


def test_nonzero_native_dust_cannot_hide_behind_a_supported_weather_label():
    plan = make_plan()
    native = plan["document"]["environment"]["nativeWeather"]["parameters"]
    native["dust_storm"] = 0.
    assert validate_authoring_plan(refresh_hashes(plan)) == plan
    native["dust_storm"] = .000001
    with pytest.raises(ValueError, match="environment.nativeWeather.parameters.dust_storm"):
        validate_authoring_plan(refresh_hashes(plan))


@pytest.mark.parametrize("state,wetness", [("dry", 0.), ("wet", .000001), ("wet", 100.)])
def test_road_state_uses_explicit_native_wetness(state, wetness):
    plan = make_plan()
    env = plan["document"]["environment"]
    env["roadState"] = state
    env["nativeWeather"]["parameters"]["wetness"] = wetness
    assert validate_authoring_plan(refresh_hashes(plan)) == plan


@pytest.mark.parametrize("state,wetness", [("dry", .000001), ("wet", 0.)])
def test_road_state_mismatch_rejects(state, wetness):
    plan = make_plan()
    env = plan["document"]["environment"]
    env["roadState"] = state
    env["nativeWeather"]["parameters"]["wetness"] = wetness
    with pytest.raises(ValueError, match="environment.roadState"):
        validate_authoring_plan(refresh_hashes(plan))


@pytest.mark.parametrize("field,value", [("snow", .1), ("roadState", "standing-water"),
    ("roadState", "snow-covered"), ("roadState", "icy"), ("lighting", "day"), ("timeOfDay", "day")])
def test_unsupported_independent_native_semantics_are_not_swallowed(field, value):
    plan = make_plan()
    plan["document"]["environment"][field] = value
    with pytest.raises(ValueError, match="environment"):
        validate_authoring_plan(refresh_hashes(plan))


def test_native_and_export_only_directories_are_retained_as_distinct_semantics():
    plan = make_plan()
    env = plan["document"]["environment"]
    env["clockTime"] = "07:30"
    env["openScenario"] = {"source": "仅OSC导出夹具，不代表CARLA日期或光照",
        "dateTime": "2024-02-29T07:30:05", "cloudState": "free",
        "sun": {"azimuthRad": 0., "elevationRad": .4, "intensity": 5000.},
        "fogVisualRangeM": 500., "roadFrictionScaleFactor": .7}
    # The runtime's native sun remains the explicit zero; OSC lux is not a CARLA input.
    checked = validate_authoring_plan(refresh_hashes(plan))
    assert checked == plan
    assert checked["document"]["environment"]["nativeWeather"]["parameters"]["sun_altitude_angle"] == 0.
    del env["nativeWeather"]
    with pytest.raises(ValueError, match="environment.nativeWeather"):
        validate_authoring_plan(refresh_hashes(plan))


@pytest.mark.parametrize("mu,factor", [(.1, 0.), (.1, 10.), (.8, 10.), (.9, 8.)])
def test_explicit_wheel_friction_in_native_and_mu_scaled_range(mu, factor):
    plan = make_plan()
    plan["road"]["roadMu"] = plan["document"]["road"]["roadMu"] = mu
    plan["dynamics"][0]["config"]["nativePhysics"]["params"]["wheels"] = [
        {"position": "FL", "frictionMultiplier": factor}, {"position": "RR", "maxBrakeTorqueNm": 1000.}]
    before = deepcopy(refresh_hashes(plan))
    assert validate_authoring_plan(plan) == before
    assert plan == before  # Sparse wheel values stay sparse; no blueprint baseline is invented.


@pytest.mark.parametrize("mu,factor", [(.9, 10.), (.8, 10.00000001), (.1, 11.), (.4, -.01), (.4, True), (.4, "1")])
def test_explicit_wheel_friction_rejects_unrepresentable_derived_native_value(mu, factor):
    plan = make_plan()
    plan["road"]["roadMu"] = plan["document"]["road"]["roadMu"] = mu
    plan["dynamics"][0]["config"]["nativePhysics"]["params"]["wheels"] = [
        {"position": "RR", "frictionMultiplier": factor}]
    with pytest.raises(ValueError, match="frictionMultiplier"):
        validate_authoring_plan(refresh_hashes(plan))


def test_absent_wheel_factors_are_left_for_exact_native_runtime_readback():
    plan = make_plan()
    plan["road"]["roadMu"] = plan["document"]["road"]["roadMu"] = .9
    assert "wheels" not in plan["dynamics"][0]["config"]["nativePhysics"]["params"]
    assert validate_authoring_plan(refresh_hashes(plan)) == plan


@pytest.mark.parametrize("field", sorted(native_weather()["parameters"]))
def test_native_schema_requires_every_explicit_base_field(field):
    native = native_weather()
    del native["parameters"][field]
    with pytest.raises(ValueError):
        Environment.model_validate({"weather": "clear", "nativeWeather": native})


@pytest.mark.parametrize("field,value", [("precipitation", -.001), ("fog_density", 100.001),
    ("sun_altitude_angle", -90.001), ("sun_altitude_angle", 90.001), ("sun_azimuth_angle", 360.001),
    ("fog_distance", -1.), ("fog_falloff", 1000001.), ("wetness", math.inf), ("cloudiness", math.nan),
    ("wind_intensity", True), ("precipitation", "10")])
def test_native_schema_rejects_nonfinite_or_malformed_fields(field, value):
    native = native_weather()
    native["parameters"][field] = value
    with pytest.raises(ValueError):
        Environment.model_validate({"weather": "clear", "nativeWeather": native})


@pytest.mark.parametrize("mode", ["root", "parameter", "target", "source"])
def test_native_schema_rejects_unknown_fields_and_unproven_targets(mode):
    native = native_weather()
    if mode == "root":
        native["unrecognized"] = 1
    elif mode == "parameter":
        native["parameters"]["unrecognized"] = 1.
    elif mode == "target":
        native["targetCarlaVersion"] = "0.9.15"
    else:
        native["source"] = " \t "
    with pytest.raises(ValueError):
        Environment.model_validate({"weather": "clear", "nativeWeather": native})


def test_legacy_documents_omit_new_optional_directories_without_changing_content_hash():
    legacy = make_plan()["document"]
    del legacy["environment"]["nativeWeather"]
    before = document_hash(legacy)
    assert before == "d862cdfed5a1bc6de1e92082a08cb6edf9d7089b6d4a3180cc382cf85d81bbdc"
    normalized = SceneDocument.model_validate(legacy)
    assert normalized.model_dump(mode="json", exclude_none=True) == legacy
    assert "nativeWeather" not in normalized.model_dump(mode="json")["environment"]
    assert "openScenario" not in normalized.model_dump(mode="json")["environment"]
    assert document_hash(normalized.model_dump(mode="json", exclude_none=True)) == before
