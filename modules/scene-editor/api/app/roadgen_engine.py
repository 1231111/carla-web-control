"""Bounded offline roadgen process adapter and checked OpenDRIVE 1.7 -> 1.6 conversion."""
from __future__ import annotations

import hashlib
import asyncio
import json
import logging
import math
import os
from pathlib import Path
import shutil
import time
import tempfile
import threading
from contextlib import nullcontext

from lxml import etree as ET

from .roadgen_validate import (
    MAX_BYTES, ROAD_ORDER, TOOLS, RoadgenUnavailable, configuration, friction_profiles,
    inspect_xodr, parse, read_roads, signal_projection,
)
from .schemas import FrictionSegment, RoadParameters, RoadReference
from .tool_process import run_process, MAX_OUTPUT, CLEANUP_TIMEOUT_S

logger = logging.getLogger(__name__)
MAX_INPUT = 64 * 1024
RUN_TIMEOUT = float(os.environ.get("SCENE_EDITOR_ROADGEN_TIMEOUT", "15"))
SLOT_COUNT = int(os.environ.get("SCENE_EDITOR_ROADGEN_SLOTS", "1"))
if not math.isfinite(RUN_TIMEOUT) or not 0 < RUN_TIMEOUT <= 15 or SLOT_COUNT != 1:
    raise ValueError("道路工具事务期限须为0至15秒，执行槽必须为1")
_SLOTS = threading.BoundedSemaphore(SLOT_COUNT)


class RoadgenBusy(RuntimeError):
    pass


class RoadgenCleanupUnknown(RuntimeError):
    def __init__(self, directory, evidence):
        super().__init__("道路工具进程树清理未确认，执行槽和目录保留隔离")
        self.evidence = {"cleanupConfirmed": False, "directory": str(directory), "process": evidence}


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


def _sha_file(file):
    file = Path(file).absolute()
    if not file.is_file() or file.is_symlink() or file.resolve() != file:
        raise RoadgenUnavailable("道路工具文件缺失或被重定向")
    digest = hashlib.sha256()
    with file.open("rb") as stream:
        for part in iter(lambda: stream.read(65536), b""):
            digest.update(part)
    return digest.hexdigest()


def _trusted_files():
    home, lock = configuration()
    executable = shutil.which("node")
    if not executable or not Path(executable).is_absolute():
        raise RoadgenUnavailable("Node.js 未安装或不可执行，道路生成未接入")
    executable = Path(executable).absolute()
    expected = {"wheel/" + lock["wheel"]["file"]: lock["wheel"]["sha256"], **lock["runtimeFiles"],
                **{"xsd/" + row["file"]: row["sha256"] for row in lock["xsd"]}}
    files = {str(executable): _sha_file(executable)}
    for name, digest in expected.items():
        file = home / name
        if _sha_file(file) != digest:
            raise RoadgenUnavailable("道路工具安装文件摘要与锁定版本不符")
        files[str(file)] = digest
    # These are the release's own fixed scripts, not client-selected commands.
    for name in ("runner.cjs", "generate.py", "upstream-lock.json"):
        file = TOOLS / name
        files[str(file)] = _sha_file(file)
    return home, lock, str(executable), files


def _unchanged(files):
    if any(_sha_file(Path(name)) != digest for name, digest in files.items()):
        raise RoadgenUnavailable("道路工具文件在执行期间改变，拒绝输出")


async def _owned_process(args, folder, deadline, cancelled, evidence):
    # The fixed request deadline includes the stage-2 owner's worst-case tree
    # cleanup. A 90-second worker cannot outlive a 15-second roads request.
    remaining = deadline - time.monotonic() - CLEANUP_TIMEOUT_S
    if remaining <= 0: raise TimeoutError("道路工具事务剩余时间不足以安全执行及清理")
    env = {key: os.environ[key] for key in ("PATH", "SystemRoot", "TEMP", "TMP", "TMPDIR") if key in os.environ}
    marker = {"cleanupConfirmed": False, "status": "owned-process-starting", "directory": str(folder)}
    evidence.append(marker)
    result = await run_process(args, folder, remaining, cancel_event=cancelled, max_output=MAX_OUTPUT, env=env)
    marker.clear(); marker.update(result)
    if result.get("cleanupConfirmed") is not True:
        raise RoadgenCleanupUnknown(folder, result)
    if result["status"] in {"timeout", "cancelled"}:
        raise TimeoutError("道路工具已超时或取消，所属进程树已回收")
    if result["status"] == "output-limit":
        raise RuntimeError("道路工具输出超过每路512KiB上限")
    if result["status"] != "ran":
        raise RoadgenUnavailable("道路工具进程未完成，不能声明已接入")
    return result


def _version_receipt(value, expected):
    try:
        version = next(json.loads(line) for line in reversed(value.splitlines()) if line.lstrip().startswith("{"))
        if (type(version) is not dict or set(version) != {"node", "pyodide", "roadgen"}
                or not isinstance(version["node"], str) or not version["node"].startswith("v24.")
                or version["pyodide"] != expected["pyodide"] or version["roadgen"] != expected["roadgenRuntime"]):
            raise ValueError("wrong versions")
        return version
    except (ValueError, TypeError, KeyError, StopIteration):
        raise RoadgenUnavailable("实际Node/Pyodide/roadgen版本探针与锁定版本不符") from None


def _parameters(parameters, road_mu, segments):
    if not isinstance(parameters, RoadParameters):
        raise ValueError("道路参数类型错误")
    if type(road_mu) not in (float, int) or not .1 <= road_mu <= .9:
        raise ValueError("roadMu 必须在 0.1–0.9 之间")
    segments = list(segments or [])
    if len(segments) > 4096 or not all(isinstance(segment, FrictionSegment) for segment in segments):
        raise ValueError("摩擦分段格式错误或超出数量上限")
    return segments


def _finish(raw_source, parameters, road_mu, segments, version):
    normalized = _convert(raw_source, parameters, road_mu, segments)
    digest = hashlib.sha256(normalized).hexdigest()
    reference = RoadReference(source="opendrive", fileSha256=digest, sourceFileId=digest,
                              parameters=parameters, segments=segments, roadMu=road_mu)
    validation, preview = inspect_xodr(normalized, reference)
    return {"road": reference.model_dump(mode="json", exclude_none=True),
        "sourceXodrSha256": hashlib.sha256(raw_source).hexdigest(),
        "sourceXodr": raw_source.decode("utf-8"), "sourceTool": "roadgen", "sourceToolVersion": version,
        "xodrSha256": digest, "xodr": normalized.decode("utf-8"), "sha256": digest,
        "validation": validation, "preview": preview}


async def _admitted(parameters=None, road_mu=.8, segments=None, *, timeout=15., cancel_event=None):
    cancelled = cancel_event or threading.Event()
    worker = asyncio.create_task(_admitted_owned(parameters, road_mu, segments, timeout=timeout, cancel_event=cancelled))
    while True:
        try: return await asyncio.shield(worker)
        except asyncio.CancelledError:
            cancelled.set()
            if worker.done(): return worker.result()


async def _admitted_owned(parameters=None, road_mu=.8, segments=None, *, timeout=15., cancel_event=None):
    if type(timeout) not in (int, float) or not math.isfinite(timeout) or not 0 < timeout <= 15:
        raise ValueError("道路事务时限须为0至15秒")
    if not _SLOTS.acquire(blocking=False): raise RoadgenBusy("道路生成或真实版本探针槽位已满")
    deadline, processes = time.monotonic() + min(timeout, RUN_TIMEOUT), []
    cancelled = cancel_event or threading.Event()
    directory = None
    try:
        home, lock, executable, files = await asyncio.to_thread(_trusted_files)
        directory = tempfile.mkdtemp(prefix="aw-hil-roadgen-")
        with nullcontext(Path(directory)) as folder:
            # A version-only probe loads the actual trusted WASM and wheel;
            # file presence alone never turns the tool ready.
            if parameters is None:
                probe = await _owned_process([executable, str(TOOLS / "runner.cjs"), "--probe", str(home)], folder, deadline, cancelled, processes)
                if probe["exitCode"] != 0: raise RoadgenUnavailable("实际道路版本探针失败")
                version = _version_receipt(probe["stdout"], lock)
                await asyncio.to_thread(_unchanged, files)
                return {"status": "ready", "versions": version, "files": files,
                        "processes": processes, "cleanupConfirmed": True}
            payload = parameters.model_dump(mode="json", exclude={"signals"}, exclude_none=True)
            encoded = json.dumps(payload, separators=(",", ":"), allow_nan=False).encode()
            if len(encoded) > MAX_INPUT: raise ValueError("道路几何参数过大")
            (folder / "parameters.json").write_bytes(encoded)
            completed = await _owned_process([executable, str(TOOLS / "runner.cjs"), "--generate", str(home)], folder, deadline, cancelled, processes)
            await asyncio.to_thread(_unchanged, files)
            version = _version_receipt(completed["stdout"], lock)
            if completed["exitCode"] == 2:
                rejection = folder / "rejected.txt"
                if not rejection.is_file() or rejection.is_symlink() or rejection.stat().st_size > 2048:
                    raise RuntimeError("道路拒绝回执缺失或超限")
                raise ValueError("roadgen 拒绝道路参数：" + rejection.read_text(encoding="utf-8")[:512])
            if completed["exitCode"] != 0:
                raise RoadgenUnavailable("道路工具失败或锁定文件校验未通过")
            source = folder / "network.xodr"
            if not source.is_file() or source.is_symlink() or not 0 < source.stat().st_size <= MAX_BYTES:
                raise RuntimeError("道路工具未输出有效的有界原件")
            raw_source = source.read_bytes()
            result = await asyncio.to_thread(_finish, raw_source, parameters, road_mu, segments, version["roadgen"])
            if cancelled.is_set() or time.monotonic() >= deadline:
                raise TimeoutError("道路处理已超过原事务期限或被取消")
            result["toolEvidence"] = {"versions": version, "files": files, "processes": processes, "cleanupConfirmed": True}
            return result
    finally:
        # An unconfirmed process tree must keep the original single slot.
        if all(row.get("cleanupConfirmed") is True for row in processes):
            if directory is not None: shutil.rmtree(directory)
            _SLOTS.release()
        else:
            logger.error("道路工具清理未确认，保留原执行槽与目录：%s", directory)


async def probe_async(*, timeout=15., cancel_event=None):
    return await _admitted(timeout=timeout, cancel_event=cancel_event)


async def generate_async(parameters, road_mu=.8, segments=None, *, timeout=15., cancel_event=None):
    segments = _parameters(parameters, road_mu, segments)
    return await _admitted(parameters, road_mu, segments, timeout=timeout, cancel_event=cancel_event)


def generate(parameters, road_mu=.8, segments=None):
    try: asyncio.get_running_loop()
    except RuntimeError: return asyncio.run(generate_async(parameters, road_mu, segments))
    raise RuntimeError("同步generate不能在事件循环中执行，请await generate_async")
