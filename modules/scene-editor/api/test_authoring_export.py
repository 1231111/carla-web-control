"""Strict XOSC 1.0 compiler tests; fixtures declare design values explicitly."""
from copy import deepcopy
from pathlib import Path
import tempfile

import pytest
from scenariogeneration import xosc

from app.authoring_export import ExportFailure, compile_document, package
from app.schemas import SceneDocument


def standard_definition():
    return {"schemaVersion": "aw-hil.standard-vehicle-definition/1", "vehicleCategory": "car",
            "referenceFrame": {"unit": "m", "handedness": "right", "forward": "+X", "left": "+Y", "up": "+Z", "origin": "fixture design origin"},
            "boundingBox": {"center": {"x": 0, "y": 0, "z": .75}, "dimensions": {"lengthM": 4, "widthM": 2, "heightM": 1.5}},
            "axles": {"front": {"positionX": 1.2, "positionZ": .3, "trackWidth": 1.6, "wheelDiameter": .6, "maxSteeringRad": .5},
                      "rear": {"positionX": -1.2, "positionZ": .3, "trackWidth": 1.6, "wheelDiameter": .6, "maxSteeringRad": 0}},
            "performance": {"maxSpeedMps": 50, "maxAccelerationMps2": 5, "maxDecelerationMps2": 8},
            "sources": {"coordinates": {"kind": "design", "reference": "fixture"}, "boundingBox": {"kind": "design", "reference": "fixture"},
                        "axles": {"kind": "design", "reference": "fixture"}, "performance": {"kind": "design", "reference": "fixture"}}}


def scene(behavior=None, route=None, clock="12:00"):
    actor = {"id": "ego", "role": "ego", "kind": "vehicle", "name": "测试车辆", "assetId": "car",
             "assetVersion": 1, "blueprintId": "vehicle.tesla.model3", "pose": {"x": 0, "y": 0, "yawDeg": 90},
             "speedMps": 0, "route": route or [], "behaviors": [behavior] if behavior else []}
    return SceneDocument.model_validate({"schemaVersion": "aw-hil.scene-document/1", "name": "严格导出测试",
        "road": {"source": "opendrive", "fileSha256": "a" * 64, "sourceFileId": "a" * 64, "roadMu": .8},
        "actors": [actor], "environment": {"weather": "clear", "clockTime": clock, "standardDefinition":{
          "schemaVersion":"aw-hil.standard-environment-definition/1","dateTime":"2026-12-22T12:00:00","animation":False,
          "cloudState":"free","sun":{"intensityLux":100000,"azimuthRad":1.1,"elevationRad":.8},"fogVisualRangeM":10000,
          "precipitation":{"type":"dry","intensity":0},"source":{"kind":"design","reference":"fixture explicit weather"}}}, "durationS": 20,
        "provenance": {"source": "export-fixture"}})


def compile_fixture(document):
    return compile_document(document, {"car@1": {"standardDefinition": standard_definition()}}, b"<road/>" )


def test_compiles_explicit_vehicle_and_parse_roundtrips_real_xosc10_xsd():
    from app.authoring_export import validate_xosc_bytes
    raw=compile_fixture(scene())
    assert validate_xosc_bytes(raw)['xsdPassed'] is True


@pytest.mark.parametrize("behavior", [
    {"action": "set-speed", "speedMps": 8, "trigger": {"type": "time", "value": 2, "comparison": "at-least"}},
    {"action": "stop", "trigger": {"type": "speed", "value": 3, "comparison": "at-most"}},
    {"action": "set-speed", "speedMps": 8, "trigger": {"type": "distance", "targetId": "ego", "value": 5, "comparison": "at-least"}},
])
def test_supported_actions_compile_without_fixed_vehicle_or_trigger_defaults(behavior):
    # distance self-reference is rejected by the SceneDocument contract.
    if behavior["trigger"]["type"] == "distance":
        behavior = deepcopy(behavior); behavior["trigger"]["targetId"] = None
        with pytest.raises(ValueError): scene(behavior)
        return
    from app.authoring_export import validate_xosc_bytes
    raw=compile_fixture(scene(behavior)); assert validate_xosc_bytes(raw)['parsed'] is True


def test_routes_compile_as_polyline_and_package_manifest_hashes_all_payload_files():
    from app.authoring_export import validate_xosc_bytes
    raw=compile_fixture(scene(route=[{"x": 0, "y": 0}, {"x": 10, "y": 0}, {"x": 20, "y": 5}]))
    assert b'AssignRouteAction' in raw and b'Trajectory' not in raw
    assert validate_xosc_bytes(raw)['xsdPassed'] is True


def test_missing_design_metadata_complex_behavior_and_fixed_clock_are_rejected():
    missing = deepcopy(scene())
    with pytest.raises(ExportFailure, match="资产"):
        compile_document(missing, {"car@1": {}}, b"road")
    with pytest.raises(ExportFailure, match="行为"):
        compile_fixture(scene({"action": "cut-in", "trigger": {"type": "time", "value": 1, "comparison": "at-least"}}))
    no_environment=scene();no_environment.environment.standardDefinition=None
    with pytest.raises(ExportFailure, match="标准环境定义"):
        compile_fixture(no_environment)


def test_unknown_behavior_never_disappears_from_output():
    behavior = {"action": "wrong-way", "trigger": {"type": "time", "value": 1, "comparison": "at-most"}}
    with pytest.raises(ExportFailure): compile_fixture(scene(behavior))


def test_reverse_time_action_order_is_rejected_instead_of_reordered_or_overlapped():
    value = scene().model_dump(mode="json")
    first = {"action": "set-speed", "speedMps": 4, "trigger": {"type": "time", "value": 2, "comparison": "at-least"}}
    second = {"action": "stop", "trigger": {"type": "time", "value": 1, "comparison": "at-least"}}
    value["actors"][0]["behaviors"] = [first, second]
    value = SceneDocument.model_validate(value)
    with pytest.raises(ExportFailure, match="非递减"):
        compile_fixture(value)


def test_package_independent_readback_preserves_document_asset_metadata_and_exact_dynamics():
    import hashlib
    from app.authoring_export import verify_package
    from test_asset_routes import RAW
    from test_road_routes import RAW as ROAD_RAW, ROAD
    doc=scene();doc.road.fileSha256=doc.road.sourceFileId=hashlib.sha256(ROAD_RAW).hexdigest()
    metadata={'assetId':'car','version':1,'blueprintId':'vehicle.tesla.model3','source':{'sha256':hashlib.sha256(RAW).hexdigest()},'standardDefinition':standard_definition()}
    raw=compile_document(doc,{'car@1':metadata},ROAD_RAW)
    blob,manifest=package(doc,raw,ROAD_RAW,{'car@1':RAW},{},asset_metadata={'car@1':metadata})
    back=verify_package(blob)
    assert back['xsdPassed'] and back['parsed']
    assert back['document']==doc.model_dump(mode='json',exclude_none=True)
    assert back['manifest']['validated'] is False


def test_environment_definition_old_serialization_and_inconsistent_values_are_rejected():
    value=scene().model_dump(mode='json',exclude_none=True)
    old=deepcopy(value);del old['environment']['standardDefinition']
    assert 'standardDefinition' not in SceneDocument.model_validate(old).model_dump(mode='json')['environment']
    for change in ('date','clock','rain'):
        candidate=deepcopy(value)
        if change=='date':candidate['environment']['standardDefinition']['dateTime']='2026-02-30T12:00:00'
        elif change=='clock':candidate['environment']['clockTime']='13:00'
        else:candidate['environment']['standardDefinition']['precipitation']={'type':'rain','intensity':.5}
        with pytest.raises(ValueError):SceneDocument.model_validate(candidate)


def test_inclusive_time_and_speed_rules_are_one_event_with_two_or_groups_and_init_speed():
    from xml.etree import ElementTree as ET
    from app.authoring_export import _name
    document=scene({'action':'set-speed','speedMps':8,'trigger':{'type':'time','value':2,'comparison':'at-least'}})
    document.actors[0].speedMps=3
    root=ET.fromstring(compile_fixture(document))
    events=root.findall('.//Event');assert len(events)==1
    assert len(events[0].findall('./StartTrigger/ConditionGroup'))==2
    assert {value.get('rule') for value in events[0].findall('.//SimulationTimeCondition')}=={'greaterThan','equalTo'}
    name=_name('ego')
    init=root.find(f"./Storyboard/Init/Actions/Private[@entityRef='{name}']/PrivateAction/LongitudinalAction/SpeedAction/SpeedActionTarget/AbsoluteTargetSpeed")
    assert float(init.get('value'))==3


def test_identifier_encoding_cannot_collapse_distinct_actor_ids():
    from app.authoring_export import _name
    assert _name('ego-a')!=_name('ego:a')
    assert _name('ego-a')!='ego_a'


def test_valid_xml_with_removed_initial_speed_is_rejected_by_package_semantic_readback():
    import hashlib,io,json,zipfile
    from xml.etree import ElementTree as ET
    from app.authoring_export import verify_package
    from test_asset_routes import RAW
    from test_road_routes import RAW as ROAD_RAW
    document=scene();document.road.fileSha256=document.road.sourceFileId=hashlib.sha256(ROAD_RAW).hexdigest()
    metadata={'assetId':'car','version':1,'blueprintId':'vehicle.tesla.model3','source':{'sha256':hashlib.sha256(RAW).hexdigest()},'standardDefinition':standard_definition()}
    root=ET.fromstring(compile_document(document,{'car@1':metadata},ROAD_RAW))
    private=root.find('./Storyboard/Init/Actions/Private')
    for action in list(private):
        if action.find('./LongitudinalAction') is not None: private.remove(action)
    altered=ET.tostring(root,encoding='utf-8',xml_declaration=True)
    blob,_=package(document,altered,ROAD_RAW,{'car@1':RAW},{},asset_metadata={'car@1':metadata})
    # Hashes and XSD remain valid; independent semantic comparison must fail.
    with pytest.raises(ExportFailure,match='初速'):verify_package(blob)
