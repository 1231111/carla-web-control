"""Bounded roadgen process adapter and OpenDRIVE 1.7 -> 1.6 conversion."""
from __future__ import annotations

import hashlib
import json
import math
import os
from pathlib import Path
import subprocess
import tempfile
import threading
import xml.etree.ElementTree as ET

from .roadgen_validate import RoadgenUnavailable, inspect_xodr
from .schemas import FrictionSegment, RoadParameters, RoadReference

TOOLS = Path(__file__).resolve().parents[2] / "tools" / "roadgen"
GENERATOR_VERSION = "0.47.3-dev.3"
MAX_INPUT = 64 * 1024
RUN_TIMEOUT = float(os.environ.get("SCENE_EDITOR_ROADGEN_TIMEOUT", "90"))
_SLOTS = threading.BoundedSemaphore(max(1, int(os.environ.get("SCENE_EDITOR_ROADGEN_SLOTS", "1"))))


class RoadgenBusy(RuntimeError):
    pass


def _home() -> Path:
    value = os.environ.get("SCENE_EDITOR_ROADGEN_HOME", "").strip()
    if not value:
        raise RoadgenUnavailable("道路生成工具未接入，请配置 SCENE_EDITOR_ROADGEN_HOME")
    home = Path(value).expanduser().resolve()
    if not home.is_dir() or home.is_symlink():
        raise RoadgenUnavailable("SCENE_EDITOR_ROADGEN_HOME 不是可信的工具目录")
    return home


def _number(value: float, name: str) -> float:
    if not isinstance(value, (int, float)) or isinstance(value, bool) or not math.isfinite(value):
        raise ValueError(f"{name} 必须为有限数字")
    return float(value)


def _project(road, x, y):
    best = None
    for geometry in road.geometry:
        projected = geometry.project(x, y)
        if projected is None:
            # The roadgen road is line/arc for authoring roads. ParamPoly3 is
            # reserved for connector roads and cannot host an authored signal.
            continue
        station, offset, heading = projected
        if min(road.bounds) - 5 <= offset <= max(road.bounds) + 5:
            candidate = (abs(offset), station, offset, heading)
            if best is None or candidate < best:
                best = candidate
    if best is None:
        raise ValueError("信号灯位置没有投影到生成道路")
    return best[1:]


def _append_signals(root, parameters: RoadParameters):
    if not parameters.signals:
        return
    # Import the bounded parser only after the engine has produced a file.
    from .roadgen_geometry import Road
    roads = [Road(node) for node in root.findall("road") if node.get("junction") == "-1"]
    for index, signal in enumerate(parameters.signals):
        x, y, z, yaw = signal.x, signal.y, signal.z, math.radians(signal.yawDeg)
        candidates = []
        for road in roads:
            try:
                station, offset, heading = _project(road, x, y)
                candidates.append((abs(offset), road, station, offset, heading))
            except ValueError:
                continue
        if not candidates:
            raise ValueError(f"第 {index + 1} 个信号灯位置超出生成道路")
        _, road, station, offset, heading = min(candidates, key=lambda item: item[0])
        signals = road.node.find("signals")
        if signals is None:
            signals = ET.SubElement(road.node, "signals")
        signal_node = ET.SubElement(signals, "signal", {
            "s": f"{station:.12g}", "t": f"{offset:.12g}", "id": str(index),
            "name": f"scene-editor/signal/{index}", "dynamic": "yes", "orientation": "none",
            "zOffset": f"{z:.12g}", "type": "1000001", "subtype": "-1",
            "hOffset": f"{yaw - heading:.12g}",
        })
        ET.SubElement(signal_node, "validity", {"fromLane": "-1", "toLane": "-1"})
        ET.SubElement(signal_node, "positionInertial", {
            "x": f"{x:.12g}", "y": f"{y:.12g}", "z": f"{z:.12g}", "hdg": f"{yaw:.12g}",
        })


def _convert(raw: bytes, parameters: RoadParameters, road_mu: float,
             segments: list[FrictionSegment]) -> bytes:
    try:
        root = ET.fromstring(raw)
    except ET.ParseError as exc:
        raise ValueError(f"roadgen 输出不是 XML：{exc}") from exc
    header = root.find("header")
    if header is None or header.get("revMajor") != "1" or header.get("revMinor") != "7":
        raise ValueError("roadgen 输出不是预期的 OpenDRIVE 1.7")
    header.set("revMinor", "6")
    values: dict[str, list[tuple[float, float]]] = {}
    by_road: dict[str, list[FrictionSegment]] = {}
    for segment in segments:
        by_road.setdefault(segment.roadId, []).append(segment)
    for road in root.findall("road"):
        road_id = road.get("id", "")
        length = float(road.get("length", "0"))
        points = [(0.0, road_mu)]
        for segment in by_road.get(road_id, []):
            if segment.endM > length:
                raise ValueError(f"道路 {road_id} 摩擦分段终点超出里程")
            points.append((segment.startM, segment.roadMu))
            if segment.endM < length:
                points.append((segment.endM, road_mu))
        points = sorted(dict(points).items())
        values[road_id] = points
        for lane in road.findall(".//lane[@type='driving']"):
            # roadgen emits roadMark before material. OpenDRIVE's schema uses
            # material after roadMark, so preserve that ordering.
            for old in lane.findall("material"):
                lane.remove(old)
            for station, friction in points:
                ET.SubElement(lane, "material", {
                    "sOffset": f"{station:.12g}", "friction": f"{friction:.12g}",
                    "surface": "custom",
                })
    _append_signals(root, parameters)
    order = {"link": 0, "type": 1, "planView": 2, "elevationProfile": 3,
             "lateralProfile": 4, "lanes": 5, "objects": 6, "signals": 7,
             "surface": 8, "railroad": 9}
    for road in root.findall("road"):
        road[:] = sorted(road, key=lambda item: order.get(item.tag, 100))
    ET.indent(root, space="  ")
    return ET.tostring(root, encoding="utf-8", xml_declaration=True)


def generate(parameters: RoadParameters, road_mu: float = 0.8,
             segments: list[FrictionSegment] | None = None) -> dict:
    if not isinstance(parameters, RoadParameters):
        raise ValueError("道路参数类型错误")
    road_mu = _number(road_mu, "roadMu")
    if not 0.1 <= road_mu <= 0.9:
        raise ValueError("roadMu 必须在 0.1–0.9 之间")
    segments = list(segments or [])
    payload = parameters.model_dump(mode="json")
    payload["roadMu"] = road_mu
    payload["segments"] = [s.model_dump(mode="json") for s in segments]
    encoded = json.dumps(payload, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    if len(encoded) > MAX_INPUT:
        raise ValueError("道路参数请求过大")
    home = _home()
    if not _SLOTS.acquire(blocking=False):
        raise RoadgenBusy("道路生成槽位已满")
    try:
        with tempfile.TemporaryDirectory(prefix="aw-hil-roadgen-") as work:
            work_path = Path(work)
            command = ["node", str(TOOLS / "runner.cjs")]
            env = os.environ.copy()
            env["SCENE_EDITOR_ROADGEN_HOME"] = str(home)
            try:
                completed = subprocess.run(command, input=encoded, cwd=work_path, env=env,
                                           stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                           timeout=RUN_TIMEOUT, check=False)
            except FileNotFoundError as exc:
                raise RoadgenUnavailable("未找到 Node.js，道路生成未接入") from exc
            except subprocess.TimeoutExpired as exc:
                raise TimeoutError("道路生成超过时间限制") from exc
            if completed.returncode:
                rejection = (work_path / "rejected.txt")
                detail = rejection.read_text(encoding="utf-8") if rejection.exists() else completed.stderr.decode("utf-8", "replace")
                raise ValueError(f"roadgen 拒绝道路参数：{detail[:512]}")
            raw_source = (work_path / "network.xodr").read_bytes()
        source_sha = hashlib.sha256(raw_source).hexdigest()
        normalized = _convert(raw_source, parameters, road_mu, segments)
        normalized_sha = hashlib.sha256(normalized).hexdigest()
        reference = RoadReference(source="opendrive", fileSha256=normalized_sha,
                                  sourceFileId=normalized_sha, parameters=parameters,
                                  segments=segments, roadMu=road_mu)
        validation, preview = inspect_xodr(normalized, reference)
        return {
            "road": reference.model_dump(mode="json", exclude_none=True),
            "sourceXodrSha256": source_sha, "sourceXodr": raw_source.decode("utf-8"),
            "sourceTool": "roadgen", "sourceToolVersion": GENERATOR_VERSION,
            "xodrSha256": normalized_sha, "xodr": normalized.decode("utf-8"),
            "sha256": normalized_sha,
            "validation": validation, "preview": preview,
        }
    finally:
        _SLOTS.release()
