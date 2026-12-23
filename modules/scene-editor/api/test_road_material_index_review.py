"""Independent boundary review of the additive projection, without an engine.

The derived index is evidence of original-byte binding only, never native
contact material or road geometry acceptance.
"""
from copy import deepcopy
from hashlib import sha256
import math
import xml.etree.ElementTree as ET

import pytest

from app.authoring_run_contract import validate_authoring_plan, plan_hash
from app.road_material_binding import build_road_material_index, verify_road_material
from test_authoring_run_contract import make_plan
from test_road_material_index import original, segmented_plan


def rebound(raw, reference):
    return {**deepcopy(reference), "sourceFileId": sha256(raw).hexdigest(), "fileSha256": sha256(raw).hexdigest()}


def test_support_one_keeps_fixed_stage3_hash_and_does_not_gain_projection_fields():
    plan = make_plan()
    expected = "25505cb13b5c09e339571cc74100a8ba4dd42d07fc2ea5751be6279e5a587e83"
    assert plan_hash(plan) == expected
    before = deepcopy(plan)
    assert validate_authoring_plan(plan) == before == plan
    assert "roadMaterialIndex" not in plan
    assert plan_hash(plan) == expected


@pytest.mark.parametrize("segments,expected", [
    ([{"roadId": "0", "startM": 0, "endM": 120, "roadMu": .3}], [(0, 120, .3, 0)]),
    ([{"roadId": "0", "startM": 0, "endM": 20, "roadMu": .3},
      {"roadId": "0", "startM": 20, "endM": 120, "roadMu": .4}], [(0, 20, .3, 0), (20, 120, .4, 1)]),
    ([{"roadId": "0", "startM": 0, "endM": 20, "roadMu": .3},
      {"roadId": "0", "startM": 20, "endM": 120, "roadMu": .3}], [(0, 20, .3, 0), (20, 120, .3, 1)]),
    ([{"roadId": "0", "startM": 10, "endM": 20, "roadMu": .3},
      {"roadId": "0", "startM": 30, "endM": 40, "roadMu": .4}],
     [(0, 10, .8, None), (10, 20, .3, 0), (20, 30, .8, None), (30, 40, .4, 1), (40, 120, .8, None)]),
])
def test_full_adjacent_equal_mu_and_gapped_segments_retain_half_open_source_identity(segments, expected):
    raw, reference = original(segments)
    raw_before, reference_before = bytes(raw), deepcopy(reference)
    index = build_road_material_index(raw, reference)
    rows = index["roads"][0]["intervals"]
    assert [(row["startM"], row["endM"], row["roadMu"], row["segmentIndex"]) for row in rows] == expected
    # Every boundary belongs only to the interval on its right, except the
    # terminal road endpoint which has no supported projection.
    for station in {row[0] for row in expected}:
        candidates = [row for row in rows if row["startM"] <= station < row["endM"]]
        assert len(candidates) == 1
    assert not any(row["startM"] <= 120 < row["endM"] for row in rows)
    assert raw == raw_before and reference == reference_before
    assert index["sourceSha256"] == sha256(raw_before).hexdigest()
    assert verify_road_material(raw, reference) == {"sha256": sha256(raw_before).hexdigest(), "roads": 1, "materialVerified": True}


@pytest.mark.parametrize("road_id", ["00", "+0", "-1", " 0", "0 ", "0.0", "0e0", "٠", "０", "2147483648"])
def test_builder_rejects_noncanonical_native_road_identity_without_rewriting_original(road_id):
    raw, reference = original([])
    tree = ET.fromstring(raw); tree.find("road").set("id", road_id)
    changed = ET.tostring(tree)
    with pytest.raises(ValueError, match="道路编号"):
        build_road_material_index(changed, rebound(changed, reference))


@pytest.mark.parametrize("lane_id", ["-01", "+1", " 1", "1 ", "1.0", "1e0", "０", "0", "2147483648", "-2147483648", None])
def test_builder_rejects_noncanonical_or_missing_driving_lane_identity(lane_id):
    raw, reference = original([])
    tree = ET.fromstring(raw); lane = tree.find("road/lanes/laneSection/right/lane")
    if lane_id is None:
        del lane.attrib["id"]
    else:
        lane.set("id", lane_id)
    changed = ET.tostring(tree)
    with pytest.raises(ValueError, match="车道编号"):
        build_road_material_index(changed, rebound(changed, reference))


@pytest.mark.parametrize("path,key,value", [
    ("road", "length", "NaN"), ("road", "length", "Infinity"),
    ("road/planView/geometry", "length", "-inf"),
    ("road/lanes/laneSection", "s", "nan"),
    ("road/lanes/laneSection/right/lane/material", "friction", "NaN"),
    ("road/lanes/laneSection/right/lane/material", "sOffset", "inf"),
])
def test_builder_does_not_accept_nonfinite_native_material_fields(path, key, value):
    raw, reference = original([])
    tree = ET.fromstring(raw); tree.find(path).set(key, value)
    changed = ET.tostring(tree)
    with pytest.raises(ValueError, match="非有限"):
        build_road_material_index(changed, rebound(changed, reference))


@pytest.mark.parametrize("field,value", [("lengthM", False), ("lengthM", math.inf), ("lengthM", math.nan),
    ("lengthM", 0), ("lengthM", 100001), ("roadId", "00"), ("roadId", "٠"), ("roadId", "2147483648"),
    ("sectionId", False), ("laneIds", [True]), ("laneIds", [1, -1]), ("laneIds", [0]),
    ("laneIds", [-1, -1]), ("laneIds", list(range(1, 66))), ("laneIds", [2147483648])])
def test_shared_validator_rejects_malformed_projection_rows(field, value):
    plan = segmented_plan()
    plan["roadMaterialIndex"]["roads"][0][field] = value
    with pytest.raises(ValueError):
        validate_authoring_plan(plan)


def test_empty_driving_lanes_only_allowed_for_nonsegmented_road_rows():
    plan = segmented_plan()
    road = plan["roadMaterialIndex"]["roads"][0]
    road["laneIds"] = []
    with pytest.raises(ValueError, match="可行驶"):
        validate_authoring_plan(plan)
    plan = segmented_plan()
    plan["roadMaterialIndex"]["roads"].append({"roadId": "1", "lengthM": 30., "sectionId": 0, "laneIds": [],
        "intervals": [{"startM": 0., "endM": 30., "roadMu": .8, "segmentIndex": None}]})
    assert validate_authoring_plan(plan) == plan
    # Empty driving-lane road rows are retained, never invented as lane 1.
    raw, reference = original([])
    tree = ET.fromstring(raw)
    added = deepcopy(tree.find("road")); added.set("id", "1")
    for lane in added.findall("lanes/laneSection/*/lane"):
        lane.set("type", "none")
    tree.append(added); changed = ET.tostring(tree)
    index = build_road_material_index(changed, rebound(changed, reference))
    assert index["roads"][1]["laneIds"] == []


def test_duplicate_road_rows_are_rejected_and_lexical_sort_is_canonical():
    plan = segmented_plan()
    plan["roadMaterialIndex"]["roads"].append(deepcopy(plan["roadMaterialIndex"]["roads"][0]))
    with pytest.raises(ValueError):
        validate_authoring_plan(plan)
    plan = segmented_plan()
    for road_id in ("10", "2"):
        plan["roadMaterialIndex"]["roads"].append({"roadId": road_id, "lengthM": 30., "sectionId": 0, "laneIds": [],
            "intervals": [{"startM": 0., "endM": 30., "roadMu": .8, "segmentIndex": None}]})
    assert validate_authoring_plan(plan) == plan
    plan["roadMaterialIndex"]["roads"][-2:] = list(reversed(plan["roadMaterialIndex"]["roads"][-2:]))
    with pytest.raises(ValueError, match="排序"):
        validate_authoring_plan(plan)


def test_builder_cannot_emit_more_lanes_than_the_shared_projection_contract_accepts():
    raw, reference = original([])
    tree = ET.fromstring(raw); section = tree.find("road/lanes/laneSection")
    section.remove(section.find("left"))
    right = section.find("right"); template = deepcopy(right.find("lane")); right.clear()
    for lane_id in range(1, 66):
        lane = deepcopy(template); lane.set("id", str(-lane_id)); right.append(lane)
    changed = ET.tostring(tree)
    with pytest.raises(ValueError, match="车道|64|上限"):
        build_road_material_index(changed, rebound(changed, reference))
