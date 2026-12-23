"""Offline, bounded export-closure admission. Never proof of platform authority.

Formal execution must independently read the immutable platform version again.
This module neither imports CARLA nor persists or mutates a world.
"""
from __future__ import annotations

from io import BytesIO
import json
from pathlib import PurePosixPath
from typing import Any
from xml.etree import ElementTree as ET
from zipfile import BadZipFile, ZIP_STORED, ZipFile

from .export_contract import (EXPORT_CONTRACT, ExportError, MAX_MANIFEST_BYTES,
                              MAX_ROAD_BYTES, MAX_XOSC_BYTES, canonical_bytes,
                              digest_bytes, require_sha)
from .xosc_export import export_xosc
from .xosc_validation import validate_xosc

IMPORT_CONTRACT = "aw-hil.scene-import/1"
MAX_BUNDLE_BYTES = 8 * 1024 * 1024
MAX_MEMBERS = 3
CLOSURE_FIELDS = {"scenarioId", "scenarioVersionId", "sourceSnapshotSha256", "documentSha256",
                  "sceneDocument", "coordinateTransform", "assets", "generator", "frictionSemantics"}
MANIFEST_FIELDS = CLOSURE_FIELDS | {"contract", "closureSha256", "roadSha256", "members", "validation",
                                   "engineVerified", "productionAccepted"}


def _unique(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("duplicate JSON key")
        result[key] = value
    return result


def _json(raw: bytes):
    try:
        value = json.loads(raw.decode("utf-8"), object_pairs_hook=_unique)
        canonical_bytes(value)
    except (UnicodeError, ValueError, RecursionError, OverflowError) as exc:
        raise ExportError("invalid_manifest", "清单必须是唯一键、有限数值的UTF-8 JSON", "manifest.json") from exc
    if type(value) is not dict:
        raise ExportError("invalid_manifest", "清单必须是JSON对象", "manifest.json")
    return value


def _safe_member(name):
    if type(name) is not str or not name or "\\" in name or name.startswith("/") or ":" in name:
        raise ExportError("unsafe_member", "导入包成员须为相对POSIX路径", "zip")
    path = PurePosixPath(name)
    if any(part in ("", ".", "..") for part in path.parts) or str(path) != name:
        raise ExportError("unsafe_member", "导入包路径无效", "zip")
    return name


def _plan(raw: bytes, manifest: dict[str, Any], contents: dict[str, bytes]):
    if set(manifest) != MANIFEST_FIELDS or manifest.get("contract") != EXPORT_CONTRACT:
        raise ExportError("invalid_manifest", "清单缺少完整版本闭包或包含未登记字段", "manifest")
    if manifest["engineVerified"] is not False or manifest["productionAccepted"] is not False:
        raise ExportError("false_engine_claim", "离线导出不能声明引擎或生产验收通过", "manifest")
    closure = {key: manifest[key] for key in CLOSURE_FIELDS}
    if require_sha(manifest["closureSha256"], "manifest.closureSha256") != digest_bytes(canonical_bytes(closure)):
        raise ExportError("closure_hash_mismatch", "场景身份与完整证据闭包摘要不一致", "manifest.closureSha256")
    document = manifest["sceneDocument"]
    if (type(document) is not dict or require_sha(manifest["documentSha256"], "manifest.documentSha256")
            != digest_bytes(canonical_bytes(document))):
        raise ExportError("document_hash_mismatch", "原始制作文档摘要与清单不一致", "manifest.sceneDocument")
    members = manifest["members"]
    expected_members = set(contents) - {"manifest.json"}
    if type(members) is not dict or set(members) != expected_members:
        raise ExportError("invalid_manifest", "成员摘要必须与ZIP成员完全一致", "manifest.members")
    for name in expected_members:
        if require_sha(members[name], "manifest.members." + name) != digest_bytes(contents[name]):
            raise ExportError("member_hash_mismatch", "文件摘要与实际字节不一致", "manifest.members." + name)
    roads = [name for name in expected_members if name != "scene.xosc"]
    if len(roads) > 1 or any(not name.endswith(".xodr") for name in roads):
        raise ExportError("unexpected_member", "最多附带一个XODR道路原件", "zip")
    if roads:
        if require_sha(manifest["roadSha256"], "manifest.roadSha256") != digest_bytes(contents[roads[0]]):
            raise ExportError("road_hash_mismatch", "道路原件摘要不一致", "manifest.roadSha256")
    elif manifest["roadSha256"] is not None:
        raise ExportError("road_hash_mismatch", "清单声明了不存在的道路原件", "manifest.roadSha256")
    validation = validate_xosc(raw)
    if not validation["structuralPassed"] or validation["xsdPassed"] is not True:
        raise ExportError("xosc_rejected", "标准场景未通过结构及完整XSD门禁", "scene.xosc")
    root = ET.fromstring(raw)
    header = root.find("FileHeader")
    identity = (f"scenario={manifest['scenarioId']};version={manifest['scenarioVersionId']};"
                f"documentSha256={manifest['documentSha256']};closureSha256={manifest['closureSha256']}")
    if header is None or identity not in header.get("description", ""):
        raise ExportError("identity_mismatch", "场景、版本及闭包身份与XOSC不一致", "scene.xosc/FileHeader")
    assets = manifest["assets"]
    if type(assets) is not list or not assets:
        raise ExportError("invalid_manifest", "缺少Actor资产闭包", "manifest.assets")
    asset_documents, closures = {}, {}
    row_fields = {"actorId", "assetId", "version", "blueprintId", "assetDocument", "assetSha256",
                  "sourceSha256", "frameDeclaration"}
    for index, row in enumerate(assets):
        if type(row) is not dict or not row_fields <= row.keys() or set(row) - row_fields - {"productionBundle", "dynamics"}:
            raise ExportError("missing_asset_closure", "资产目录、原件、坐标或动力学闭包字段不完整", f"manifest.assets[{index}]")
        aid = row["actorId"]
        if type(aid) is not str or aid in asset_documents or type(row["assetDocument"]) is not dict:
            raise ExportError("asset_closure_mismatch", "Actor编号重复或资产目录无效", f"manifest.assets[{index}]")
        config = row["assetDocument"]
        if config.get("assetId") != row["assetId"] or config.get("version") != row["version"] or config.get("blueprintId") != row["blueprintId"]:
            raise ExportError("asset_identity_mismatch", "资产清单与目录版本身份不符", f"manifest.assets[{index}]")
        asset_documents[aid] = config
        closures[aid] = {key: row[key] for key in ("assetSha256", "sourceSha256", "frameDeclaration", "productionBundle", "dynamics") if key in row}
    generator = manifest["generator"]
    if type(generator) is not dict or set(generator) != {"version", "generatedAt", "xsdSha256"}:
        raise ExportError("invalid_generator", "生成器版本、时刻及XSD摘要不完整", "manifest.generator")
    road = document.get("road")
    if type(road) is not dict:
        raise ExportError("missing_road", "制作文档缺道路绑定", "manifest.sceneDocument.road")
    # Recompile from the complete retained closure and compare all semantics and
    # evidence. This does not authenticate that closure against a live platform.
    payload = {"scenarioId": manifest["scenarioId"], "scenarioVersionId": manifest["scenarioVersionId"],
               "sourceSnapshotSha256": manifest["sourceSnapshotSha256"], "authoritative": True,
               "document": document, "documentSha256": manifest["documentSha256"], "assets": asset_documents,
               "assetClosures": closures, "road": {**road, "path": roads[0] if roads else "road.xodr"},
               "generatedAt": generator["generatedAt"]}
    if roads:
        payload["roadBytes"] = contents[roads[0]].hex()
    expected_raw, expected_manifest = export_xosc(payload)
    if expected_raw != raw or canonical_bytes(expected_manifest) != canonical_bytes(manifest):
        raise ExportError("export_closure_mismatch", "XOSC执行语义或分级校验证据与完整闭包不一致", "manifest")
    return {"contract": IMPORT_CONTRACT, "status": "validated-offline", "engineVerified": False,
            "authorityVerified": False, "productionAccepted": False,
            "scenarioId": manifest["scenarioId"], "scenarioVersionId": manifest["scenarioVersionId"],
            "sourceSnapshotSha256": manifest["sourceSnapshotSha256"], "documentSha256": manifest["documentSha256"],
            "closureSha256": manifest["closureSha256"], "xoscSha256": digest_bytes(raw),
            "roadPath": roads[0] if roads else root.find("RoadNetwork/LogicFile").get("filepath"),
            **({"roadSha256": manifest["roadSha256"]} if roads else {}),
            "actors": [{key: row[key] for key in ("actorId", "assetId", "version", "blueprintId", "sourceSha256", "assetSha256")}
                       for row in assets], "validation": validation}


def validate_import_bundle(bundle: bytes):
    if type(bundle) is not bytes or not 0 < len(bundle) <= MAX_BUNDLE_BYTES:
        raise ExportError("bundle_size_limit", "导入包为空或超过8MiB", "bundle")
    try:
        with ZipFile(BytesIO(bundle)) as archive:
            infos = archive.infolist()
            if len(infos) > MAX_MEMBERS or any(info.compress_type != ZIP_STORED for info in infos):
                raise ExportError("invalid_zip", "成员数量或压缩方式不符合契约", "zip")
            names = [_safe_member(info.filename) for info in infos]
            if len(set(names)) != len(names):
                raise ExportError("duplicate_member", "成员名称重复", "zip")
            if not {"scene.xosc", "manifest.json"} <= set(names):
                raise ExportError("missing_member", "缺少scene.xosc或manifest.json", "zip")
            contents = {}
            for info in infos:
                limit = MAX_MANIFEST_BYTES if info.filename == "manifest.json" else MAX_XOSC_BYTES if info.filename == "scene.xosc" else MAX_ROAD_BYTES
                if info.file_size <= 0 or info.file_size > limit or info.flag_bits & 1:
                    raise ExportError("member_size_limit", "成员为空、超限或加密，不能读取", info.filename)
                with archive.open(info) as member:
                    value = member.read(limit + 1)
                if len(value) != info.file_size or len(value) > limit:
                    raise ExportError("member_size_limit", "成员长度不一致或超过约定上限", info.filename)
                contents[info.filename] = value
            return _plan(contents["scene.xosc"], _json(contents["manifest.json"]), contents)
    except (BadZipFile, EOFError, RuntimeError, OSError) as exc:
        raise ExportError("invalid_zip", "导入包不是有效的未加密ZIP", "bundle") from exc
