"""Bounded, offline open-source tool adapters for the scene editor."""
from __future__ import annotations

import asyncio
import base64
import hashlib
from importlib import metadata
import json
import math
import os
from pathlib import Path
import shutil
import struct
import subprocess
import tempfile
import threading

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import JSONResponse

from . import blender_pipeline
from .roadgen_validate import configuration, RoadgenUnavailable

MAX_SOURCE_BYTES = 16 * 1024 * 1024
MAX_OUTPUT_BYTES = 32 * 1024 * 1024
MAX_REPORT_BYTES = 1024 * 1024
BLENDER_VERSION = "4.5.18"
KINDS = {"obstacle", "vehicle", "pedestrian", "traffic-light"}
_CONVERSION_SLOT = threading.Lock()


def _tool(identifier, name, version, license, status, detail):
    return dict(id=identifier, name=name, version=version, license=license,
                status=status, detail=detail)


def _version(executable):
    result = subprocess.run([str(executable), "--version"], capture_output=True,
                            text=True, encoding="utf-8", errors="replace", timeout=5, check=False)
    lines = result.stdout.splitlines()
    if result.returncode or not lines:
        raise ValueError("无法读取工具版本")
    return lines[0][:160]


def _roadgen_status():
    if not os.environ.get("SCENE_EDITOR_ROADGEN_HOME"):
        return _tool("roadgen", "roadgen", "0.47.3-dev.3", "Apache-2.0", "not-configured",
                     "未配置道路生成工具目录")
    try:
        home, lock = configuration()
        required = {"wheel/" + lock["wheel"]["file"]: lock["wheel"]["sha256"], **lock["runtimeFiles"]}
        required.update({"xsd/" + item["file"]: item["sha256"] for item in lock["xsd"]})
        for name, digest in required.items():
            path = home / name
            if (not path.is_file() or path.is_symlink() or path.resolve() != path
                    or hashlib.sha256(path.read_bytes()).hexdigest() != digest):
                raise ValueError("工具文件不完整或与固定版本摘要不符")
        if not shutil.which("node"):
            raise ValueError("未找到 Node.js")
        return _tool("roadgen", "roadgen", lock["roadgenRuntime"], lock["roadgenLicense"],
                     "ready", "工具、Pyodide 与 ASAM 校验文件摘要已核验")
    except (OSError, ValueError, KeyError, RoadgenUnavailable):
        return _tool("roadgen", "roadgen", "0.47.3-dev.3", "Apache-2.0", "unavailable",
                     "道路工具安装不完整或版本不符")


def _blender_status():
    configured = os.environ.get("SCENE_EDITOR_BLENDER", "")
    if not configured:
        return _tool("blender", "Blender", BLENDER_VERSION, "GPL-3.0-or-later", "not-configured",
                     "未配置 Blender 可执行文件")
    try:
        path = Path(configured)
        if not path.is_file():
            raise ValueError("未找到 Blender")
        first = _version(path)
        if not first.startswith("Blender " + BLENDER_VERSION + " ") and first != "Blender " + BLENDER_VERSION:
            raise ValueError("Blender 版本不符")
        return _tool("blender", "Blender", BLENDER_VERSION, "GPL-3.0-or-later", "ready",
                     "已核对 Blender 版本，可处理上传的自包含 GLB")
    except (OSError, ValueError, subprocess.SubprocessError):
        return _tool("blender", "Blender", BLENDER_VERSION, "GPL-3.0-or-later", "unavailable",
                     "Blender 不可执行或版本不符，需要 4.5.18 LTS")


def tools_status():
    try:
        version = metadata.version("scenariogeneration")
        generator = _tool("scenariogeneration", "scenariogeneration", version, "MPL-2.0", "ready",
                          "标准文件生成库已安装，当前导出范围以接口契约为准")
    except metadata.PackageNotFoundError:
        generator = _tool("scenariogeneration", "scenariogeneration", "0.16.7", "MPL-2.0", "unavailable",
                          "未安装标准文件生成库")
    configured = os.environ.get("ESMINI_BIN", "")
    if configured:
        executable = shutil.which(configured) or (configured if Path(configured).is_file() else None)
        validator = _tool("esmini", "esmini", None, "MPL-2.0", "ready" if executable else "unavailable",
                          "已配置离线校验程序，实际校验结果须逐场景核对" if executable else "未找到已配置的校验程序")
    else:
        validator = _tool("esmini", "esmini", None, "MPL-2.0", "not-configured", "未配置离线标准场景校验器")
    return [_roadgen_status(), _blender_status(), generator, validator]


def validate_glb(raw, limit=MAX_SOURCE_BYTES):
    """Reject external buffers and textures before invoking an importer."""
    if not 12 <= len(raw) <= limit:
        raise ValueError("GLB 文件大小无效")
    if raw[:4] != b"glTF" or struct.unpack_from("<II", raw, 4) != (2, len(raw)):
        raise ValueError("只接受完整 glTF 2.0 binary 文件")
    offset, document, chunks = 12, None, 0
    while offset < len(raw):
        if offset + 8 > len(raw):
            raise ValueError("GLB 数据块不完整")
        size, kind = struct.unpack_from("<II", raw, offset)
        offset += 8
        if size % 4 or offset + size > len(raw):
            raise ValueError("GLB 数据块长度无效")
        if kind == 0x4E4F534A:
            if document is not None or chunks != 0:
                raise ValueError("GLB JSON 数据块重复或位置无效")
            document = json.loads(bytes(raw[offset:offset+size]).decode("utf-8"))
        offset += size
        chunks += 1
    if (not isinstance(document, dict) or not isinstance(document.get("asset"), dict)
            or document["asset"].get("version") != "2.0"):
        raise ValueError("GLB 缺少 glTF 2.0 说明")
    if not document.get("meshes"):
        raise ValueError("GLB 不包含模型网格")
    for collection in ("buffers", "images"):
        values = document.get(collection, [])
        if not isinstance(values, list):
            raise ValueError("GLB 资源表无效")
        for item in values:
            if not isinstance(item, dict):
                raise ValueError("GLB 资源表无效")
            uri = item.get("uri")
            if uri is not None and (not isinstance(uri, str) or not uri.startswith("data:")):
                raise ValueError("模型必须自包含，禁止引用外部缓冲区或纹理")
    return document


def convert_glb(raw, kind):
    validate_glb(raw)
    with tempfile.TemporaryDirectory(prefix="aw-hil-blender-") as temporary:
        directory = Path(temporary)
        source, output, report_file = (directory / name for name in ("source.glb", "candidate.glb", "report.json"))
        source.write_bytes(raw)
        blender_pipeline.export(kind, str(source), str(output), str(report_file))
        if (not output.is_file() or output.is_symlink() or output.stat().st_size > MAX_OUTPUT_BYTES
                or not report_file.is_file() or report_file.is_symlink() or report_file.stat().st_size > MAX_REPORT_BYTES):
            raise ValueError("Blender 未输出完整的有界模型与报告")
        result = output.read_bytes()
        validate_glb(result, MAX_OUTPUT_BYTES)
        report = json.loads(report_file.read_text(encoding="utf-8"))
        source_digest, output_digest = hashlib.sha256(raw).hexdigest(), hashlib.sha256(result).hexdigest()
        if (report.get("kind") != kind or report.get("sourceSha256") != source_digest
                or report.get("outputSha256") != output_digest or report.get("productionAccepted") is not False
                or report.get("engineVerified") is not False or str(report.get("blender", "")).split()[:1] != [BLENDER_VERSION]):
            raise ValueError("Blender 报告与实际文件或固定工具版本不一致")
        dimensions, collision = report.get("dimensions"), report.get("collision")
        if (not isinstance(dimensions, dict) or not all(type(dimensions.get(k)) in (int, float)
                and math.isfinite(dimensions[k]) and dimensions[k] > 0 for k in ("lengthM", "widthM", "heightM"))
                or not isinstance(collision, dict) or collision.get("shape") != "box" or collision.get("dimensions") != dimensions
                or not isinstance(collision.get("center"), dict) or not all(type(collision["center"].get(k)) in (int, float)
                and math.isfinite(collision["center"][k]) for k in ("x", "y", "z"))):
            raise ValueError("Blender 几何或碰撞候选报告无效")
        # Server-local paths have no role in the browser contract.
        safe_report = {key: report[key] for key in ("kind", "sourceSha256", "outputSha256", "dimensions", "collision",
                                                   "meshCount", "materials", "blender", "productionAccepted", "engineVerified")}
        return {"glbBase64": base64.b64encode(result).decode("ascii"), "sha256": output_digest,
                "sourceSha256": source_digest, "bytes": len(result), "report": safe_report}


def create_tool_router():
    router = APIRouter(prefix="/api/v1/scene-editor/tools")

    def failure(status, message):
        return JSONResponse(status_code=status, content={"code": status, "message": message, "data": None})

    @router.get("")
    async def tools():
        return {"code": 0, "message": "成功", "data": {"tools": await asyncio.to_thread(tools_status)}}

    @router.post("/blender/convert")
    async def convert(request: Request, kind: str = "obstacle"):
        if (kind not in KINDS or any(key != "kind" for key in request.query_params)
                or len(request.query_params.getlist("kind")) > 1):
            return failure(400, "请选择支持的模型分类，禁止传入本机路径")
        if request.headers.getlist("content-type") != ["model/gltf-binary"] or "content-encoding" in request.headers:
            return failure(415, "请上传未压缩的 model/gltf-binary 原件")
        if not _CONVERSION_SLOT.acquire(blocking=False):
            return failure(503, "Blender 正在处理另一份模型，请等待完成")
        future = None

        def complete(task):
            _CONVERSION_SLOT.release()
            if not task.cancelled():
                task.exception()

        try:
            body = bytearray()
            async with asyncio.timeout(30):
                async for part in request.stream():
                    if len(body) + len(part) > MAX_SOURCE_BYTES:
                        raise HTTPException(413, "模型原件不能超过 16 MiB")
                    body.extend(part)
            validate_glb(body)
            # Keep the physical Blender task alive if the HTTP caller disconnects.
            # The admission slot is released only when this worker completes.
            future = asyncio.create_task(asyncio.to_thread(convert_glb, body, kind))
            future.add_done_callback(complete)
            async with asyncio.timeout(350):
                result = await asyncio.shield(future)
            return {"code": 0, "message": "Blender 候选已生成，尚未登记或进行引擎验证", "data": result}
        except HTTPException as exc:
            return failure(exc.status_code, str(exc.detail))
        except blender_pipeline.BlenderUnavailable as exc:
            return failure(501, str(exc))
        except (TimeoutError, subprocess.TimeoutExpired):
            return failure(504, "Blender 处理超时，未确认候选")
        except OSError:
            return failure(422, "模型或工具文件读取失败，候选未确认")
        except (ValueError, KeyError, TypeError, AttributeError, RecursionError) as exc:
            return failure(422, "模型或工具输出校验失败：" + str(exc)[:400])
        finally:
            if future is None:
                _CONVERSION_SLOT.release()

    return router
