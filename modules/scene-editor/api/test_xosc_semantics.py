"""Executable XML and evidence admission tests; all inputs are isolated fixtures."""
from copy import deepcopy
from io import BytesIO
import json
from unittest.mock import patch
from xml.etree import ElementTree as ET
from zipfile import ZIP_STORED, ZipFile

import pytest

from app.authoring_import import CLOSURE_FIELDS, validate_import_bundle
from app.export_contract import ExportError, canonical_bytes, digest_bytes
from app.xosc_export import export_bundle, export_xosc
from app.xosc_validation import validate_xosc
from test_xosc_export import payload, rehash


def with_other_actor(value):
    other = deepcopy(value["document"]["actors"][0])
    other.update(id="other", role="traffic", name="参照测试车辆")
    value["document"]["actors"].append(other)
    value["assets"]["other"] = deepcopy(value["assets"]["ego"])
    value["assetClosures"]["other"] = deepcopy(value["assetClosures"]["ego"])
    return rehash(value)


def rewrite(bundle, mutate):
    with ZipFile(BytesIO(bundle)) as archive:
        entries = {name: archive.read(name) for name in archive.namelist()}
    manifest = json.loads(entries["manifest.json"])
    mutate(entries, manifest)
    entries["manifest.json"] = canonical_bytes(manifest)
    output = BytesIO()
    with ZipFile(output, "w", ZIP_STORED) as archive:
        for name, raw in entries.items():
            archive.writestr(name, raw)
    return output.getvalue()


def test_init_speed_and_route_are_real_actions_and_model_provenance_is_xsd_valid():
    raw, manifest = export_xosc(payload())
    root = ET.fromstring(raw)
    assert root.find("Storyboard/Init/Actions/Private/PrivateAction/LongitudinalAction/SpeedAction/SpeedActionTarget/AbsoluteTargetSpeed").get("value") == "2"
    points = root.findall(".//AssignRouteAction/Route/Waypoint/Position/WorldPosition")
    assert len(points) == 2 and float(points[1].get("x")) == 8
    assert root.find("Entities/ScenarioObject/Properties") is None
    assert root.find("Entities/ScenarioObject/Vehicle/Properties/Property[@name='aw-hil.sourceActorId']").get("value") == "ego"
    assert manifest["validation"]["structuralPassed"] is True
    assert manifest["validation"]["xsdPassed"] is True
    assert manifest["validation"]["passed"] is False
    assert manifest["validation"]["esmini"] == {"status": "not-run", "passed": None}
    assert manifest["validation"]["scenarioRunner"] == {"status": "not-run", "passed": None}


@pytest.mark.parametrize("trigger_type", ["time", "speed", "distance"])
@pytest.mark.parametrize("comparison,strict", [("at-least", "greaterThan"), ("at-most", "lessThan")])
@pytest.mark.parametrize("action,target_speed", [("stop", 0), ("set-speed", 4)])
def test_speed_actions_preserve_inclusive_trigger_semantics(trigger_type, comparison, strict, action, target_speed):
    value = with_other_actor(payload())
    trigger = {"type": trigger_type, "value": 3., "comparison": comparison}
    if trigger_type == "distance":
        trigger["targetId"] = "other"
    behavior = {"action": action, "trigger": trigger}
    if action == "set-speed":
        behavior["speedMps"] = target_speed
    value["document"]["actors"][0]["behaviors"] = [behavior]
    raw, _ = export_xosc(rehash(value))
    root = ET.fromstring(raw)
    event = root.find(".//Event")
    assert float(event.find(".//AbsoluteTargetSpeed").get("value")) == target_speed
    groups = event.findall("StartTrigger/ConditionGroup")
    assert len(groups) == 2  # OR: strict inequality or equality, never silently exclusive.
    tag = {"time": "SimulationTimeCondition", "speed": "SpeedCondition", "distance": "RelativeDistanceCondition"}[trigger_type]
    assert {row.get("rule") for row in event.findall(".//" + tag)} == {strict, "equalTo"}
    if trigger_type == "distance":
        condition = event.find(".//RelativeDistanceCondition")
        assert condition.get("entityRef") == "other"
        assert condition.get("relativeDistanceType") == "cartesianDistance"
        assert condition.get("freespace") == "false"
    assert validate_xosc(raw)["xsdPassed"] is True


@pytest.mark.parametrize("path,attr,value", [
    (".//WorldPosition", "x", "nan"), (".//WorldPosition", "y", "inf"),
    (".//WorldPosition", "z", "-inf"), (".//WorldPosition", "h", "180"),
    ("./Storyboard/StopTrigger//SimulationTimeCondition", "value", "nan"),
    ("./Storyboard/StopTrigger//SimulationTimeCondition", "value", "0"),
    (".//AbsoluteTargetSpeed", "value", "NaN"),
    (".//Sun", "intensity", "INF"),
])
def test_nonfinite_values_and_degree_heading_are_not_admitted(path, attr, value):
    raw, _ = export_xosc(payload())
    root = ET.fromstring(raw)
    root.find(path).set(attr, value)
    result = validate_xosc(ET.tostring(root))
    assert result["structuralPassed"] is False
    assert result["passed"] is False


def test_complete_xsd_rejects_invalid_structure_even_if_local_subset_checks_pass():
    raw, _ = export_xosc(payload())
    root = ET.fromstring(raw)
    root.find("Storyboard/Story/Act").remove(root.find("Storyboard/Story/Act/StartTrigger"))
    result = validate_xosc(ET.tostring(root))
    assert result["structuralPassed"] is True
    assert result["xsdPassed"] is False
    assert result["xsd"]["issues"]
    with patch("app.xosc_export.validate_xosc", return_value=result), pytest.raises(ExportError, match="XSD"):
        export_bundle(payload())


def test_missing_or_changed_locked_schema_cannot_generate_successful_bundle(tmp_path):
    raw, _ = export_xosc(payload())
    with patch("app.xosc_validation.CONTRACTS", tmp_path):
        result = validate_xosc(raw)
        assert result["xsd"]["status"] == "unavailable"
        with pytest.raises(ExportError, match="XSD"):
            export_bundle(payload())


def test_locked_complete_xsd_has_no_network_dependencies_and_tampering_is_rejected(tmp_path):
    from app.xosc_validation import CONTRACTS, schema_evidence
    raw = (CONTRACTS / "xosc-1.0.xsd").read_bytes()
    (tmp_path / "xosc-1.0.lock.json").write_bytes((CONTRACTS / "xosc-1.0.lock.json").read_bytes())
    (tmp_path / "xosc-1.0.xsd").write_bytes(raw.replace(b"OpenScenario", b"OpenScenariO", 1))
    with patch("app.xosc_validation.CONTRACTS", tmp_path), pytest.raises(ExportError, match="摘要"):
        schema_evidence()


def test_independent_locked_generation_library_can_parse_compiled_semantics():
    from scenariogeneration import xosc
    value = with_other_actor(payload())
    value["document"]["actors"][0]["behaviors"] = [
        {"action": "set-speed", "speedMps": 4., "trigger": {"type": "time", "value": 2., "comparison": "at-least"}},
        {"action": "stop", "trigger": {"type": "distance", "targetId": "other", "value": 3., "comparison": "at-most"}},
    ]
    raw, _ = export_xosc(rehash(value))
    # An additional local parser check, never reported as esmini/ScenarioRunner execution.
    assert isinstance(xosc.Scenario.parse(ET.fromstring(raw)), xosc.Scenario)


@pytest.mark.parametrize("action", ["follow", "cut-in", "cross", "wrong-way", "run-red-light"])
def test_unmapped_behavior_identifies_actor_and_index_and_refuses_whole_export(action):
    value = with_other_actor(payload())
    behavior = {"action": action, "trigger": {"type": "time", "value": 2., "comparison": "at-least"}}
    if action == "follow":
        behavior["targetId"] = "other"
    value["document"]["actors"][0]["behaviors"] = [behavior]
    with pytest.raises(ExportError) as error:
        export_xosc(rehash(value))
    assert error.value.code == "unsupported_behavior"
    assert error.value.path == "actors[ego].behaviors[0]"


def test_explicit_environment_date_light_visibility_and_friction_are_not_guessed():
    value = payload()
    value["document"]["environment"]["openScenario"]["roadFrictionScaleFactor"] = .61
    raw, manifest = export_xosc(rehash(value))
    root = ET.fromstring(raw)
    assert float(root.find(".//RoadCondition").get("frictionScaleFactor")) == .61
    assert value["document"]["road"]["roadMu"] == .8
    assert root.find(".//TimeOfDay").get("dateTime") == "2026-12-22T12:00:00"
    assert float(root.find(".//Sun").get("intensity")) == 50000
    assert float(root.find(".//Fog").get("visualRange")) == 1000
    assert "not-contact-mu" in manifest["frictionSemantics"]["openScenario"]


@pytest.mark.parametrize("field,bad", [("lighting", "night"), ("timeOfDay", "day"), ("fog", .4), ("roadState", "icy")])
def test_unmapped_environment_fields_cannot_silently_disappear(field, bad):
    value = payload()
    value["document"]["environment"][field] = bad
    with pytest.raises(ExportError) as error:
        export_bundle(rehash(value))
    assert error.value.path == "environment." + field


@pytest.mark.parametrize("label", ["cloudy", "rain", "snow", "fog", "night", "dawn", "dusk", "dust"])
def test_weather_label_changes_are_never_swallowed_with_unchanged_exact_catalog(label):
    value = payload()
    value["document"]["environment"]["weather"] = label
    with pytest.raises(ExportError) as error:
        export_bundle(rehash(value))
    assert error.value.code in {"unsupported_environment", "environment_conflict"}


@pytest.mark.parametrize("label,cloud,precipitation", [
    ("clear", "free", "dry"), ("clear", "skyOff", "dry"),
    ("cloudy", "cloudy", "dry"), ("cloudy", "overcast", "dry"),
    ("rain", "rainy", "rain"), ("snow", "overcast", "snow"), ("snow", "rainy", "snow"),
])
def test_supported_weather_labels_require_consistent_exact_cloud_and_precipitation(label, cloud, precipitation):
    value = payload()
    environment = value["document"]["environment"]
    environment["weather"] = label
    environment["openScenario"]["cloudState"] = cloud
    if precipitation != "dry":
        environment[precipitation] = .4
    raw, _ = export_xosc(rehash(value))
    root = ET.fromstring(raw)
    assert root.find(".//Weather").get("cloudState") == cloud
    assert root.find(".//Precipitation").get("precipitationType") == precipitation
    assert float(root.find(".//Precipitation").get("intensity")) == (0 if precipitation == "dry" else .4)


@pytest.mark.parametrize("behavior", [False, True])
def test_speed_above_registered_vehicle_performance_is_rejected_before_tool_clamping(behavior):
    value = payload()
    value["assets"]["ego"]["openScenario"]["performance"]["maxSpeedMps"] = 1.
    expected_path = "actors[ego].speedMps"
    if behavior:
        value["document"]["actors"][0]["speedMps"] = 0.
        value["document"]["actors"][0]["behaviors"] = [
            {"action": "set-speed", "speedMps": 50.,
             "trigger": {"type": "time", "value": 2., "comparison": "at-least"}}]
        expected_path = "actors[ego].behaviors[0].speedMps"
    with pytest.raises(ExportError) as error:
        export_bundle(rehash(value))
    assert error.value.code == "speed_exceeds_asset_capability"
    assert error.value.path == expected_path


def test_zero_speed_and_exact_registered_limit_are_preserved_without_fabricated_targets():
    value = payload()
    value["assets"]["ego"]["openScenario"]["performance"]["maxSpeedMps"] = 2.
    value["document"]["actors"][0]["speedMps"] = 0.
    value["document"]["actors"][0]["behaviors"] = [
        {"action": "set-speed", "speedMps": 2.,
         "trigger": {"type": "time", "value": 2., "comparison": "at-least"}}]
    raw, _ = export_xosc(rehash(value))
    targets = [float(row.get("value")) for row in ET.fromstring(raw).findall(".//AbsoluteTargetSpeed")]
    assert targets == [0., 2.]


def test_builtin_map_without_original_is_not_a_successful_external_export():
    value = payload()
    value["document"]["road"] = {"source": "carla-map", "mapName": "Town03", "roadMu": .8}
    value["road"] = value["document"]["road"]
    del value["roadBytes"]
    with pytest.raises(ExportError) as error:
        export_bundle(rehash(value))
    assert error.value.code == "missing_road_original" and error.value.status == 409


def test_asset_source_frame_and_dynamics_hash_closures_are_retained_and_checked():
    value = payload()
    reference = {"resourceId": "dynamics-fixture", "resourceVersion": 3, "resourceType": "vehicle"}
    value["document"]["actors"][0]["dynamicsProfile"] = reference
    value["assets"]["ego"]["dynamicsProfile"] = reference
    value["assetClosures"]["ego"]["dynamics"] = {**reference, "configSha256": "4" * 64}
    bundle, manifest = export_bundle(rehash(value))
    assert manifest["sourceSnapshotSha256"] == "3" * 64
    assert manifest["assets"][0]["dynamics"]["configSha256"] == "4" * 64
    assert manifest["assets"][0]["sourceSha256"] == "2" * 64
    result = validate_import_bundle(bundle)
    assert result["authorityVerified"] is False and result["engineVerified"] is False
    assert result["sourceSnapshotSha256"] == "3" * 64
    value["assetClosures"]["ego"]["assetSha256"] = "0" * 64
    with pytest.raises(ExportError, match="摘要"):
        export_xosc(value)


@pytest.mark.parametrize("change", ["frame", "duration", "source", "validation", "sourceSnapshot"])
def test_import_rejects_manifest_or_semantic_tampering_even_if_members_are_rehashed(change):
    bundle, _ = export_bundle(payload())
    def mutate(entries, manifest):
        if change == "frame":
            manifest["assets"][0]["frameDeclaration"]["collision"]["origin"][0] = 1.
        elif change == "duration":
            root = ET.fromstring(entries["scene.xosc"])
            for row in root.findall("./Storyboard/StopTrigger//SimulationTimeCondition"):
                row.set("value", "99")
            entries["scene.xosc"] = ET.tostring(root)
            manifest["members"]["scene.xosc"] = digest_bytes(entries["scene.xosc"])
        elif change == "source":
            manifest["assets"][0]["sourceSha256"] = "9" * 64
        elif change == "sourceSnapshot":
            manifest["sourceSnapshotSha256"] = "8" * 64
        else:
            manifest["validation"]["esmini"] = {"status": "passed", "passed": True}
        # A forged caller can rehash its own manifest. Header binding and
        # complete deterministic recompilation still must reject the mismatch.
        manifest["closureSha256"] = digest_bytes(canonical_bytes({k: manifest[k] for k in CLOSURE_FIELDS}))
    with pytest.raises(ExportError):
        validate_import_bundle(rewrite(bundle, mutate))


def test_pedestrian_and_static_catalogs_use_true_kind_mass_and_model_properties():
    value = payload()
    for aid, kind, blueprint in [("walker", "pedestrian", "walker.fixture"), ("signal", "traffic-light", "traffic.fixture")]:
        actor = deepcopy(value["document"]["actors"][0])
        actor.update(id=aid, assetId=aid, name="测试参与者", kind=kind, blueprintId=blueprint,
                     role="static" if kind == "traffic-light" else "traffic", speedMps=0., route=[])
        asset = deepcopy(value["assets"]["ego"])
        asset.update(assetId=aid, kind=kind, blueprintId=blueprint,
                     physics=[{"key": "massKg", "value": 80., "unit": "kg", "source": "隔离测试工程设计", "effect": "asset-reload"}])
        del asset["openScenario"]
        value["document"]["actors"].append(actor)
        value["assets"][aid] = asset
        value["assetClosures"][aid] = deepcopy(value["assetClosures"]["ego"])
    raw, _ = export_xosc(rehash(value))
    root = ET.fromstring(raw)
    walker = root.find("Entities/ScenarioObject[@name='walker']/Pedestrian")
    assert walker.get("mass") == "80" and walker.get("pedestrianCategory") == "pedestrian"
    assert walker.get("model").startswith("asset://")
    assert root.find("Entities/ScenarioObject[@name='signal']/MiscObject") is not None
    assert validate_xosc(raw)["xsdPassed"] is True
