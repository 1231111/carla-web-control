# Published aw-hil.authoring-plan/2 contract. DO NOT EDIT; use tools/publish-contract.py.
"""Published authoring-plan/2 contract with explicit SceneScript/1 support.

Version 1 remains unchanged and rejects a document script.  Version 2 admits
the explicitly supported templates and carries the script digest in the
immutable plan.  This module validates the wire contract only; it does not
execute events or claim CARLA evidence.
"""
from __future__ import annotations

from copy import deepcopy

from modules.platform.modules.tasks.contracts.authoring_run_contract_v1 import (
    AUTHORING_SUPPORT as V1_AUTHORING_SUPPORT,
    SEGMENTED_AUTHORING_SUPPORT as V1_SEGMENTED_AUTHORING_SUPPORT,
    PLAN_FIELDS as V1_PLAN_FIELDS,
    _doc_hash,
    _need,
    canonical_plan,
    plan_hash,
    validate_authoring_plan as validate_authoring_plan_v1,
)
from modules.platform.modules.scenarios.contracts.authoring_schema_v1 import SceneDocument

ENGINE_PLAN_SCHEMA = "aw-hil.authoring-plan/2"
SCENE_SCRIPT_SCHEMA = "aw-hil.scene-script/1"
SCRIPT_TEMPLATES = ("overtaking", "red-light-stop", "pedestrian-crossing", "cut-in", "custom")
SCRIPT_ACTIONS = ("set-speed", "follow-route", "change-lane", "signal-state", "hold")
SCRIPT_TRIGGERS = ("time", "distance", "distance-to-line", "speed", "after-event")

# The support object is part of the immutable plan and is compared exactly.
# Versions 3/4 distinguish the new script runtime contract from v1's
# uniform/segmented road support versions 1/2.
SCRIPT_AUTHORING_SUPPORT = {
    **deepcopy(V1_AUTHORING_SUPPORT),
    "version": 3,
    "actions": list(SCRIPT_ACTIONS),
    "triggers": list(SCRIPT_TRIGGERS),
    "dynamicSignals": True,
    "sceneScript": SCENE_SCRIPT_SCHEMA,
    "scriptTemplates": list(SCRIPT_TEMPLATES),
}
SCRIPT_SEGMENTED_AUTHORING_SUPPORT = {
    **deepcopy(SCRIPT_AUTHORING_SUPPORT),
    "version": 4,
    "segmentedRoadMu": True,
    "roadMuMethod": "wheel-center-lane-projected-equivalent-tire-friction",
}
PLAN_FIELDS = set(V1_PLAN_FIELDS) | {"scriptSha256"}


def _script_support(script, actors):
    _need(script.schemaVersion == SCENE_SCRIPT_SCHEMA, "document.script.schemaVersion", "剧本契约版本不受支持")
    _need(script.template in SCRIPT_TEMPLATES, "document.script.template", "剧本模板未接入运行契约")
    for index, event in enumerate(script.events):
        _need(event.trigger.type in SCRIPT_TRIGGERS,
              f"document.script.events[{index}].trigger.type", "触发器未接入本运行契约")
        _need(event.action.type in SCRIPT_ACTIONS,
              f"document.script.events[{index}].action.type", "动作未接入本运行契约")

    if script.template == "overtaking":
        _need(any(rule.metric == "overtaking-time" for rule in script.evaluations),
              "document.script.evaluations", "超车剧本必须有超车完成判定")
        _need(sum(actor.kind == "vehicle" for actor in actors) >= 2,
              "document.actors", "超车剧本必须有主车和至少一辆参照车辆")
    elif script.template == "red-light-stop":
        _need(bool(script.stopLines), "document.script.stopLines", "红灯急停剧本必须有停止线")
        _need(any(event.action.type == "signal-state" for event in script.events),
              "document.script.events", "红灯急停剧本必须有原生信号灯状态事件")
        metrics = {rule.metric for rule in script.evaluations}
        _need({"red-light-violations", "stop-before-line"} <= metrics,
              "document.script.evaluations", "红灯急停剧本必须有闯红灯和停止线判定")
    elif script.template == "pedestrian-crossing":
        _need(any(actor.kind == "pedestrian" for actor in actors), "document.actors", "行人横穿需要真实行人参与者")
        _need(any(event.action.type in {"set-speed", "follow-route"} and any(actor.id == event.actorId and actor.kind == "pedestrian" for actor in actors) for event in script.events),
              "document.script.events", "行人横穿需要绑定行人的移动事件")
    elif script.template == "cut-in":
        _need(any(event.action.type == "change-lane" for event in script.events), "document.script.events", "切入剧本需要原生换道动作")


def _validate_script(document: SceneDocument):
    script = document.script
    _need(script is not None, "document.script", "authoring-plan/2 必须包含版本化剧本")
    # Pydantic's SceneDocument validator already checked actor links. Keep the
    # actor list as an explicit input rather than trusting client booleans.
    _script_support(script, document.actors)
    return script


def _legacy_plan(value, document):
    """Validate the unchanged v1 closure with the script removed.

    This reuses the published v1 validator for all road, asset, dynamics and
    actor-binding checks.  It cannot admit a script because v1 deliberately
    rejects one; the v2 validator performs script checks separately below.
    """
    raw_document = document.model_dump(mode="json", exclude_none=True)
    raw_document.pop("script", None)
    legacy = deepcopy(value)
    legacy["schemaVersion"] = "aw-hil.authoring-plan/1"
    legacy["document"] = raw_document
    legacy["documentSha256"] = _doc_hash(raw_document)
    legacy.pop("scriptSha256", None)
    segmented = bool(document.road.segments)
    legacy["support"] = deepcopy(V1_SEGMENTED_AUTHORING_SUPPORT if segmented else V1_AUTHORING_SUPPORT)
    return validate_authoring_plan_v1(legacy)


def validate_authoring_plan(value):
    _need(type(value) is dict and PLAN_FIELDS <= value.keys()
          and not value.keys() - PLAN_FIELDS - {"roadMaterialIndex"},
          "authoringPlan", "v2计划字段不完整或包含未知字段")
    try:
        raw = canonical_plan(value)
    except (ValueError, UnicodeError, RecursionError, OverflowError) as exc:
        raise ValueError("authoringPlan：必须是有限规范JSON") from exc
    _need(0 < len(raw) <= 4 * 1024 * 1024, "authoringPlan", "超过4MiB既有文档预算")
    _need(value["schemaVersion"] == ENGINE_PLAN_SCHEMA and value["productionAccepted"] is False,
          "authoringPlan.schemaVersion", "版本无效或宣称未经验证的生产验收")
    raw_document = value.get("document")
    _need(type(raw_document) is dict, "document", "文档必须是对象")
    _need(value["documentSha256"] == _doc_hash(raw_document), "documentSha256", "原文摘要不一致")
    try:
        document = SceneDocument.model_validate(raw_document)
    except ValueError as exc:
        raise ValueError("document：制作文档未通过统一契约") from exc
    script = _validate_script(document)
    _need(value["scriptSha256"] == _doc_hash(raw_document.get("script")),
          "scriptSha256", "剧本摘要与冻结文档不一致")
    segmented = bool(document.road.segments)
    expected_support = SCRIPT_SEGMENTED_AUTHORING_SUPPORT if segmented else SCRIPT_AUTHORING_SUPPORT
    _need(value["support"] == expected_support, "support", "运行支持域与authoring-plan/2不一致")

    # Validate every existing v1 closure rule against the same document and
    # exact asset/dynamics/road bytes, while preserving the original v2 value.
    _legacy_plan(value, document)
    return deepcopy(value)
