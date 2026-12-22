"""Offline admission for an aw-hil.scene-export/1 bundle.

This module only validates and describes an import.  It never imports CARLA,
opens a world, or persists a scene.  The GPU verification script is the only
place that may call the CARLA Python API.
"""
from __future__ import annotations

from hashlib import sha256
import json
import re
from dataclasses import dataclass
from io import BytesIO
from pathlib import PurePosixPath
from typing import Any
from zipfile import BadZipFile, ZIP_STORED, ZipFile
import xml.etree.ElementTree as ET

from .export_contract import EXPORT_CONTRACT, ExportError, MAX_MANIFEST_BYTES, MAX_ROAD_BYTES, MAX_XOSC_BYTES
from .xosc_validation import validate_xosc

IMPORT_CONTRACT = "aw-hil.scene-import/1"
MAX_BUNDLE_BYTES = 8 * 1024 * 1024
MAX_MEMBERS = 3
SHA_RE = re.compile(r"^[0-9a-f]{64}$")


def _sha(value: bytes) -> str:
    return sha256(value).hexdigest()


def _json(raw: bytes, name: str) -> dict[str, Any]:
    try:
        value = json.loads(raw.decode("utf-8"), object_pairs_hook=_unique)
    except (UnicodeDecodeError, json.JSONDecodeError, ValueError) as exc:
        raise ExportError("invalid_manifest", f"{name} 不是唯一键 UTF-8 JSON", name) from exc
    if not isinstance(value, dict):
        raise ExportError("invalid_manifest", f"{name} 必须是 JSON 对象", name)
    return value


def _unique(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError(f"duplicate JSON key: {key}")
        result[key] = value
    return result


def _safe_member(name: str) -> str:
    if not isinstance(name, str) or not name or "\\" in name or name.startswith("/") or ":" in name:
        raise ExportError("unsafe_member", "导入包成员必须是相对 POSIX 路径", "zip")
    path = PurePosixPath(name)
    if any(part in ("", ".", "..") for part in path.parts) or str(path) != name:
        raise ExportError("unsafe_member", "导入包禁止绝对路径和父目录", "zip")
    return name


def _member_sha(manifest: dict[str, Any], member: str) -> str:
    members = manifest.get("members")
    if not isinstance(members, dict):
        raise ExportError("invalid_manifest", "清单缺少 members", "manifest.members")
    value = members.get(member)
    if not isinstance(value, str) or not SHA_RE.fullmatch(value):
        raise ExportError("invalid_manifest", f"清单缺少 {member} 的摘要", f"manifest.members.{member}")
    return value


def _plan(raw: bytes, manifest: dict[str, Any], names: list[str]) -> dict[str, Any]:
    if manifest.get("contract") != EXPORT_CONTRACT:
        raise ExportError("contract_mismatch", "导入包不是 aw-hil.scene-export/1", "manifest.contract")
    scenario_id = manifest.get("scenarioId")
    version_id = manifest.get("scenarioVersionId")
    if not all(isinstance(item, str) and item for item in (scenario_id, version_id)):
        raise ExportError("missing_identity", "清单缺少场景或不可变版本身份", "manifest")
    if names.count("scene.xosc") != 1 or "manifest.json" not in names:
        raise ExportError("missing_member", "导入包必须包含唯一 scene.xosc 和 manifest.json", "zip")
    allowed = {"scene.xosc", "manifest.json"}
    road_names = [name for name in names if name not in allowed]
    if len(road_names) > 1 or road_names and not road_names[0].endswith(".xodr"):
        raise ExportError("unexpected_member", "导入包只能附带一个 .xodr 道路原件", "zip")
    if set(names) - allowed - set(road_names):
        raise ExportError("unexpected_member", "导入包包含未登记成员", "zip")
    if _member_sha(manifest, "scene.xosc") != _sha(raw):
        raise ExportError("member_hash_mismatch", "scene.xosc 摘要与实际字节不一致", "manifest.members.scene.xosc")
    members = manifest.get("members")
    expected_members = {"scene.xosc", *road_names}
    if not isinstance(members, dict) or set(members) != expected_members:
        raise ExportError("invalid_manifest", "清单成员摘要必须与 ZIP 成员完全一致", "manifest.members")
    validation = validate_xosc(raw)
    if not validation.get("structuralPassed"):
        raise ExportError("xosc_rejected", "OpenSCENARIO 未通过离线结构门禁", "scene.xosc")
    logic_path = next((row.get("path") for row in validation.get("checks", []) if row.get("name") == "road-reference"), None)
    if road_names and logic_path != road_names[0]:
        raise ExportError("road_reference_mismatch", "XOSC 道路引用与 ZIP 成员不一致", "scene.xosc/RoadNetwork/LogicFile")
    if not road_names and isinstance(logic_path, str) and logic_path.endswith(".xodr") and not logic_path.startswith("carla-map/"):
        raise ExportError("missing_road", "XOSC 引用了道路原件但 ZIP 未提供", "scene.xosc/RoadNetwork/LogicFile")
    try:
        xosc_root = ET.fromstring(raw)
    except ET.ParseError as exc:
        raise ExportError("xosc_rejected", "OpenSCENARIO XML 无法复读", "scene.xosc") from exc
    header = xosc_root.find("FileHeader")
    description = header.get("description", "") if header is not None else ""
    document_sha = manifest.get("documentSha256")
    if not isinstance(document_sha, str) or not SHA_RE.fullmatch(document_sha):
        raise ExportError("invalid_manifest", "清单缺少有效 documentSha256", "manifest.documentSha256")
    expected_identity = f"scenario={scenario_id};version={version_id};documentSha256={document_sha}"
    if expected_identity not in description:
        raise ExportError("identity_mismatch", "清单身份与 XOSC FileHeader 不一致", "scene.xosc/FileHeader.description")
    assets = manifest.get("assets")
    if not isinstance(assets, list) or any(not isinstance(row, dict) for row in assets):
        raise ExportError("invalid_manifest", "清单 assets 必须是对象数组", "manifest.assets")
    asset_ids = [row.get("actorId") for row in assets]
    if any(not isinstance(value, str) or not value for value in asset_ids) or len(set(asset_ids)) != len(asset_ids):
        raise ExportError("invalid_manifest", "清单 assets 的 actorId 必须唯一", "manifest.assets")
    if any(not isinstance(row.get("blueprintId"), str) or not row.get("blueprintId", "").strip() for row in assets):
        raise ExportError("invalid_manifest", "清单 assets 缺少明确 blueprintId", "manifest.assets")
    entity_ids = []
    entities = xosc_root.find("Entities")
    if entities is not None:
        for entity in entities.findall("ScenarioObject"):
            source = next((row.get("value") for row in entity.findall("./Properties/Property")
                           if row.get("name") == "aw-hil.sourceActorId"), None)
            if not isinstance(source, str) or not source:
                raise ExportError("missing_provenance", "XOSC 实体缺少源 Actor 身份", "scene.xosc/Entities")
            entity_ids.append(source)
    if len(entity_ids) != len(asset_ids) or set(entity_ids) != set(asset_ids):
        raise ExportError("asset_closure_mismatch", "清单 assets 与 XOSC 实体身份不一致", "manifest.assets")
    return {"contract": IMPORT_CONTRACT, "status": "validated-offline", "engineVerified": False,
            "scenarioId": scenario_id, "scenarioVersionId": version_id,
            "xoscSha256": _sha(raw), "roadPath": road_names[0] if road_names else logic_path,
            "actors": [{"actorId": row.get("actorId"), "assetId": row.get("assetId"),
                        "version": row.get("version"), "blueprintId": row.get("blueprintId")}
                       for row in assets], "validation": validation}


def validate_import_bundle(bundle: bytes) -> dict[str, Any]:
    if not isinstance(bundle, bytes) or not 0 < len(bundle) <= MAX_BUNDLE_BYTES:
        raise ExportError("bundle_size_limit", "导入包为空或超过 8 MiB", "bundle")
    try:
        with ZipFile(BytesIO(bundle)) as archive:
            infos = archive.infolist()
            if len(infos) > MAX_MEMBERS or any(info.compress_type != ZIP_STORED for info in infos):
                raise ExportError("invalid_zip", "导入包成员数量或压缩方式不符合契约", "zip")
            names = [_safe_member(info.filename) for info in infos]
            if len(set(names)) != len(names):
                raise ExportError("duplicate_member", "导入包成员名称重复", "zip")
            if "manifest.json" not in names or "scene.xosc" not in names:
                raise ExportError("missing_member", "导入包缺少 manifest.json 或 scene.xosc", "zip")
            manifest_raw = archive.read("manifest.json")
            if len(manifest_raw) > MAX_MANIFEST_BYTES:
                raise ExportError("manifest_size_limit", "manifest.json 超过 256 KiB", "manifest.json")
            scene = archive.read("scene.xosc")
            if len(scene) > MAX_XOSC_BYTES:
                raise ExportError("xosc_size_limit", "scene.xosc 超过 2 MiB", "scene.xosc")
            manifest = _json(manifest_raw, "manifest.json")
            plan = _plan(scene, manifest, names)
            road = next((name for name in names if name.endswith(".xodr")), None)
            if road:
                road_bytes = archive.read(road)
                if len(road_bytes) > MAX_ROAD_BYTES or _member_sha(manifest, road) != _sha(road_bytes):
                    raise ExportError("road_hash_mismatch", "道路原件摘要与实际字节不一致", f"manifest.members.{road}")
                if manifest.get("roadSha256") != _sha(road_bytes):
                    raise ExportError("road_hash_mismatch", "清单道路摘要与实际字节不一致", "manifest.roadSha256")
                plan["roadSha256"] = _sha(road_bytes)
            elif manifest.get("roadSha256") is not None:
                raise ExportError("road_hash_mismatch", "清单声明了不存在的道路摘要", "manifest.roadSha256")
            return plan
    except BadZipFile as exc:
        raise ExportError("invalid_zip", "导入包不是有效 ZIP", "bundle") from exc

