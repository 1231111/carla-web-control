import httpx
import pytest
from fastapi.testclient import TestClient

from app import main, site


@pytest.fixture
def authenticated_headers(monkeypatch):
    token = "s" * 43
    def platform(request):
        assert request.url.path == "/api/v1/auth/session/resolve"
        assert request.headers["authorization"] == "Bearer " + token
        assert request.headers["x-aw-user"] == "fixture"
        return httpx.Response(200, json={"code": 0, "data": {
            "authenticated": True, "expiresInSeconds": 900,
            "user": {"id": "fixture", "name": "测试用户", "role": "operator"}}})
    monkeypatch.setattr(main, "_transport", httpx.MockTransport(platform))
    return {"Authorization": "Bearer " + token, "X-AW-Scene-User": "fixture"}


def test_optional_wrapper_preserves_api_only_routes(monkeypatch, authenticated_headers):
    monkeypatch.delenv("SCENE_EDITOR_STATIC_DIR", raising=False)
    client = TestClient(site.app, base_url="http://127.0.0.1:8010")
    assert client.get("/").status_code == 404
    assert client.get("/health").json()["contract"] == "aw-hil.scene-editor/1"
    assert client.get("/api/v1/scene-editor/contract").json()["scenarioSource"] == "platform-api"
    assert client.get("/api/v1/scene-pipeline/export-xosc").status_code == 401
    assert client.get("/api/v1/scene-pipeline/export-xosc", headers=authenticated_headers).status_code == 405


def test_static_root_serves_known_pages_and_assets(tmp_path, monkeypatch):
    (tmp_path / "index.html").write_text("<html>editor</html>", encoding="utf-8")
    (tmp_path / "assets").mkdir()
    (tmp_path / "assets" / "app.js").write_text("ok", encoding="utf-8")
    monkeypatch.setenv("SCENE_EDITOR_STATIC_DIR", str(tmp_path))
    client = TestClient(site.app)
    for path in ("/", "/compose", "/compose-standard", "/tools", "/roads", "/assets", "/pipeline", "/modeling"):
        response = client.get(path)
        assert response.status_code == 200
        assert response.text == "<html>editor</html>"
    head = client.head("/compose")
    assert head.status_code == 200 and head.content == b""
    assert head.headers["content-length"] == str(len(response.content))
    assert head.headers["cache-control"] == "no-cache"
    asset = client.get("/assets/app.js")
    assert asset.text == "ok"
    cached = client.get("/assets/app.js", headers={"If-None-Match": asset.headers["etag"]})
    assert cached.status_code == 304 and not cached.content
    assert TestClient(main.app).get("/").status_code == 404


def test_static_site_does_not_turn_unknown_api_or_page_into_spa(tmp_path, monkeypatch, authenticated_headers):
    (tmp_path / "index.html").write_text("editor", encoding="utf-8")
    (tmp_path / "private.txt").write_text("private", encoding="utf-8")
    (tmp_path / "assets-copy").mkdir()
    (tmp_path / "assets-copy" / "app.js").write_text("private", encoding="utf-8")
    monkeypatch.setenv("SCENE_EDITOR_STATIC_DIR", str(tmp_path))
    client = TestClient(site.app, base_url="http://127.0.0.1:8010")
    assert client.get("/api/v1/unknown").status_code == 401
    for path in (
        "/api/v1/unknown", "/missing-page", "/canvas-legacy", "/workstation", "/index.html", "/assets/missing.js",
        "/assets-copy/app.js", "/assets/%2e%2e/private.txt", "/models/%2e%2e%5cprivate.txt",
    ):
        assert client.get(path, headers=authenticated_headers).status_code == 404, path
    for path in ("/workstation", "/canvas-legacy"):
        assert client.head(path).status_code == 404, path
