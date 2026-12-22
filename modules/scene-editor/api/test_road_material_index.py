"""Pure road-original projections; no engine/contact-physics claims."""
from copy import deepcopy
from hashlib import sha256

import pytest

from app.authoring_run_contract import (AUTHORING_SUPPORT, SEGMENTED_AUTHORING_SUPPORT,
    validate_authoring_plan, plan_hash)
from app.road_material_binding import build_road_material_index, verify_road_material
from app.schemas import SceneDocument
from test_authoring_run_contract import make_plan, document_hash
from test_road_routes import RAW, ROAD


def original(segments):
    materials = '<material sOffset="0" friction="0.8"/>'
    target = '<material sOffset="0" friction="0.8"/>'
    for station, mu in sorted({value: friction for row in segments for value, friction in
                              ((row["startM"], row["roadMu"]), (row["endM"], .8)) if value < 120}.items()):
        if station == 0:
            target = target.replace('friction="0.8"', f'friction="{mu}"')
        else:
            target += f'<material sOffset="{station}" friction="{mu}"/>'
    raw = RAW.replace(materials.encode(), target.encode())
    reference = {**deepcopy(ROAD), "segments": segments, "fileSha256": sha256(raw).hexdigest(),
                 "sourceFileId": sha256(raw).hexdigest()}
    return raw, reference


def test_index_preserves_old_verification_and_derives_complete_half_open_intervals():
    segments = [{"roadId": "0", "startM": 20, "endM": 40, "roadMu": .3}]
    raw, reference = original(segments)
    assert verify_road_material(raw, reference) == {"sha256": sha256(raw).hexdigest(), "roads": 1, "materialVerified": True}
    index = build_road_material_index(raw, reference)
    assert index == {"schemaVersion": "aw-hil.road-material-index/1", "sourceSha256": sha256(raw).hexdigest(), "roads": [
        {"roadId": "0", "lengthM": 120., "sectionId": 0, "laneIds": [-1, 1], "intervals": [
            {"startM": 0., "endM": 20., "roadMu": .8, "segmentIndex": None},
            {"startM": 20., "endM": 40., "roadMu": .3, "segmentIndex": 0},
            {"startM": 40., "endM": 120., "roadMu": .8, "segmentIndex": None}]}]}
    index["roads"][0]["laneIds"].append(99)
    assert build_road_material_index(raw, reference)["roads"][0]["laneIds"] == [-1, 1]


def segmented_plan():
    plan = make_plan()
    segments = [{"roadId": "0", "startM": 20, "endM": 40, "roadMu": .3}]
    raw, road = original(segments)
    plan["document"]["road"] = {key: value for key, value in road.items() if key != "schemaVersion"}
    plan["document"] = SceneDocument.model_validate(plan["document"]).model_dump(mode="json", exclude_none=True)
    plan["documentSha256"] = document_hash(plan["document"])
    plan["road"] = {**{key: road[key] for key in ("source", "sourceFileId", "fileSha256", "roadMu", "segments")},
                    "bytes": len(raw), "semanticSha256": "5" * 64}
    plan["roadMaterialIndex"] = build_road_material_index(raw, road)
    plan["support"] = deepcopy(SEGMENTED_AUTHORING_SUPPORT)
    return plan


def test_segmented_support_is_additive_and_old_uniform_plan_is_unchanged():
    old = make_plan(); before = plan_hash(old)
    assert validate_authoring_plan(old) == old and old["support"] == AUTHORING_SUPPORT
    assert plan_hash(old) == before and "roadMaterialIndex" not in old
    plan = segmented_plan()
    assert validate_authoring_plan(plan) == plan
    assert AUTHORING_SUPPORT["version"] == 1 and "segmentedRoadMu" not in AUTHORING_SUPPORT


@pytest.mark.parametrize("change", [
    lambda plan: plan.update(support=deepcopy(AUTHORING_SUPPORT)),
    lambda plan: plan.pop("roadMaterialIndex"),
    lambda plan: plan["roadMaterialIndex"].update(sourceSha256="0" * 64),
    lambda plan: plan["roadMaterialIndex"]["roads"][0].update(lengthM=30),
    lambda plan: plan["roadMaterialIndex"]["roads"][0].update(sectionId=1),
    lambda plan: plan["roadMaterialIndex"]["roads"][0].update(laneIds=[1, 1]),
    lambda plan: plan["roadMaterialIndex"]["roads"][0]["intervals"][1].update(segmentIndex=None),
    lambda plan: plan["roadMaterialIndex"]["roads"][0]["intervals"][1].update(roadMu=.4),
    lambda plan: plan["roadMaterialIndex"]["roads"][0]["intervals"][1].update(segmentIndex=False),
    lambda plan: plan["roadMaterialIndex"]["roads"][0]["intervals"][0].update(startM=False),
    lambda plan: plan["roadMaterialIndex"]["roads"][0]["intervals"].pop(),
])
def test_plan_rejects_incomplete_wrong_source_or_nonmatching_material_projection(change):
    plan = segmented_plan(); change(plan)
    with pytest.raises(ValueError): validate_authoring_plan(plan)


@pytest.mark.parametrize("mutate", [
    lambda raw: raw.replace(b'id="-1"', b'id="1"'),
    lambda raw: raw.replace(b'id="-1"', b'id="bad"'),
    lambda raw: raw.replace(b'id="0" junction', b'id="00" junction'),
    lambda raw: raw.replace(b'friction="0.3"', b'friction="0.4"'),
])
def test_index_does_not_accept_unverified_lane_ids_or_materials(mutate):
    raw, reference = original([{"roadId": "0", "startM": 20, "endM": 40, "roadMu": .3}])
    changed = mutate(raw)
    reference.update(fileSha256=sha256(changed).hexdigest(), sourceFileId=sha256(changed).hexdigest())
    with pytest.raises(ValueError): build_road_material_index(changed, reference)
