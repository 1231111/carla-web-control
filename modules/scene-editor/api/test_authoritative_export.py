"""Immutable export closure over isolated HTTP fixtures, never live services.

The triangle and all model/dynamics values are synthetic protocol fixtures.
They are not evidence of a real asset, vehicle calibration, tool or CARLA run.
"""
from __future__ import annotations

import asyncio
from copy import deepcopy
from hashlib import sha256
import json
import struct

from fastapi import FastAPI
from fastapi.testclient import TestClient
import httpx
import pytest
from starlette.requests import Request

from app import authoritative_export as authority
from app.authoritative_export import resolve_authoritative_export
from app.documents import to_snapshot
from app.export_contract import ExportError, canonical_bytes, digest_bytes
from app.export_routes import create_export_router
from app.schemas import ActorAsset, READ_ONLY_PHYSICS, SceneDocument
from app.vehicle_dynamics_routes import config_digest
from test_road_routes import XML as EXTERNAL_ROAD_XML


SID, VID, AID = "scene-authority-fixture", "version-immutable-2", "triangle-vehicle"
REFERENCE = {"scenarioId": SID, "scenarioVersionId": VID}
IDENTITY = [(b"x-aw-user", b"fixture-operator"), (b"authorization", b"Bearer isolated-fixture")]
VERSION_PATH = f"/api/v1/scenarios/{SID}/versions/{VID}"
ASSET_PATH = f"/api/v1/resources/actor-assets/{AID}"


def triangle_glb():
    binary = struct.pack("<9f", 0, 0, 0, 1, 0, 0, 0, 1, 1)
    document = {
        "asset": {"version": "2.0"}, "buffers": [{"byteLength": len(binary)}],
        "bufferViews": [{"buffer": 0, "byteLength": len(binary)}],
        "accessors": [{"bufferView": 0, "componentType": 5126, "count": 3, "type": "VEC3"}],
        "meshes": [{"primitives": [{"attributes": {"POSITION": 0}}]}],
        "nodes": [{"mesh": 0}], "scenes": [{"nodes": [0]}], "scene": 0,
    }
    raw = json.dumps(document, separators=(",", ":")).encode()
    raw += b" " * (-len(raw) % 4)
    return (b"glTF" + struct.pack("<II", 2, 28 + len(raw) + len(binary))
            + struct.pack("<I4s", len(raw), b"JSON") + raw
            + struct.pack("<I4s", len(binary), b"BIN\0") + binary)


RAW = triangle_glb()
SOURCE_SHA = sha256(RAW).hexdigest()
ROAD_RAW = EXTERNAL_ROAD_XML.encode("utf-8")
ROAD_SHA = sha256(ROAD_RAW).hexdigest()
ROAD_PATH = f"/api/v1/scenarios/source-files/{ROAD_SHA}/original"


def envelope(data, status=200):
    return httpx.Response(status, json={"code": 0 if status == 200 else status, "data": data})


def request(headers=IDENTITY):
    return Request({"type": "http", "method": "POST", "path": "/api/v1/scene-export/bundle",
                    "headers": list(headers), "query_string": b""})


class Platform:
    def __init__(self):
        self.calls = []
        self.override = lambda _request: None
        self.source = RAW
        self.road_bytes = ROAD_RAW
        self.resource = None
        size = {"lengthM": 4, "widthM": 2, "heightM": 1.5}
        basis = {"forward": [1, 0, 0], "left": [0, 1, 0], "up": [0, 0, 1], "origin": [0, 0, 0]}
        self.asset = {
            "schemaVersion": "aw-hil.actor-asset/1", "assetId": AID, "version": 2,
            "kind": "vehicle", "name": "测试三角形车辆资产", "blueprintId": "vehicle.tesla.model3",
            "dimensions": size, "collision": {"shape": "box", "dimensions": size,
                                               "center": {"x": 0, "y": 0, "z": 0}},
            "source": {"fileName": "triangle.glb", "sha256": SOURCE_SHA,
                       "origin": "本文件构建的隔离协议夹具，不是真实车辆模型"},
            "license": {"name": "本测试代码生成的几何夹具", "reference": "test_authoritative_export.py#triangle_glb"},
            "physics": [{"key": key, "effect": "unavailable", "source": "仅软件测试，无真实标定",
                         "reason": "未接入；协议夹具不代表物理参数", "unit": "未接入"}
                        for key in sorted(READ_ONLY_PHYSICS)],
            "status": "active", "available": True, "placementReady": True,
            "originalUrl": "https://must-never-be-fetched.invalid/model.glb",
            "frameDeclaration": {
                "schemaVersion": "aw-hil.actor-frame/1", "glbSha256": SOURCE_SHA,
                "unit": "m", "handedness": "right", "engineVerified": False,
                "glb": deepcopy(basis), "collision": deepcopy(basis),
                "source": {"method": "manual-review", "reference": "本测试显式构造的坐标基；非模型审核证据"},
            },
        }
        self.document = {
            "schemaVersion": "aw-hil.scene-document/1", "name": "权威导出隔离测试",
            "road": {"source": "opendrive", "sourceFileId": ROAD_SHA,
                     "fileSha256": ROAD_SHA, "roadMu": 0.8},
            "actors": [{"id": "ego", "role": "ego", "kind": "vehicle", "name": "测试主车",
                        "assetId": AID, "assetVersion": 2, "blueprintId": "vehicle.tesla.model3",
                        "pose": {"x": 1, "y": 2, "z": 0, "yawDeg": 90}, "speedMps": 2,
                        "route": [{"x": 1, "y": 2, "z": 0}, {"x": 8, "y": 2, "z": 0}],
                        "behaviors": []}],
            "environment": {"weather": "clear", "clockTime": "12:00"},
            "durationS": 12, "provenance": {"source": "隔离协议测试；不是仿真执行或实车数据"},
        }
        self.freeze()

    def freeze(self):
        model = SceneDocument.model_validate(self.document)
        self.version = {"id": VID, "scenarioId": SID, "version": "v2", "snapshot": to_snapshot(model, SID),
                        "createdAt": "2026-12-22T12:00:00.123456+00:00"}  # Explicit protocol fixture time.

    def bind_dynamics(self):
        reference = {"resourceId": "dynamics-fixture", "resourceVersion": 2, "resourceType": "vehicle"}
        self.asset["dynamicsProfile"] = deepcopy(reference)
        self.document["actors"][0]["dynamicsProfile"] = deepcopy(reference)
        config = {"model": "tesla-model3", "nativePhysics": {
            "schemaVersion": "aw-hil.native-dynamics/2", "blueprintId": "vehicle.tesla.model3",
            "targetCarlaVersion": "1.0", "source": "隔离协议夹具；非实车参数或标定",
            "params": {"massKg": 1800},
        }}
        self.resource = {"id": reference["resourceId"], "version": 2, "type": "vehicle",
                         "name": "隔离动力学档案", "status": "active", "config": config, "history": [],
                         "capabilities": {"nativePhysics": {"sha256": config_digest(config)}}}
        self.freeze()

    def __call__(self, req):
        self.calls.append(req)
        assert req.method == "GET", "authority resolution must never write"
        assert req.headers["x-aw-user"] == "fixture-operator"
        assert req.headers["authorization"] == "Bearer isolated-fixture"
        assert req.headers["accept-encoding"] == "identity"
        response = self.override(req)
        if response is not None:
            return response
        if req.url.path == VERSION_PATH:
            return envelope(self.version)
        if req.url.path == ASSET_PATH:
            assert dict(req.url.params) == {"version": "2"}
            return envelope(self.asset)
        if req.url.path == f"{ASSET_PATH}/versions/2/files/{self.asset['source']['sha256']}":
            return httpx.Response(200, content=self.source, headers={"content-type": "model/gltf-binary"})
        if req.url.path.startswith("/api/v1/scenarios/source-files/"):
            return httpx.Response(200, content=self.road_bytes, headers={"content-type": "application/octet-stream"})
        if req.url.path == "/api/v1/resources/dynamics-fixture":
            return envelope(self.resource)
        raise AssertionError("unexpected or client-supplied upstream URL: " + str(req.url))

    def resolve(self, payload=None, headers=IDENTITY, timeout=1):
        return asyncio.run(resolve_authoritative_export(request(headers), REFERENCE if payload is None else payload,
                                                       "https://platform.invalid", timeout,
                                                       lambda: httpx.MockTransport(self)))

    def client(self):
        app = FastAPI()
        app.include_router(create_export_router("https://platform.invalid", 1,
                                                lambda: httpx.MockTransport(self)))
        return TestClient(app)


@pytest.fixture
def platform(monkeypatch):
    # This file tests authority resolution and exact byte/hash delivery to the
    # validator. Real OpenDRIVE XSD/geometry tests live in test_road_routes.py.
    from app import roadgen_validate
    monkeypatch.setattr(roadgen_validate, "inspect_xodr", lambda *_args: None)
    return Platform()


def test_exact_immutable_version_and_asset_bytes_form_closure(platform):
    result = platform.resolve()
    assert result["scenarioId"] == SID and result["scenarioVersionId"] == VID
    assert result["authoritative"] is True
    assert result["documentSha256"] == digest_bytes(canonical_bytes(result["document"]))
    assert result["sourceSnapshotSha256"] == digest_bytes(canonical_bytes(platform.version["snapshot"]))
    config = ActorAsset.model_validate({k: v for k, v in platform.asset.items() if k in ActorAsset.model_fields})
    assert result["assets"] == {"ego": config.model_dump(mode="json", exclude_none=True)}
    closure = result["assetClosures"]["ego"]
    assert closure["sourceSha256"] == SOURCE_SHA
    assert closure["assetSha256"] == digest_bytes(canonical_bytes(result["assets"]["ego"]))
    assert closure["frameDeclaration"]["glbSha256"] == SOURCE_SHA
    assert closure["frameDeclaration"]["engineVerified"] is False
    assert result["roadBytes"] == ROAD_RAW.hex()
    assert [req.url.path for req in platform.calls] == [
        VERSION_PATH, ASSET_PATH, f"{ASSET_PATH}/versions/2/files/{SOURCE_SHA}", ROAD_PATH]


@pytest.mark.parametrize("extra", ["document", "assets", "road", "documentSha256", "authoritative", "sourceSnapshotSha256", "generatedAt"])
def test_client_supplied_body_catalog_or_authority_is_rejected_before_network(platform, extra):
    response = platform.client().post("/api/v1/scene-export/bundle", json={**REFERENCE, extra: {}}, headers=dict(IDENTITY))
    assert response.status_code == 422
    assert response.json()["code"] == "authority_reference_required"
    assert platform.calls == []


@pytest.mark.parametrize("value", [
    {}, {"scenarioId": SID}, {"scenarioVersionId": VID},
    {**REFERENCE, "scenarioId": "../other"}, {**REFERENCE, "scenarioVersionId": True},
    {**REFERENCE, "options": {"skipValidation": True}}, {**REFERENCE, "options": []},
])
def test_invalid_reference_or_options_never_touch_platform(platform, value):
    with pytest.raises(ExportError):
        platform.resolve(value)
    assert platform.calls == []


@pytest.mark.parametrize("headers", [
    [], [(b"authorization", b"Bearer isolated-fixture")],
    [*IDENTITY, (b"x-aw-user", b"fixture-operator")],
    [*IDENTITY, (b"authorization", b"Bearer second")],
    [(b"x-aw-user", b"contains space")],
])
def test_missing_invalid_or_duplicate_identity_rejected_before_network(platform, headers):
    response = platform.client().post("/api/v1/scene-export/bundle", json=REFERENCE, headers=headers)
    assert response.status_code == 401
    assert response.json()["code"] == "identity_required"
    assert platform.calls == []


@pytest.mark.parametrize("field,bad", [("id", "wrong-version"), ("scenarioId", "wrong-scene"), ("version", "current")])
def test_wrong_immutable_version_identity_is_rejected(platform, field, bad):
    platform.version[field] = bad
    with pytest.raises(ExportError) as failure:
        platform.resolve()
    assert (failure.value.code, failure.value.status) == ("version_identity_mismatch", 409)
    assert len(platform.calls) == 1


@pytest.mark.parametrize("mutation", ["scene-id", "document-hash", "document-content", "projection"])
def test_snapshot_identity_hash_and_projection_cannot_be_rebound(platform, mutation):
    snapshot = platform.version["snapshot"]
    if mutation == "scene-id":
        snapshot["sceneId"] = "other"
    elif mutation == "document-hash":
        snapshot["metadata"]["authoringDocument"]["sha256"] = "0" * 64
    elif mutation == "document-content":
        snapshot["metadata"]["authoringDocument"]["document"]["name"] = "篡改名称"
    else:
        snapshot["egoVehicle"]["pose"]["yaw"] = 1.5708
    with pytest.raises(ExportError) as failure:
        platform.resolve()
    assert failure.value.status == 409
    assert len(platform.calls) == 1


@pytest.mark.parametrize("field,bad", [
    ("assetId", "wrong-asset"), ("version", 3), ("available", False),
    ("placementReady", False), ("status", "retired"),
])
def test_asset_must_be_exact_available_reviewed_version(platform, field, bad):
    platform.asset[field] = bad
    with pytest.raises(ExportError) as failure:
        platform.resolve()
    assert failure.value.code == "asset_not_ready" and failure.value.status == 409
    assert len(platform.calls) == 2


def test_asset_blueprint_cannot_substitute_another_vehicle(platform):
    platform.asset["blueprintId"] = "vehicle.nissan.patrol"
    with pytest.raises(ExportError) as failure:
        platform.resolve()
    assert (failure.value.code, failure.value.status) == ("asset_identity_mismatch", 409)


@pytest.mark.parametrize("mutation", ["missing", "sha", "unit", "basis", "engine-claim"])
def test_asset_frame_is_independently_checked(platform, mutation):
    frame = platform.asset["frameDeclaration"]
    if mutation == "missing":
        del platform.asset["frameDeclaration"]
    elif mutation == "sha":
        frame["glbSha256"] = "0" * 64
    elif mutation == "unit":
        frame["unit"] = "cm"
    elif mutation == "basis":
        frame["glb"]["up"] = frame["glb"]["forward"]
    else:
        frame["engineVerified"] = True
    with pytest.raises(ExportError) as failure:
        platform.resolve()
    assert (failure.value.code, failure.value.status) == ("asset_frame_invalid", 409)
    assert len(platform.calls) == 2


@pytest.mark.parametrize("source", [b"", RAW + b"changed"])
def test_asset_original_bytes_must_match_frozen_digest(platform, source):
    platform.source = source
    with pytest.raises(ExportError) as failure:
        platform.resolve()
    assert (failure.value.code, failure.value.status) == ("resource_hash_mismatch", 409)


def test_shared_asset_is_read_once_but_each_actor_gets_closure(platform):
    other = deepcopy(platform.document["actors"][0])
    other.update(id="npc", role="traffic", name="测试交通车")
    platform.document["actors"].append(other)
    platform.freeze()
    result = platform.resolve()
    assert set(result["assetClosures"]) == {"ego", "npc"}
    assert len(platform.calls) == 4


def test_exact_dynamics_reference_and_content_sha_join_closure(platform):
    platform.bind_dynamics()
    result = platform.resolve()
    dynamics = result["assetClosures"]["ego"]["dynamics"]
    assert dynamics == {"resourceId": "dynamics-fixture", "resourceVersion": 2, "resourceType": "vehicle",
                        "configSha256": config_digest(platform.resource["config"])}
    assert [req.url.path for req in platform.calls].count("/api/v1/resources/dynamics-fixture") == 1


def test_shared_exact_dynamics_version_is_read_once_for_multiple_actors(platform):
    platform.bind_dynamics()
    other = deepcopy(platform.document["actors"][0])
    other.update(id="npc", role="traffic", name="共用精确动力学的测试交通车")
    platform.document["actors"].append(other)
    platform.freeze()
    result = platform.resolve()
    assert result["assetClosures"]["ego"]["dynamics"] == result["assetClosures"]["npc"]["dynamics"]
    paths = [req.url.path for req in platform.calls]
    assert paths.count("/api/v1/resources/dynamics-fixture") == 1
    assert paths.count(ASSET_PATH) == 1
    assert len(paths) == 5


def test_builtin_carla_map_without_authoritative_road_original_is_rejected(platform):
    platform.document["road"] = {"source": "carla-map", "mapName": "Town03", "roadMu": 0.8}
    platform.freeze()
    with pytest.raises(ExportError) as failure:
        platform.resolve()
    assert (failure.value.code, failure.value.status) == ("missing_road_original", 409)
    assert not any("/source-files/" in req.url.path for req in platform.calls)


def test_historical_dynamics_are_resolved_without_current_version_fallback(platform):
    platform.bind_dynamics()
    historical = deepcopy(platform.resource["config"])
    platform.resource["version"] = 3
    platform.resource["history"] = [{"version": 2, "config": historical}]
    platform.resource["config"]["nativePhysics"]["params"]["massKg"] = 1900
    platform.resource["capabilities"]["nativePhysics"]["sha256"] = config_digest(platform.resource["config"])
    result = platform.resolve()
    closure = result["assetClosures"]["ego"]["dynamics"]
    assert closure["resourceVersion"] == 2
    assert closure["configSha256"] == config_digest(historical)
    assert closure["configSha256"] != config_digest(platform.resource["config"])


@pytest.mark.parametrize("mutation", ["reference", "hash", "version", "blueprint"])
def test_dynamics_reference_version_hash_and_blueprint_fail_closed(platform, mutation):
    platform.bind_dynamics()
    if mutation == "reference":
        platform.asset["dynamicsProfile"]["resourceVersion"] = 3
    elif mutation == "hash":
        platform.resource["capabilities"]["nativePhysics"]["sha256"] = "0" * 64
    elif mutation == "version":
        platform.resource["version"] = 3
    else:
        config = platform.resource["config"]
        config["model"] = "nissan-patrol"
        config["nativePhysics"]["blueprintId"] = "vehicle.nissan.patrol"
        platform.resource["capabilities"]["nativePhysics"]["sha256"] = config_digest(config)
    with pytest.raises(ExportError) as failure:
        platform.resolve()
    assert failure.value.status in (404, 409)


def test_opendrive_original_hash_is_checked_before_delegated_validation(platform, monkeypatch):
    from app import roadgen_validate
    inspected = []
    monkeypatch.setattr(roadgen_validate, "inspect_xodr", lambda raw, reference: inspected.append((raw, reference)))
    digest = sha256(platform.road_bytes).hexdigest()
    platform.document["road"] = {"source": "opendrive", "sourceFileId": digest,
                                 "fileSha256": digest, "roadMu": 0.8}
    platform.freeze()
    result = platform.resolve()
    assert result["roadBytes"] == platform.road_bytes.hex()
    assert inspected[0][0] == platform.road_bytes
    assert platform.calls[-1].url.path == f"/api/v1/scenarios/source-files/{digest}/original"
    platform.road_bytes += b"tampered"
    inspected.clear()
    with pytest.raises(ExportError) as failure:
        platform.resolve()
    assert failure.value.code == "resource_hash_mismatch"
    assert inspected == []


def test_missing_road_validator_is_explicitly_unavailable(platform, monkeypatch):
    from app import roadgen_validate

    def unavailable(*_args):
        raise roadgen_validate.RoadgenUnavailable("isolated tool configuration absent")

    monkeypatch.setattr(roadgen_validate, "inspect_xodr", unavailable)
    digest = sha256(platform.road_bytes).hexdigest()
    platform.document["road"] = {"source": "opendrive", "sourceFileId": digest,
                                 "fileSha256": digest, "roadMu": 0.8}
    platform.freeze()
    with pytest.raises(ExportError) as failure:
        platform.resolve()
    assert (failure.value.code, failure.value.status) == ("road_validation_unavailable", 501)


def test_receiving_body_and_upstream_share_one_original_deadline(platform):
    async def check():
        raw = json.dumps(REFERENCE).encode()
        upstream_started = False
        upstream_completed = False

        async def receive():
            await asyncio.sleep(0.08)
            return {"type": "http.request", "body": raw, "more_body": False}

        async def handler(req):
            nonlocal upstream_started, upstream_completed
            if req.url.path == VERSION_PATH:
                upstream_started = True
                await asyncio.sleep(0.08)
                upstream_completed = True
            return platform(req)

        req = Request({"type": "http", "method": "POST", "headers": IDENTITY}, receive)
        with pytest.raises(ExportError) as failure:
            await authority.resolve_export_request(req, "https://platform.invalid", 0.12,
                                                   lambda: httpx.MockTransport(handler))
        assert (failure.value.code, failure.value.status) == ("upstream_unavailable", 502)
        assert upstream_started and not upstream_completed

    asyncio.run(check())


class Chunks(httpx.AsyncByteStream):
    def __init__(self, parts=(), *, error=None, stall=False):
        self.parts, self.error, self.stall = parts, error, stall
        self.consumed = 0
        self.closed = False

    async def __aiter__(self):
        for part in self.parts:
            self.consumed += 1
            yield part
        if self.error:
            raise self.error
        if self.stall:
            await asyncio.Event().wait()

    async def aclose(self):
        self.closed = True


@pytest.mark.parametrize("case,code", [
    ("non-json", "upstream_media"), ("invalid-json", "upstream_json_invalid"),
    ("duplicate-json", "upstream_json_invalid"), ("nan-json", "upstream_json_invalid"),
    ("compression", "upstream_encoding"), ("bad-envelope", "upstream_envelope"),
])
def test_upstream_media_encoding_json_and_envelope_errors_are_explicit(platform, case, code):
    def bad(_req):
        if case == "non-json":
            return httpx.Response(200, content=b"<html/>", headers={"content-type": "text/html"})
        if case == "compression":
            return httpx.Response(200, headers={"content-type": "application/json", "content-encoding": "gzip"},
                                  stream=Chunks([b"not-consumed"]))
        bodies = {"invalid-json": b"{", "duplicate-json": b'{"code":0,"data":{},"data":{}}',
                  "nan-json": b'{"code":0,"data":{"x":NaN}}', "bad-envelope": b'{"code":true,"data":{}}'}
        return httpx.Response(200, content=bodies[case], headers={"content-type": "application/json"})

    platform.override = bad
    with pytest.raises(ExportError) as failure:
        platform.resolve()
    assert (failure.value.code, failure.value.status) == (code, 502)
    assert len(platform.calls) == 1


def test_upstream_size_limit_stops_before_tail_and_closes_stream(platform):
    stream = Chunks([b" " * authority.MAX_JSON, b"x", b"unread"])
    platform.override = lambda _req: httpx.Response(200, stream=stream, headers={"content-type": "application/json"})
    with pytest.raises(ExportError) as failure:
        platform.resolve()
    assert (failure.value.code, failure.value.status) == ("upstream_size_limit", 502)
    assert stream.consumed == 2 and stream.closed


@pytest.mark.parametrize("case", ["disconnect", "timeout"])
def test_upstream_disconnect_and_total_timeout_release_stream_without_retry(platform, case):
    stream = Chunks([b'{"code":0,'], error=httpx.ReadError("isolated disconnect") if case == "disconnect" else None,
                    stall=case == "timeout")
    platform.override = lambda _req: httpx.Response(200, stream=stream, headers={"content-type": "application/json"})
    with pytest.raises(ExportError) as failure:
        platform.resolve(timeout=0.03 if case == "timeout" else 1)
    assert (failure.value.code, failure.value.status) == ("upstream_unavailable", 502)
    assert stream.closed and len(platform.calls) == 1


@pytest.mark.parametrize("status,expected", [(401, 401), (403, 403), (404, 404), (409, 409), (500, 502), (302, 502)])
def test_upstream_rejection_preserves_known_status_and_never_retries(platform, status, expected):
    platform.override = lambda _req: httpx.Response(status, headers={"location": "https://must-not-follow.invalid"})
    with pytest.raises(ExportError) as failure:
        platform.resolve()
    assert (failure.value.code, failure.value.status) == ("upstream_rejected", expected)
    assert len(platform.calls) == 1
