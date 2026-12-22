"""HTTP contracts with a real offline validator and an isolated platform transport."""
from hashlib import sha256
import math
import xml.etree.ElementTree as ET

import httpx
from fastapi import FastAPI
from fastapi.testclient import TestClient
import pytest

from app import road_routes as routes
from app.schemas import RoadReference

URL = "/api/v1/scene-editor/roads"
USER = {"X-AW-User": "operator-2", "Authorization": "Bearer contract-fixture"}
SOURCE = "/api/v1/scenarios/source-files"

# Independently authored external file. Preserve the non-ASCII name, CRLF
# and trailing newline, including when calculating hashes and downloading.
XML = """<?xml version="1.0" encoding="UTF-8"?>
<OpenDRIVE>
<header revMajor="1" revMinor="6" name="外部直路"/>
<road name="试验路" id="0" junction="-1" length="120" rule="RHT">
<planView><geometry s="0" x="-60" y="0" hdg="0" length="120"><line/></geometry></planView>
<lanes><laneSection s="0">
<left><lane id="1" type="driving"><width sOffset="0" a="3.5" b="0" c="0" d="0"/>
<roadMark sOffset="0" type="solid" color="white" width="0.13"/>
<material sOffset="0" friction="0.8"/></lane></left>
<center><lane id="0" type="none"><roadMark sOffset="0" type="solid" color="white" width="0.13"/></lane></center>
<right><lane id="-1" type="driving"><width sOffset="0" a="3.5" b="0" c="0" d="0"/>
<roadMark sOffset="0" type="solid" color="white" width="0.13"/>
<material sOffset="0" friction="0.8"/></lane></right>
</laneSection></lanes>
</road>
</OpenDRIVE>
""".replace("\n", "\r\n")
RAW = XML.encode("utf-8")
DIGEST = sha256(RAW).hexdigest()
ROAD = RoadReference(source="opendrive", sourceFileId=DIGEST, fileSha256=DIGEST,
                     roadMu=0.8).model_dump(exclude_none=True)
PAYLOAD = {"xodr": XML, "road": ROAD}


def offline(request):
    pytest.fail(f"unexpected platform request: {request.method} {request.url.path}")


def client(handler=offline):
    app = FastAPI()
    app.include_router(routes.create_road_router("http://platform.invalid", 15,
                                                lambda: httpx.MockTransport(handler)))
    return TestClient(app)


def checked(response):
    assert response.status_code == 200, response.text[:1024]
    data = response.json()["data"]
    assert data["contract"] == "aw-hil.road-authoring/1"
    assert data["engineVerified"] is False
    return data


def test_catalog_and_generation_return_real_sources_preview_and_download():
    api = client()
    catalog = checked(api.get(URL + "/templates"))
    assert catalog["maxXodrBytes"] == 2 * 1024 * 1024
    assert {row["id"] for row in catalog["templates"]} == {
        "straight", "curve", "cross", "t-junction", "roundabout", "merge"}
    defaults = catalog["templates"][0]["defaults"]
    for row in catalog["templates"]:
        assert routes.GenerateRoad.model_validate(row["defaults"]).parameters.template == row["id"]
        assert row["name"]
    defaults["segments"] = [{"roadId": "0", "startM": 10, "endM": 30, "roadMu": 0.32}]
    data = checked(api.post(URL + "/generate", json=defaults))
    assert data["sourceTool"] == "roadgen" and data["sourceToolVersion"]
    assert sha256(data["sourceXodr"].encode()).hexdigest() == data["sourceXodrSha256"]
    assert data["storageVerified"] is False
    assert data["validation"]["passed"] is True
    assert data["road"]["segments"] == defaults["segments"]
    assert data["preview"]["roads"][0]["lanes"]
    raw = data["xodr"].encode()
    assert data["road"]["fileSha256"] == data["sha256"] == sha256(raw).hexdigest()
    download = api.post(URL + "/export", json={"road": data["road"], "xodr": data["xodr"]})
    assert download.status_code == 200 and download.content == raw
    assert download.headers["x-road-sha256"] == data["sha256"]


def test_external_xml_roundtrips_byte_exactly_without_invented_parameters():
    api = client()
    data = checked(api.post(URL + "/import", json={"xodr": XML, "roadMu": 0.8, "sha256": DIGEST}))
    assert data["storageVerified"] is False and data["validation"]["passed"] is True
    assert data["road"] == ROAD and data["sha256"] == DIGEST
    assert data["xodr"].encode() == RAW
    assert data["preview"]["roads"][0]["lengthM"] == 120
    response = api.post(URL + "/export", json=PAYLOAD)
    assert response.status_code == 200 and response.content == RAW
    assert response.headers["x-road-sha256"] == DIGEST
    assert response.headers["x-content-type-options"] == "nosniff"
    assert response.headers["content-disposition"] == f'attachment; filename="road-{DIGEST}.xodr"'


def test_import_rejects_broken_junction_and_lane_links_even_without_an_expected_hash():
    api = client()
    designs = checked(api.get(URL + "/templates"))["templates"]
    cross = next(row["defaults"] for row in designs if row["id"] == "cross")
    data = checked(api.post(URL + "/generate", json=cross))
    for element, key, wrong in (("junction/connection", "connectingRoad", "99999999"),
                                ("junction/connection/laneLink", "to", "-999")):
        root = ET.fromstring(data["xodr"])
        root.find(element).set(key, wrong)
        response = api.post(URL + "/import", json={"xodr": ET.tostring(root, encoding="unicode"),
                                                  "roadMu": cross["roadMu"]})
        assert response.status_code == 422, response.text[:1024]
        assert response.json()["message"] and response.json()["outcomeUnknown"] is False


def test_store_requires_identity_even_for_an_existing_digest():
    api = client()
    for headers in ({}, {"X-AW-User": "bad user"},
                    [("X-AW-User", "alice"), ("X-AW-User", "bob")],
                    [*USER.items(), ("Authorization", "Bearer other")]):
        response = api.post(URL + "/store", json=PAYLOAD, headers=headers)
        assert response.status_code == 401 and response.json()["outcomeUnknown"] is False


def receipt(**overrides):
    # The main platform de-duplicates by bytes. A previous name can be retained.
    summary = {"id": DIGEST, "bytes": len(RAW), "format": "OpenDRIVE", "revision": "1.6",
               "fileName": "已登记道路.xodr", **overrides}
    return httpx.Response(200, json={"code": 0, "data": summary})


def test_store_requires_matching_manifest_then_exact_original():
    calls = []

    def platform(request):
        calls.append(request.method)
        for key, expected in USER.items():
            assert request.headers[key] == expected
        assert request.headers["accept-encoding"] == "identity"
        assert "cookie" not in request.headers and "x-private" not in request.headers
        if request.method == "POST":
            assert request.url.path == SOURCE
            assert dict(request.url.params) == {"name": f"road-{DIGEST}.xodr"}
            assert request.content == RAW and request.headers["content-type"] == "application/xml"
            return receipt()
        assert request.url.path == f"{SOURCE}/{DIGEST}/original"
        return httpx.Response(200, content=RAW)

    response = client(platform).post(URL + "/store", json=PAYLOAD, headers={
        **USER, "X-Private": "secret", "Cookie": "private=true"})
    result = checked(response)
    assert calls == ["POST", "GET"]
    assert result["storageVerified"] is True
    assert result["road"] == ROAD and result["sha256"] == DIGEST


@pytest.mark.parametrize("case", [
    "timeout", "server", "redirect", "408", "malformed", "receipt-size", "wrong-id", "wrong-size",
    "wrong-format", "wrong-revision", "read-missing", "read-timeout", "read-extra", "read-tampered",
])
def test_unknown_outcome_never_acknowledges_or_retries(case):
    calls = []

    def platform(request):
        calls.append(request.method)
        if request.method == "POST":
            if case == "timeout":
                raise httpx.ReadTimeout("fixture", request=request)
            return {
                "server": httpx.Response(500),
                "redirect": httpx.Response(307, headers={"Location": "http://untrusted.invalid"}),
                "408": httpx.Response(408),
                "malformed": httpx.Response(200, content=b'{"code":1,"code":0}'),
                "receipt-size": httpx.Response(200, content=b" " * (routes.MAX_RECEIPT_BYTES + 1)),
                "wrong-id": receipt(id="a" * 64),
                "wrong-size": receipt(bytes=len(RAW) + 1),
                "wrong-format": receipt(format="OpenSCENARIO"),
                "wrong-revision": receipt(revision="1.7"),
            }.get(case, receipt())
        if case == "read-timeout":
            raise httpx.ReadTimeout("fixture", request=request)
        if case == "read-missing":
            return httpx.Response(404)
        return httpx.Response(200, content=RAW + b" " if case == "read-extra" else RAW[:-1] + b" ")

    response = client(platform).post(URL + "/store", json=PAYLOAD, headers=USER)
    assert calls == (["POST", "GET"] if case.startswith("read-") else ["POST"])
    assert response.status_code == 502 and response.json()["outcomeUnknown"] is True
    assert "禁止自动重发" in response.json()["message"] and "data" not in response.json()


def test_explicit_platform_rejection_is_not_an_unknown_outcome():
    calls = []

    def refuse(request):
        calls.append(request.method)
        return httpx.Response(403)

    response = client(refuse).post(URL + "/store", json=PAYLOAD, headers=USER)
    assert calls == ["POST"] and response.status_code == 403
    assert response.json()["outcomeUnknown"] is False


def test_raw_byte_and_json_limits_reject_before_processing():
    api = client()
    body = {"xodr": "路" * (routes.MAX_XODR_BYTES // 3 + 1), "roadMu": 0.8}
    assert api.post(URL + "/import", json=body).status_code == 413
    assert api.post(URL + "/generate", content=b" " * (4 * 1024 * 1024 + 1)).status_code == 413
    for content in (b'{"roadMu":0.7,"roadMu":0.8}', b'{"roadMu":NaN}', b'"\xff"'):
        assert api.post(URL + "/generate", content=content).status_code == 400
    for timeout in (math.inf, math.nan, 0, -1):
        with pytest.raises(ValueError):
            routes.create_road_router("http://platform.invalid", timeout, lambda: None)


def test_rejects_invalid_xodr_and_unbound_changes_before_store_or_export():
    api = client()
    assert api.post(URL + "/import", json={"xodr": XML, "roadMu": 0.8, "sha256": "0" * 64}).status_code == 409
    for xml in (XML.replace('length="120"', 'length="110"', 1),
                XML.replace("<OpenDRIVE>", "<!DOCTYPE OpenDRIVE><OpenDRIVE>"),
                XML.replace('friction="0.8"', 'friction="0.2"')):
        response = api.post(URL + "/import", json={"xodr": xml, "roadMu": 0.8})
        assert response.status_code == 422 and response.json()["outcomeUnknown"] is False
    for suffix in ("/store", "/export"):
        for payload, code in (({**PAYLOAD, "xodr": XML + " "}, 409),
                              ({**PAYLOAD, "road": {**ROAD, "roadMu": 0.2}}, 422),
                              ({**PAYLOAD, "road": {"source": "carla-map", "mapName": "Town03", "roadMu": 0.8}}, 422)):
            response = api.post(URL + suffix, json=payload, headers=USER)
            assert response.status_code == code and response.json()["outcomeUnknown"] is False


def test_invalid_parameters_have_field_specific_chinese_issues():
    api = client()
    defaults = checked(api.get(URL + "/templates"))["templates"][0]["defaults"]
    defaults["parameters"]["lanesPerDirection"] = 4
    result = api.post(URL + "/generate", json=defaults)
    assert result.status_code == 422
    assert result.json()["issues"] == [{"field": "parameters.lanesPerDirection", "message": "不能大于 3"}]


def test_unavailable_generator_is_explicit(monkeypatch):
    monkeypatch.delenv("SCENE_EDITOR_ROADGEN_HOME", raising=False)
    api = client()
    defaults = checked(api.get(URL + "/templates"))["templates"][0]["defaults"]
    result = api.post(URL + "/generate", json=defaults)
    assert result.status_code == 501 and result.json()["outcomeUnknown"] is False
    for suffix, payload in (("/import", {"xodr": XML, "roadMu": 0.8}), ("/store", PAYLOAD),
                            ("/export", PAYLOAD)):
        result = api.post(URL + suffix, json=payload, headers=USER)
        assert result.status_code == 501 and result.json()["outcomeUnknown"] is False


@pytest.mark.parametrize("error,status", [(routes.RoadgenBusy("执行槽已满"), 503), (TimeoutError(), 504)])
def test_busy_or_timeout_does_not_retry(monkeypatch, error, status):
    attempts = []

    async def unavailable(*args, **kwargs):
        attempts.append(args)
        raise error

    monkeypatch.setattr(routes, "generate_async", unavailable)
    api = client()
    defaults = checked(api.get(URL + "/templates"))["templates"][0]["defaults"]
    result = api.post(URL + "/generate", json=defaults)
    assert result.status_code == status and result.json()["outcomeUnknown"] is False
    assert len(attempts) == 1
