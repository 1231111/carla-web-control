"""Strict aw-hil.scene-export/1 input and deterministic manifest helpers."""
from __future__ import annotations

from dataclasses import dataclass
from hashlib import sha256
import json
import math
import re
from typing import Any

EXPORT_CONTRACT = "aw-hil.scene-export/1"
SHA_RE = re.compile(r"^[0-9a-f]{64}$")
MAX_XOSC_BYTES = 2 * 1024 * 1024
MAX_ROAD_BYTES = 2 * 1024 * 1024
MAX_MANIFEST_BYTES = 256 * 1024


class ExportError(ValueError):
    def __init__(self, code: str, message: str, path: str = "", category: str = "non-retryable", *, status: int = 422):
        super().__init__(message)
        self.code, self.path, self.category = code, path, category
        self.status = status

    def as_dict(self) -> dict[str, Any]:
        return {"code": self.code, "category": self.category, "documentPath": self.path,
                "messageZh": str(self)}


def canonical_bytes(value: Any) -> bytes:
    try:
        return json.dumps(value, ensure_ascii=False, allow_nan=False, sort_keys=True,
                          separators=(",", ":")).encode("utf-8")
    except (TypeError, ValueError) as exc:
        raise ExportError("invalid_json", "导出数据不是有限 JSON", category="non-retryable") from exc


def digest_bytes(value: bytes) -> str:
    return sha256(value).hexdigest()


def require_sha(value: Any, path: str) -> str:
    if not isinstance(value, str) or not SHA_RE.fullmatch(value):
        raise ExportError("invalid_sha256", "必须提供小写 SHA-256 摘要", path)
    return value


def finite(value: Any, path: str) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
        raise ExportError("invalid_number", "必须为有限数字", path)
    return float(value)


def safe_relative(path: Any, field: str = "road.path") -> str:
    if not isinstance(path, str) or not path or len(path) > 240 or "\\" in path:
        raise ExportError("unsafe_path", "道路路径必须是安全的相对 POSIX 路径", field)
    parts = path.split("/")
    if any(not part or part in (".", "..") for part in parts) or path.startswith("/") or ":" in path:
        raise ExportError("unsafe_path", "道路路径不能包含绝对路径、父目录或协议", field)
    if path.startswith(("http:", "https:", "file:")):
        raise ExportError("unsafe_path", "道路路径不能访问网络或本地协议", field)
    return path


@dataclass(frozen=True)
class ExportInput:
    scenario_id: str
    version_id: str
    document: dict[str, Any]
    document_sha256: str
    assets: dict[str, dict[str, Any]]
    road_bytes: bytes | None
    road_path: str
    source_snapshot_sha256: str
    asset_closures: dict[str, dict[str, Any]]


def parse_input(payload: Any) -> ExportInput:
    if not isinstance(payload, dict):
        raise ExportError("invalid_request", "导出请求必须是对象")
    if payload.get("authoritative") is not True:
        raise ExportError("authoritative_resolution_required", "导出编译器只接受服务端已读回的不可变版本，不接收客户端草稿")
    source_sha = require_sha(payload.get("sourceSnapshotSha256"), "sourceSnapshotSha256")
    closures = payload.get("assetClosures")
    if type(closures) is not dict:
        raise ExportError("missing_asset_closure", "缺少服务端精确资产及动力学闭包", "assetClosures")
    scenario_id = payload.get("scenarioId")
    version_id = payload.get("scenarioVersionId")
    if not isinstance(scenario_id, str) or not scenario_id.strip():
        raise ExportError("missing_identity", "缺少主平台场景编号", "scenarioId")
    if not isinstance(version_id, str) or not version_id.strip():
        raise ExportError("missing_identity", "缺少不可变场景版本编号", "scenarioVersionId")
    document = payload.get("document")
    if not isinstance(document, dict):
        raise ExportError("missing_document", "导出必须携带结构化制作文档", "document")
    document_sha = require_sha(payload.get("documentSha256"), "documentSha256")
    if digest_bytes(canonical_bytes(document)) != document_sha:
        raise ExportError("document_hash_mismatch", "制作文档摘要与内容不一致", "documentSha256")
    assets = payload.get("assets")
    if not isinstance(assets, dict):
        raise ExportError("missing_assets", "必须提供精确资产版本导出目录", "assets")
    road = payload.get("road")
    if not isinstance(road, dict):
        raise ExportError("missing_road", "必须提供道路导出绑定", "road")
    road_sha = road.get("fileSha256")
    source = road.get("source")
    road_path = safe_relative(road.get("path", "road.xodr"))
    raw = payload.get("roadBytes")
    if source == "opendrive":
        require_sha(road_sha, "road.fileSha256")
        if not isinstance(raw, str):
            raise ExportError("missing_road_bytes", "OpenDRIVE 导出必须携带已读取原件字节", "roadBytes")
        try:
            road_bytes = bytes.fromhex(raw)
        except ValueError as exc:
            raise ExportError("invalid_road_bytes", "道路原件必须使用十六进制字节封装", "roadBytes") from exc
        if len(road_bytes) == 0 or len(road_bytes) > MAX_ROAD_BYTES:
            raise ExportError("road_size_limit", "道路原件超过 2 MiB 或为空", "roadBytes")
        if digest_bytes(road_bytes) != road_sha:
            raise ExportError("road_hash_mismatch", "道路原件摘要与绑定不一致", "road.fileSha256")
    elif source == "carla-map":
        raise ExportError("missing_road_original", "内置地图缺少可独立复读的权威道路原件，不能导出缺件场景包", "road.mapName", status=409)
    else:
        raise ExportError("invalid_road_source", "道路来源不受支持", "road.source")
    if {k: v for k, v in road.items() if k != "path"} != document.get("road"):
        raise ExportError("road_binding_mismatch", "道路导出绑定与权威制作文档不一致", "road")
    return ExportInput(scenario_id, version_id, document, document_sha, assets, road_bytes,
                       road_path, source_sha, closures)


def error_response(error: ExportError) -> dict[str, Any]:
    return {"contract": EXPORT_CONTRACT, "code": error.code, "category": error.category,
            "documentPath": error.path, "messageZh": str(error)}
