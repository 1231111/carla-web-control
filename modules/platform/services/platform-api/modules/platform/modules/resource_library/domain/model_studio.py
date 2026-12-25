# -*- coding: utf-8 -*-
"""模型工作室（Model Studio）——建模草稿 → 资产包 → 自动校验 → 人工签核 → 发布 → 场景绑定 → CARLA 导入。

这是「从 0 建模」的权威后端：
  * A 路线（blender）：Blender 插件产出 .blend 与 manifest，平台只认后端复核结果；
  * B 路线（parametric）：Web 参数规格 JSON 为唯一数据源，后端调用 Blender headless 生成资产包；
  * 两条路线最终收敛到同一状态机与同一份不可变资产包。

设计约束（见任务书）：
  * 状态机固定，不允许绕过；
  * 所有写接口带幂等键（Idempotency-Key）与乐观锁（expectedRevision）；
  * 校验门禁任意硬项失败都不允许签核/发布；
  * 已发布版本不可原地修改；
  * engineVerified 只能来自 CARLA 真实回读，当前环境不具备时一律 import_blocked。
"""
from __future__ import annotations

import copy
import functools
import hashlib
import json
import os
import re
import shutil
import subprocess
import tempfile
import threading
import time
import uuid
from datetime import datetime, timezone
from pathlib import Path
from modules._shared.locations import SERVICE_DIR

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import JSONResponse

# ---------------------------------------------------------------------------
# 目录 / 状态机
# ---------------------------------------------------------------------------

MODEL_TYPES = ("pedestrian", "vehicle", "traffic_light", "building", "obstacle")
SOURCE_ROUTES = ("blender", "parametric")
TYPE_LABELS = {
    "pedestrian": "人（行人）",
    "vehicle": "车",
    "traffic_light": "交通灯",
    "building": "建筑",
    "obstacle": "障碍物",
}

# 模型状态（冻结）
S_DRAFT = "draft"
S_EDITING = "editing"
S_SUBMITTED = "submitted"
S_VALIDATING = "validating"
S_VALIDATION_FAILED = "validation_failed"
S_READY_REVIEW = "ready_for_review"
S_APPROVED = "approved"
S_REJECTED = "rejected"
S_PUBLISHED = "published"
S_IMPORTING = "importing"
S_ENGINE_VERIFIED = "engine_verified"
S_IMPORT_FAILED = "import_failed"

STATES = (
    S_DRAFT, S_EDITING, S_SUBMITTED, S_VALIDATING, S_VALIDATION_FAILED,
    S_READY_REVIEW, S_APPROVED, S_REJECTED, S_PUBLISHED, S_IMPORTING,
    S_ENGINE_VERIFIED, S_IMPORT_FAILED,
)
STATE_LABELS = {
    S_DRAFT: "草稿", S_EDITING: "草稿（编辑中）", S_SUBMITTED: "已提交",
    S_VALIDATING: "校验中", S_VALIDATION_FAILED: "校验未通过",
    S_READY_REVIEW: "待签核", S_APPROVED: "已签核（待发布）",
    S_REJECTED: "已驳回", S_PUBLISHED: "已发布",
    S_IMPORTING: "导入中", S_ENGINE_VERIFIED: "引擎已验证",
    S_IMPORT_FAILED: "导入失败",
}
NEXT_STATES = {
    S_DRAFT: {S_EDITING, S_SUBMITTED},
    S_EDITING: {S_EDITING, S_SUBMITTED},
    S_SUBMITTED: {S_VALIDATING},
    S_VALIDATING: {S_VALIDATION_FAILED, S_READY_REVIEW},
    S_VALIDATION_FAILED: {S_EDITING},
    S_READY_REVIEW: {S_APPROVED, S_REJECTED},
    S_REJECTED: {S_EDITING},
    S_APPROVED: {S_PUBLISHED},
    S_PUBLISHED: {S_IMPORTING},
    S_IMPORTING: {S_ENGINE_VERIFIED, S_IMPORT_FAILED},
    S_IMPORT_FAILED: {S_IMPORTING, S_PUBLISHED},
    S_ENGINE_VERIFIED: set(),
}
# 允许修改草稿（spec / 名称 / 草稿文件）的状态
EDITABLE_STATES = {S_DRAFT, S_EDITING, S_VALIDATION_FAILED, S_REJECTED}
# 允许提交校验的状态
SUBMITTABLE_STATES = {S_DRAFT, S_EDITING, S_VALIDATION_FAILED, S_REJECTED}

SCHEMA_VERSION = "aw-hil.model-package/1"
ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.:-]{1,63}$")
SHA_RE = re.compile(r"^[0-9a-f]{64}$")
IDEM_RE = re.compile(r"^[A-Za-z0-9_.:-]{8,128}$")


def utcnow() -> str:
    return datetime.now(timezone.utc).isoformat()


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def canonical_json(value) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


# ---------------------------------------------------------------------------
# B 路线：参数化规格（唯一数据源）。每个参数必须有 unit / range / default / 说明来源。
# ---------------------------------------------------------------------------

def _p(key, label, unit, default, *, lo=None, hi=None, options=None, note=""):
    item = {"key": key, "label": label, "unit": unit, "default": default, "note": note}
    if lo is not None:
        item["min"] = lo
    if hi is not None:
        item["max"] = hi
    if options is not None:
        item["options"] = options
    return item


PARAM_SPECS = {
    "pedestrian": [
        _p("height", "身高", "m", 1.72, lo=1.20, hi=2.10, note="站立姿态头顶到脚底"),
        _p("build", "体型系数", "ratio", 1.0, lo=0.60, hi=1.60, note="1.0 为匀称体型"),
        _p("headRatio", "头身高比", "ratio", 0.135, lo=0.10, hi=0.18, note="头高 / 身高"),
        _p("shoulderWidth", "肩宽", "m", 0.42, lo=0.30, hi=0.55),
        _p("armLength", "臂长", "m", 0.62, lo=0.50, hi=0.85),
        _p("legLength", "腿长", "m", 0.86, lo=0.60, hi=1.05),
        _p("clothColor", "衣服颜色", "hex", "#3b82f6", note="sRGB 十六进制"),
        _p("clothMaterial", "衣服材质", "enum", "cotton", options=["cotton", "nylon", "leather"]),
        _p("animation", "动画", "enum", "walk", options=["idle", "walk", "run"]),
    ],
    "vehicle": [
        _p("length", "车长", "m", 4.60, lo=3.20, hi=6.00),
        _p("width", "车宽", "m", 1.86, lo=1.40, hi=2.40),
        _p("height", "车高", "m", 1.48, lo=1.10, hi=2.20),
        _p("wheelbase", "轴距", "m", 2.78, lo=2.00, hi=3.80, note="前后轴中心距"),
        _p("frontTrack", "前轮距", "m", 1.58, lo=1.20, hi=2.10),
        _p("rearTrack", "后轮距", "m", 1.58, lo=1.20, hi=2.10),
        _p("wheelRadius", "轮半径", "m", 0.34, lo=0.24, hi=0.55),
        _p("wheelWidth", "轮宽", "m", 0.22, lo=0.14, hi=0.35),
        _p("bodyColor", "车身颜色", "hex", "#2563eb"),
        _p("bodyMaterial", "车身材质", "enum", "paint", options=["paint", "matte", "metal"]),
        _p("lampStyle", "车灯样式", "enum", "led", options=["led", "halogen", "matrix"]),
        _p("spoiler", "尾翼", "bool", False),
    ],
    "traffic_light": [
        _p("poleHeight", "灯杆高度", "m", 4.20, lo=2.50, hi=8.00),
        _p("armLength", "横臂长度", "m", 2.80, lo=0.00, hi=8.00),
        _p("headCount", "灯头数量", "count", 1, lo=1, hi=4),
        _p("lensDiameter", "灯面直径", "m", 0.30, lo=0.18, hi=0.45),
        _p("mountDir", "安装朝向", "enum", "right", options=["right", "left", "front"]),
        _p("phaseTemplate", "相位模板", "enum", "standard_3phase", options=["standard_3phase", "pedestrian_bridge", "flash"]),
    ],
    "building": [
        _p("length", "长", "m", 12.0, lo=2.0, hi=120.0),
        _p("width", "宽", "m", 9.0, lo=2.0, hi=120.0),
        _p("height", "高", "m", 15.0, lo=2.5, hi=120.0),
        _p("floors", "层数", "count", 5, lo=1, hi=40),
        _p("wallMaterial", "墙面材质", "enum", "concrete", options=["concrete", "brick", "glass", "panel"]),
        _p("openings", "门窗部件", "bool", True),
        _p("collisionLevel", "碰撞简化等级", "enum", "box", options=["box", "hull", "mesh"]),
    ],
    "obstacle": [
        _p("length", "长", "m", 1.20, lo=0.2, hi=8.0),
        _p("width", "宽", "m", 0.80, lo=0.2, hi=8.0),
        _p("height", "高", "m", 1.00, lo=0.1, hi=6.0),
        _p("material", "材质", "enum", "plastic", options=["plastic", "metal", "concrete", "wood"]),
        _p("collisionLevel", "碰撞简化等级", "enum", "box", options=["box", "hull", "mesh"]),
    ],
}

# 各类型在 A 路线（Blender）中要求的导出门槛（模板骨架的最小要求）
TEMPLATE_REQUIREMENTS = {
    "pedestrian": {"min_bones": 8, "min_animations": 1, "min_frames": 4, "collision_type": "capsule"},
    "vehicle": {"min_objects": 5, "wheels": 4, "collision_type": "box"},
    "traffic_light": {"lenses": ["red", "yellow", "green"], "collision_type": "compound"},
    "building": {"collision_type": "mesh", "max_triangles": 600000},
    "obstacle": {"collision_type": "box", "max_triangles": 50000},
}

# 面数 / 贴图预算（硬门禁）
BUDGET = {"pedestrian": 60000, "vehicle": 250000, "traffic_light": 40000, "building": 600000, "obstacle": 50000}
MAX_TEXTURE = 4096
AXIS_FORWARD = "+X"   # CARLA: x 前、y 右、z 上
AXIS_UP = "+Z"


# ---------------------------------------------------------------------------
# 规格校验（参数化路线）：超界直接拒绝，绝不静默截断
# ---------------------------------------------------------------------------

class ParamError(ValueError):
    def __init__(self, errors):
        self.errors = errors
        super().__init__("; ".join(e["message"] for e in errors))


def param_spec(type_: str) -> list[dict]:
    if type_ not in PARAM_SPECS:
        raise ParamError([{"param": None, "message": "未知模型类型：%s" % type_}])
    return PARAM_SPECS[type_]


def default_params(type_: str) -> dict:
    return {p["key"]: p["default"] for p in PARAM_SPECS[type_]}


def validate_params(type_: str, values: dict) -> dict:
    """返回规范化后的完整参数；任何未知键、越界、类型错误都报 422（不静默截断）。"""
    if not isinstance(values, dict):
        raise ParamError([{"param": None, "message": "参数必须是对象"}])
    specs = {p["key"]: p for p in param_spec(type_)}
    errors = []
    out = {}
    for key in values:
        if key not in specs:
            errors.append({"param": key, "message": "未知参数：%s（不在 %s 模板能力内）" % (key, type_)})
    for key, spec in specs.items():
        if key not in values:
            out[key] = spec["default"]
            continue
        value = values[key]
        unit = spec["unit"]
        if unit == "bool":
            if not isinstance(value, bool):
                errors.append({"param": key, "message": "%s 必须是布尔值" % key})
            else:
                out[key] = value
        elif unit == "enum":
            if value not in spec["options"]:
                errors.append({"param": key, "message": "%s 取值 %r 不在 %r 内" % (key, value, spec["options"])})
            else:
                out[key] = value
        elif unit == "hex":
            if not isinstance(value, str) or not re.fullmatch(r"#[0-9a-fA-F]{6}", value):
                errors.append({"param": key, "message": "%s 必须是 #RRGGBB" % key})
            else:
                out[key] = value.lower()
        elif unit == "count":
            if isinstance(value, bool) or not isinstance(value, int):
                errors.append({"param": key, "message": "%s 必须是整数" % key})
            elif not (spec["min"] <= value <= spec["max"]):
                errors.append({"param": key, "message": "%s=%r 超出范围 [%s, %s]" % (key, value, spec["min"], spec["max"])})
            else:
                out[key] = value
        else:  # m / ratio: number
            if isinstance(value, bool) or not isinstance(value, (int, float)):
                errors.append({"param": key, "message": "%s 必须是数值" % key})
            elif not (spec["min"] <= value <= spec["max"]):
                errors.append({"param": key, "message": "%s=%r %s 超出范围 [%s, %s]" % (key, value, unit, spec["min"], spec["max"])})
            else:
                out[key] = round(float(value), 4)
    # 跨参数一致性（模板能力边界）
    if type_ == "pedestrian" and not errors:
        if out["headRatio"] * out["height"] > 0.40:
            errors.append({"param": "headRatio", "message": "头高 %.2fm 超过模板上限（头身比×身高 > 0.40m）" % (out["headRatio"] * out["height"])})
        if out["armLength"] > out["height"] * 0.55:
            errors.append({"param": "armLength", "message": "臂长超过身高 55%% 的模板上限"})
        torso_h = out["height"] - out["legLength"] - out["height"] * out["headRatio"]
        if torso_h < 0.25:
            errors.append({"param": "legLength", "message": "腿长+头高占满身高，躯干只剩 %.2fm（需 ≥0.25m）" % torso_h})
    if type_ == "vehicle" and not errors:
        if out["wheelbase"] > out["length"] - 0.6:
            errors.append({"param": "wheelbase", "message": "轴距超过车长可布置上限（车长−0.6m）"})
        if out["wheelRadius"] * 2 > out["height"] * 0.75:
            errors.append({"param": "wheelRadius", "message": "轮径超过车高 75% 的模板上限"})
        if max(out["frontTrack"], out["rearTrack"]) > out["width"] - 0.2:
            errors.append({"param": "frontTrack", "message": "轮距超过车宽可布置上限（车宽−0.2m）"})
    if errors:
        raise ParamError(errors)
    return out


# ---------------------------------------------------------------------------
# 自动校验门禁（唯一的"通过"依据；插件上报不作数）
# ---------------------------------------------------------------------------

def _item(key, label, status, message="", suggestion="", location=""):
    return {"key": key, "label": label, "status": status, "message": message,
            "suggestion": suggestion, "location": location}


def _close(a, b, tol=1e-3):
    return abs(float(a) - float(b)) <= tol


def validate_package(manifest: dict, resolve_file) -> dict:
    """校验资产包。resolve_file(rel_path) -> Path | None（包目录内可读文件）。

    返回 {reportId, passed, hardFailed, warnings, items, toolVersions, inputHashes}。
    任何 hard 门禁失败 -> passed=False；warning 需要签核人显式确认（见 approve）。
    """
    items = []
    if not isinstance(manifest, dict):
        items.append(_item("manifest", "资产包清单", "fail", "manifest 缺失或不是对象", "重新提交完整 manifest.json"))
        return _finalize_report(items, manifest)

    def fail(key, label, msg, sug="", loc=""):
        items.append(_item(key, label, "fail", msg, sug, loc))

    def ok(key, label, msg=""):
        items.append(_item(key, label, "pass", msg))

    def warn(key, label, msg, sug=""):
        items.append(_item(key, label, "warn", msg, sug))

    # 1) 文件完整性与哈希
    files = manifest.get("files")
    file_ok = isinstance(files, list) and len(files) > 0
    if not file_ok:
        fail("files", "文件完整性与哈希", "manifest.files 缺失或为空", "提交时列出全部资产包文件及其 sha256", "manifest.files")
    else:
        missing, mismatched = [], []
        for f in files:
            if not isinstance(f, dict) or not f.get("path") or not SHA_RE.match(str(f.get("sha256", ""))):
                mismatched.append(str(f.get("path") if isinstance(f, dict) else f))
                continue
            path = resolve_file(str(f["path"]))
            if path is None or not path.is_file():
                missing.append(str(f["path"]))
                continue
            if sha256_file(path) != f["sha256"]:
                mismatched.append(str(f["path"]))
        if missing:
            fail("files", "文件完整性与哈希", "缺少文件：%s" % "、".join(missing[:6]), "把缺失文件补进资产包后重新提交", "manifest.files")
        elif mismatched:
            fail("files", "文件完整性与哈希", "哈希不一致或清单项非法：%s" % "、".join(mismatched[:6]), "重新导出并重算 sha256", "manifest.files")
        else:
            ok("files", "文件完整性与哈希", "%d 个文件全部匹配" % len(files))

    # 2) 单位
    if manifest.get("units") == "meter":
        ok("units", "单位", "meter")
    else:
        fail("units", "单位", "units 必须为 meter（当前 %r）" % manifest.get("units"), "导出时使用米制", "manifest.units")

    # 3) 坐标轴
    if manifest.get("forwardAxis") == AXIS_FORWARD and manifest.get("upAxis") == AXIS_UP:
        ok("axes", "坐标轴", "forward=%s up=%s" % (AXIS_FORWARD, AXIS_UP))
    else:
        fail("axes", "坐标轴", "须为 forwardAxis=%s / upAxis=%s（当前 %r / %r）" % (
            AXIS_FORWARD, AXIS_UP, manifest.get("forwardAxis"), manifest.get("upAxis")),
            "在 Blender 导出时统一 +X 前向、+Z 向上", "manifest.forwardAxis|upAxis")

    # 4) 包围盒 / 尺寸 / 原点落地
    dims = manifest.get("dimensions") or {}
    bounds = manifest.get("bounds") or {}
    dim_ok = all(isinstance(dims.get(k), (int, float)) and dims.get(k, 0) > 0 for k in ("length", "width", "height"))
    if not dim_ok:
        fail("bounds", "包围盒与尺寸", "dimensions.length/width/height 必须为正数", "重新计算包围盒", "manifest.dimensions")
    else:
        mx = bounds.get("max") or []
        mn = bounds.get("min") or []
        if len(mx) == 3 and len(mn) == 3:
            calc = {"length": mx[0] - mn[0], "width": mx[1] - mn[1], "height": mx[2] - mn[2]}
            bad = [k for k in calc if not _close(calc[k], dims[k], tol=0.01 * max(1.0, dims[k]))]
            origin = manifest.get("origin")
            if bad:
                fail("bounds", "包围盒与尺寸", "dimensions 与 bounds 不一致：%s" % ",".join(bad), "以实际网格的包围盒重算 dimensions", "manifest.bounds")
            elif not (isinstance(origin, list) and len(origin) == 3 and _close(origin[2], mn[2], 1e-3)):
                fail("bounds", "包围盒与尺寸", "原点未落地（origin.z 应等于包围盒最低点）", "把模型脚底/轮底对齐 z=0", "manifest.origin")
            else:
                ok("bounds", "包围盒与尺寸", "%.2f×%.2f×%.2f m，原点落地" % (dims["length"], dims["width"], dims["height"]))
        else:
            fail("bounds", "包围盒与尺寸", "bounds.min/max 必须是长度 3 的数组", "重新计算包围盒", "manifest.bounds")

    # 5) 网格（法线 / 退化面 / 面数预算）
    meshes = manifest.get("meshes") or {}
    tris = meshes.get("triangles", 0) if isinstance(meshes, dict) else 0
    deg = meshes.get("degenerateTriangles", 0) if isinstance(meshes, dict) else 0
    n_mesh = meshes.get("count", 0) if isinstance(meshes, dict) else 0
    type_ = manifest.get("type")
    if not isinstance(meshes, dict) or not n_mesh:
        fail("mesh", "网格", "没有可导出的网格对象", "确认提交的 .blend 含网格", "manifest.meshes")
    elif deg and deg > 0:
        fail("mesh", "网格", "存在 %d 个退化面" % deg, "清理零面积/重叠顶点后重新导出", "manifest.meshes.degenerateTriangles")
    elif type_ in BUDGET and tris > BUDGET[type_]:
        fail("budget", "面数/贴图预算", "面数 %d 超出 %s 预算 %d" % (tris, type_, BUDGET[type_]), "减面或拆分 LOD", "manifest.meshes.triangles")
    else:
        ok("mesh", "网格", "%d 个网格 / %d 三角面" % (n_mesh, tris))

    # 6) 材质与贴图
    materials = manifest.get("materials")
    tex_missing = []
    if not isinstance(materials, list) or not materials:
        fail("materials", "材质与贴图", "没有材质定义", "至少导出一个真实 PBR 材质", "manifest.materials")
    else:
        for mat in materials:
            if not isinstance(mat, dict) or not mat.get("name"):
                fail("materials", "材质与贴图", "材质项缺少 name", "补齐材质名", "manifest.materials")
                break
            for tex in (mat.get("textures") or {}).values():
                if not isinstance(tex, str) or resolve_file(tex) is None:
                    tex_missing.append(str(tex))
        if tex_missing:
            fail("materials", "材质与贴图", "贴图文件缺失：%s" % "、".join(tex_missing[:4]), "贴图随包保存且使用相对路径", "manifest.materials.textures")
        elif isinstance(materials, list) and materials and all(isinstance(m, dict) and m.get("name") for m in materials):
            ok("materials", "材质与贴图", "%d 个材质，贴图齐全" % len(materials))

    # 7) 骨骼 / 蒙皮 / 动画（人形路线必检）
    req = TEMPLATE_REQUIREMENTS.get(type_, {})
    if type_ == "pedestrian":
        bones = manifest.get("bones")
        names = [b.get("name") for b in bones if isinstance(b, dict)] if isinstance(bones, list) else []
        if not isinstance(bones, list) or len(bones) < req.get("min_bones", 8):
            fail("bones", "骨骼命名与层级", "骨骼不足：%d < %d（至少包含 root/spine/head/四肢）" % (
                len(names), req.get("min_bones", 8)),
                "用人体模板建 Armature，保留标准命名 root/spine/chest/head 及四肢", "manifest.bones")
        else:
            bad_parent = [b.get("name") for b in bones if isinstance(b, dict) and b.get("parent") is not None and b.get("parent") not in names]
            dup = len(set(names)) != len(names)
            if dup:
                fail("bones", "骨骼命名与层级", "骨骼重名", "骨骼命名唯一", "manifest.bones")
            elif bad_parent:
                fail("bones", "骨骼命名与层级", "骨骼父级不存在：%s" % "、".join(map(str, bad_parent[:4])), "修正父子层级", "manifest.bones")
            else:
                ok("bones", "骨骼命名与层级", "%d 根骨骼，层级闭合" % len(names))
        skin = manifest.get("skinning") or {}
        if isinstance(skin, dict) and skin.get("weightedVertices", 0) > 0 and skin.get("unweightedVertices", 0) == 0:
            ok("skinning", "蒙皮权重", "%d 顶点已加权" % skin.get("weightedVertices", 0))
        else:
            fail("skinning", "蒙皮权重", "存在未加权顶点或没有蒙皮数据（weightedVertices=%r, unweightedVertices=%r）" % (
                (skin or {}).get("weightedVertices"), (skin or {}).get("unweightedVertices")),
                "对网格执行自动权重并检查是否每个顶点都有权重", "manifest.skinning")
        anims = manifest.get("animations")
        ok_anim = False
        if isinstance(anims, list) and anims:
            for a in anims:
                if isinstance(a, dict) and a.get("frames", 0) >= req.get("min_frames", 4) and a.get("fps", 0) > 0:
                    ok_anim = True
            if ok_anim:
                ok("animations", "动画完整性", "%d 段动画" % len(anims))
            else:
                fail("animations", "动画完整性", "动画帧数或 fps 无效（要求 ≥ %d 帧、fps>0）" % req.get("min_frames", 4), "为骨骼建立真实关键帧动画", "manifest.animations")
        else:
            fail("animations", "动画完整性", "没有动画轨道", "至少建立 walk/idle/run 之一的关键帧动画", "manifest.animations")

    # 8) 车辆：轮位 / 轴距 / 轮距
    if type_ == "vehicle":
        wheels = manifest.get("wheels")
        wb = manifest.get("wheelbase")
        if not isinstance(wheels, list) or len(wheels) != 4:
            fail("wheels", "轮位与轴距轮距", "必须正好 4 个车轮（含位置和半径）", "为前后四个轮位置命名并记录坐标", "manifest.wheels")
        else:
            errors = []
            coords = {}
            for w in wheels:
                if not isinstance(w, dict) or w.get("name") not in ("fl", "fr", "rl", "rr"):
                    errors.append("轮名必须为 fl/fr/rl/rr")
                    continue
                pos = w.get("position") or []
                if len(pos) != 3:
                    errors.append("%s 缺少 position" % w.get("name"))
                    continue
                coords[w["name"]] = pos
                if not (w.get("radius", 0) > 0):
                    errors.append("%s 缺少有效 radius" % w.get("name"))
            if len(coords) == 4:
                if not _close(coords["fl"][1], -coords["fr"][1], 0.02) or not _close(coords["rl"][1], -coords["rr"][1], 0.02):
                    errors.append("左右轮不对称（y 坐标不镜像）")
                if coords["fl"][1] >= 0 or coords["rl"][1] >= 0:
                    errors.append("fl/rl 应在车身左侧（y<0）")
                front_x = (coords["fl"][0] + coords["fr"][0]) / 2
                rear_x = (coords["rl"][0] + coords["rr"][0]) / 2
                if not _close(front_x, -rear_x, 0.05):
                    errors.append("前后轴相对原点不对称（前轴 %.2f / 后轴 %.2f）" % (front_x, rear_x))
                calc_wb = abs(front_x - rear_x)
                if not isinstance(wb, (int, float)) or not _close(calc_wb, wb, 0.02):
                    errors.append("wheelbase %r 与轮位算出的 %.2f 不一致" % (wb, calc_wb))
                track_f = abs(coords["fl"][1] - coords["fr"][1])
                track_r = abs(coords["rl"][1] - coords["rr"][1])
                for key, calc in (("frontTrack", track_f), ("rearTrack", track_r)):
                    declared = manifest.get(key)
                    if isinstance(declared, (int, float)) and not _close(declared, calc, 0.02):
                        errors.append("%s %r 与轮位算出的 %.2f 不一致" % (key, declared, calc))
                if not errors:
                    ok("wheels", "轮位与轴距轮距", "轴距 %.2f m，前轮距 %.2f m，后轮距 %.2f m" % (wb, track_f, track_r))
            if errors:
                fail("wheels", "轮位与轴距轮距", "；".join(errors[:4]), "按模板四轮骨架对齐并同步 wheelbase/frontTrack/rearTrack", "manifest.wheels")

    # 9) 碰撞体
    collision = manifest.get("collision") or {}
    want = req.get("collision_type")
    ctype = collision.get("type") if isinstance(collision, dict) else None
    if not isinstance(collision, dict) or not ctype:
        fail("collision", "碰撞体", "缺少碰撞描述", "为模型添加碰撞体（%s）" % want, "manifest.collision")
    elif type_ == "pedestrian" and ctype not in ("capsule", "convex", "mesh"):
        fail("collision", "碰撞体", "行人碰撞应为 capsule/凸包，当前 %r" % ctype, "使用胶囊碰撞", "manifest.collision.type")
    elif type_ == "vehicle" and ctype not in ("box", "convex", "compound"):
        fail("collision", "碰撞体", "车辆碰撞应为 box/compound，当前 %r" % ctype, "使用车身盒+四轮碰撞", "manifest.collision.type")
    elif type_ == "traffic_light" and not (collision.get("post") and collision.get("head")):
        fail("collision", "碰撞体", "交通灯碰撞需包含灯杆 post 与灯头 head", "补灯杆/灯头碰撞", "manifest.collision")
    elif type_ in ("building", "obstacle") and ctype not in ("box", "hull", "mesh", "convex"):
        fail("collision", "碰撞体", "建筑/障碍物碰撞应为 box/hull/mesh，当前 %r" % ctype, "使用简化碰撞网格", "manifest.collision.type")
    else:
        ok("collision", "碰撞体", "type=%s" % ctype)

    # 10) 交通灯：三色灯面可分别驱动
    if type_ == "traffic_light":
        tl = manifest.get("trafficLight") or {}
        faces = tl.get("faces") if isinstance(tl, dict) else None
        colors = {f.get("color"): f for f in faces if isinstance(f, dict)} if isinstance(faces, list) else {}
        missing_c = [c for c in ("red", "yellow", "green") if c not in colors or not colors[c].get("controllable")]
        if missing_c:
            fail("traffic_light_faces", "交通灯灯面绑定", "缺少可独立点亮的灯面：%s" % "、".join(missing_c), "把三色灯面分别绑定为可独立驱动材质", "manifest.trafficLight.faces")
        else:
            ok("traffic_light_faces", "交通灯灯面绑定", "红/黄/绿三面独立绑定")
        if not tl.get("signalBinding") or not isinstance(tl.get("signalBinding"), dict):
            warn("traffic_light_signal", "信号相位绑定", "尚未绑定信号相位控制器（导入前需补）", "在 trafficLightBinding 指定相位控制器")

    # 11) 贴图尺寸
    tex_sizes = manifest.get("textures") or []
    oversized = [t for t in tex_sizes if isinstance(t, dict) and max(t.get("width", 0), t.get("height", 0)) > MAX_TEXTURE]
    if oversized:
        fail("texture_size", "贴图尺寸", "贴图超过 %dpx：%s" % (MAX_TEXTURE, "、".join(str(t.get("path")) for t in oversized[:3])), "缩到 4K 以内", "manifest.textures")
    elif tex_sizes:
        ok("texture_size", "贴图尺寸", "%d 张贴图，≤%dpx" % (len(tex_sizes), MAX_TEXTURE))

    # 12) 许可与来源
    lic = manifest.get("license") or {}
    spdx = str(lic.get("spdx") or "").strip()
    if not spdx or spdx.lower() in ("unknown", "proprietary-unknown"):
        fail("license", "许可与来源", "许可未声明或不明（spdx=%r）" % spdx, "为每个自有/第三方资产声明 SPDX 许可与来源", "manifest.license")
    elif not lic.get("source"):
        fail("license", "许可与来源", "未记录模型来源（自有/第三方）", "填写 license.source（self-authored / 第三方名称+URL）", "manifest.license.source")
    else:
        ok("license", "许可与来源", "%s（%s）" % (spdx, lic.get("source")))

    # 13) 部件/结构要求（车：车灯；建筑：落地校验已覆盖）
    if type_ == "vehicle":
        parts = manifest.get("parts")
        lamp = any(isinstance(p, dict) and p.get("role") == "lamp" for p in (parts or []))
        if not lamp:
            warn("parts", "部件（车灯）", "未登记车灯部件", "为前/后灯添加命名部件并在 parts 记录 role=lamp")

    report = _finalize_report(items, manifest)
    report["engineVerified"] = False
    return report


def _finalize_report(items, manifest=None):
    hard = [i["key"] for i in items if i["status"] == "fail"]
    warns = [i["key"] for i in items if i["status"] == "warn"]
    report = {
        "reportId": "vr-" + uuid.uuid4().hex[:16],
        "createdAt": utcnow(),
        "passed": len(hard) == 0,
        "hardFailed": hard,
        "warnings": warns,
        "items": items,
        "manifestHashes": None,
        "toolVersions": {"validator": "aw-hil.model-validator/1"},
        "inputHashes": {},
    }
    if isinstance(manifest, dict) and manifest.get("files"):
        report["inputHashes"] = {str(f.get("path")): f.get("sha256") for f in manifest["files"] if isinstance(f, dict)}
    return report


# ---------------------------------------------------------------------------
# 存储（JSON 文件；乐观锁 + 幂等键）
# ---------------------------------------------------------------------------

class StudioError(Exception):
    def __init__(self, status: int, message: str, *, code: str = "error", detail=None):
        super().__init__(message)
        self.status = status
        self.code = code
        self.detail = detail


class ModelStudioStore:
    """项目文件落盘 + 版本快照（不可变）。所有变更都在进程内锁里完成。"""

    def __init__(self, root: Path):
        self.root = Path(root)
        (self.root / "projects").mkdir(parents=True, exist_ok=True)
        (self.root / "versions").mkdir(parents=True, exist_ok=True)
        (self.root / "packages").mkdir(parents=True, exist_ok=True)
        (self.root / "bindings").mkdir(parents=True, exist_ok=True)
        self._lock = threading.RLock()
        self._idem: dict[str, dict] = {}
        idem_file = self.root / "idempotency.json"
        if idem_file.is_file():
            try:
                self._idem = json.loads(idem_file.read_text("utf-8"))
            except Exception:
                self._idem = {}

    # --- project files
    def _ppath(self, pid: str) -> Path:
        return self.root / "projects" / ("%s.json" % pid)

    def load(self, pid: str) -> dict | None:
        p = self._ppath(pid)
        if not p.is_file():
            return None
        return json.loads(p.read_text("utf-8"))

    def save(self, project: dict) -> None:
        p = self._ppath(project["id"])
        tmp = p.with_suffix(".tmp")
        tmp.write_text(json.dumps(project, ensure_ascii=False, indent=2), "utf-8")
        os.replace(tmp, p)

    def list_projects(self) -> list[dict]:
        out = []
        for f in sorted((self.root / "projects").glob("*.json")):
            try:
                out.append(json.loads(f.read_text("utf-8")))
            except Exception:
                continue
        return out

    def package_dir(self, pid: str, revision: int) -> Path:
        d = self.root / "packages" / pid / ("r%d" % revision)
        d.mkdir(parents=True, exist_ok=True)
        return d

    def version_path(self, pid: str, version: int) -> Path:
        d = self.root / "versions" / pid
        d.mkdir(parents=True, exist_ok=True)
        return d / ("v%d.json" % version)

    def load_version(self, pid: str, version: int) -> dict | None:
        p = self.version_path(pid, version)
        if not p.is_file():
            return None
        return json.loads(p.read_text("utf-8"))

    def list_versions(self, pid: str) -> list[dict]:
        out = []
        d = self.root / "versions" / pid
        if d.is_dir():
            for f in sorted(d.glob("v*.json"), key=lambda x: int(x.stem[1:])):
                try:
                    out.append(json.loads(f.read_text("utf-8")))
                except Exception:
                    continue
        return out

    # --- bindings (场景 → 已发布模型版本)
    def _bpath(self, scene_id: str) -> Path:
        return self.root / "bindings" / ("%s.json" % re.sub(r"[^A-Za-z0-9_.-]", "_", scene_id))

    def load_bindings(self, scene_id: str) -> list[dict]:
        p = self._bpath(scene_id)
        return json.loads(p.read_text("utf-8")) if p.is_file() else []

    def save_bindings(self, scene_id: str, rows: list[dict]) -> None:
        p = self._bpath(scene_id)
        tmp = p.with_suffix(".tmp")
        tmp.write_text(json.dumps(rows, ensure_ascii=False, indent=2), "utf-8")
        os.replace(tmp, p)

    # --- idempotency
    def idem_get(self, key: str):
        with self._lock:
            return self._idem.get(key)

    def idem_put(self, key: str, fingerprint: str, status: int, payload) -> None:
        with self._lock:
            self._idem[key] = {"fingerprint": fingerprint, "status": status, "payload": payload}
            (self.root / "idempotency.json").write_text(
                json.dumps(self._idem, ensure_ascii=False), "utf-8")


# ---------------------------------------------------------------------------
# Blender 环境探测（真实存在性，不假装）
# ---------------------------------------------------------------------------

def blender_executable() -> Path | None:
    """SCENE_EDITOR_BLENDER 指向 blender.exe 时返回；不存在/未配置返回 None。"""
    configured = os.environ.get("SCENE_EDITOR_BLENDER", "").strip()
    if not configured:
        return None
    p = Path(configured)
    if p.is_file():
        return p
    # 兼容传入安装目录
    cand = p / "blender.exe"
    return cand if cand.is_file() else None


def carla_import_readiness() -> dict:
    """当前机器是否具备 CARLA/UE 导入条件。不满足时给出明确缺失项（import_blocked）。"""
    missing = []
    carla_root = os.environ.get("CARLA_ROOT", r"D:\CARLA\CARLA_0.9.16")
    if not Path(carla_root).exists():
        missing.append("CARLA 运行目录 %s 不存在" % carla_root)
    if not (Path(carla_root) / "CarlaUE4.exe").exists():
        missing.append("CARLA 引擎可执行文件缺失（无法加载蓝图/材质）")
    ue_editor = os.environ.get("AW_HIL_UE_EDITOR", "")
    if not ue_editor or not Path(ue_editor).exists():
        missing.append("UE 编辑器（命令行 Python 自动化）未配置：无法执行 FBX 导入/蓝图生成/Cook")
    if not os.environ.get("AW_HIL_CARLA_IMPORT_CMD", "").strip():
        missing.append("未配置 UE 自动化导入命令（AW_HIL_CARLA_IMPORT_CMD），无法自动生成蓝图资产")
    return {"ready": len(missing) == 0, "missing": missing}


# ---------------------------------------------------------------------------
# 业务服务（状态机 + 幂等 + 乐观锁）
# ---------------------------------------------------------------------------

class ModelStudioService:
    def __init__(self, store: ModelStudioStore):
        self.store = store

    # ---- helpers
    def _require(self, pid: str) -> dict:
        project = self.store.load(pid)
        if project is None:
            raise StudioError(404, "模型草稿不存在：%s" % pid, code="not_found")
        return project

    @staticmethod
    def _check_revision(project: dict, expected) -> None:
        if expected is not None and expected != project.get("revision"):
            raise StudioError(409, "草稿已被其他会话修改（当前 revision=%s，请求 revision=%s）" % (
                project.get("revision"), expected), code="revision_conflict",
                detail={"currentRevision": project.get("revision")})

    def _touch(self, project: dict) -> None:
        project["revision"] = int(project.get("revision") or 0) + 1
        project["updatedAt"] = utcnow()

    @staticmethod
    def _transition(project: dict, target: str, actor=None, note: str = "") -> None:
        cur = project["state"]
        if target not in NEXT_STATES.get(cur, set()):
            raise StudioError(409, "状态机不允许：%s → %s" % (cur, target), code="invalid_transition")
        project["state"] = target
        project.setdefault("stateHistory", []).append({
            "from": cur, "to": target, "at": utcnow(),
            "by": (actor or {}).get("id"), "name": (actor or {}).get("name"), "note": note,
        })

    # ---- create / read
    def create_project(self, actor: dict, *, type_: str, name: str, source_route: str, spec=None) -> dict:
        if type_ not in MODEL_TYPES:
            raise StudioError(422, "未知模型类型：%r（可选：%s）" % (type_, "、".join(MODEL_TYPES)), code="invalid_type")
        if source_route not in SOURCE_ROUTES:
            raise StudioError(422, "未知建模路线：%r（可选：%s）" % (source_route, "、".join(SOURCE_ROUTES)), code="invalid_route")
        name = (name or "").strip()
        if not (1 <= len(name) <= 80):
            raise StudioError(422, "模型名称长度须为 1~80 字", code="invalid_name")
        if source_route == "parametric":
            params = validate_params(type_, spec or {})
        else:
            params = None
        pid = "mdl-" + uuid.uuid4().hex[:12]
        now = utcnow()
        project = {
            "id": pid, "name": name, "type": type_, "sourceRoute": source_route,
            "state": S_DRAFT, "revision": 1, "draftRevision": 1,
            "spec": params, "draft": {"blendFile": None, "blendSha256": None, "externalModified": False},
            "submittedRevision": None, "manifest": None,
            "validation": None, "approval": None,
            "versions": [], "engine": {"verified": False, "blueprintId": None, "import": None},
            "createdBy": actor.get("id"), "createdAt": now, "updatedAt": now,
            "stateHistory": [{"from": None, "to": S_DRAFT, "at": now, "by": actor.get("id"), "name": actor.get("name"), "note": "创建草稿"}],
        }
        self.store.save(project)
        return project

    def list_projects(self) -> list[dict]:
        rows = self.store.list_projects()
        rows.sort(key=lambda r: r.get("updatedAt") or "", reverse=True)
        return rows

    def get(self, pid: str) -> dict:
        return self._require(pid)

    # ---- edit draft (spec / name)
    def patch(self, pid: str, actor: dict, *, expected_revision, name=None, spec=None) -> dict:
        with self.store._lock:
            project = self._require(pid)
            self._check_revision(project, expected_revision)
            if project["state"] not in EDITABLE_STATES:
                raise StudioError(409, "当前状态 %s 不允许编辑草稿" % project["state"], code="locked")
            if name is not None:
                name = str(name).strip()
                if not (1 <= len(name) <= 80):
                    raise StudioError(422, "模型名称长度须为 1~80 字", code="invalid_name")
                project["name"] = name
            if spec is not None:
                if project["sourceRoute"] != "parametric":
                    raise StudioError(409, "Blender 路线的草稿不接受参数化 spec", code="route_mismatch")
                project["spec"] = validate_params(project["type"], spec)
                project["draftRevision"] = int(project.get("draftRevision") or 1) + 1
            if project["state"] in (S_VALIDATION_FAILED, S_REJECTED):
                # 退回草稿修订后重新编辑
                self._transition(project, S_EDITING, actor, "修改草稿")
            elif project["state"] == S_DRAFT:
                self._transition(project, S_EDITING, actor, "开始编辑")
            self._touch(project)
            self.store.save(project)
            return project

    # ---- B 路线：参数化生成（调用 Blender headless；未接入时明确拒绝）
    def generate(self, pid: str, actor: dict, *, expected_revision) -> dict:
        with self.store._lock:
            project = self._require(pid)
            self._check_revision(project, expected_revision)
            if project["sourceRoute"] != "parametric":
                raise StudioError(409, "仅参数化路线使用参数生成", code="route_mismatch")
            if project["state"] not in EDITABLE_STATES and project["state"] != S_DRAFT:
                raise StudioError(409, "当前状态 %s 不允许重新生成" % project["state"], code="locked")
            spec = validate_params(project["type"], project.get("spec") or {})
            exe = blender_executable()
            if exe is None:
                raise StudioError(409, "未检测到 Blender（SCENE_EDITOR_BLENDER 未配置或不存在），无法执行参数化生成",
                                  code="blender_unavailable",
                                  detail={"missing": ["Blender 4.5 LTS 未安装/未配置：设置 SCENE_EDITOR_BLENDER 指向 blender.exe"]})
            out_dir = self.store.package_dir(pid, project["draftRevision"])
            gen = blender_generate_param(project["type"], spec, out_dir, exe)
            gen["manifest"]["modelId"] = pid
            gen["manifest"]["version"] = 1
            project["draft"]["generatedAt"] = utcnow()
            project["draft"]["generatedDir"] = str(out_dir)
            project["draft"]["manifest"] = gen["manifest"]
            project["draft"]["specSha256"] = sha256_bytes(canonical_json({"type": project["type"], "spec": spec}).encode("utf-8"))
            project["draft"]["blendFile"] = gen.get("blendFile")
            project["draft"]["blendSha256"] = gen.get("blendSha256")
            self._touch(project)
            self.store.save(project)
            return {"project": project, "manifest": gen["manifest"]}

    # ---- open Blender
    def open_blender(self, pid: str) -> dict:
        project = self._require(pid)
        if project["state"] not in EDITABLE_STATES:
            raise StudioError(409, "当前状态 %s 不允许打开 Blender 编辑" % project["state"], code="locked")
        exe = blender_executable()
        if exe is None:
            return {"ok": False, "blocked": True, "reason": "blender_unavailable",
                    "missing": ["未检测到 Blender 4.5 LTS：安装后设置 SCENE_EDITOR_BLENDER=/path/to/blender.exe"],
                    "projectId": pid}
        out_dir = self.store.package_dir(pid, project["draftRevision"])
        blend_path = project["draft"].get("blendFile")
        created = False
        if not blend_path or not Path(blend_path).is_file():
            blend_path = str(blender_template(project["type"], out_dir, exe))
            project["draft"]["blendFile"] = blend_path
            created = True
        plugin = str(TOOLS_BLENDER / "model_studio_plugin.py")
        command = [str(exe), blend_path]
        env = {"AW_HIL_MODEL_STUDIO_URL": os.environ.get("AW_HIL_MODEL_STUDIO_URL", "http://127.0.0.1:8000"),
               "AW_HIL_STUDIO_PROJECT_ID": pid}
        if created:
            # 首次生成空白模板也算一次草稿修订
            self._touch(project)
            self.store.save(project)
        return {"ok": True, "projectId": pid, "blendFile": blend_path, "templateCreated": created,
                "launch": {"command": command, "env": env},
                "plugin": plugin, "pluginInstall": "Blender 编辑 → 偏好设置 → 插件 → 从磁盘安装",
                "message": "在已安装插件的工作站 Blender 中打开草稿；使用侧栏「AW-HIL 模型工作室」面板保存/提交"}

    # ---- Blender 插件保存草稿（后端记录哈希；外部修改检测）
    def blender_save_draft(self, pid: str, body: dict) -> dict:
        with self.store._lock:
            project = self._require(pid)
            if project["state"] not in EDITABLE_STATES:
                raise StudioError(409, "当前状态 %s 不允许保存草稿" % project["state"], code="locked")
            blend = project["draft"].get("blendFile")
            if not blend or not Path(blend).is_file():
                raise StudioError(409, "草稿 .blend 文件不存在", code="blend_missing")
            actual = sha256_file(Path(blend))
            claimed = body.get("blendSha256")
            if claimed and claimed != actual:
                raise StudioError(409, "上报哈希与磁盘文件不一致：拒绝记录（请让插件重新读取 .blend）",
                                  code="hash_mismatch", detail={"actual": actual, "claimed": claimed})
            old = project["draft"].get("blendSha256")
            modified = old is not None and old != actual
            project["draft"]["blendSha256"] = actual
            if modified:
                project["draftRevision"] = int(project.get("draftRevision") or 1) + 1
                project["draft"]["externalModified"] = True
            project["draft"]["savedAt"] = utcnow()
            project["draft"]["savedBy"] = (body.get("author") or "blender-plugin")
            if project["state"] == S_DRAFT:
                self._transition(project, S_EDITING, {"id": "blender-plugin"}, "插件保存草稿")
            self._touch(project)
            self.store.save(project)
            return {"ok": True, "revision": project["revision"], "draftRevision": project["draftRevision"],
                    "blendSha256": actual, "changed": old is None or modified}

    # ---- submit + validate
    def submit(self, pid: str, actor: dict, *, expected_revision, manifest=None) -> dict:
        with self.store._lock:
            project = self._require(pid)
            self._check_revision(project, expected_revision)
            if project["state"] not in SUBMITTABLE_STATES:
                raise StudioError(409, "当前状态 %s 不允许提交校验" % project["state"], code="invalid_state")
            if project["sourceRoute"] == "parametric":
                if manifest is None:
                    manifest = (project["draft"] or {}).get("manifest")
                if manifest is None:
                    raise StudioError(409, "参数化模型尚未生成资产包：请先执行参数生成再提交", code="not_generated")
            else:
                if manifest is None:
                    blend = (project.get("draft") or {}).get("blendFile")
                    if not blend or not Path(blend).is_file():
                        # 也允许 generatedDir 下的 model.blend（参数化产物经 blender 路线复核时）
                        gd = (project.get("draft") or {}).get("generatedDir")
                        cand = Path(gd) / "model.blend" if gd else None
                        blend = str(cand) if cand and cand.is_file() else None
                    if not blend:
                        raise StudioError(422, "缺少 .blend 草稿文件，无法从后端复核", code="blend_missing")
                    exe = blender_executable()
                    if exe is None:
                        raise StudioError(409, "未检测到 Blender，无法重新打开 .blend 复核", code="blender_unavailable")
                    manifest = blender_extract(Path(blend), project["type"],
                                               self.store.package_dir(pid, project["draftRevision"]), exe)
                    manifest["modelId"] = pid
                    manifest["version"] = 1
            try:
                manifest_models = canonical_json(manifest)
            except Exception:
                raise StudioError(422, "manifest 无法序列化", code="manifest_invalid")
            submitted_rev = project["draftRevision"]
            project["submittedRevision"] = submitted_rev
            # submitted → validating → 结果
            self._transition(project, S_SUBMITTED, actor, "提交校验（锁定修订 r%s）" % submitted_rev)
            self._transition(project, S_VALIDATING, actor, "开始自动校验")

            pkg = self.store.package_dir(pid, submitted_rev)

            def resolve(rel: str):
                try:
                    target = (pkg / rel).resolve()
                    target.relative_to(pkg.resolve())
                    return target if target.is_file() else None
                except Exception:
                    return None

            report = validate_package(manifest, resolve)
            report["manifestSha256"] = sha256_bytes(manifest_models.encode("utf-8"))
            report["revision"] = submitted_rev
            (pkg / "validation-report.json").write_text(json.dumps(report, ensure_ascii=False, indent=2), "utf-8")
            project["manifest"] = manifest
            project["validation"] = report
            if report["passed"]:
                self._transition(project, S_READY_REVIEW, actor, "校验通过，等待人工签核")
            else:
                self._transition(project, S_VALIDATION_FAILED, actor, "校验未通过：%s" % ("、".join(report["hardFailed"][:5])))
                project["draftRevision"] = int(submitted_rev) + 1
            self._touch(project)
            self.store.save(project)
            return {"project": project, "report": report}

    def validation(self, pid: str) -> dict:
        project = self._require(pid)
        if not project.get("validation"):
            raise StudioError(404, "尚无校验报告", code="no_report")
        return project["validation"]

    # ---- approve / reject
    def approve(self, pid: str, actor: dict, *, expected_revision, decision: str, checks=None, comment: str = "") -> dict:
        with self.store._lock:
            project = self._require(pid)
            self._check_revision(project, expected_revision)
            if project["state"] != S_READY_REVIEW:
                raise StudioError(409, "只有「待签核」状态可以签核（当前 %s）" % project["state"], code="invalid_state")
            if decision not in ("approved", "rejected"):
                raise StudioError(422, "decision 只能是 approved 或 rejected", code="invalid_decision")
            report = project.get("validation") or {}
            if decision == "approved" and not report.get("passed"):
                raise StudioError(409, "校验未通过，禁止签核通过", code="validation_not_passed")
            checks = checks if isinstance(checks, dict) else {}
            unresolved = []
            if decision == "approved":
                for key in report.get("warnings", []):
                    if checks.get(key) not in (True, "accepted", "confirmed"):
                        unresolved.append(key)
                if unresolved:
                    raise StudioError(422, "存在未确认的警告项：%s（需在 checks 中显式确认）" % "、".join(unresolved),
                                      code="warnings_unconfirmed", detail={"warnings": unresolved})
            self._transition(project, S_APPROVED if decision == "approved" else S_REJECTED, actor,
                             "人工签核：" + ("通过" if decision == "approved" else "驳回"))
            if decision == "rejected" and not (comment or "").strip():
                # 驳回必须给理由
                project["state"] = S_READY_REVIEW
                project["stateHistory"].pop()
                raise StudioError(422, "驳回必须填写理由", code="reason_required")
            project["approval"] = {"decision": decision, "by": actor.get("id"), "name": actor.get("name"),
                                   "at": utcnow(), "comment": (comment or "").strip(), "checks": checks,
                                   "validationReportId": report.get("reportId")}
            self._touch(project)
            self.store.save(project)
            return project

    # ---- publish（生成不可变版本）
    def publish(self, pid: str, actor: dict, *, expected_revision) -> dict:
        with self.store._lock:
            project = self._require(pid)
            self._check_revision(project, expected_revision)
            if project["state"] != S_APPROVED:
                raise StudioError(409, "只有「已签核」状态可以发布（当前 %s）" % project["state"], code="invalid_state")
            report = project.get("validation") or {}
            if not report.get("passed"):
                raise StudioError(409, "没有通过的校验报告，禁止发布", code="validation_not_passed")
            manifest = project.get("manifest")
            if not isinstance(manifest, dict):
                raise StudioError(409, "缺少资产包 manifest，禁止发布", code="manifest_missing")
            versions = project.get("versions") or []
            version = (max(int(v["version"]) for v in versions) + 1) if versions else 1
            frozen = {
                "modelId": pid, "version": version, "name": project["name"], "type": project["type"],
                "sourceRoute": project["sourceRoute"], "state": S_PUBLISHED,
                "publishedAt": utcnow(), "publishedBy": actor.get("id"),
                "manifest": copy.deepcopy(manifest),
                "manifestSha256": report.get("manifestSha256"),
                "validationReportId": report.get("reportId"),
                "approvedBy": (project.get("approval") or {}).get("by"),
                "spec": project.get("spec"),
                "package": {"draftRevision": project.get("submittedRevision")},
                "engineVerified": False,
            }
            vpath = self.store.version_path(pid, version)
            if vpath.is_file():
                raise StudioError(409, "版本 %d 已存在（不可变版本禁止覆写）" % version, code="version_exists")
            vpath.write_text(json.dumps(frozen, ensure_ascii=False, indent=2), "utf-8")
            project["publishedVersion"] = version
            project["versions"] = versions + [{"version": version, "publishedAt": frozen["publishedAt"],
                                               "manifestSha256": frozen["manifestSha256"]}]
            self._transition(project, S_PUBLISHED, actor, "发布不可变版本 v%d" % version)
            self._touch(project)
            self.store.save(project)
            return {"project": project, "version": frozen}

    # ---- CARLA import
    def import_carla(self, pid: str, actor: dict, *, expected_revision) -> dict:
        with self.store._lock:
            project = self._require(pid)
            self._check_revision(project, expected_revision)
            if project["state"] not in (S_PUBLISHED, S_IMPORT_FAILED):
                raise StudioError(409, "只有已发布模型可以导入 CARLA（当前 %s）" % project["state"], code="invalid_state")
            if project["state"] == S_IMPORT_FAILED:
                project["state"] = S_PUBLISHED
            self._transition(project, S_IMPORTING, actor, "请求导入 CARLA")
            ready = carla_import_readiness()
            if not ready["ready"]:
                project["engine"]["verified"] = False
                project["engine"]["import"] = {"blocked": True, "reason": "import_blocked",
                                               "missing": ready["missing"], "at": utcnow()}
                self._transition(project, S_IMPORT_FAILED, actor, "导入被阻塞：环境不具备（import_blocked）")
                self._touch(project)
                self.store.save(project)
                return {"ok": False, "blocked": True, "reason": "import_blocked",
                        "missing": ready["missing"], "project": project}
            # 环境就绪但自动化导入流水线需要真实执行器；这里不假装成功
            project["engine"]["import"] = {"blocked": True, "reason": "importer_not_implemented",
                                           "missing": ["UE 自动化导入执行器尚未接入（需要实测 UE 编辑器）"], "at": utcnow()}
            self._transition(project, S_IMPORT_FAILED, actor, "导入失败：执行器未接入")
            self._touch(project)
            self.store.save(project)
            return {"ok": False, "blocked": True, "reason": "importer_not_implemented", "project": project}

    # ---- published catalog + binding
    def published_models(self) -> list[dict]:
        out = []
        for project in self.store.list_projects():
            for version in self.store.list_versions(project["id"]):
                out.append({
                    "modelId": project["id"], "name": version.get("name"), "type": version.get("type"),
                    "version": version.get("version"), "publishedAt": version.get("publishedAt"),
                    "manifestSha256": version.get("manifestSha256"),
                    "engineVerified": False,
                })
        return out

    def bind(self, actor: dict, *, scene_id: str, model_id: str, version) -> dict:
        if not scene_id or not model_id:
            raise StudioError(422, "sceneId 与 modelId 必填", code="invalid_argument")
        if version is None:
            raise StudioError(422, "必须指定精确的已发布版本号（禁止浮动最新版）", code="version_required")
        project = self._require(model_id)
        published = [v for v in project.get("versions", []) if int(v["version"]) == int(version)]
        if project["state"] not in (S_PUBLISHED, S_IMPORTING, S_ENGINE_VERIFIED, S_IMPORT_FAILED) or not published:
            raise StudioError(409, "模型 %s v%s 尚未发布或版本不符（当前状态 %s），禁止绑定正式场景" % (
                model_id, version, STATE_LABELS.get(project["state"], project["state"])),
                code="not_published")
        rows = self.store.load_bindings(scene_id)
        row = {"sceneId": scene_id, "modelId": model_id, "version": int(version),
               "name": project["name"], "type": project["type"],
               "boundBy": actor.get("id"), "boundAt": utcnow()}
        rows = [r for r in rows if not (r["modelId"] == model_id and r["version"] == int(version))]
        rows.append(row)
        self.store.save_bindings(scene_id, rows)
        return row

    def bindings(self, scene_id: str) -> list[dict]:
        return self.store.load_bindings(scene_id)


# ---------------------------------------------------------------------------
# Blender 调用（headless）：模板 / 参数化生成
# ---------------------------------------------------------------------------

TOOLS_BLENDER = SERVICE_DIR / "tools" / "blender"
BLENDER_TIMEOUT_S = 240


def _run_blender(script: Path, args: list[str], exe: Path, timeout: int = BLENDER_TIMEOUT_S) -> subprocess.CompletedProcess:
    cmd = [str(exe), "--background", "--factory-startup", "--python", str(script), "--"] + args
    return subprocess.run(cmd, capture_output=True, text=True, timeout=timeout, check=False)


def blender_template(type_: str, out_dir: Path, exe: Path) -> Path:
    """用 Blender headless 生成空白模板 .blend（只有坐标/单位/命名/校验骨架，没有成品）。"""
    script = TOOLS_BLENDER / "model_studio" / "template.py"
    out = out_dir / ("%s-template.blend" % type_)
    proc = _run_blender(script, [type_, str(out)], exe)
    if proc.returncode != 0 or not out.is_file():
        raise StudioError(500, "Blender 生成模板失败：%s" % (proc.stderr or proc.stdout)[-400:], code="blender_failed")
    return out


def blender_extract(blend: Path, type_: str, out_dir: Path, exe: Path) -> dict:
    """后端复核：headless 重新打开 .blend，导出资产包并产出 manifest（不采信插件上报）。"""
    script = TOOLS_BLENDER / "model_studio" / "extract.py"
    proc = _run_blender(script, [str(blend), type_, str(out_dir)], exe)
    manifest_path = out_dir / "manifest.json"
    if proc.returncode != 0 or not manifest_path.is_file():
        raise StudioError(500, "Blender 复核 .blend 失败：%s" % (proc.stderr or proc.stdout)[-400:], code="blender_failed")
    return json.loads(manifest_path.read_text("utf-8"))


def blender_generate_param(type_: str, spec: dict, out_dir: Path, exe: Path) -> dict:
    script = TOOLS_BLENDER / "model_studio" / "generate.py"
    spec_path = out_dir / "spec.json"
    spec_path.write_text(json.dumps({"type": type_, "spec": spec}, ensure_ascii=False, indent=2), "utf-8")
    proc = _run_blender(script, [str(spec_path), str(out_dir)], exe)
    manifest_path = out_dir / "manifest.json"
    if proc.returncode != 0 or not manifest_path.is_file():
        raise StudioError(500, "Blender 参数化生成失败：%s" % (proc.stderr or proc.stdout)[-500:], code="blender_failed")
    manifest = json.loads(manifest_path.read_text("utf-8"))
    blend = out_dir / "model.blend"
    return {"manifest": manifest, "blendFile": str(blend) if blend.is_file() else None,
            "blendSha256": sha256_file(blend) if blend.is_file() else None}


# ---------------------------------------------------------------------------
# HTTP 路由（/api/v1/model-studio）
# ---------------------------------------------------------------------------

def create_model_studio_router(store: ModelStudioStore, authorize) -> APIRouter:
    """authorize(request, action) -> actor dict。action: read / write / approve。

    所有写接口必须携带 Idempotency-Key（8~128 位）与 expectedRevision（PATCH/submit/approve/publish/import），
    缺幂等键 400；重复 key 同 body 返回首次结果，同 key 不同 body 409。
    """
    service = ModelStudioService(store)
    router = APIRouter(prefix="/api/v1/model-studio", tags=["model-studio"])

    async def _json(request: Request) -> dict:
        try:
            raw = await request.body()
            data = json.loads(raw or b"{}")
        except Exception:
            raise HTTPException(400, "请求体必须是 JSON")
        if not isinstance(data, dict):
            raise HTTPException(400, "请求体必须是 JSON 对象")
        return data

    def _actor(request: Request, action: str) -> dict:
        actor = authorize(request, action)
        if not actor:
            raise HTTPException(401, "需要登录身份")
        return actor

    def _idem(request: Request, body: dict, method: str, path: str):
        key = request.headers.get("Idempotency-Key")
        if not key or not IDEM_RE.match(key):
            raise StudioError(400, "写接口必须携带 Idempotency-Key（8~128 位字母数字）", code="idempotency_key_required")
        fp = sha256_bytes(canonical_json({"m": method, "p": path, "b": body}).encode("utf-8"))
        existing = store.idem_get(key)
        if existing:
            if existing["fingerprint"] != fp:
                raise StudioError(409, "同一个 Idempotency-Key 携带了不同的请求内容", code="idempotency_conflict")
            return key, fp, existing, True
        return key, fp, None, False

    def _wrap(fn):
        @functools.wraps(fn)
        async def inner(*args, **kwargs):
            try:
                return await fn(*args, **kwargs)
            except StudioError as exc:
                return JSONResponse(status_code=exc.status, content={"detail": str(exc), "code": exc.code, "detailData": exc.detail})
            except ParamError as exc:
                return JSONResponse(status_code=422, content={"detail": "参数校验失败", "code": "invalid_params", "errors": exc.errors})
        return inner

    # ---- 读接口
    @router.get("/types")
    def get_types(request: Request):
        _actor(request, "read")
        return {"types": [{
            "type": t, "label": TYPE_LABELS[t], "routes": list(SOURCE_ROUTES),
            "params": PARAM_SPECS[t], "paramDefaults": default_params(t),
            "budget": {"triangles": BUDGET.get(t), "textureMax": MAX_TEXTURE},
            "template": TEMPLATE_REQUIREMENTS.get(t, {}),
        } for t in MODEL_TYPES], "states": [{"key": s, "label": STATE_LABELS[s]} for s in STATES]}

    @router.get("/projects")
    def list_projects(request: Request):
        _actor(request, "read")
        return {"projects": service.list_projects()}

    @router.get("/models/published")
    def published(request: Request):
        _actor(request, "read")
        return {"models": service.published_models()}

    @router.get("/bindings")
    def list_bindings(request: Request, sceneId: str = ""):
        _actor(request, "read")
        if not sceneId:
            raise HTTPException(400, "sceneId 必填")
        return {"bindings": service.bindings(sceneId)}

    @router.get("/projects/{pid}")
    def get_project(pid: str, request: Request):
        _actor(request, "read")
        try:
            return service.get(pid)
        except StudioError as exc:
            return JSONResponse(status_code=exc.status, content={"detail": str(exc), "code": exc.code})

    @router.get("/projects/{pid}/validation")
    def get_validation(pid: str, request: Request):
        _actor(request, "read")
        try:
            return service.validation(pid)
        except StudioError as exc:
            return JSONResponse(status_code=exc.status, content={"detail": str(exc), "code": exc.code})

    # ---- 写接口
    @router.post("/projects")
    async def create_project(request: Request):
        actor = _actor(request, "write")
        body = await _json(request)
        try:
            key, fp, cached, hit = _idem(request, body, "POST", "/projects")
        except StudioError as exc:
            return JSONResponse(status_code=exc.status, content={"detail": str(exc), "code": exc.code, "detailData": exc.detail})
        if hit:
            return JSONResponse(status_code=200, content=cached["payload"])
        try:
            project = service.create_project(actor, type_=body.get("type"), name=body.get("name"),
                                             source_route=body.get("sourceRoute"), spec=body.get("spec"))
        except StudioError as exc:
            return JSONResponse(status_code=exc.status, content={"detail": str(exc), "code": exc.code, "detailData": exc.detail})
        except ParamError as exc:
            return JSONResponse(status_code=422, content={"detail": "参数校验失败", "code": "invalid_params", "errors": exc.errors})
        payload = {"project": project}
        store.idem_put(key, fp, 201, payload)
        return JSONResponse(status_code=201, content=payload)

    @router.patch("/projects/{pid}")
    @_wrap
    async def patch_project(pid: str, request: Request):
        actor = _actor(request, "write")
        body = await _json(request)
        key, fp, cached, hit = _idem(request, body, "PATCH", "/projects/%s" % pid)
        if hit:
            return cached["payload"]
        if "expectedRevision" not in body:
            raise StudioError(400, "缺少 expectedRevision（乐观锁）", code="revision_required")
        project = service.patch(pid, actor, expected_revision=body.get("expectedRevision"),
                                name=body.get("name"), spec=body.get("spec"))
        payload = {"project": project}
        store.idem_put(key, fp, 200, payload)
        return payload

    @router.post("/projects/{pid}/open-blender")
    @_wrap
    async def open_blender(pid: str, request: Request):
        _actor(request, "write")
        body = await _json(request)
        key, fp, cached, hit = _idem(request, body, "POST", "/projects/%s/open-blender" % pid)
        if hit:
            return cached["payload"]
        payload = service.open_blender(pid)
        store.idem_put(key, fp, 200, payload)
        return payload

    @router.post("/projects/{pid}/blender/draft")
    @_wrap
    async def blender_draft(pid: str, request: Request):
        _actor(request, "write")
        body = await _json(request)
        key, fp, cached, hit = _idem(request, body, "POST", "/projects/%s/blender/draft" % pid)
        if hit:
            return cached["payload"]
        payload = service.blender_save_draft(pid, body)
        store.idem_put(key, fp, 200, payload)
        return payload

    @router.post("/projects/{pid}/generate")
    @_wrap
    async def generate(pid: str, request: Request):
        _actor(request, "write")
        body = await _json(request)
        key, fp, cached, hit = _idem(request, body, "POST", "/projects/%s/generate" % pid)
        if hit:
            return cached["payload"]
        if "expectedRevision" not in body:
            raise StudioError(400, "缺少 expectedRevision（乐观锁）", code="revision_required")
        payload = service.generate(pid, _actor(request, "write"), expected_revision=body.get("expectedRevision"))
        store.idem_put(key, fp, 200, payload)
        return payload

    @router.post("/projects/{pid}/submit")
    @_wrap
    async def submit(pid: str, request: Request):
        actor = _actor(request, "write")
        body = await _json(request)
        key, fp, cached, hit = _idem(request, body, "POST", "/projects/%s/submit" % pid)
        if hit:
            return cached["payload"]
        if "expectedRevision" not in body:
            raise StudioError(400, "缺少 expectedRevision（乐观锁）", code="revision_required")
        payload = service.submit(pid, actor, expected_revision=body.get("expectedRevision"), manifest=body.get("manifest"))
        store.idem_put(key, fp, 200, payload)
        return payload

    @router.post("/projects/{pid}/approve")
    @_wrap
    async def approve(pid: str, request: Request):
        actor = _actor(request, "approve")
        body = await _json(request)
        key, fp, cached, hit = _idem(request, body, "POST", "/projects/%s/approve" % pid)
        if hit:
            return cached["payload"]
        if "expectedRevision" not in body:
            raise StudioError(400, "缺少 expectedRevision（乐观锁）", code="revision_required")
        project = service.approve(pid, actor, expected_revision=body.get("expectedRevision"),
                                  decision=body.get("decision"), checks=body.get("checks"), comment=body.get("comment") or "")
        payload = {"project": project}
        store.idem_put(key, fp, 200, payload)
        return payload

    @router.post("/projects/{pid}/publish")
    @_wrap
    async def publish(pid: str, request: Request):
        actor = _actor(request, "write")
        body = await _json(request)
        key, fp, cached, hit = _idem(request, body, "POST", "/projects/%s/publish" % pid)
        if hit:
            return cached["payload"]
        if "expectedRevision" not in body:
            raise StudioError(400, "缺少 expectedRevision（乐观锁）", code="revision_required")
        payload = service.publish(pid, actor, expected_revision=body.get("expectedRevision"))
        store.idem_put(key, fp, 200, payload)
        return payload

    @router.post("/projects/{pid}/import-carla")
    @_wrap
    async def import_carla(pid: str, request: Request):
        actor = _actor(request, "write")
        body = await _json(request)
        key, fp, cached, hit = _idem(request, body, "POST", "/projects/%s/import-carla" % pid)
        if hit:
            return cached["payload"]
        if "expectedRevision" not in body:
            raise StudioError(400, "缺少 expectedRevision（乐观锁）", code="revision_required")
        payload = service.import_carla(pid, actor, expected_revision=body.get("expectedRevision"))
        store.idem_put(key, fp, 200, payload)
        return payload

    @router.post("/bindings")
    @_wrap
    async def bind(request: Request):
        actor = _actor(request, "write")
        body = await _json(request)
        key, fp, cached, hit = _idem(request, body, "POST", "/bindings")
        if hit:
            return cached["payload"]
        row = service.bind(actor, scene_id=body.get("sceneId"), model_id=body.get("modelId"), version=body.get("version"))
        payload = {"binding": row}
        store.idem_put(key, fp, 201, payload)
        return JSONResponse(status_code=201, content=payload)

    return router
