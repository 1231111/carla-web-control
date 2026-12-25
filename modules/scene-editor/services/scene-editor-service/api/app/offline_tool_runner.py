"""Owned asynchronous esmini execution and independent bounded record checks.

This validates only the declared OSC subset with the pinned offline player.
No CARLA connection, native asset verification, or physical accuracy claim.
"""
from __future__ import annotations

import asyncio
import csv
from hashlib import sha256
import inspect
import math
from pathlib import Path
import shutil
import tempfile
import threading
from xml.etree import ElementTree as ET

from .export_contract import EXPORT_CONTRACT, ExportError, digest_bytes, safe_relative
from .tool_lock import RECORDING_ARGS, SLOT, admitted_installation, ToolUnavailable
from .tool_process import MAX_OUTPUT, run_process
from .xosc_validation import validate_xosc

MAX_RECORD_BYTES = 8 * 1024 * 1024
STEP_S = .05
TIME_ROUNDING = 0.000001  # Logger writes decimal seconds with six places.
VALUE_ROUNDING = 0.00001  # Six-place logger rounding and native float target storage.
ENTITY_COLUMNS = ["Entity_Name [-]", "Entity_ID [-]", "Current_Speed [m/s]", "Wheel_Angle [deg]",
                  "Wheel_Rotation [-]", "bb_x [m]", "bb_y [m]", "bb_z [m]", "bb_length [m]",
                  "bb_width [m]", "bb_height [m]", "World_Position_X [m]", "World_Position_Y [m]",
                  "World_Position_Z [m]", "Vel_X [m/s]", "Vel_Y [m/s]", "Vel_Z [m/s]",
                  "Acc_X [m/s2]", "Acc_Y [m/s2]", "Acc_Z [m/s2]", "Distance_Travelled_Along_Road_Segment [m]",
                  "Lateral_Distance_Lanem [m]", "lane_id", "lane_offset[m]", "World_Heading_Angle [rad]",
                  "Heading_Angle_Rate [rad/s]", "Relative_Heading_Angle [rad]",
                  "Relative_Heading_Angle_Drive_Direction [rad]", "World_Pitch_Angle [rad]",
                  "Road_Curvature [1/m]", "collision_ids"]


def _result(status, detail, *, passed=False, cleanup=True, **extra):
    return {"contract": EXPORT_CONTRACT, "status": status, "passed": passed,
            "cleanupConfirmed": cleanup, "detail": detail,
            "engineVerified": False, "productionAccepted": False, **extra}


class _OwnedWork:
    """Unconfirmed native ownership must retain its files and process quota."""
    def __init__(self):
        self.path = Path(tempfile.mkdtemp(prefix="aw-hil-esmini-"))
        self.cleanup_confirmed = False

    def __enter__(self):
        return self

    def __exit__(self, *_):
        if self.cleanup_confirmed:
            shutil.rmtree(self.path)


def run_esmini(xosc_bytes: bytes, road_bytes: bytes | None = None, timeout_s: float = 60):
    """Compatibility entry. Never starts a subprocess or blocks an async API."""
    import os
    if not os.environ.get("ESMINI_BIN", "").strip():
        return _result("not-configured", "esmini未配置，不计校验通过", passed=None)
    return _result("async-required", "同步工具入口已停用，请提交可查询、可取消的异步校验作业", passed=None)


async def _phase(callback, value):
    if callback is not None:
        result = callback(value)
        if inspect.isawaitable(result):
            await result


def _record_hash(path):
    if not path.is_file() or path.is_symlink() or not 0 < path.stat().st_size <= MAX_RECORD_BYTES:
        raise ValueError("运行记录缺失、为空、链接或超过8MiB")
    digest = sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(256 * 1024), b""):
            digest.update(chunk)
    return {"sha256": digest.hexdigest(), "bytes": path.stat().st_size}


def _input_unchanged(path, expected_bytes, expected_sha):
    if not path.is_file() or path.is_symlink() or path.stat().st_size != expected_bytes:
        return False
    actual, count = sha256(), 0
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(256 * 1024), b""):
            count += len(chunk)
            if count > expected_bytes:
                return False
            actual.update(chunk)
    return count == expected_bytes and actual.hexdigest() == expected_sha


def _condition(condition, entities, timestamp):
    by_value = condition.find("ByValueCondition/SimulationTimeCondition")
    if by_value is not None:
        actual, leaf = timestamp, by_value
    else:
        by_entity = condition.find("ByEntityCondition")
        if by_entity is None:
            raise ValueError("记录复验不支持此触发类型")
        name = by_entity.find("TriggeringEntities/EntityRef").get("entityRef")
        entity = entities[name]
        leaf = by_entity.find("EntityCondition/SpeedCondition")
        if leaf is not None:
            actual = entity["speed"]
        else:
            leaf = by_entity.find("EntityCondition/RelativeDistanceCondition")
            if leaf is None or leaf.get("relativeDistanceType") != "cartesianDistance" or leaf.get("freespace") != "false":
                raise ValueError("记录复验不支持此距离触发语义")
            other = entities[leaf.get("entityRef")]
            actual = math.dist(entity["position"], other["position"])
    value = float(leaf.get("value"))
    rule = leaf.get("rule")
    return actual > value if rule == "greaterThan" else actual < value if rule == "lessThan" else abs(actual-value) <= TIME_ROUNDING


def validate_record(csv_path: Path, dat_path: Path, xosc_bytes: bytes, evidence: dict):
    """Strict grammar for the independently inspected pinned csv_logger output."""
    csv_evidence, dat_evidence = _record_hash(csv_path), _record_hash(dat_path)
    root = ET.fromstring(xosc_bytes)
    expected_names = {row.get("name") for row in root.findall("Entities/ScenarioObject")}
    duration = max(float(row.get("value")) for row in root.findall("Storyboard/StopTrigger//SimulationTimeCondition"))
    initial = {}
    for private in root.findall("Storyboard/Init/Actions/Private"):
        target = private.find(".//AbsoluteTargetSpeed")
        initial[private.get("entityRef")] = float(target.get("value")) if target is not None else 0.
    actions = []
    for group in root.findall("Storyboard/Story/Act/ManeuverGroup"):
        actor = group.find("Actors/EntityRef").get("entityRef")
        for event in group.findall("Maneuver/Event"):
            speed = event.find(".//AbsoluteTargetSpeed")
            if speed is not None:
                actions.append({"name": event.get("name"), "actor": actor, "speed": float(speed.get("value")),
                                "trigger": event.find("StartTrigger"), "observedAt": None, "confirmedAt": None})
    count, previous, names_by_slot, entity_ids = 0, None, None, None
    first_time, last_time = None, None
    with csv_path.open("r", encoding="utf-8", errors="strict", newline="") as stream:
        reader = csv.reader(stream, skipinitialspace=True)
        lines = [next(reader, None) for _ in range(6)]
        if (any(row is None or len(row) != 1 for row in lines)
                or lines[0][0] != evidence["revision"] or lines[1][0] != "esmini GIT TAG: v3.13.0"
                or not lines[2][0].startswith("esmini GIT BRANCH: ")
                or not lines[3][0].startswith("esmini BUILD VERSION: ")
                or not lines[4][0].startswith("Scenario File Name: ")
                or lines[5][0] != "Number of Vehicles: " + str(len(expected_names))):
            raise ValueError("CSV版本、来源或实体数量头不匹配")
        header = next(reader, None)
        if header is None:
            raise ValueError("CSV缺少列目录")
        expected_header = ["Index [-]", "TimeStamp [s]"]
        for index in range(1, len(expected_names)+1):
            expected_header.extend(f"#{index} {name}" for name in ENTITY_COLUMNS)
        expected_header.append("")
        if header != expected_header:
            raise ValueError("CSV列目录不符合锁定版本，禁止宽松猜测字段")
        for row in reader:
            if len(row) != len(header) or row[-1] != "":
                raise ValueError("CSV记录列数不完整")
            if not row[0].isdigit() or int(row[0]) != count:
                raise ValueError("CSV帧序号不连续")
            timestamp = float(row[1])
            if not math.isfinite(timestamp) or (count == 0 and abs(timestamp) > TIME_ROUNDING):
                raise ValueError("CSV起始时间不是有限零时刻")
            if previous is not None and (timestamp <= previous or abs(timestamp - previous - STEP_S) > TIME_ROUNDING):
                raise ValueError("CSV时间不单调或缺少固定步")
            entities, slot_names, ids = {}, [], []
            for index in range(len(expected_names)):
                values = row[2+index*len(ENTITY_COLUMNS):2+(index+1)*len(ENTITY_COLUMNS)]
                name = values[0]
                if name not in expected_names or name in entities or not values[1].isdigit():
                    raise ValueError("CSV实体身份缺失或重复")
                slot_names.append(name)
                ids.append(int(values[1]))
                numbers = {}
                for column, text in zip(ENTITY_COLUMNS[2:-1], values[2:-1]):
                    value = float(text)
                    if not math.isfinite(value):
                        raise ValueError("CSV存在非有限实体数值")
                    numbers[column] = value
                if values[-1] and not all(part.isdigit() for part in values[-1].split()):
                    raise ValueError("CSV碰撞对象编号格式不符")
                entities[name] = {"speed": numbers["Current_Speed [m/s]"],
                                  "position": [numbers[f"World_Position_{axis} [m]"] for axis in "XYZ"]}
                if count == 0 and abs(entities[name]["speed"] - initial[name]) > VALUE_ROUNDING:
                    raise ValueError("初始速度回读与标准动作不一致")
            if len(set(ids)) != len(ids) or (names_by_slot is not None and (names_by_slot != slot_names or entity_ids != ids)):
                raise ValueError("CSV实体编号或列归属在运行中漂移")
            names_by_slot, entity_ids = slot_names, ids
            for action in actions:
                if action["confirmedAt"] is not None:
                    continue
                if action["observedAt"] is None:
                    groups = action["trigger"].findall("ConditionGroup")
                    if any(all(_condition(c, entities, timestamp) for c in group.findall("Condition")) for group in groups):
                        action["observedAt"] = count
                if action["observedAt"] is not None:
                    if abs(entities[action["actor"]]["speed"] - action["speed"]) <= VALUE_ROUNDING:
                        action["confirmedAt"] = timestamp
                    elif count - action["observedAt"] > 2:
                        raise ValueError("已触发速度动作未在两固定步内回读确认：" + action["name"])
            previous = timestamp
            first_time = timestamp if first_time is None else first_time
            last_time = timestamp
            count += 1
    if count < 2 or last_time is None or last_time + TIME_ROUNDING < duration or last_time > duration + STEP_S + TIME_ROUNDING:
        raise ValueError("记录未达到声明场景时长或超出结束窗口")
    if any(row["observedAt"] is not None and row["confirmedAt"] is None for row in actions):
        raise ValueError("已触发动作没有完成回读")
    return {"passed": True, "csv": csv_evidence, "record": dat_evidence, "frames": count,
            "startTimeS": first_time, "endTimeS": last_time, "durationS": duration,
            "entityNames": names_by_slot, "entityIds": entity_ids,
            "actions": [{key: value for key, value in row.items() if key != "trigger"} for row in actions],
            "scope": "pinned-offline-record-structure-time-entities-and-speed-actions",
            "routeTrackingVerified": False, "nativeAssetsVerified": False, "physicalAccuracyVerified": False}


async def _run_esmini_owned(xosc_bytes, road_bytes=None, *, cancel_event=None, phase_callback=None):
    if cancel_event is None:
        cancel_event = threading.Event()
    if not isinstance(cancel_event, threading.Event):
        return _result("rejected", "取消句柄无效")
    if cancel_event.is_set():
        return _result("cancelled", "作业在启动前已取消")
    validation = await asyncio.to_thread(validate_xosc, xosc_bytes)
    if validation.get("structuralPassed") is not True or validation.get("xsdPassed") is not True:
        return _result("rejected", "输入未通过结构与完整XSD门禁", validation=validation)
    root = ET.fromstring(xosc_bytes)
    logic = root.find("RoadNetwork/LogicFile")
    try:
        road_path = safe_relative(logic.get("filepath"))
    except ExportError:
        return _result("rejected", "道路路径不可安全暂存")
    if type(road_bytes) is not bytes or not 0 < len(road_bytes) <= 2*1024*1024 or road_path.startswith("carla-map/"):
        return _result("rejected", "缺少有界、可独立复读的道路原件")
    try:
        executable, installation, evidence = await admitted_installation(slot_owned=True, cancel_event=cancel_event)
    except ToolUnavailable as exc:
        import os
        missing = not os.environ.get("ESMINI_BIN", "").strip()
        if cancel_event.is_set() and exc.cleanup_confirmed:
            return _result("cancelled", "作业在版本探针期间取消，进程树已确认清理")
        if not exc.cleanup_confirmed:
            return _result("unavailable", "版本探针进程树清理未确认，执行槽保持锁定", cleanup=False)
        return _result("not-configured" if missing else "unavailable", str(exc),
                       passed=None if missing else False, cleanup=exc.cleanup_confirmed)
    if cancel_event.is_set():
        return _result("cancelled", "版本探针后已取消，未启动场景进程")
    input_evidence = {"xoscSha256": digest_bytes(xosc_bytes), "roadSha256": digest_bytes(road_bytes)}
    with _OwnedWork() as owned:
        work = owned.path
        scenario, staged = work / "scene.xosc", work.joinpath(*road_path.split("/"))
        scenario.write_bytes(xosc_bytes)
        staged.parent.mkdir(parents=True, exist_ok=True)
        staged.write_bytes(road_bytes)
        owned_cancel = threading.Event()
        limit_hit = False
        await _phase(phase_callback, "RUNNING")
        if cancel_event.is_set():
            owned.cleanup_confirmed = True
            return _result("cancelled", "启动场景进程前已取消")
        task = asyncio.create_task(run_process([str(executable), "--osc", str(scenario), *RECORDING_ARGS],
                                               cwd=work, timeout=60, cancel_event=owned_cancel, max_output=MAX_OUTPUT))
        try:
            while not task.done():
                if cancel_event.is_set():
                    owned_cancel.set()
                for filename in ("sim.dat", "sim.csv"):
                    path = work / filename
                    if path.exists() and path.stat().st_size > MAX_RECORD_BYTES:
                        limit_hit = True
                        owned_cancel.set()
                await asyncio.sleep(.02)
            process = await task
        except asyncio.CancelledError:
            owned_cancel.set()
            while not task.done():
                try:
                    await asyncio.shield(task)
                except asyncio.CancelledError:
                    continue
            process = task.result()
            owned.cleanup_confirmed = process.get("cleanupConfirmed") is True
            return _result("cancelled", "异步作业已取消并等待进程树收束", cleanup=process.get("cleanupConfirmed") is True)
        base = {**input_evidence, "tool": evidence, "process": process}
        cleanup = process.get("cleanupConfirmed") is True
        owned.cleanup_confirmed = cleanup
        if not cleanup:
            base["preservedArtifactDirectory"] = str(work)
        if limit_hit:
            return _result("output-limit", "运行产物超过8MiB，已停止进程树", cleanup=cleanup, **base)
        if process.get("status") != "ran" or process.get("exitCode") != 0 or not cleanup:
            return _result(process.get("status", "error"), "工具未正常结束或进程树清理未确认", cleanup=cleanup, **base)
        if cancel_event.is_set():
            return _result("cancelled", "作业在产物复验前已取消", **base)
        await _phase(phase_callback, "VALIDATING")
        if cancel_event.is_set():
            return _result("cancelled", "产物复验前已取消", **base)
        try:
            if (not _input_unchanged(scenario, len(xosc_bytes), input_evidence["xoscSha256"])
                    or not _input_unchanged(staged, len(road_bytes), input_evidence["roadSha256"])):
                raise ValueError("运行期间输入原件发生变化")
            # asyncio cancellation does not stop a to_thread worker. Retain its
            # file ownership until it has actually finished before deleting the
            # job directory or releasing the shared process quota.
            validation_task = asyncio.create_task(asyncio.to_thread(validate_record, work/"sim.csv", work/"sim.dat", xosc_bytes, evidence))
            try:
                record = await asyncio.shield(validation_task)
            except asyncio.CancelledError:
                # A second shutdown/cancel request must not revoke the worker's
                # ownership either. Wait for the same task, without restarting
                # verification or treating cancellation as cleanup evidence.
                while not validation_task.done():
                    try:
                        await asyncio.shield(validation_task)
                    except asyncio.CancelledError:
                        continue
                validation_task.result()
                return _result("cancelled", "产物复验期间取消，已等待验证线程结束后清理", **base)
        except (ValueError, OSError, UnicodeError, csv.Error, KeyError, AttributeError) as exc:
            return _result("invalid-output", "进程退出不能证明通过，产物复验失败：" + str(exc), **base)
        if cancel_event.is_set():
            return _result("cancelled", "产物复验期间取消，未发布成功结果", **base)
        return _result("ran", "锁定离线播放器的有界运行记录已独立复验", passed=True, recordValidation=record, **base)


async def run_esmini_async(xosc_bytes, road_bytes=None, *, cancel_event=None, phase_callback=None):
    """One global process slot covers probing, execution, validation and cleanup."""
    if not SLOT.acquire(blocking=False):
        return _result("busy", "离线工具执行槽繁忙，没有等待队列")
    release = False
    if cancel_event is None:
        cancel_event = threading.Event()
    if not isinstance(cancel_event, threading.Event):
        SLOT.release()
        return _result("rejected", "取消句柄无效")
    worker = asyncio.create_task(_run_esmini_owned(xosc_bytes, road_bytes, cancel_event=cancel_event,
                                                  phase_callback=phase_callback))
    try:
        while True:
            try:
                result = await asyncio.shield(worker)
                break
            except asyncio.CancelledError:
                # Convert every shutdown request to the same cancellation
                # intent, never cancellation of the process/validator owner.
                cancel_event.set()
                if worker.done():
                    result = worker.result()
                    break
        release = result.get("cleanupConfirmed") is True
        return result
    except asyncio.CancelledError:
        # Any process owner normally converts cancellation into a structured
        # cleanup result. An unconfirmed unexpected cancellation retains quota.
        return _result("cancelled", "取消后的进程树清理未确认，执行槽保持锁定", cleanup=False)
    except Exception as exc:
        return _result("error", "工具执行或清理异常，执行槽保持锁定：" + type(exc).__name__, cleanup=False)
    finally:
        if release:
            SLOT.release()
