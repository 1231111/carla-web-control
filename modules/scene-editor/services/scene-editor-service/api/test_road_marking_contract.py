"""Road marking metadata/serialization boundaries only; no model or engine creation."""
from copy import deepcopy

import pytest
from pydantic import ValidationError

from app.authoring_run_contract import AUTHORING_SUPPORT, plan_hash, validate_authoring_plan
from app.documents import make_envelope, read_document, to_snapshot
from app.export_contract import ExportError, canonical_bytes, digest_bytes
from app.export_readiness import design_issues
from app.schemas import Actor, ActorAsset, SceneDocument
from app.xosc_export import export_xosc
from test_authoring_run_contract import make_plan, document_hash
from test_documents import example
from test_xosc_export import payload


def marking_actor():
    return {"id": "crosswalk", "name": "真实来源斑马线引用", "role": "static", "kind": "road-marking",
            "assetId": "fixture-crosswalk", "assetVersion": 1, "blueprintId": "static.fixture",
            "pose": {"x": 4, "y": 8, "z": .02, "yawDeg": 90}, "speedMps": 0, "route": [], "behaviors": []}


def marking_asset():
    size = {"lengthM": 4, "widthM": 2, "heightM": .02}
    return {"schemaVersion": "aw-hil.actor-asset/1", "assetId": "fixture-crosswalk", "version": 1,
            "kind": "road-marking", "name": "契约斑马线测试原件", "blueprintId": "static.fixture",
            "dimensions": size, "collision": {"shape": "none", "dimensions": size, "center": {"x": 0, "y": 0, "z": 0}},
            "physics": [], "license": {"name": "仅契约夹具", "reference": "test_road_marking_contract.py"},
            "source": {"fileName": "fixture.glb", "sha256": "a" * 64, "origin": "离线协议夹具，不是交付模型"}}


def test_marking_and_non_collision_are_exact_and_preserve_old_kind_constraints():
    asset = ActorAsset.model_validate(marking_asset())
    assert asset.kind == "road-marking" and asset.collision.shape == "none"
    for kind in ("vehicle", "pedestrian", "cyclist", "traffic-light", "obstacle"):
        with pytest.raises(ValidationError, match="仅路面标线"):
            ActorAsset.model_validate({**marking_asset(), "kind": kind})
    for shape in ("box", "capsule"):
        changed = marking_asset(); changed["collision"]["shape"] = shape
        with pytest.raises(ValidationError, match="明确声明无碰撞体"):
            ActorAsset.model_validate(changed)
    changed = marking_asset(); changed["collision"]["meshSha256"] = "b" * 64
    with pytest.raises(ValidationError, match="网格"):
        ActorAsset.model_validate(changed)


@pytest.mark.parametrize("patch", [{"role": "traffic"}, {"role": "ego"}, {"speedMps": 1},
                                    {"route": [{"x": 0, "y": 0}, {"x": 1, "y": 1}]},
                                    {"behaviors": [{"action": "stop", "trigger": {"type": "time", "value": 1, "comparison": "at-least"}}]}])
def test_marking_cannot_be_a_driving_actor(patch):
    with pytest.raises(ValidationError):
        Actor.model_validate({**marking_actor(), **patch})


def test_static_marking_roundtrips_in_full_envelope_without_a_fake_obstacle_projection():
    source = example(); source["actors"].append(marking_actor())
    document = SceneDocument.model_validate(source)
    snapshot = to_snapshot(document)
    assert snapshot["metadata"]["source"] == "scene-editor-document/1"
    assert snapshot["obstacles"] == []
    assert all(row["id"] != "crosswalk" for row in snapshot["traffic"])
    restored = read_document(snapshot)
    assert make_envelope(restored) == make_envelope(document)
    assert restored.actors[-1].kind == "road-marking"


def test_xosc_rejects_marking_explicitly_instead_of_falling_back_to_misc_obstacle():
    request = payload(); request["document"]["actors"].append(marking_actor())
    request["documentSha256"] = digest_bytes(canonical_bytes(request["document"]))
    with pytest.raises(ExportError) as failure:
        export_xosc(request)
    assert failure.value.code == "road_marking_semantics_not_mapped"
    issues = design_issues(SceneDocument.model_validate(request["document"]))
    assert any(row["code"] == "road-marking-semantics-not-mapped" for row in issues)


def test_execution_plan_still_rejects_unsupported_marking_before_native_side_effects():
    plan = make_plan(); plan["document"]["actors"].append(marking_actor())
    plan["document"] = SceneDocument.model_validate(plan["document"]).model_dump(mode="json", exclude_none=True)
    plan["documentSha256"] = document_hash(plan["document"])
    asset = ActorAsset.model_validate(marking_asset()).model_dump(mode="json", exclude_none=True)
    row = deepcopy(plan["assets"][0]); row.update(assetId=asset["assetId"], config=asset,
        sourceSha256=asset["source"]["sha256"], assetSha256=document_hash(asset))
    row["frameDeclaration"]["glbSha256"] = asset["source"]["sha256"]
    row["engineAssetBinding"].update(sourceSha256=asset["source"]["sha256"], blueprintId=asset["blueprintId"])
    plan["assets"].append(row)
    plan["actorBindings"].append({"actorId": "crosswalk", "assetId": asset["assetId"], "assetVersion": 1})
    assert "road-marking" not in AUTHORING_SUPPORT["actorKinds"]
    with pytest.raises(ValueError, match=r"actors\[crosswalk\].kind.*未接入"):
        validate_authoring_plan(plan)
