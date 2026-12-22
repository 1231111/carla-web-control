"""Bounded, offline open-source tool adapters for the scene editor."""
from __future__ import annotations

import asyncio
import hashlib
from importlib import metadata
import json
import os
from pathlib import Path
import shutil
import struct
import subprocess

from fastapi import APIRouter
from fastapi.responses import JSONResponse

from . import blender_pipeline
from .roadgen_validate import configuration, RoadgenUnavailable

MAX_SOURCE_BYTES = 16 * 1024 * 1024
BLENDER_VERSION = "4.5.18"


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
        path = blender_pipeline.blender_executable()
        first = _version(path)
        if not first.startswith("Blender " + BLENDER_VERSION + " ") and first != "Blender " + BLENDER_VERSION:
            raise ValueError("Blender 版本不符")
        return _tool("blender", "Blender", BLENDER_VERSION, "GPL-3.0-or-later", "ready",
                     "工具摘要及版本已核验；车辆、行人和灯使用已审核配置制作完整候选包")
    except (OSError, ValueError, subprocess.SubprocessError, blender_pipeline.BlenderUnavailable):
        return _tool("blender", "Blender", BLENDER_VERSION, "GPL-3.0-or-later", "unavailable",
                     "Blender 不可执行或摘要/版本不符，需要锁定的 4.5.18 LTS")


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


def create_tool_router():
    router = APIRouter(prefix="/api/v1/scene-editor/tools")

    @router.get("")
    async def tools():
        return {"code": 0, "message": "成功", "data": {"tools": await asyncio.to_thread(tools_status)}}

    @router.post("/blender/convert")
    async def convert():
        # The old GLB-only prototype cannot preserve the audited profile and
        # complete production bundle. Never invoke a second, weaker pipeline.
        return JSONResponse(status_code=410, content={
            "code": 410, "status": "unsupported", "data": None,
            "message": "通用 GLB 转换入口已停用。请在资产制作中选择已审核配置，生成完整候选包后登记。",
            "workflow": {
                "profiles": "/api/v1/scene-editor/blender/profiles",
                "process": "/api/v1/scene-editor/blender/process",
                "assets": "/api/v1/scene-editor/assets",
            },
            "engineVerified": False, "productionAccepted": False,
        })

    return router
