# Published aw-hil.scene-document/1 contract. DO NOT EDIT; use tools/publish-contract.py.
"""Pure authoring codecs. The platform version is the sole persistent record."""
from __future__ import annotations

from copy import deepcopy
from hashlib import sha256
import json
import math
import re
from xml.etree import ElementTree as ET

from modules.platform.modules.scenarios.contracts.authoring_schema_v1 import AUTHORING_SOURCE, DOCUMENT_CONTRACT, SceneDocument

MAX_DOCUMENT_BYTES = 4 * 1024 * 1024


def validate_script_lane_refs(document, raw):
    """Sole scene writer checks script target lanes against its bound original."""
    script = document.get('script')
    if script is None:
        return
    if not isinstance(raw, bytes) or not 0 < len(raw) <= 2 * 1024 * 1024:
        raise ValueError('剧本道路原件缺失或超限')
    if re.search(br'<!\s*(DOCTYPE|ENTITY)\b', raw, re.I):
        raise ValueError('剧本道路禁止文档类型或实体声明')
    try:
        root = ET.fromstring(raw)
        lanes = {(road.attrib['id'], int(lane.attrib['id'])) for road in root.findall('./road')
                 for lane in road.findall('./lanes/laneSection/left/lane') + road.findall('./lanes/laneSection/right/lane')
                 if lane.get('type') == 'driving'}
    except (ET.ParseError, KeyError, ValueError) as exc:
        raise ValueError('剧本道路车道目录无效') from exc
    targets = [event['action']['targetLane'] for event in script['events'] if event['action'].get('targetLane') is not None]
    targets.extend(rule['overtaking']['targetLane'] for rule in script['evaluations'] if rule.get('overtaking') is not None)
    for target in targets:
        if (target['roadId'], target['laneId']) not in lanes:
            raise ValueError('剧本目标引用不存在或非行驶车道')


def canonical_bytes(value) -> bytes:
    if isinstance(value, SceneDocument):
        value = value.model_dump(mode="json", exclude_none=True)
    return json.dumps(value, sort_keys=True, allow_nan=False, ensure_ascii=False,
                      separators=(",", ":")).encode("utf-8")


def canonical_sha256(value) -> str:
    return sha256(canonical_bytes(value)).hexdigest()


def make_envelope(document: SceneDocument) -> dict:
    data = document.model_dump(mode="json", exclude_none=True)
    return {"contract": DOCUMENT_CONTRACT, "sha256": canonical_sha256(data), "document": data}


def to_snapshot(document: SceneDocument, scene_id: str = "authoring-draft") -> dict:
    """Project compatible fields only; static actors stay in the full envelope.

    Road markings have no legacy obstacle equivalent. The authored source and
    complete document remain authoritative; this projection cannot bypass the
    authoring-plan kind allowlist or qualify the scene for native execution.
    """
    snapshot = {
        "schemaVersion": "1.0", "sceneId": scene_id,
        "map": {"mapId": document.road.map_id},
        "coordinateSystem": {"type": "ENU", "unit": "m", "origin": {"x": 0, "y": 0, "z": 0},
                             "yawConvention": "ccw-from-east"},
        "metadata": {"name": document.name, "source": AUTHORING_SOURCE,
                     "tags": ["scene-editor"], "authoringDocument": make_envelope(document)},
        "traffic": [], "routes": [], "sensors": [], "events": [], "obstacles": [],
        "environment": {**document.environment.model_dump(exclude_none=True, exclude={"standardDefinition", "openScenario", "nativeWeather"}),
                        "roadFriction": document.road.roadMu},
    }
    if document.description is not None:
        snapshot["metadata"]["description"] = document.description
    for actor in document.actors:
        if actor.role == "static":
            continue
        route_id = None
        if actor.route:
            route_id = f"route:{actor.id}"
            snapshot["routes"].append({"id": route_id,
                                       "waypoints": [p.model_dump() for p in actor.route]})
        entity = {
            "id": actor.id, "name": actor.name, "model": actor.blueprintId,
            "pose": {"x": actor.pose.x, "y": actor.pose.y, "z": actor.pose.z,
                     "yaw": actor.pose.yawDeg},
            "speedMps": actor.speedMps, "routeId": route_id,
            "behavior": "cruise" if actor.speedMps else "idle",
        }
        if actor.role == "ego":
            snapshot["egoVehicle"] = {**entity, "role": "ego", "dynamics": {}}
        else:
            snapshot["traffic"].append({**entity, "kind": actor.kind})
    return snapshot


def scenario_fields(document: SceneDocument, scene_id: str = "authoring-draft") -> dict:
    snapshot = to_snapshot(document, scene_id)
    return {"name": document.name, "map": snapshot["map"],
            "environment": snapshot["environment"], "snapshot": snapshot}


def _check_projection(expected, got, path="snapshot"):
    """The platform expands optional fields and integer-valued floats on validation."""
    if isinstance(expected, dict) and isinstance(got, dict):
        for key, value in expected.items():
            if key not in got:
                raise ValueError(f"{path}.{key} 缺失")
            _check_projection(value, got[key], f"{path}.{key}")
    elif isinstance(expected, list) and isinstance(got, list) and len(expected) == len(got):
        for index, (left, right) in enumerate(zip(expected, got)):
            _check_projection(left, right, f"{path}[{index}]")
    elif expected != got or isinstance(expected, bool) != isinstance(got, bool):
        raise ValueError(f"{path} 与制作文档不一致")


def read_document(snapshot: dict) -> SceneDocument:
    """Reject a damaged envelope; never downgrade an authored record to a legacy draft."""
    if not isinstance(snapshot, dict) or snapshot.get("schemaVersion") != "1.0":
        raise ValueError("只接受普通平台快照，原生记录不能修改")
    metadata = snapshot.get("metadata")
    if not isinstance(metadata, dict) or metadata.get("source") != AUTHORING_SOURCE:
        raise ValueError("缺少制作文档来源标识")
    envelope = metadata.get("authoringDocument")
    if (not isinstance(envelope, dict) or set(envelope) != {"contract", "sha256", "document"}
            or envelope["contract"] != DOCUMENT_CONTRACT):
        raise ValueError("制作文档封套缺失或版本不受支持")
    if len(canonical_bytes(envelope)) > MAX_DOCUMENT_BYTES:
        raise ValueError("制作文档超过 4 MiB，原始资产请单独登记")
    try:
        document = SceneDocument.model_validate(envelope["document"])
    except ValueError as exc:
        raise ValueError("制作文档内容无效，请先通过场景编辑服务的逐字段校验") from exc
    if (canonical_sha256(envelope["document"]) != envelope["sha256"]
            or canonical_sha256(document) != envelope["sha256"]):
        raise ValueError("制作文档内容摘要不一致")
    scene_id = snapshot.get("sceneId")
    if not isinstance(scene_id, str) or not scene_id.strip():
        raise ValueError("场景编号为空")
    projected = to_snapshot(document, scene_id)
    # Hash verification above already covers every byte of the authoring document.
    del projected["metadata"]["authoringDocument"]
    _check_projection(projected, snapshot)
    return document


def _legacy_number(value, field: str) -> float:
    if type(value) not in (int, float) or abs(value) > 2**53 or not math.isfinite(value):
        raise ValueError(f"历史场景 {field} 须为有限数字")
    return value


def migrate_snapshot(snapshot: dict) -> dict:
    """Read-only conversion. Do not invent missing asset versions, behaviour or duration."""
    if not isinstance(snapshot, dict):
        raise ValueError("历史快照须为对象")
    version = snapshot.get("schemaVersion")
    if version == "carla-native-bind-existing/1.0":
        if snapshot.get("mode") != "bind-existing":
            raise ValueError("原生场景来源标记无效")
        return {"readOnly": True, "source": "native", "originalSnapshot": deepcopy(snapshot),
                "warnings": ["原生场景是采集证据，禁止改写或转成制作草稿。"]}
    metadata = snapshot.get("metadata")
    if version != "1.0" or not isinstance(metadata, dict):
        raise ValueError("无法识别历史场景版本或元数据")
    if metadata.get("source") == AUTHORING_SOURCE or "authoringDocument" in metadata:
        return {"readOnly": True, "source": AUTHORING_SOURCE, "warnings": [],
                **make_envelope(read_document(snapshot))}
    canvas = metadata.get("source") == "scene-editor-canvas"
    warnings = ["历史档案只读。请核对资产编号、版本、时长及原始行为后另存为新场景。"]
    if canvas:
        warnings.append("旧画布来源的航向由弧度转换为度，原始快照未修改。")
    else:
        warnings.append("普通平台快照的航向按度读取。")
    ego = snapshot.get("egoVehicle")
    traffic = snapshot.get("traffic", [])
    obstacles = snapshot.get("obstacles", [])
    routes = snapshot.get("routes", [])
    if (not isinstance(ego, dict) or not isinstance(traffic, list)
            or not isinstance(obstacles, list) or not isinstance(routes, list)
            or not all(isinstance(item, dict) for item in routes)):
        raise ValueError("历史场景缺少主车或交通对象、路线列表无效")
    paths = {r["id"]: r.get("waypoints", []) for r in routes if isinstance(r.get("id"), str)}
    if len(paths) != len(routes):
        raise ValueError("历史场景路线编号无效或重复")
    actors, seen = [], set()
    for role, items in (("ego", [ego]), ("traffic", traffic), ("static", obstacles)):
        for item in items:
            if not isinstance(item, dict) or not isinstance(item.get("pose"), dict):
                raise ValueError("历史场景存在缺少位姿的对象")
            identifier = item.get("id")
            if not isinstance(identifier, str) or not identifier or identifier in seen:
                raise ValueError("历史场景对象编号无效或重复")
            seen.add(identifier)
            pose = item["pose"]
            yaw = _legacy_number(pose.get("yaw", 0), "航向")
            route = item.get("routeId")
            if route is not None and (not isinstance(route, str) or route not in paths):
                raise ValueError(f"历史场景对象 {identifier} 绑定的路线不存在")
            actors.append({
                "id": identifier, "name": item.get("name"), "role": role,
                "kind": "obstacle" if role == "static" else item.get("kind", "vehicle"),
                "blueprintId": item.get("model"), "assetId": None, "assetVersion": None,
                "pose": {"x": _legacy_number(pose.get("x"), "横坐标"),
                         "y": _legacy_number(pose.get("y"), "纵坐标"),
                         "z": _legacy_number(pose.get("z", 0), "高度"),
                         "yawDeg": math.degrees(yaw) if canvas else yaw},
                "speedMps": _legacy_number(item.get("speedMps", 0), "速度"),
                "route": deepcopy(paths[route] if route is not None else item.get("trajectory", [])),
                "legacyBehavior": item.get("behavior"), "legacyTrigger": deepcopy(item.get("trigger")),
            })
    env, road = snapshot.get("environment"), snapshot.get("map")
    if not isinstance(env, dict) or not isinstance(road, dict) or not road.get("mapId"):
        raise ValueError("历史快照缺少有效地图或环境")
    digest = canonical_sha256(snapshot)
    draft = {
        "name": metadata.get("name"), "description": metadata.get("description"),
        "actors": actors, "durationS": snapshot.get("durationS"),
        "road": {"mapName": road["mapId"], "roadMu": env.get("roadFriction")},
        "environment": {k: deepcopy(v) for k, v in env.items() if k != "roadFriction"},
        "provenance": {"source": "legacy-snapshot", "sourceSha256": digest},
    }
    return {"readOnly": True, "source": "legacy", "draft": draft, "warnings": warnings,
            "originalSnapshot": deepcopy(snapshot)}
