"""HTTP contract checks with no network, engine or platform storage."""
import hashlib
import json
import math

import httpx
import pytest
from fastapi.testclient import TestClient

from app import main
from app.schemas import ActorAsset, Environment, SceneDocument
from app.documents import read_document, to_snapshot
from pydantic import ValidationError

PIPELINE = "/api/v1/scene-pipeline"


def asset_document():
    return {"schemaVersion": "aw-hil.actor-asset/1", "assetId": "catalog-fixture", "version": 1,
            "kind": "vehicle", "blueprintId": "vehicle.catalog.fixture", "name": "契约测试车辆",
            "dimensions": {"lengthM": 4.0, "widthM": 2.0, "heightM": 1.5},
            "collision": {"shape": "box", "dimensions": {"lengthM": 4.0, "widthM": 2.0, "heightM": 1.5},
                          "center": {"x": 0.0, "y": 0.0, "z": 0.0}},
            "physics": [{"key": key, "unit": "fixture", "source": "offline-contract-fixture",
                         "effect": "unavailable", "reason": "未接入"} for key in
                        ("wheelWidthM", "corneringStiffness", "springRate", "suspensionDampingRatio")],
            "license": {"name": "仅用于契约夹具", "reference": "fixture/LICENSE"},
            "source": {"fileName": "fixture.glb", "sha256": "a" * 64, "origin": "offline-contract-fixture"}}


def vehicle_catalog():
    return {"source": "offline-contract-fixture，不代表真实车型参数",
            "performance": {"maxSpeedMps": 40.0, "maxAccelerationMps2": 3.0, "maxDecelerationMps2": 7.0},
            "frontAxle": {"maxSteering": math.pi / 2, "wheelDiameter": 0.6, "trackWidth": 1.6,
                          "positionX": 1.3, "positionZ": -0.2},
            "rearAxle": {"maxSteering": 0.0, "wheelDiameter": 0.6, "trackWidth": 1.6,
                         "positionX": -1.3, "positionZ": 0.0}}


def test_optional_vehicle_catalog_preserves_legacy_asset_bytes_and_hash():
    legacy = ActorAsset.model_validate(asset_document()).model_dump(mode="json")
    assert "openScenario" not in legacy
    encoded = json.dumps(legacy, ensure_ascii=True, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()
    # Captured with the pre-addition schema; no new null/default keys may enter old records.
    assert hashlib.sha256(encoded).hexdigest() == "ab801eb00dc8e589404b88b073bcb546e6a485eb19b5a5f33ce1c3c8574e4a88"
    assert ActorAsset.model_validate_json(json.dumps(legacy)).model_dump(mode="json") == legacy


def test_vehicle_catalog_roundtrip_keeps_explicit_capabilities_and_source():
    document = asset_document()
    document["openScenario"] = vehicle_catalog()
    parsed = ActorAsset.model_validate(document)
    assert parsed.model_dump(mode="json")["openScenario"] == document["openScenario"]
    assert ActorAsset.model_validate_json(parsed.model_dump_json()).model_dump(mode="json") == parsed.model_dump(mode="json")
    for kind in ("pedestrian", "cyclist", "traffic-light", "obstacle"):
        document["kind"] = kind
        with pytest.raises(ValidationError, match="仅车辆资产"):
            ActorAsset.model_validate(document)


@pytest.mark.parametrize("section,field,value", [
    ("performance", "maxSpeedMps", 0), ("performance", "maxAccelerationMps2", -1),
    ("performance", "maxDecelerationMps2", float("inf")), ("performance", "maxSpeedMps", "40"),
    ("performance", "maxSpeedMps", True), ("performance", "maxAccelerationMps2", float("nan")),
    ("frontAxle", "maxSteering", -0.01), ("rearAxle", "maxSteering", math.pi / 2 + 0.001),
    ("frontAxle", "wheelDiameter", 0), ("rearAxle", "trackWidth", -1),
    ("frontAxle", "positionX", float("inf")), ("rearAxle", "positionZ", float("nan")),
    ("frontAxle", "positionZ", "0"), ("rearAxle", "wheelDiameter", True),
])
def test_vehicle_catalog_rejects_invalid_numbers_at_the_field(section, field, value):
    document = asset_document()
    document["openScenario"] = vehicle_catalog()
    document["openScenario"][section][field] = value
    with pytest.raises(ValidationError) as rejected:
        ActorAsset.model_validate(document)
    assert any(error["loc"] == ("openScenario", section, field) for error in rejected.value.errors())


@pytest.mark.parametrize("target,field", [(None, "source"), (None, "frontAxle"),
                                         ("performance", "maxAccelerationMps2"), ("rearAxle", "positionZ")])
def test_vehicle_catalog_rejects_missing_required_evidence(target, field):
    document = asset_document()
    document["openScenario"] = vehicle_catalog()
    node = document["openScenario"][target] if target else document["openScenario"]
    del node[field]
    with pytest.raises(ValidationError):
        ActorAsset.model_validate(document)


@pytest.mark.parametrize("target", [None, "performance", "frontAxle", "rearAxle"])
def test_vehicle_catalog_rejects_unknown_fields_and_empty_source(target):
    document = asset_document()
    document["openScenario"] = vehicle_catalog()
    node = document["openScenario"][target] if target else document["openScenario"]
    node["unrecognized"] = 1
    with pytest.raises(ValidationError, match="Extra inputs"):
        ActorAsset.model_validate(document)
    del node["unrecognized"]
    document["openScenario"]["source"] = " \t "
    with pytest.raises(ValidationError):
        ActorAsset.model_validate(document)


def environment_catalog():
    return {"source": "offline-contract-fixture，不代表实测气象",
            "cloudState": "overcast", "dateTime": "2024-02-29T07:30:05.125", "fogVisualRangeM": 500.0,
            "roadFrictionScaleFactor": 0.7,
            "sun": {"azimuthRad": 0.0, "elevationRad": -0.2, "intensity": 0.0}}


def test_optional_environment_catalog_preserves_legacy_bytes_and_does_not_supply_evidence():
    legacy = Environment(weather="rain", rain=0.4).model_dump(mode="json")
    assert "openScenario" not in legacy
    encoded = json.dumps(legacy, ensure_ascii=True, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()
    assert hashlib.sha256(encoded).hexdigest() == "cc9545f90d4328dba453e95243784909dbf66902d8a64836158100333628d4ec"
    parsed = Environment.model_validate({**legacy, "openScenario": None})
    assert parsed.model_dump(mode="json") == legacy


def test_environment_catalog_roundtrip_and_explicit_local_clock_agree():
    catalog = environment_catalog()
    parsed = Environment(weather="fog", clockTime="07:30", openScenario=catalog)
    assert parsed.model_dump(mode="json")["openScenario"] == catalog
    assert Environment.model_validate_json(parsed.model_dump_json()).model_dump(mode="json") == parsed.model_dump(mode="json")
    with pytest.raises(ValidationError, match="时分一致"):
        Environment(weather="fog", clockTime="07:31", openScenario=catalog)


@pytest.mark.parametrize("date_time", ["2023-02-29T07:30:00", "2024-04-31T07:30:00", "0000-01-01T00:00:00",
                                       "2024-02-29T24:00:00", "2024-02-29T07:30:00Z", "2024-02-29T07:30:00+08:00",
                                       "2024-02-29 07:30:00", "2024-02-29T07:30", "not-a-date"])
def test_environment_catalog_rejects_invalid_or_ambiguous_datetime(date_time):
    with pytest.raises(ValidationError):
        Environment(weather="clear", openScenario={**environment_catalog(), "dateTime": date_time})


@pytest.mark.parametrize("field,value", [("azimuthRad", -0.01), ("azimuthRad", math.pi * 2 + 0.001),
                                         ("elevationRad", -math.pi / 2 - 0.001), ("elevationRad", math.pi / 2 + 0.001),
                                         ("intensity", -1), ("intensity", float("inf")),
                                         ("azimuthRad", float("nan")), ("elevationRad", True), ("intensity", "0")])
def test_environment_catalog_rejects_invalid_sun_evidence(field, value):
    catalog = environment_catalog()
    catalog["sun"][field] = value
    with pytest.raises(ValidationError) as rejected:
        Environment(weather="clear", openScenario=catalog)
    assert any(error["loc"] == ("openScenario", "sun", field) for error in rejected.value.errors())


@pytest.mark.parametrize("field,value", [("source", " \t "), ("source", "x" * 257),
                                         ("cloudState", "clear"), ("cloudState", None),
                                         ("fogVisualRangeM", 0), ("fogVisualRangeM", -1),
                                         ("fogVisualRangeM", float("inf")), ("fogVisualRangeM", "500"),
                                         ("roadFrictionScaleFactor", 0), ("roadFrictionScaleFactor", -1),
                                         ("roadFrictionScaleFactor", float("inf")), ("roadFrictionScaleFactor", "0.7")])
def test_environment_catalog_rejects_missing_source_or_invalid_visual_range(field, value):
    with pytest.raises(ValidationError):
        Environment(weather="clear", openScenario={**environment_catalog(), field: value})


@pytest.mark.parametrize("field", ["source", "cloudState", "dateTime", "sun", "fogVisualRangeM", "roadFrictionScaleFactor"])
def test_environment_catalog_has_no_defaults_for_required_evidence(field):
    catalog = environment_catalog()
    del catalog[field]
    with pytest.raises(ValidationError):
        Environment(weather="clear", openScenario=catalog)


def test_environment_catalog_rejects_unknown_root_and_sun_fields():
    catalog = environment_catalog()
    with pytest.raises(ValidationError):
        Environment(weather="clear", openScenario={**catalog, "unrecognized": 1})
    catalog["sun"]["unrecognized"] = 1
    with pytest.raises(ValidationError):
        Environment(weather="clear", openScenario=catalog)


@pytest.mark.parametrize("cloud_state", ["skyOff", "free", "cloudy", "overcast", "rainy"])
def test_environment_catalog_keeps_explicit_cloud_state_instead_of_guessing_from_weather(cloud_state):
    parsed = Environment(weather="snow", openScenario={**environment_catalog(), "cloudState": cloud_state})
    assert parsed.model_dump(mode="json")["openScenario"]["cloudState"] == cloud_state


def test_environment_catalog_survives_authoring_envelope_without_expanding_compatibility_projection():
    document = SceneDocument.model_validate({
        "schemaVersion": "aw-hil.scene-document/1", "name": "环境目录契约测试",
        "road": {"source": "carla-map", "mapName": "Town03", "roadMu": 0.8},
        "actors": [{"id": "ego", "role": "ego", "kind": "vehicle", "name": "主车",
                    "assetId": "catalog-fixture", "assetVersion": 1, "blueprintId": "vehicle.catalog.fixture",
                    "pose": {"x": 0, "y": 0, "yawDeg": 0}, "speedMps": 0}],
        "environment": {"weather": "fog", "clockTime": "07:30", "openScenario": environment_catalog()},
        "durationS": 60, "provenance": {"source": "offline-contract-fixture"}})
    snapshot = to_snapshot(document)
    assert "openScenario" not in snapshot["environment"]
    assert snapshot["metadata"]["authoringDocument"]["document"]["environment"]["openScenario"] == environment_catalog()
    assert read_document(snapshot) == document


def test_template_http_contract():
    client = TestClient(main.app)
    editor = client.get("/api/v1/scene-editor/contract").json()
    assert editor["contract"] == "aw-hil.scene-editor/1"
    assert editor["pipeline"] == "aw-hil.scene-pipeline/1"
    catalog = client.get(f"{PIPELINE}/road-templates").json()
    assert catalog["contract"] == "aw-hil.road-template/1"
    assert {item["id"] for item in catalog["templates"]} == {"straight", "curve", "cross"}


@pytest.mark.parametrize("template,roads", [("straight", 1), ("curve", 1), ("cross", 12)])
def test_road_xml_download_matches_summary_and_validation(template, roads):
    client = TestClient(main.app)
    payload = {"template": template, "params": {"roadMu": 0.4}}
    download = client.post(f"{PIPELINE}/generate-road", json=payload)
    assert download.status_code == 200
    assert download.headers["content-type"] == "application/xml"
    assert download.headers["x-road-template"] == "aw-hil.road-template/1"
    assert download.headers["content-disposition"] == 'attachment; filename="road.xodr"'
    digest = hashlib.sha256(download.content).hexdigest()
    assert download.headers["x-road-sha256"] == digest
    summary = client.post(f"{PIPELINE}/generate-road", json={**payload, "format": "summary"}).json()
    assert "xodr" not in summary and summary["roadMu"] == 0.4
    check = client.post(f"{PIPELINE}/validate-xodr", content=download.content).json()
    assert check["pipeline"] == "aw-hil.scene-pipeline/1"
    assert check["contract"] == summary["contract"] == "aw-hil.road-template/1"
    assert summary["validation"]["passed"] is True
    assert summary["validationLevel"] == "legacy-structural"
    assert check["passed"] is summary["standardValidation"]["passed"] is False
    assert check["sha256"] == summary["sha256"] == digest
    assert check["roads"] == summary["roads"] == roads


def test_road_rejects_missing_geometry_and_unknown_template():
    client = TestClient(main.app)
    xml = b'<OpenDRIVE><header revMajor="1" revMinor="6"/><road id="1"/></OpenDRIVE>'
    result = client.post(f"{PIPELINE}/validate-xodr", content=xml).json()
    assert result["passed"] is False
    assert any(c["name"] == "xsd-and-semantic" and not c["passed"] for c in result["checks"])
    invalid = client.post(f"{PIPELINE}/generate-road", json={"template": "unknown"})
    assert invalid.status_code == 400 and invalid.json()["code"] == 400


def test_update_preserves_identity_bytes_query_status_and_attachment(monkeypatch):
    path = "/api/v1/scenarios/sc-1"
    body = b'{"name": "contract test"}'
    user_headers = {"X-AW-User": "alice", "Authorization": "Bearer test", "Content-Type": "application/json"}
    attachment = 'attachment; filename="version.json"'

    def platform(request):
        assert request.method == "PUT" and request.content == body
        assert request.url.path == path and dict(request.url.params) == {"version": "2"}
        assert all(request.headers.get(key) == value for key, value in user_headers.items())
        assert "cookie" not in request.headers and "x-private" not in request.headers
        return httpx.Response(409, content=b'{"code":409}', headers={
            "Content-Type": "application/json", "Content-Disposition": attachment,
            "X-AW-Workstation-Proxy": "test", "Set-Cookie": "internal=true",
        })

    monkeypatch.setattr(main, "PLATFORM_API_URL", "http://platform.invalid")
    monkeypatch.setattr(main, "_transport", httpx.MockTransport(platform))
    response = TestClient(main.app).put(path + "?version=2", content=body, headers={
        **user_headers, "Cookie": "internal=true", "X-Private": "sensitive",
    })
    assert response.status_code == 409 and response.content == b'{"code":409}'
    assert response.headers["content-disposition"] == attachment
    assert response.headers["x-aw-workstation-proxy"] == "test"
    assert "set-cookie" not in response.headers


def test_unavailable_platform_does_not_acknowledge_save_or_retry(monkeypatch):
    attempts = []

    def unavailable(request):
        attempts.append(request.method)
        raise httpx.ReadTimeout("no response", request=request)

    monkeypatch.setattr(main, "_transport", httpx.MockTransport(unavailable))
    response = TestClient(main.app).post("/api/v1/scenarios", json={"name": "unsaved"})
    assert attempts == ["POST"]
    assert response.status_code == 502
    assert response.json()["data"] is None
    assert response.json()["contract"] == "aw-hil.scene-editor/1"
