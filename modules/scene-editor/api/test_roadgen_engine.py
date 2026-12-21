"""Roadgen adapter tests. The real six-template run is an external evidence job."""
from __future__ import annotations

import hashlib
import json
from pathlib import Path
import subprocess
from unittest.mock import patch

import pytest

from app.roadgen_engine import RoadgenBusy, RoadgenUnavailable, _convert, generate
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
    monkeypatch.setenv("SCENE_EDITOR_ROADGEN_HOME", str(tmp_path))
    with patch("app.roadgen_engine.subprocess.run",
               return_value=subprocess.CompletedProcess([], 2, b"", b"rejected")):
        with pytest.raises(ValueError, match="拒绝"):
            generate(parameters("straight"))


def test_slot_busy_is_explicit(monkeypatch, tmp_path):
    monkeypatch.setenv("SCENE_EDITOR_ROADGEN_HOME", str(tmp_path))
    with patch("app.roadgen_engine._SLOTS") as slots:
        slots.acquire.return_value = False
        with pytest.raises(RoadgenBusy, match="槽位"):
            generate(parameters("straight"))
