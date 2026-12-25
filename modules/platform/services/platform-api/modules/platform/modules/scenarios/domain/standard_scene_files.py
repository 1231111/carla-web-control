"""Original standard scene files and explicit OpenDRIVE load admission."""
from __future__ import annotations

import hashlib
import json
import os
import re
from pathlib import Path
import tempfile
import uuid
from urllib.parse import quote
from xml.parsers import expat
from zipfile import BadZipFile, ZIP_STORED, ZipFile

from fastapi import APIRouter, HTTPException, Query, Request
from fastapi.responses import Response
from starlette.concurrency import run_in_threadpool

from modules.simulation.modules.live_engine.api.ports import engine_gateway as _port_live_engine_engine_gateway
EngineGatewayError = _port_live_engine_engine_gateway.EngineGatewayError
GatewayMapRejected = _port_live_engine_engine_gateway.GatewayMapRejected
GatewayOutcomeUnknown = _port_live_engine_engine_gateway.GatewayOutcomeUnknown
MAX_OPENDRIVE_EXECUTION_BYTES = _port_live_engine_engine_gateway.MAX_OPENDRIVE_EXECUTION_BYTES
MAX_SAFE_INTEGER = _port_live_engine_engine_gateway.MAX_SAFE_INTEGER

MAX_BYTES = 16 * 1024 * 1024
KINDS = {".xodr": "OpenDRIVE", ".xosc": "OpenSCENARIO"}


class OpenDriveTooLarge(ValueError):
    pass


def _uuid(value):
    try:
        return isinstance(value, str) and str(uuid.UUID(value)) == value
    except ValueError:
        return False


def _world_id(value):
    return (isinstance(value, str) and re.fullmatch(r"(?:0|[1-9][0-9]{0,19})", value)
            and int(value) < 2**64)


def _optional_id(value):
    return value is None or type(value) is int and 0 <= value <= MAX_SAFE_INTEGER


def _unique_keys(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("duplicate JSON member")
        result[key] = value
    return result


def _expected_gateway(value):
    if not isinstance(value, dict) or set(value) != {"gatewayId", "source", "sensors"} or not _uuid(value["gatewayId"]):
        return False
    source = value["source"]
    if (not isinstance(source, dict) or set(source) != {"worldId", "egoId", "cameraId"}
            or not _world_id(source["worldId"]) or not all(_optional_id(source[key]) for key in ("egoId", "cameraId"))):
        return False
    sensors = value["sensors"]
    if not isinstance(sensors, list) or len(sensors) > 32:
        return False
    kinds = set()
    for row in sensors:
        if (not isinstance(row, dict) or set(row) != {"kind", "sensorId", "parentId", "generation"}
                or not isinstance(row["kind"], str) or not 0 < len(row["kind"]) <= 64 or row["kind"] in kinds
                or not all(_optional_id(row[key]) for key in ("sensorId", "parentId", "generation"))):
            return False
        if row["sensorId"] is not None and (row["parentId"] != source["egoId"] or row["generation"] is None
                or row["kind"] == "camera" and row["sensorId"] != source["cameraId"]):
            return False
        kinds.add(row["kind"])
    return len(json.dumps(value, ensure_ascii=True)) <= 4096


def _load_receipt(value, sha256, request_id, expected_gateway=None):
    if (not isinstance(value, dict) or set(value) != {"requestId", "operationId", "sha256", "status", "code", "world"}
            or value["requestId"] != request_id or value["sha256"] != sha256
            or value["status"] not in ("pending", "running", "succeeded", "rejected", "unknown")
            or value["operationId"] is not None and (not isinstance(value["operationId"], str)
                or not (_uuid(value["operationId"]) or re.fullmatch(r"op-[0-9a-f]{10}", value["operationId"])))
            or value["code"] is not None and (not isinstance(value["code"], str) or not re.fullmatch(r"[a-z0-9_]{1,64}", value["code"]))):
        raise GatewayOutcomeUnknown()
    if value["status"] == "succeeded":
        world = value["world"]
        if (value["operationId"] is None or value["code"] is not None or not isinstance(world, dict)
                or set(world) != {"worldId", "mapName", "opendriveSha256"} or not _world_id(world["worldId"])
                or not isinstance(world["mapName"], str) or not 0 < len(world["mapName"]) <= 256
                or not isinstance(world["opendriveSha256"], str) or not re.fullmatch(r"[0-9a-f]{64}", world["opendriveSha256"])):
            raise GatewayOutcomeUnknown()
        if expected_gateway is not None and world["worldId"] == expected_gateway["source"]["worldId"]:
            raise GatewayOutcomeUnknown()
    elif value["world"] is not None or (value["status"] in ("pending", "running")
            and (value["operationId"] is None or value["code"] is not None)):
        raise GatewayOutcomeUnknown()
    return value


def inspect_xml(name: str, raw: bytes) -> dict:
    kind = KINDS.get(Path(name).suffix.lower())
    if not kind or len(name) > 200 or any(c in "/\\" or ord(c) < 32 for c in name):
        raise ValueError("请选择 .xosc 或 .xodr 文件")
    if not 0 < len(raw) <= MAX_BYTES:
        raise ValueError("文件须为 1 字节至 16 MiB")
    # Expat only visits element names/selected attributes. No external file,
    # network, entity declarations, or stylesheet is opened.
    parser = expat.ParserCreate(namespace_separator="}")
    path = []
    header = None
    counts = dict(roads=0, junctions=0, entities=0, stories=0)
    map_ref = None
    has_storyboard = False
    tags = 0

    def start(tag, attrs):
        nonlocal header, map_ref, has_storyboard, tags
        tags += 1
        if tags > 500_000 or len(path) >= 128:
            raise ValueError("XML 节点数量或嵌套深度超限")
        tag = tag.rsplit("}", 1)[-1]
        path.append(tag)
        if len(path) == 1 and tag != kind:
            raise ValueError(f"文件扩展名要求 XML 根节点为 {kind}")
        if len(path) == 2:
            if tag == ("header" if kind == "OpenDRIVE" else "FileHeader"):
                if header is not None:
                    raise ValueError("文件头重复")
                major, minor = attrs.get("revMajor", ""), attrs.get("revMinor", "")
                if not re.fullmatch(r"[0-9]{1,3}", major) or not re.fullmatch(r"[0-9]{1,3}", minor):
                    raise ValueError("文件头缺少有效的 revMajor / revMinor")
                header = f"{int(major)}.{int(minor)}"
            elif kind == "OpenDRIVE" and tag == "road":
                counts["roads"] += 1
            elif kind == "OpenDRIVE" and tag == "junction":
                counts["junctions"] += 1
            elif kind == "OpenSCENARIO" and tag == "Storyboard":
                has_storyboard = True
        elif len(path) == 3 and kind == "OpenSCENARIO":
            if path[1:] == ["Entities", "ScenarioObject"]:
                counts["entities"] += 1
            elif path[1:] == ["Storyboard", "Story"]:
                counts["stories"] += 1
            elif path[1:] == ["RoadNetwork", "LogicFile"]:
                map_ref = attrs.get("filepath", "")[:512]

    def reject_dtd(*_args):
        raise ValueError("场景文件不接受 DTD 或实体声明")

    parser.StartDoctypeDeclHandler = reject_dtd
    parser.EntityDeclHandler = reject_dtd
    parser.StartElementHandler = start
    parser.EndElementHandler = lambda tag: path.pop()
    try:
        parser.Parse(raw, True)
    except (expat.ExpatError, LookupError) as exc:
        raise ValueError(f"XML 解析失败：{exc}") from exc
    if not header:
        raise ValueError("缺少标准文件头")
    if kind == "OpenDRIVE" and not counts["roads"]:
        raise ValueError("路网文件至少需要一条 road")
    if kind == "OpenSCENARIO" and not has_storyboard:
        raise ValueError("场景文件缺少 Storyboard")
    return {"id": hashlib.sha256(raw).hexdigest(), "fileName": name, "format": kind,
            "revision": header, "bytes": len(raw), "mapReference": map_ref, **counts}


class StandardSceneFiles:
    """One atomic container per content hash, with a small separately readable manifest."""
    def __init__(self, directory: Path):
        self.directory = directory

    def save(self, name: str, raw: bytes) -> dict:
        summary = inspect_xml(name, raw)
        self.directory.mkdir(parents=True, exist_ok=True)
        path = self.directory / (summary["id"] + ".zip")
        if path.is_file():
            with ZipFile(path) as archive:
                return json.loads(archive.read("summary.json"))
        with tempfile.NamedTemporaryFile(dir=self.directory, suffix=".tmp", delete=False) as temp:
            tmp = Path(temp.name)
        try:
            with ZipFile(tmp, "w", compression=ZIP_STORED) as archive:
                archive.writestr("summary.json", json.dumps(summary, ensure_ascii=False))
                archive.writestr("original", raw)
            # Two workers importing identical bytes share the first complete
            # manifest, including the original name returned in both receipts.
            try:
                os.link(tmp, path)
            except FileExistsError:
                with ZipFile(path) as archive:
                    return json.loads(archive.read("summary.json"))
        finally:
            tmp.unlink(missing_ok=True)
        return summary

    def list(self):
        rows = []
        for path in sorted(self.directory.glob("*.zip"), key=lambda p: p.stat().st_mtime_ns, reverse=True):
            with ZipFile(path) as archive:
                rows.append(json.loads(archive.read("summary.json")))
        return rows

    def original(self, source_id: str):
        if not re.fullmatch(r"[0-9a-f]{64}", source_id):
            raise FileNotFoundError
        with ZipFile(self.directory / (source_id + ".zip")) as archive:
            summary = json.loads(archive.read("summary.json"))
            return summary["fileName"], archive.read("original")

    def open_drive_for_load(self, source_id):
        if not re.fullmatch(r"[0-9a-f]{64}", source_id):
            raise FileNotFoundError
        try:
            with ZipFile(self.directory / (source_id + ".zip")) as archive:
                with archive.open("summary.json") as stream:
                    encoded = stream.read(8193)
                if len(encoded) > 8192:
                    raise ValueError("场景源文件清单超限")
                summary = json.loads(encoded, object_pairs_hook=_unique_keys)
                if summary["format"] != "OpenDRIVE":
                    raise ValueError("仅 OpenDRIVE 源文件可以加载至 CARLA")
                info = archive.getinfo("original")
                if info.file_size > MAX_OPENDRIVE_EXECUTION_BYTES:
                    raise OpenDriveTooLarge("CARLA 加载仅支持最多 2 MiB 的 UTF-8 OpenDRIVE 文件")
                with archive.open(info) as stream:
                    raw = stream.read(MAX_OPENDRIVE_EXECUTION_BYTES + 1)
                if len(raw) > MAX_OPENDRIVE_EXECUTION_BYTES:
                    raise OpenDriveTooLarge("CARLA 加载仅支持最多 2 MiB 的 UTF-8 OpenDRIVE 文件")
            raw.decode("utf-8")
            if summary != inspect_xml(summary["fileName"], raw) or hashlib.sha256(raw).hexdigest() != source_id:
                raise ValueError("场景源文件不匹配已归档的 SHA-256 或清单")
            return raw
        except (BadZipFile, IndexError, KeyError, TypeError, UnicodeError) as exc:
            raise ValueError("场景源文件已损坏或内容非 UTF-8") from exc


def create_standard_scene_router(directory, ok, require_perm, audit, *, map_request=None, current_map_source=None):
    files = StandardSceneFiles(directory)
    router = APIRouter(prefix="/api/v1/scenarios/source-files")

    @router.get("")
    def list_sources():
        return ok({"files": files.list()})

    @router.post("")
    async def import_source(request: Request, name: str = Query(min_length=1, max_length=200)):
        actor = require_perm(request, "write")
        raw = bytearray()
        async for part in request.stream():
            if len(raw) + len(part) > MAX_BYTES:
                raise HTTPException(413, "场景文件超过 16 MiB")
            raw.extend(part)
        try:
            summary = await run_in_threadpool(files.save, name, bytes(raw))
        except ValueError as exc:
            raise HTTPException(400, str(exc)) from exc
        audit(actor, "import-source", "scenario", summary["id"], name)
        return ok(summary)

    @router.get("/{source_id}/original")
    def download(source_id: str):
        try:
            name, raw = files.original(source_id)
        except FileNotFoundError as exc:
            raise HTTPException(404, "找不到场景源文件") from exc
        return Response(raw, media_type="application/octet-stream", headers={
            "Content-Disposition": f"attachment; filename*=UTF-8''{quote(name, safe='')}",
            "X-Content-Type-Options": "nosniff",
        })

    async def engine_receipt(method, source_id, request_id, **kwargs):
        if map_request is None or current_map_source is None:
            raise HTTPException(503, "opendrive_gateway_unsupported")
        try:
            receipt = _load_receipt(await map_request(method, source_id, request_id, **kwargs), source_id,
                request_id, kwargs.get("expected_gateway"))
        except GatewayMapRejected as exc:
            raise HTTPException(exc.status, exc.reason) from None
        except GatewayOutcomeUnknown:
            if method == "POST":
                return {"requestId": request_id, "operationId": None, "sha256": source_id,
                        "status": "unknown", "code": "gateway_outcome_unknown", "world": None}
            raise HTTPException(502, "opendrive_invalid_gateway_receipt") from None
        except EngineGatewayError as exc:
            raise HTTPException(503, exc.reason) from None
        if receipt["status"] == "succeeded":
            try:
                current = await current_map_source()
            except EngineGatewayError:
                current = None
            if (not isinstance(current, dict) or current.get("worldId") != receipt["world"]["worldId"]
                    or kwargs.get("expected_gateway") and current.get("gatewayId") != kwargs["expected_gateway"]["gatewayId"]):
                return {**receipt, "status": "unknown", "code": "opendrive_world_unconfirmed", "world": None}
        return receipt

    @router.post("/{source_id}/load-opendrive")
    async def load_open_drive(source_id: str, request: Request):
        actor = require_perm(request, "write")
        raw = bytearray()
        async for part in request.stream():
            if len(raw) + len(part) > 8192:
                raise HTTPException(413, "OpenDRIVE 加载请求超限")
            raw.extend(part)
        try:
            body = json.loads(raw, object_pairs_hook=_unique_keys)
        except (ValueError, RecursionError) as exc:
            raise HTTPException(400, "OpenDRIVE 加载请求不是有效 JSON") from exc
        if (not isinstance(body, dict) or set(body) != {"requestId", "expectedGateway"}
                or not _uuid(body["requestId"]) or not _expected_gateway(body["expectedGateway"])):
            raise HTTPException(400, "需要有效的 requestId 与当前 CARLA 来源身份")
        try:
            original = await run_in_threadpool(files.open_drive_for_load, source_id)
        except FileNotFoundError as exc:
            raise HTTPException(404, "找不到场景源文件") from exc
        except OpenDriveTooLarge as exc:
            raise HTTPException(413, str(exc)) from exc
        except ValueError as exc:
            raise HTTPException(400, str(exc)) from exc
        result = await engine_receipt("POST", source_id, body["requestId"], body=original,
            expected_gateway=body["expectedGateway"])
        audit(actor, "load-opendrive", "scenario", source_id, f"{body['requestId']} {result['status']}")
        return ok(result)

    @router.get("/{source_id}/load-opendrive/{request_id}")
    async def open_drive_load_status(source_id: str, request_id: str, response: Response):
        if not re.fullmatch(r"[0-9a-f]{64}", source_id) or not _uuid(request_id):
            raise HTTPException(404, "opendrive_operation_not_found")
        response.headers["Cache-Control"] = "no-store"
        return ok(await engine_receipt("GET", source_id, request_id))

    return router
