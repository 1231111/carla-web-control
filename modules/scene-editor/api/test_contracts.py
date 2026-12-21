"""HTTP contract checks with no network, engine or platform storage."""
import hashlib

import httpx
import pytest
from fastapi.testclient import TestClient

from app import main

PIPELINE = "/api/v1/scene-pipeline"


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
    assert check["passed"] is summary["validation"]["passed"] is True
    assert check["sha256"] == summary["sha256"] == digest
    assert check["roads"] == summary["roads"] == roads


def test_road_rejects_missing_geometry_and_unknown_template():
    client = TestClient(main.app)
    xml = b'<OpenDRIVE><header revMajor="1" revMinor="6"/><road id="1"/></OpenDRIVE>'
    result = client.post(f"{PIPELINE}/validate-xodr", content=xml).json()
    assert result["passed"] is False
    assert any(c["name"] == "geometry-length-continuity" and not c["passed"] for c in result["checks"])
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
