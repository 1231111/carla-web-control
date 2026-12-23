import httpx
from fastapi.testclient import TestClient
from app import main

def client(handler):
    main.set_transport(httpx.MockTransport(handler))
    return TestClient(main.app)

def test_health_and_contract():
    c = client(lambda r: httpx.Response(200, json={}))
    assert c.get("/health").json()["contract"] == "aw-hil.scene-editor/1"
    assert c.get("/api/v1/scene-editor/contract").json()["scenarioSource"] == "platform-api"

def test_proxy_preserves_identity_status_and_path():
    seen = {}
    def handler(request):
        seen["url"] = str(request.url); seen["user"] = request.headers.get("x-aw-user")
        return httpx.Response(201, json={"code": 0, "data": {"id": "sc-1", "version": 1}})
    r = client(handler).post("/api/v1/scenarios", json={"name": "x"},
                             headers={"x-aw-user": "alice"})
    assert r.status_code == 201 and r.json()["data"]["version"] == 1
    assert seen["user"] == "alice" and seen["url"].endswith("/api/v1/scenarios")

def test_versions_route_and_upstream_down_fail_closed():
    def down(request): raise httpx.ConnectError("down", request=request)
    r = client(down).get("/api/v1/scenarios/sc-1/versions")
    assert r.status_code == 502 and "不可用" in r.json()["message"]

def test_pipeline_export_validate_execute_not_configured(monkeypatch):
    monkeypatch.delenv("ESMINI_BIN", raising=False)
    monkeypatch.delenv("SCENARIO_RUNNER_CMD", raising=False)
    c = client(lambda r: httpx.Response(200, json={}))
    contract = c.get("/api/v1/scene-editor/contract").json()
    assert [r["tool"] for r in contract["route"]][:4] == ["自研网页画布", "scenariogeneration", "esmini", "CARLA ScenarioRunner"]
    scenario = {"name": "cut-in", "map": {"mapId": "Town03"},
                "environment": {"weather": "clear"},
                "snapshot": {"participants": [
                    {"name": "ego", "position": {"x": 1, "y": 2, "z": 0, "heading": 0}},
                    {"name": "no-pos"}]}}
    r = c.post("/api/v1/scene-pipeline/export-xosc", json={"scenario": scenario})
    assert r.status_code == 422 and r.json()["code"] == "authority_reference_required"
    # Historical serializer coverage stays separate from the HTTP authority
    # boundary. Its output must never bypass immutable platform version reads.
    raw = main.pipeline.scenario_to_xosc(scenario)
    assert b'revMinor="0"' in raw
    assert b"skippedParticipants=1" in raw and b"Town03.xodr" in raw
    v = c.post("/api/v1/scene-pipeline/validate-xosc", content=raw).json()
    assert v["structuralPassed"] is False and v["fullyValidated"] is False
    assert v["passed"] is False and v["esmini"]["status"] == "not-run"
    # The historical serializer lacks the modern provenance/closure. Only the
    # authoritative compiler emits the currently admitted standard subset.
    from test_xosc_export import payload
    from app.xosc_export import export_xosc
    compiled, _ = export_xosc(payload())
    checked = c.post("/api/v1/scene-pipeline/validate-xosc", content=compiled).json()
    assert checked["structuralPassed"] is True and checked["xsdPassed"] is True
    assert checked["passed"] is False and checked["esmini"]["status"] == "not-run"
    e = c.post("/api/v1/scene-pipeline/execute-xosc", content=raw)
    assert e.status_code == 501 and e.json()["status"] == "blocked"
    bad = c.post("/api/v1/scene-pipeline/validate-xosc", content=b"<x").json()
    assert bad["passed"] is False
    road = c.post("/api/v1/scene-pipeline/validate-xodr",
                  content=b'<OpenDRIVE><header revMajor="1" revMinor="8"/><road id="1"/></OpenDRIVE>').json()
    assert road["contract"] == "aw-hil.road-template/1"
    assert road["pipeline"] == "aw-hil.scene-pipeline/1"
    assert "editorStatus" not in road
    assert road["passed"] is False
    assert any(check["name"] == "xsd-and-semantic" and not check["passed"]
               for check in road["checks"])
    generated = c.post("/api/v1/scene-pipeline/generate-road", json={"template": "straight"})
    assert generated.status_code == 200
    valid = c.post("/api/v1/scene-pipeline/validate-xodr", content=generated.content)
    assert valid.status_code == 200
    validated = valid.json()
    assert validated["contract"] == road["contract"] and validated["pipeline"] == road["pipeline"]
    assert validated["passed"] is False and validated["standardValidation"]["passed"] is False and validated["xsdPassed"] is False
    assert validated["sha256"] == generated.headers["X-Road-Sha256"]
    assert generated.headers["X-Road-Validation-Level"] == "legacy-structural"
    assert generated.headers["X-Road-Standard-Passed"] == "false"


def test_subset_guard_rejects_newer_version_and_outside_elements(monkeypatch):
    monkeypatch.delenv("ESMINI_BIN", raising=False)
    monkeypatch.delenv("SCENARIO_RUNNER_CMD", raising=False)
    c = client(lambda r: httpx.Response(200, json={}))
    newer = (b'<OpenSCENARIO><FileHeader revMajor="1" revMinor="2"/>'
             b'<RoadNetwork><LogicFile filepath="Town03.xodr"/></RoadNetwork>'
             b'<Storyboard/></OpenSCENARIO>')
    v = c.post("/api/v1/scene-pipeline/validate-xosc", content=newer).json()
    assert v["structuralPassed"] is False
    assert any(ch["name"] == "osc-1.0-subset" and not ch["passed"]
               for ch in v["checks"])
    outside = newer.replace(b'revMinor="2"', b'revMinor="0"').replace(
        b"<Storyboard/>", b"<Storyboard><FutureElement/></Storyboard>")
    v2 = c.post("/api/v1/scene-pipeline/validate-xosc", content=outside).json()
    assert v2["structuralPassed"] is False
    e = c.post("/api/v1/scene-pipeline/execute-xosc", content=outside)
    assert e.status_code == 501 and e.json()["status"] == "blocked"


def test_legacy_execution_cannot_spawn_even_with_an_unlocked_configured_command(monkeypatch):
    monkeypatch.setenv("SCENARIO_RUNNER_CMD", "fixture-runner --openscenario")
    def forbidden(*_args, **_kwargs):
        raise AssertionError("Legacy URL must not invoke any CARLA-writing command")
    monkeypatch.setattr(main.pipeline, "execute_xosc", forbidden)
    c = client(lambda _r: (_ for _ in ()).throw(AssertionError("No upstream execution allowed")))
    response = c.post("/api/v1/scene-pipeline/execute-xosc", content=b"<OpenSCENARIO/>")
    assert response.status_code == 501 and response.json()["passed"] is False
