"""Offline roadgen adapter, generation, geometry and tamper regression."""
from __future__ import annotations

import hashlib
import json
from xml.etree import ElementTree as ET
import subprocess
from unittest.mock import patch, AsyncMock

import pytest

from app.roadgen_engine import RoadgenBusy, RoadgenUnavailable, _convert, generate
from app.roadgen_validate import validate_xodr
from app.schemas import FrictionSegment, RoadParameters


def parameters(template: str) -> RoadParameters:
    values = {
        "template": template,
        "lanesPerDirection": 1,
        "laneWidthM": 3.5,
        "marking": "solid",
    }
    if template in {"straight", "curve", "merge"}:
        values["lengthM"] = 120
    if template in {"curve", "roundabout"}:
        values["radiusM"] = 60
    if template in {"cross", "t-junction", "roundabout"}:
        values["approachLengthM"] = 80
    return RoadParameters.model_validate(values)


@pytest.mark.parametrize("template", ["straight", "curve", "cross", "t-junction", "roundabout", "merge"])
def test_all_authoring_templates_validate(template):
    model = parameters(template)
    assert model.template == template
    assert 1 <= model.lanesPerDirection <= 3


def test_missing_external_tool_is_explicit(monkeypatch):
    monkeypatch.delenv("SCENE_EDITOR_ROADGEN_HOME", raising=False)
    with pytest.raises(RoadgenUnavailable, match="未接入"):
        generate(parameters("straight"))


def test_conversion_retains_raw_and_writes_segment_materials():
    raw = b"""<?xml version='1.0' encoding='utf-8'?>
<OpenDRIVE><header revMajor='1' revMinor='7' name='x'/>
<road id='0' name='main' junction='-1' length='20'>
<type s='0' type='town'/><planView><geometry s='0' x='-10' y='0' hdg='0' length='20'><line/></geometry></planView>
<lanes><laneSection s='0'><left><lane id='1' type='driving'><width sOffset='0' a='3.5' b='0' c='0' d='0'/><roadMark sOffset='0' type='solid'/></lane></left>
<center><lane id='0' type='none'/></center><right><lane id='-1' type='driving'><width sOffset='0' a='3.5' b='0' c='0' d='0'/><roadMark sOffset='0' type='solid'/></lane></right></laneSection></lanes>
<elevationProfile><elevation s='0' a='0' b='0' c='0' d='0'/></elevationProfile></road></OpenDRIVE>"""
    model = parameters("straight")
    result = _convert(raw, model, .8, [FrictionSegment(roadId="0", startM=1, endM=3, roadMu=.35)])
    assert b'revMinor="6"' in result
    assert result.index(b"<planView") < result.index(b"<elevationProfile")
    assert result.count(b'friction="0.35"') == 2
    assert hashlib.sha256(raw).hexdigest() != hashlib.sha256(result).hexdigest()


def test_runner_failure_is_not_success(monkeypatch, tmp_path):
    async def rejected(args, cwd, *rest, **kwargs):
        (cwd / "rejected.txt").write_text("fixture rejection")
        return {"status": "ran", "exitCode": 2, "stdout": '{"node":"v24.16.0","pyodide":"0.28.3","roadgen":"0.47.3-dev.3"}',
                "stderr": "", "cleanupConfirmed": True}
    with patch("app.roadgen_engine.run_process", side_effect=rejected):
        with pytest.raises(ValueError, match="拒绝"):
            generate(parameters("straight"))


def test_slot_busy_is_explicit(monkeypatch, tmp_path):
    monkeypatch.setenv("SCENE_EDITOR_ROADGEN_HOME", str(tmp_path))
    with patch("app.roadgen_engine._SLOTS") as slots:
        slots.acquire.return_value = False
        with pytest.raises(RoadgenBusy, match="槽位"):
            generate(parameters("straight"))


def test_missing_locked_runtime_is_unavailable(monkeypatch, tmp_path):
    monkeypatch.setenv("SCENE_EDITOR_ROADGEN_HOME", str(tmp_path))
    with pytest.raises(RoadgenUnavailable, match="缺失"):
        generate(parameters("straight"))


def test_runner_cleanup_on_timeout():
    directories = []

    async def timeout(args, cwd, *rest, **kwargs):
        directories.append(cwd)
        return {"status": "timeout", "exitCode": 1, "stdout": "", "stderr": "", "cleanupConfirmed": True}

    with patch("app.roadgen_engine.run_process", side_effect=timeout):
        for _ in range(2):
            with pytest.raises(TimeoutError):
                generate(parameters("straight"))
    assert len(set(directories)) == 2
    assert all(not path.exists() for path in directories)


def test_large_segment_list_and_high_precision_are_not_wasm_geometry():
    # This valid document exceeds the geometry IPC limit when mistakenly sent
    # through that channel. Every interval must still appear on both lanes.
    p = RoadParameters(template="straight", lengthM=1200, laneWidthM=3.5, lanesPerDirection=1,
                       signals=[dict(x=1.123456789012345, y=-1.8, z=3.25, yawDeg=180)])
    mu = 0.12345678901234567
    segments = [FrictionSegment(roadId="0", startM=i, endM=i + .75, roadMu=mu) for i in range(1000)]
    assert len(json.dumps([s.model_dump() for s in segments])) > 65536
    result = generate(p, .8, segments)
    tree = ET.fromstring(result["xodr"])
    for lane in tree.findall(".//lane[@type='driving']"):
        marks = lane.findall("material")
        assert len(marks) == 2000
        assert all(float(m.get("friction")) == mu for m in marks[::2])
        assert float(marks[-1].get("sOffset")) == 999.75
    pos = tree.find(".//signal/positionInertial")
    assert float(pos.get("x")) == p.signals[0].x
    assert result["preview"]["signals"] == [p.signals[0].model_dump()]


@pytest.mark.parametrize("template,expected", [
    ("straight", 0), ("curve", 0), ("cross", 36),
    ("t-junction", 18), ("merge", 6), ("roundabout", 36),
])
def test_real_three_lane_templates(template, expected):
    p = RoadParameters.model_validate({**parameters(template).model_dump(), "lanesPerDirection": 3,
                                       "marking": "broken", "shoulderWidthM": 1, "sidewalkWidthM": 1.5})
    result = generate(p)
    assert result["validation"]["vehicleConnections"] == expected
    assert result["sourceToolVersion"] == "0.47.3-dev.3"
    assert result["sourceXodrSha256"] == hashlib.sha256(result["sourceXodr"].encode()).hexdigest()
    assert result["road"]["fileSha256"] == hashlib.sha256(result["xodr"].encode()).hexdigest()
    assert ET.fromstring(result["sourceXodr"]).find("header").get("revMinor") == "7"
    doc = ET.fromstring(result["xodr"])
    assert doc.find("header").get("revMinor") == "6"
    first = result["preview"]["roads"][0]
    assert [l["type"] for l in first["lanes"] if l["id"] < 0] == [
        "driving", "driving", "driving", "shoulder", "sidewalk"]
    assert all(l["marking"] == "broken" for l in first["lanes"] if l["type"] == "driving")
    if template == "cross":
        # A real but wrong lane passes the numeric-ID checks and must still fail.
        doc.find("junction/connection/laneLink").set("from", "-3")
        with pytest.raises(ValueError, match="车道"):
            validate_xodr(ET.tostring(doc))


def test_geometric_foldover_even_if_xsd_lengths_are_valid():
    p = RoadParameters(template="merge", lengthM=20, lanesPerDirection=3, laneWidthM=5,
                       shoulderWidthM=10, sidewalkWidthM=10)
    with pytest.raises(ValueError, match="折返"):
        generate(p)
