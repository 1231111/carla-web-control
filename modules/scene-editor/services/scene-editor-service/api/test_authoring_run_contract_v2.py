"""Contract-only tests for aw-hil.authoring-plan/2.

These tests exercise immutable wire validation. They do not contact CARLA or
claim that script events have been executed.
"""
from copy import deepcopy

import pytest

from app.authoring_run_contract import validate_authoring_plan as validate_v1
from app.authoring_run_contract_v2 import (
    ENGINE_PLAN_SCHEMA,
    SCRIPT_AUTHORING_SUPPORT,
    plan_hash,
    validate_authoring_plan,
)
from test_authoring_run_contract import document_hash, make_plan


def _frame(source_sha):
    basis = {"forward": [1.0, 0.0, 0.0], "left": [0.0, 1.0, 0.0], "up": [0.0, 0.0, 1.0], "origin": [0.0, 0.0, 0.0]}
    return {"schemaVersion": "aw-hil.actor-frame/1", "glbSha256": source_sha,
            "unit": "m", "handedness": "right", "glb": basis, "collision": basis,
            "engineVerified": False, "source": {"method": "manual-review", "reference": "contract fixture"}}


def _light_config():
    size = {"lengthM": 0.5, "widthM": 0.5, "heightM": 3.0}
    source = "6" * 64
    return {"schemaVersion": "aw-hil.actor-asset/1", "assetId": "light-fixture", "version": 1,
            "kind": "traffic-light", "blueprintId": "traffic.traffic_light", "name": "原生交通灯",
            "dimensions": size, "collision": {"shape": "box", "dimensions": size,
            "center": {"x": 0.0, "y": 0.0, "z": 1.5}}, "physics": [],
            "license": {"name": "仅协议测试", "reference": "test_authoring_run_contract_v2.py"},
            "source": {"fileName": "fixture-light.glb", "sha256": source, "origin": "显式协议夹具"}}


def red_light_plan():
    plan = make_plan()
    document = plan["document"]
    ego = document["actors"][0]
    ego.update(assetDigest="2" * 64, evaluationRefs=["eval-red", "eval-stop"])
    light_source = "6" * 64
    document["actors"].append({"id": "signal", "role": "static", "kind": "traffic-light",
        "name": "原生交通灯", "assetId": "light-fixture", "assetVersion": 1,
        "assetDigest": light_source, "evaluationRefs": [], "blueprintId": "traffic.traffic_light",
        "pose": {"x": 1.0, "y": 5.0, "z": 0.0, "yawDeg": 0.0}, "speedMps": 0.0})
    light = _light_config()
    document["script"] = {"schemaVersion": "aw-hil.scene-script/1", "template": "red-light-stop",
        "stopLines": [{"id": "line", "name": "路口停止线", "signalActorId": "signal",
            "start": {"x": 1.0, "y": 2.0, "z": 0.5}, "end": {"x": 1.0, "y": 3.0, "z": 0.5},
            "approachYawDeg": 0.0}],
        "events": [{"id": "red", "name": "保持红灯", "actorId": "signal",
            "trigger": {"type": "time", "value": 0.0, "comparison": "at-least"},
            "action": {"type": "signal-state", "signalState": "red"}, "durationS": 5.0}],
        "evaluations": [
            {"id": "eval-red", "metric": "red-light-violations", "actorId": "ego", "stopLineId": "line",
             "comparison": "at-most", "threshold": 0, "required": True},
            {"id": "eval-stop", "metric": "stop-before-line", "actorId": "ego", "stopLineId": "line",
             "comparison": "at-most", "threshold": 1, "required": True},
        ]}
    plan["assets"].append({"assetId": "light-fixture", "version": 1, "config": light,
        "sourceSha256": light_source, "assetSha256": document_hash(light),
        "frameDeclaration": _frame(light_source),
        "engineAssetBinding": {"sourceSha256": light_source, "blueprintId": "traffic.traffic_light",
            "targetCarlaVersion": "1.0", "reviewState": "approved", "evidenceSha256": "9" * 64}})
    plan["actorBindings"].append({"actorId": "signal", "assetId": "light-fixture", "assetVersion": 1})
    plan["schemaVersion"] = ENGINE_PLAN_SCHEMA
    plan["support"] = deepcopy(SCRIPT_AUTHORING_SUPPORT)
    plan["documentSha256"] = document_hash(document)
    plan["scriptSha256"] = document_hash(document["script"])
    return plan


def test_v2_accepts_red_light_plan_and_preserves_hash_inputs():
    plan = red_light_plan()
    checked = validate_authoring_plan(plan)
    assert checked == plan
    assert checked["schemaVersion"] == ENGINE_PLAN_SCHEMA
    assert checked["scriptSha256"] == document_hash(checked["document"]["script"])
    assert plan_hash(checked) == plan_hash(plan)


def test_v1_rejects_v2_and_v2_requires_script_digest():
    plan = red_light_plan()
    with pytest.raises(ValueError):
        validate_v1(plan)
    plan.pop("scriptSha256")
    with pytest.raises(ValueError, match="字段不完整"):
        validate_authoring_plan(plan)


def test_v2_rejects_unsupported_template_even_when_scene_document_is_valid():
    plan = red_light_plan()
    plan["document"]["script"]["template"] = "custom"
    plan["documentSha256"] = document_hash(plan["document"])
    plan["scriptSha256"] = document_hash(plan["document"]["script"])
    with pytest.raises(ValueError, match="正式运行仅支持"):
        validate_authoring_plan(plan)


def test_v2_rejects_script_digest_mutation_and_support_drift():
    plan = red_light_plan()
    plan["scriptSha256"] = "a" * 64
    with pytest.raises(ValueError, match="scriptSha256"):
        validate_authoring_plan(plan)
    plan = red_light_plan()
    plan["support"]["dynamicSignals"] = False
    with pytest.raises(ValueError, match="support"):
        validate_authoring_plan(plan)


def test_v2_rejects_unknown_action_before_execution():
    plan = red_light_plan()
    plan["document"]["script"]["events"][0]["action"] = {"type": "random-traffic"}
    plan["documentSha256"] = document_hash(plan["document"])
    plan["scriptSha256"] = document_hash(plan["document"]["script"])
    with pytest.raises(ValueError, match="制作文档未通过统一契约"):
        validate_authoring_plan(plan)
