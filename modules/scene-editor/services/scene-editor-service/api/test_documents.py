"""Offline contract fixtures, not evidence of a real simulation or platform deployment."""
from copy import deepcopy
from hashlib import sha256
import json
import math

import httpx
from fastapi import FastAPI
from fastapi.testclient import TestClient
import pytest

from app.document_routes import create_document_router
from app.documents import canonical_sha256, make_envelope, migrate_snapshot, read_document, to_snapshot
from app.schemas import (ASSET_CONTRACT, DOCUMENT_CONTRACT, READ_ONLY_PHYSICS,
                         READ_ONLY_REASON, SceneDocument)

URL = "/api/v1/scene-editor/documents"
USER = {"X-AW-User": "operator-1", "Authorization": "Bearer test-fixture"}
from test_road_routes import XML as VALID_EXTERNAL_XML
XODR = (VALID_EXTERNAL_XML.replace('id="0" junction','id="1" junction').replace('length="120"','length="80"')
        .replace('name="试验路"','name="main"').replace('x="-60"','x="-40"').replace('friction="0.8"','friction="0.35"')).encode('utf-8')
HASH = sha256(XODR).hexdigest()


def example():
    ego = {"id": "ego", "role": "ego", "name": "测试主车", "kind": "vehicle",
           "assetId": "vehicle-fixture", "assetVersion": 1, "blueprintId": "vehicle.tesla.model3",
           "pose": {"x": 0, "y": 2, "z": 0, "yawDeg": 90}, "speedMps": 2,
           "route": [{"x": 0, "y": 2}, {"x": 0, "y": 102}]}
    other = {**ego, "id": "car-2", "role": "traffic", "name": "测试跟车",
             "pose": {"x": 0, "y": -12, "yawDeg": 90}, "behaviors": [
                 {"action": "follow", "targetId": "ego",
                  "trigger": {"type": "distance", "targetId": "ego", "value": 20, "comparison": "at-most"}},
                 {"action": "stop", "trigger": {"type": "time", "value": 30, "comparison": "at-least"}}]}
    light = {"id": "traffic-signal", "role": "static", "kind": "traffic-light", "name": "信号灯测试件",
             "assetId": "signal-fixture", "assetVersion": 1, "blueprintId": "traffic.traffic_light",
             "pose": {"x": 4, "y": 31, "yawDeg": -90}, "speedMps": 0}
    return {"schemaVersion": DOCUMENT_CONTRACT, "name": "文档契约验证", "durationS": 60,
            "description": "说明文字保持原样", "provenance": {"source": "contract-fixture"},
            "actors": [ego, other, light], "environment": {"weather": "rain", "rain": 0.4},
            "road": {"source": "carla-map", "mapName": "Town03", "roadMu": 0.8}}


def road():
    return {"source": "opendrive", "sourceFileId": HASH, "fileSha256": HASH,
            "roadMu": 0.8, "segments": [{"roadId": "1", "startM": 0, "endM": 80, "roadMu": 0.35}],
            "parameters": {"template": "straight", "lengthM": 80, "lanesPerDirection": 1, "laneWidthM": 3.5}}


def script_example():
    """Contract-only fixture; live road/GLB readback is recorded separately."""
    doc = example()
    for actor in doc['actors']:
        actor.update(assetDigest='a'*64, behaviors=[], evaluationRefs=[])
    doc['actors'][0].update(route=[], evaluationRefs=['stop'])
    doc['actors'][1]['route'] = [{'x': 0, 'y': -12, 'z': 0}, {'x': 0, 'y': 80, 'z': 0}]
    doc['script'] = {'schemaVersion': 'aw-hil.scene-script/1', 'template': 'red-light-stop',
        'stopLines': [{'id': 'line', 'name': '停止线', 'signalActorId': 'traffic-signal',
            'start': {'x': -2, 'y': 30, 'z': 0}, 'end': {'x': 2, 'y': 30, 'z': 0}, 'approachYawDeg': 90}],
        'events': [{'id': 'red', 'name': '接近后红灯', 'actorId': 'traffic-signal', 'durationS': .05,
            'trigger': {'type': 'distance-to-line', 'actorId': 'ego', 'stopLineId': 'line', 'value': 25, 'comparison': 'at-most'},
            'action': {'type': 'signal-state', 'signalState': 'red'}},
            {'id': 'cross', 'name': '横向车延迟出发', 'actorId': 'car-2', 'durationS': 15,
             'trigger': {'type': 'after-event', 'eventId': 'red', 'value': 2, 'comparison': 'at-least'},
             'action': {'type': 'follow-route', 'speedMps': 8, 'accelerationMps2': 2}}],
        'evaluations': [{'id': 'stop', 'metric': 'stop-before-line', 'actorId': 'ego', 'stopLineId': 'line',
            'comparison': 'at-most', 'threshold': 5, 'required': True}]}
    return doc


def test_script_canonical_snapshot_round_trip_and_absent_legacy_bytes():
    original = SceneDocument.model_validate(script_example())
    snapshot = to_snapshot(original)
    recovered = read_document(snapshot)
    assert make_envelope(recovered) == make_envelope(original)
    assert recovered.script.events[1].trigger.eventId == 'red'
    legacy = SceneDocument.model_validate(example()).model_dump(mode='json', exclude_none=True)
    assert 'script' not in legacy and all('assetDigest' not in actor and 'evaluationRefs' not in actor for actor in legacy['actors'])


@pytest.mark.parametrize('path,value', [
    (('script','events',0,'actorId'), 'ego'),
    (('script','events',1,'trigger','eventId'), 'missing'),
    (('script','events',1,'trigger','comparison'), 'at-most'),
    (('script','events',0,'trigger','stopLineId'), 'missing'),
    (('script','events',0,'action','signalState'), 'blue'),
    (('script','events',1,'action','speedMps'), 61),
    (('script','stopLines',0,'signalActorId'), 'car-2'),
    (('script','stopLines',0,'approachYawDeg'), 0),
    (('script','evaluations',0,'actorId'), 'missing'),
    (('actors',0,'evaluationRefs'), []),
    (('actors',0,'assetDigest'), None),
    (('actors',1,'route'), []),
])
def test_script_refuses_unfrozen_dangling_and_unexecutable_parameters(path, value):
    doc = script_example(); target = doc
    for key in path[:-1]: target = target[key]
    target[path[-1]] = value
    with pytest.raises(ValueError): SceneDocument.model_validate(doc)


def test_script_rejects_dependency_cycle_and_duplicate_rule_ids():
    doc = script_example()
    doc['script']['events'][0]['trigger'] = {'type': 'after-event', 'eventId': 'cross', 'value': 0, 'comparison': 'at-least'}
    with pytest.raises(ValueError, match='循环'): SceneDocument.model_validate(doc)
    doc = script_example(); doc['script']['evaluations'].append(deepcopy(doc['script']['evaluations'][0]))
    with pytest.raises(ValueError, match='重复'): SceneDocument.model_validate(doc)


def test_script_lane_binding_checks_the_bound_original_not_just_a_road_name():
    from app.documents import validate_script_lane_refs
    doc = script_example()
    doc['script']['events'][1]['action'].update(type='change-lane', targetLane={'roadId': '1', 'laneId': -1})
    validate_script_lane_refs(doc, XODR)
    doc['script']['events'][1]['action']['targetLane']['laneId'] = -99
    with pytest.raises(ValueError, match='不存在'): validate_script_lane_refs(doc, XODR)
    with pytest.raises(ValueError, match='实体'): validate_script_lane_refs(doc, b'<!DOCTYPE OpenDRIVE><OpenDRIVE/>')


def asset():
    size = {"lengthM": 4, "widthM": 2, "heightM": 1.5}
    return {"schemaVersion": ASSET_CONTRACT, "assetId": "fixture", "version": 1,
            "kind": "vehicle", "name": "测试资产", "blueprintId": "vehicle.tesla.model3",
            "dimensions": size, "collision": {"shape": "box", "dimensions": size, "center": {"x": 0, "y": 0}},
            "source": {"fileName": "test.glb", "sha256": "2" * 64, "origin": "contract-fixture"},
            "license": {"name": "仅限契约测试", "reference": "fixture/LICENSE"},
            "physics": [{"key": key, "effect": "unavailable", "source": "测试夹具",
                         "reason": READ_ONLY_REASON, "unit": "未接入"} for key in sorted(READ_ONLY_PHYSICS)]}


class PlatformFixture:
    """HTTP seam emulating the platform's distinct mutable draft and immutable versions."""
    def __init__(self):
        self.calls = []
        self.draft = None
        self.versions = {}

    def __call__(self, request):
        path = request.url.path.removeprefix("/api/v1/scenarios")
        method = request.method
        self.calls.append((method, path))
        assert request.headers["x-aw-user"] == USER["X-AW-User"]
        assert request.headers["authorization"] == USER["Authorization"]
        if method == "PUT" or method == "POST" and path:
            digest = self.draft["snapshot"]["metadata"]["authoringDocument"]["sha256"]
            assert request.headers["if-match"] == f'"{digest}"'
        if path == f"/source-files/{HASH}/original":
            return httpx.Response(200, content=XODR)
        if method == "GET":
            data = self.draft if path == "/sc-id" else self.versions[path.rsplit("/", 1)[-1]]
        elif method == "PUT":
            assert path == "/sc-id"
            self.draft.update(json.loads(request.content))
            data = self.draft
        else:
            assert method == "POST"
            if not path:
                self.draft = {"id": "sc-id", **json.loads(request.content)}
                self.draft["snapshot"]["sceneId"] = "sc-id"
            else:
                assert path == "/sc-id/versions"
            number = len(self.versions) + 1
            vid = f"ver-{number}"
            self.draft.update(version=number, currentVersionId=vid)
            record = {"id": vid, "scenarioId": "sc-id", "version": f"v{number}",
                      "snapshot": deepcopy(self.draft["snapshot"])}
            self.versions[vid] = record
            data = {"versionRecord": record, "scenario": self.draft} if path else self.draft
        return httpx.Response(200, json={"code": 0, "data": data})


def client(handler=None):
    def offline(_):
        raise AssertionError("Pure validation must not call platform or engine services")

    app = FastAPI()
    app.include_router(create_document_router("https://test.invalid", 2,
                                              lambda: httpx.MockTransport(handler or offline)))
    return TestClient(app)


def test_projection_hash_full_roundtrip_and_tampering():
    doc = SceneDocument.model_validate(example())
    snap = to_snapshot(doc)
    assert read_document(snap) == doc
    assert snap["metadata"]["description"] == "说明文字保持原样"
    assert snap["egoVehicle"]["pose"]["yaw"] == 90  # degrees in the platform, never radians
    assert snap["traffic"][0]["routeId"] == snap["routes"][1]["id"]
    assert len(snap["traffic"]) == 1 and len(doc.actors) == 3  # lights have no old traffic equivalent
    assert make_envelope(doc)["sha256"] == canonical_sha256(dict(reversed(list(
        doc.model_dump(exclude_none=True).items()))))
    assert snap["environment"]["roadFriction"] == 0.8
    snap["egoVehicle"]["pose"]["yaw"] = math.pi / 2
    with pytest.raises(ValueError, match="不一致"):
        read_document(snap)
    snap = to_snapshot(doc)
    snap["metadata"]["authoringDocument"]["document"]["actors"][-1]["name"] = "被改动的灯"
    with pytest.raises(ValueError, match="摘要不一致"):
        read_document(snap)
    with pytest.raises(ValueError):
        canonical_sha256({"number": math.nan})


def test_standard_environment_survives_envelope_without_leaking_into_legacy_projection():
    value = example()
    value["environment"] = {"weather": "clear", "clockTime": "12:00", "standardDefinition": {
        "schemaVersion": "aw-hil.standard-environment-definition/1", "dateTime": "2026-12-23T12:00:00",
        "animation": False, "cloudState": "free", "sun": {"intensityLux": 100000, "azimuthRad": 1.1, "elevationRad": .8},
        "fogVisualRangeM": 10000, "precipitation": {"type": "dry", "intensity": 0},
        "source": {"kind": "design", "reference": "isolated protocol design; not measured weather"}}}
    document = SceneDocument.model_validate(value)
    snapshot = to_snapshot(document)
    assert "standardDefinition" not in snapshot["environment"]
    assert snapshot["environment"]["clockTime"] == "12:00"
    assert snapshot["metadata"]["authoringDocument"]["document"]["environment"]["standardDefinition"] == value["environment"]["standardDefinition"]
    assert read_document(snapshot) == document
    assert make_envelope(read_document(snapshot))["sha256"] == make_envelope(document)["sha256"]


@pytest.mark.parametrize("source,yaw,target", [
    ("workstation-capture", 1.5, 1.5), ("scene-editor-canvas", math.pi / 2, 90),
])
def test_history_source_specific_conversion_never_rewrites_input(source, yaw, target):
    snap = to_snapshot(SceneDocument.model_validate(example()))
    snap["metadata"] = {"name": "旧记录", "source": source}
    snap["egoVehicle"]["pose"]["yaw"] = yaw
    snap["sensors"] = [{"id": "historical-camera"}]
    before = deepcopy(snap)
    result = migrate_snapshot(snap)
    assert result["readOnly"] and result["warnings"]
    assert result["draft"]["actors"][0]["pose"]["yawDeg"] == pytest.approx(target)
    assert result["draft"]["actors"][0]["assetVersion"] is None
    assert result["draft"]["durationS"] is None
    assert result["originalSnapshot"] == before == snap
    result["originalSnapshot"]["sensors"].clear()
    assert snap == before
    assert client().post(URL + "/migrate", json=snap).json()["data"]["originalSnapshot"] == before


def test_frozen_native_and_legacy_snapshots_cannot_be_overwritten():
    fixture = PlatformFixture()
    fixture.draft = {"id": "sc-id", "snapshot": {"schemaVersion": "carla-native-bind-existing/1.0",
                                                  "mode": "bind-existing", "sceneId": "sc-id"}}
    c = client(fixture)
    assert c.get(URL + "/sc-id", headers=USER).json()["data"]["readOnly"]
    assert c.put(URL + "/sc-id", headers=USER, json={"document": example(), "baseSha256": HASH}).status_code == 409
    assert all(method == "GET" for method, _ in fixture.calls)


@pytest.mark.parametrize("field,bad", [
    ("schemaVersion", "future"), ("durationS", -1), ("durationS", True),
    ("durationS", "12"), ("actors", []), ("extraField", 1),
    ("coordinateSystem", {"yawUnit": "rad"}), ("environment", {"weather": "unsupported"}),
])
def test_invalid_document_has_chinese_field_issue(field, bad):
    result = client().post(URL + "/validate", json={**example(), field: bad})
    assert result.status_code == 422
    issue = result.json()["issues"][0]
    assert issue["field"].startswith(field) and any("\u4e00" <= c <= "\u9fff" for c in issue["message"])


@pytest.mark.parametrize("raw", [b'{"a":NaN}', b'{"a":1e800}', b'{"a":0,"a":1}', b'{'])
def test_invalid_json_denied(raw):
    result = client().post(URL + "/validate", content=raw)
    assert result.status_code == 400


def test_actor_integrity_and_road_segment_boundaries():
    c = client()
    for patch in ({"id": "ego"}, {"role": "ego"}, {"blueprintId": "other"},
                  {"speedMps": 70}, {"pose": {"x": 0, "y": 0, "yawDeg": 190}}):
        doc = example()
        doc["actors"][1].update(patch)
        assert c.post(URL + "/validate", json=doc).status_code == 422
    doc = example()
    doc["actors"][1]["behaviors"][0]["targetId"] = "unknown"
    assert c.post(URL + "/validate", json=doc).status_code == 422
    for patch in ({"roadMu": 0.99}, {"endM": 0}, {"startM": -3}):
        value = road()
        value["segments"][0].update(patch)
        assert c.post(URL + "/validate-road", json=value).status_code == 422
    value = road()
    value["segments"] *= 2
    assert c.post(URL + "/validate-road", json=value).status_code == 422
    assert c.post(URL + "/validate-road", json=road()).status_code == 200
    assert c.post(URL + "/validate-road", json={**road(), "fileSha256": "1" * 64}).status_code == 422


def test_asset_license_and_all_ignored_wheel_fields_are_mandatory_and_never_writable():
    c = client()
    endpoint = URL + "/validate-asset"
    assert c.post(endpoint, json=asset()).status_code == 200
    for prop in ("license", "source", "collision"):
        value = asset()
        del value[prop]
        assert c.post(endpoint, json=value).status_code == 422
    # A real, unmapped design candidate has no invented engine blueprint.
    # This optional field grants no native execution or physics authority.
    for missing in (True, False):
        value = asset()
        if missing: del value['blueprintId']
        else: value['blueprintId'] = None
        assert c.post(endpoint, json=value).status_code == 200
    from test_modeling_platform import platform_modules
    from importlib import import_module
    platform_modules()
    engine = import_module('_isolated_modeling_platform.actor_asset_reviews')
    with pytest.raises(ValueError, match='engine_blueprint_missing'):
        engine.validate_engine_binding(None, {'blueprintId':None})
    value = asset()
    value["license"]["name"] = "  "
    assert c.post(endpoint, json=value).status_code == 422
    for index in range(4):
        value = asset()
        value["physics"][index].update(effect="runtime", value=0.1)
        result = c.post(endpoint, json=value)
        assert result.status_code == 422 and "只读" in result.json()["issues"][0]["message"]
        del value["physics"][index]
        assert c.post(endpoint, json=value).status_code == 422


def test_platform_create_get_update_publish_history_and_stale_write():
    fixture = PlatformFixture()
    c = client(fixture)
    doc = {**example(), "road": road()}
    created = c.post(URL, headers=USER, json={"document": doc}).json()["data"]
    assert created["versionId"] == "ver-1" and created["storageVerified"] and not created["engineVerified"]
    assert fixture.calls == [("GET", f"/source-files/{HASH}/original"), ("POST", ""),
                             ("GET", "/sc-id/versions/ver-1")]
    assert fixture.draft["map"]["mapId"] == "OpenDRIVE/" + HASH
    assert c.get(URL + "/sc-id", headers=USER).json()["data"]["document"] == created["document"]
    update = {"document": {**doc, "durationS": 45}, "baseSha256": created["sha256"]}
    updated = c.put(URL + "/sc-id", headers=USER, json=update).json()["data"]
    assert updated["versionId"] is None and len(fixture.versions) == 1
    assert c.put(URL + "/sc-id", headers=USER, json=update).status_code == 409
    published = c.post(URL + "/sc-id/versions", headers=USER,
                       json={"baseSha256": updated["sha256"]}).json()["data"]
    assert published["versionId"] == "ver-2" and published["readOnly"]
    assert published["sha256"] == updated["sha256"] != created["sha256"]
    original = c.get(URL + "/sc-id/versions/ver-1", headers=USER).json()["data"]
    assert original["document"]["durationS"] == 60
    assert published["document"]["durationS"] == 45
    assert fixture.calls.count(("POST", "/sc-id/versions")) == 1


def test_identity_required_even_with_bearer_and_no_retries_on_uncertain_write():
    c = client()
    assert c.post(URL, json={"document": example()}, headers={"authorization": "Bearer only"}).status_code == 401
    requests = []

    def disconnect(request):
        requests.append(request)
        raise httpx.ReadTimeout("lost response")

    result = client(disconnect).post(URL, headers=USER, json={"document": example()})
    assert result.status_code == 502 and result.json()["outcomeUnknown"]
    assert len(requests) == 1


def test_source_mismatch_and_invalid_segments_cannot_reach_write():
    fixture = PlatformFixture()
    doc = {**example(), "road": road()}
    bad = client(lambda _: httpx.Response(200, content=b"bad"))
    assert bad.post(URL, headers=USER, json={"document": doc}).status_code == 409
    doc["road"]["segments"][0]["endM"] = 81
    result = client(fixture).post(URL, headers=USER, json={"document": doc})
    assert result.status_code == 422
    assert fixture.calls == [("GET", f"/source-files/{HASH}/original")]


def test_wrong_readback_is_not_success_and_does_not_repeat_post():
    fixture = PlatformFixture()

    def tamper(request):
        response = fixture(request)
        if request.method == "GET":
            payload = response.json()
            payload["data"]["snapshot"]["egoVehicle"]["pose"]["yaw"] = 0
            return httpx.Response(200, json=payload)
        return response

    result = client(tamper).post(URL, headers=USER, json={"document": example()})
    assert result.status_code == 502 and result.json()["outcomeUnknown"]
    assert fixture.calls == [("POST", ""), ("GET", "/sc-id/versions/ver-1")]


@pytest.mark.parametrize("publish", [False, True])
def test_racing_update_is_rejected_by_platform_precondition_without_retry(publish):
    fixture = PlatformFixture()
    attempts = []

    def race(request):
        if request.method == "PUT" or request.url.path.endswith("/versions"):
            attempts.append(request.headers["if-match"])
            return httpx.Response(412)
        return fixture(request)

    c = client(race)
    created = c.post(URL, headers=USER, json={"document": example()}).json()["data"]
    base = created["sha256"]
    if publish:
        result = c.post(URL + "/sc-id/versions", headers=USER, json={"baseSha256": base})
    else:
        result = c.put(URL + "/sc-id", headers=USER, json={"document": example(), "baseSha256": base})
    assert result.status_code == 412 and not result.json()["outcomeUnknown"]
    assert attempts == [f'"{base}"']
