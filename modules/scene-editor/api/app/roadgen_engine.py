"""Bounded offline roadgen process adapter and checked OpenDRIVE 1.7 -> 1.6 conversion."""
from __future__ import annotations

import hashlib
import json
import logging
import math
import os
from pathlib import Path
import subprocess
import tempfile
import threading

from lxml import etree as ET

from .roadgen_validate import (
    MAX_BYTES, ROAD_ORDER, TOOLS, RoadgenUnavailable, configuration, friction_profiles,
    inspect_xodr, parse, read_roads, signal_projection,
)
from .schemas import FrictionSegment, RoadParameters, RoadReference

logger = logging.getLogger(__name__)
MAX_INPUT = 64 * 1024
RUN_TIMEOUT = float(os.environ.get("SCENE_EDITOR_ROADGEN_TIMEOUT", "90"))
SLOT_COUNT = int(os.environ.get("SCENE_EDITOR_ROADGEN_SLOTS", "1"))
if not math.isfinite(RUN_TIMEOUT) or RUN_TIMEOUT <= 0 or SLOT_COUNT <= 0:
    raise ValueError("道路工具超时和执行槽数必须为有限正数")
_SLOTS = threading.BoundedSemaphore(SLOT_COUNT)


class RoadgenBusy(RuntimeError):
    pass


def _decimal(value):
    # Python's shortest round-trip representation preserves precision. Compact
    # exact integers keep the existing canonical serialization of whole metres.
    return str(int(value)) if value == int(value) else repr(float(value))


def _append_signals(roads, parameters):
    for index, signal in enumerate(parameters.signals):
        x, y, z, yaw = signal.x, signal.y, signal.z, math.radians(signal.yawDeg)
        try:
            road, station, offset, heading = signal_projection(roads, x, y)
        except ValueError as exc:
            raise ValueError(f"第 {index + 1} 个信号灯位置超出生成道路") from exc
        group = road.node.find("signals")
        if group is None:
            group = ET.SubElement(road.node, "signals")
        node = ET.SubElement(group, "signal", {
            "s": _decimal(station), "t": _decimal(offset), "id": str(index),
            "name": f"scene-editor/signal/{index}", "dynamic": "yes", "orientation": "none",
            "zOffset": _decimal(z), "type": "1000001", "subtype": "-1",
            "hOffset": _decimal(yaw - heading),
        })
        # The pose contract does not assign a controlled lane. Do not invent
        # validity for a particular lane. Record both physical and logical poses.
        ET.SubElement(node, "positionInertial", {
            "x": _decimal(x), "y": _decimal(y), "z": _decimal(z), "hdg": _decimal(yaw),
        })


def _convert(raw: bytes, parameters: RoadParameters, road_mu: float,
             segments: list[FrictionSegment]) -> bytes:
    root = parse(raw, minor="7")
    if root.find(".//material") is not None or root.find(".//signals") is not None:
        raise ValueError("道路生成器原件已含未约定的摩擦或信号，拒绝覆盖")
    roads = read_roads(root)
    profiles = friction_profiles(roads, road_mu, segments)
    _append_signals(roads, parameters)
    for road in roads.values():
        if any(child.tag not in ROAD_ORDER for child in road.node):
            raise ValueError(f"道路 {road.id} 存在不可转换的 1.7 内容")
        # The exporter writes elevation before planView. Reorder the common
        # subset by the ASAM 1.6 sequence. Never discard an unsupported element.
        road.node[:] = sorted(road.node, key=lambda item: ROAD_ORDER.index(item.tag))
        for lane in road.lanes.values():
            if lane.kind == "driving":
                for station, friction in profiles[road.id]:
                    ET.SubElement(lane.node, "material", {
                        "sOffset": _decimal(station), "friction": _decimal(friction), "surface": "custom",
                    })
    root.find("header").set("revMinor", "6")
    ET.indent(root, space="  ")
    return ET.tostring(root, encoding="utf-8", xml_declaration=True)


def _run(parameters: RoadParameters):
    # The WASM engine owns road geometry only. Friction and arbitrary inertial
    # signal positions are applied exactly once by the bounded 1.6 converter.
    payload = parameters.model_dump(mode="json", exclude={"signals"}, exclude_none=True)
    encoded = json.dumps(payload, separators=(",", ":"), allow_nan=False).encode()
    if len(encoded) > MAX_INPUT:
        raise ValueError("道路几何参数过大")
    home, lock = configuration()
    if not all((TOOLS / name).is_file() for name in ("generate.py", "runner.cjs")):
        raise RoadgenUnavailable("道路工具脚本缺失，请重新部署场景模块")
    env = {k: os.environ[k] for k in ("PATH", "SystemRoot", "TEMP", "TMP", "TMPDIR") if k in os.environ}
    env["SCENE_EDITOR_ROADGEN_HOME"] = str(home)
    with tempfile.TemporaryDirectory(prefix="aw-hil-roadgen-") as work:
        folder = Path(work)
        try:
            completed = subprocess.run(["node", str(TOOLS / "runner.cjs")], input=encoded, cwd=folder,
                                       env=env, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE,
                                       timeout=RUN_TIMEOUT, check=False)
        except (FileNotFoundError, PermissionError) as exc:
            raise RoadgenUnavailable("Node.js 未安装或不可执行，道路生成未接入") from exc
        except subprocess.TimeoutExpired as exc:
            raise TimeoutError("道路生成超过时间限制") from exc
        if completed.returncode == 2:
            rejection = folder / "rejected.txt"
            detail = rejection.read_text(encoding="utf-8")[:512] if rejection.is_file() else "参数无效"
            raise ValueError(f"roadgen 拒绝道路参数：{detail}")
        if completed.returncode:
            logger.error("roadgen exited with %s: %s", completed.returncode,
                         completed.stderr[-2048:].decode("utf-8", "replace"))
            if completed.returncode == 3:
                raise RoadgenUnavailable("道路生成工具缺失、版本不符或摘要异常，请重新安装")
            raise RuntimeError("道路工具执行异常")
        source = folder / "network.xodr"
        if not source.is_file() or source.is_symlink() or not 0 < source.stat().st_size <= MAX_BYTES:
            raise RuntimeError("道路工具未输出有效的有界原件")
        return source.read_bytes(), lock["roadgenRuntime"]


def generate(parameters: RoadParameters, road_mu: float = 0.8,
             segments: list[FrictionSegment] | None = None) -> dict:
    if not isinstance(parameters, RoadParameters):
        raise ValueError("道路参数类型错误")
    if type(road_mu) not in (float, int) or not .1 <= road_mu <= .9:
        raise ValueError("roadMu 必须在 0.1–0.9 之间")
    segments = list(segments or [])
    if len(segments) > 4096 or not all(isinstance(segment, FrictionSegment) for segment in segments):
        raise ValueError("摩擦分段格式错误或超出数量上限")
    if not _SLOTS.acquire(blocking=False):
        raise RoadgenBusy("道路生成槽位已满")
    try:
        raw_source, version = _run(parameters)
        normalized = _convert(raw_source, parameters, road_mu, segments)
        digest = hashlib.sha256(normalized).hexdigest()
        reference = RoadReference(source="opendrive", fileSha256=digest, sourceFileId=digest,
                                  parameters=parameters, segments=segments, roadMu=road_mu)
        validation, preview = inspect_xodr(normalized, reference)
        return {
            "road": reference.model_dump(mode="json", exclude_none=True),
            "sourceXodrSha256": hashlib.sha256(raw_source).hexdigest(),
            "sourceXodr": raw_source.decode("utf-8"),
            "sourceTool": "roadgen", "sourceToolVersion": version,
            "xodrSha256": digest, "xodr": normalized.decode("utf-8"), "sha256": digest,
            "validation": validation, "preview": preview,
        }
    finally:
        _SLOTS.release()
