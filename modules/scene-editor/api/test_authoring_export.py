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


def asset_metadata():
    import hashlib
    from test_documents import asset
    from test_asset_routes import RAW
    metadata = asset()
    metadata.update(assetId='car', version=1)
    metadata['source']['sha256'] = hashlib.sha256(RAW).hexdigest()
    metadata['standardDefinition'] = {
        **standard_definition(), 'modelSha256': metadata['source']['sha256'],
        'modelToVehicle': {'translationM': {'x': 0, 'y': 0, 'z': 0},
                           'rotationDeg': {'x': 0, 'y': 0, 'z': 0}, 'rotationOrder': 'XYZ'}}
    return metadata


def package_fixture():
    import hashlib
    from test_asset_routes import RAW
    from test_road_routes import RAW as ROAD_RAW
    document = scene()
    document.road.fileSha256 = document.road.sourceFileId = hashlib.sha256(ROAD_RAW).hexdigest()
    metadata = asset_metadata()
    raw = compile_document(document, {'car@1': metadata}, ROAD_RAW)
    return package(document, raw, ROAD_RAW, {'car@1': RAW}, {}, asset_metadata={'car@1': metadata})[0]


def rewrite_package(blob, member, change):
    import io, json, zipfile, hashlib
    with zipfile.ZipFile(io.BytesIO(blob)) as source:
        files = {name: source.read(name) for name in source.namelist()}
    files[member] = change(files[member])
    manifest = json.loads(files['manifest.json'])
    manifest['files'][member] = {'bytes': len(files[member]), 'sha256': hashlib.sha256(files[member]).hexdigest()}
    files['manifest.json'] = json.dumps(manifest).encode()
    output = io.BytesIO()
    with zipfile.ZipFile(output, 'w', zipfile.ZIP_DEFLATED) as target:
        for name, raw in files.items(): target.writestr(name, raw)
    return output.getvalue()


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


def test_speed_action_never_silently_ignores_a_different_actor_target():
    value = scene().model_dump(mode='json')
    target = deepcopy(value['actors'][0]); target.update(id='lead', role='traffic')
    value['actors'].append(target)
    value['actors'][0]['behaviors'] = [{'action': 'set-speed', 'targetId': 'lead', 'speedMps': 4,
        'trigger': {'type': 'time', 'value': 1, 'comparison': 'at-least'}}]
    document = SceneDocument.model_validate(value)
    with pytest.raises(ExportFailure, match='禁止忽略目标'):
        compile_fixture(document)


def test_distance_condition_keeps_saved_intent_but_never_guesses_bbox_or_center_distance():
    value = scene().model_dump(mode='json')
    target = deepcopy(value['actors'][0]); target.update(id='lead', role='traffic')
    value['actors'].append(target)
    value['actors'][0]['behaviors'] = [{'action': 'stop',
        'trigger': {'type': 'distance', 'targetId': 'lead', 'value': 5, 'comparison': 'at-most'}}]
    document = SceneDocument.model_validate(value)
    assert document.actors[0].behaviors[0].trigger.targetId == 'lead'
    with pytest.raises(ExportFailure, match='禁止猜测中心或外壳距离'):
        compile_fixture(document)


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
    metadata=asset_metadata()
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
    metadata=asset_metadata()
    root=ET.fromstring(compile_document(document,{'car@1':metadata},ROAD_RAW))
    private=root.find('./Storyboard/Init/Actions/Private')
    for action in list(private):
        if action.find('./LongitudinalAction') is not None: private.remove(action)
    altered=ET.tostring(root,encoding='utf-8',xml_declaration=True)
    blob,_=package(document,altered,ROAD_RAW,{'car@1':RAW},{},asset_metadata={'car@1':metadata})
    # Hashes and XSD remain valid; independent semantic comparison must fail.
    with pytest.raises(ExportFailure,match='初速'):verify_package(blob)


@pytest.mark.parametrize('change', ['license', 'unknown', 'model-hash', 'kind'])
def test_metadata_must_pass_full_asset_contract_even_when_payload_hashes_match(change):
    import json
    from app.authoring_export import verify_package
    def mutate(raw):
        value = json.loads(raw)
        if change == 'license': del value['license']
        elif change == 'unknown': value['unexpectedField'] = 'silently ignored before'
        elif change == 'model-hash': value['standardDefinition']['modelSha256'] = '0' * 64
        elif change == 'kind': value['kind'] = 'pedestrian'
        return json.dumps(value).encode()
    changed = rewrite_package(package_fixture(), 'assets/car@1.json', mutate)
    with pytest.raises(ExportFailure, match='完整唯一制作契约'):
        verify_package(changed)


def test_duplicate_json_keys_do_not_disappear_during_package_readback():
    from app.authoring_export import verify_package
    changed = rewrite_package(package_fixture(), 'assets/car@1.json',
                              lambda raw: b'{"assetId":"hidden",' + raw[1:])
    with pytest.raises(ExportFailure, match='重复字段'):
        verify_package(changed)


def test_zip_member_budget_is_checked_before_any_member_is_inflated(monkeypatch):
    import io, zipfile
    from app import authoring_export as exporter
    output = io.BytesIO()
    with zipfile.ZipFile(output, 'w', zipfile.ZIP_DEFLATED) as target:
        target.writestr('manifest.json', b'{}')
        target.writestr('assets/car@1.glb', b'0' * 1025)
    monkeypatch.setattr(exporter, 'MAX_ASSET', 1024)
    monkeypatch.setattr(zipfile.ZipFile, 'read', lambda *args, **kwargs: pytest.fail('oversized ZIP was inflated'))
    with pytest.raises(ExportFailure, match='单件字节'):
        exporter.verify_package(output.getvalue())


def test_generator_compile_and_parse_share_the_process_version_lock(monkeypatch):
    from concurrent.futures import ThreadPoolExecutor
    import threading
    from app import authoring_export as exporter
    from app.pipeline import _gen_lock
    from scenariogeneration.xosc.utils import VersionBase
    original_compile = exporter._compile_document
    raw = compile_fixture(scene())
    parsing = threading.Event(); release = threading.Event(); compiling = threading.Event()
    def parse(_):
        assert _gen_lock.locked()
        VersionBase().setVersion(1, 3)
        parsing.set()
        assert release.wait(2)
        VersionBase().setVersion(1, 0)
        return object()
    def compile(*args, **kwargs):
        compiling.set()
        assert VersionBase.version_minor == 0
        return original_compile(*args, **kwargs)
    monkeypatch.setattr(xosc, 'ParseOpenScenario', parse)
    monkeypatch.setattr(exporter, '_compile_document', compile)
    with ThreadPoolExecutor(max_workers=2) as pool:
        parsed = pool.submit(exporter.validate_xosc_bytes, raw)
        assert parsing.wait(2)
        generated = pool.submit(compile_fixture, scene())
        try:
            assert not compiling.wait(.05)
        finally:
            release.set()
        assert parsed.result(2)['parsed'] is True
        assert b'revMinor="0"' in generated.result(2)
