"""Plan, run and review isolated vehicle dynamics trials. No live gateway writes."""
from __future__ import annotations

import argparse
import csv
from datetime import datetime, timezone
import hashlib
import json
import math
import os
from pathlib import Path
import re
import statistics
import sys
import time
import uuid

if __package__:
    from . import dynamics_native as native, vehicle_physics_profile as profiles
    from .dynamics_capture import load_capture
    from .dynamics_metrics import evaluate_case
    from .dynamics_physics import validate_overrides
    from .dynamics_protocol import Actuators, cases_for, disqualifications
    from .dynamics_reference import load_references
    from .dynamics_report import render_report
    from .dynamics_steering import select as select_steering
else:
    import dynamics_native as native
    import vehicle_physics_profile as profiles
    from dynamics_capture import load_capture
    from dynamics_metrics import evaluate_case
    from dynamics_physics import validate_overrides
    from dynamics_protocol import Actuators, cases_for, disqualifications
    from dynamics_reference import load_references
    from dynamics_report import render_report
    from dynamics_steering import select as select_steering


HERE = Path(__file__).resolve().parent
PLAN = "aw-hil.vehicle-dynamics-plan/1"
REPORT = "aw-hil.vehicle-dynamics-report/1"
BLUEPRINTS = ("vehicle.tesla.model3", "vehicle.nissan.patrol")
HISTORY = HERE.parents[4] / "docs/verification/native-wheel-grip-2026-12-11.json"
HISTORY_LF_SHA256 = "6b49e9162e1fb79437af43246d37cbeef4e2b213bf4d3b6e65adbd1fdcf19121"
SIGNALS = ("frame", "simulationS", "tS", "speedMps", "accelMps2", "distanceM", "yawRateDegS",
           "sideslipDeg", "originSlipDeg", "lateralAccelMps2", "roadWheelDeg", "brakePressureKPa",
           "requestedThrottle", "appliedThrottle", "requestedBrake", "appliedBrake", "modelPressureKPa",
           "requestedSteer", "appliedSteer", "commandConfirmedFrame", "xM", "yM", "zM", "yawDeg",
           "frontLeftDeg", "frontRightDeg", "confirmedBrake", "confirmedThrottle", "confirmedSteer",
           "sourceCommandTimeS")


def digest(data):
    return hashlib.sha256(data).hexdigest()


def encoded(data):
    return json.dumps(data, sort_keys=True, ensure_ascii=False, allow_nan=False,
                      separators=(",", ":")).encode("utf-8")


def write(path, data):
    # Exclusive run directory and files. A partial directory has no final manifest.
    with path.open("xb") as out:
        out.write(data)
        out.flush()
        os.fsync(out.fileno())
    checksum = digest(data)
    if profiles._file_hash(path) != checksum:
        raise OSError(f"evidence readback mismatch: {path.name}")
    return checksum


def _code_digest():
    files = [*HERE.glob("dynamics_*.py"), Path(__file__), HERE.parents[4] / "modules/simulation/services/simulation-service/application/runtime/actuator_models.py",
             HERE / "verify_world_dynamics.py", HERE / "vehicle_physics_profile.py",
             HERE.parents[4] / "modules/simulation/services/simulation-service/application/runtime/brake_pad.py",
             HERE.parents[4] / "modules/platform/services/platform-api/app/vehicle_physics.py"]
    return digest(encoded({f.name: digest(f.read_bytes().replace(b"\r\n", b"\n")) for f in files}))


def make_plan(settings, profile=None):
    allowed = {"blueprintId", "loadCase", "surface", "overrides", "actuators", "repeats",
               "maneuvers", "speedsKph"}
    if not isinstance(settings, dict) or set(settings) - allowed:
        raise ValueError("试验配置包含未定义字段")
    blueprint = settings.get("blueprintId", "vehicle.tesla.model3")
    surface = settings.get("surface", "dry")
    load = settings.get("loadCase", "native-baseline")
    if (blueprint not in BLUEPRINTS or surface not in ("dry", "wet") or
            not isinstance(load, str) or not load.isprintable() or not load.strip()
            or len(load) > 160 or load != load.strip()):
        raise ValueError("车型、载荷或路面标识无效")
    if profile is not None and (profile["source"]["blueprintId"] != blueprint or
                                profile["source"]["kind"] != "carla-native"
                                or profile["source"]["engineVersion"] != "1.0"):
        raise ValueError("只能应用同一蓝图的原生档案")
    for key in ("maneuvers", "speedsKph"):
        if key in settings and not isinstance(settings[key], list):
            raise ValueError(f"{key} 必须为数组")
    cases = cases_for(settings.get("repeats", 5), settings.get("maneuvers"), settings.get("speedsKph"))
    plan = dict(schemaVersion=PLAN, blueprintId=blueprint, surface=surface, loadCase=load,
                profile=profile, overrides=validate_overrides(settings.get("overrides")),
                actuators=Actuators(settings.get("actuators")).spec, cases=cases, dtS=native.DT,
                trackSha256=digest(native.TRACK.encode()), softwareSha256=_code_digest())
    plan["diagnosticSteering"] = select_steering(plan)
    return plan


def new_report(source, run_id):
    return dict(schemaVersion=REPORT, runId=run_id, source=source, status="blocked", cases=[],
                startedAt=datetime.now(timezone.utc).isoformat(), productionAccepted=False, reasons=[])


def finish_case(entry, ref):
    case = entry["case"]
    if ref:
        entry["reference"] = ref["samples"]
        entry["referenceEvidence"] = {k: v for k, v in ref.items() if k not in ("samples", "commands")}
    result = evaluate_case(case, entry["samples"], entry.get("reference"), ref["uncertainty"] if ref else None)
    entry["evaluation"] = result
    result["numericStatus"] = result["status"]
    if ref:
        result["referenceSource"] = "file-digest-checked"
        entry["reasons"].extend("参考 · " + r for r in disqualifications(case, ref["samples"]))
    entry["reasons"].extend(disqualifications(case, entry["samples"]))
    if not entry.get("eventComplete"):
        entry["reasons"].append("试验未达到结束条件")
    if not (entry.get("physics", {}).get("applyConfirmed") and entry["physics"].get("restoredBaseline")
            and entry.get("parkConfirmed") and entry.get("destroyConfirmed")):
        entry["reasons"].append("参数、停车或试验车辆清理证据不完整")
    if entry.get("executionError"):
        result["status"] = "fail"
    if entry["reasons"] and result["status"] != "fail":
        result["status"] = "blocked"


def summarize(report):
    groups = {}
    for entry in report["cases"]:
        c = entry["case"]
        group = groups.setdefault(c["id"].rsplit("-r", 1)[0], {"calibration": [], "holdout": []})
        group[c["split"]].append(entry["evaluation"])
    summary = []
    for name, split in groups.items():
        item = {"id": name, "statistics": {}}
        for key in ("calibration", "holdout"):
            item[key] = {label: sum(r["status"] == label for r in split[key])
                         for label in ("pass", "blocked", "fail")}
        values = {}
        for result in split["holdout"]:
            for k, metric in result["metrics"].items():
                if metric["value"] is not None:
                    values.setdefault(k, []).append(metric["value"])
        for key, numbers in values.items():
            item["statistics"][key] = dict(count=len(numbers), mean=statistics.fmean(numbers),
                                           max=max(numbers), stddev=statistics.pstdev(numbers))
        summary.append(item)
    report["groups"] = summary
    report["completed"] = sum(bool(r.get("eventComplete")) for r in report["cases"])
    attempted = {r["case"]["id"] for r in report["cases"]}
    report["unattempted"] = [c["id"] for c in report["plan"]["cases"] if c["id"] not in attempted]
    report["counts"] = {
        name: {label: sum(r["evaluation"][name] == label for r in report["cases"])
               for label in ("pass", "blocked", "fail")}
        for name in ("numericStatus", "status")}
    if any(r["evaluation"]["status"] == "fail" for r in report["cases"]):
        report["status"] = "fail"
    if len(groups) != 24 or any(g["holdout"]["pass"] != 3 or g["calibration"]["pass"] != 2
                                for g in summary):
        report["reasons"].append("工况覆盖或独立重复不足，每组需 2 次标定和 3 次独立留出。")
    report["reasons"].append("独立道路附着、车型标定、轮角来源及执行器精度未签署，整体验收阻塞。")


def run_batch(args, plan, report, out):
    frozen = report["frozenSha256"]
    report.update(referenceCount=0, roadPhysicsVerified=False, calibrationVerified=False)
    report["reasons"].append("载荷与干湿标签按计划登记，天气回读不能证明道路附着或实际轴荷。")
    report["reasons"].append("每步取当前或过去最近的请求。原生制动和转向模型还积分步内变化，20 Hz 下发不能证明步内脉冲已原样重放。")
    refs = load_references(args.references, plan["cases"], plan["blueprintId"], plan["loadCase"],
                           plan["surface"], frozen) if args.references else {}
    report["referenceCount"] = len(refs)
    if len(refs) < len(plan["cases"]):
        report["reasons"].append("未提供完整独立实测输入和真值，未配对工况仅作诊断。")
    if args.mode == "compare":
        report.update(source="external-simulation", captureSha256=args.capture_sha256)
        report["reasons"].append("外部仿真离线复算。文件来源、信号参考点与仪器溯源需要独立核验。")
        for entry in load_capture(args.capture, args.capture_sha256, plan, frozen, refs):
            entry.update(runId=report["runId"], frozenSha256=frozen)
            report["cases"].append(entry)
            identifier = entry["case"]["id"]
            finish_case(entry, refs[identifier])
            write(out / (identifier + ".json"), encoded(entry))
        return
    report["reasons"].append("压力模型和车身原点侧偏估计单列。原生前轮角可能回退到轮姿，不能替代独立仪器。")
    with native.isolated(args.carla_root, args.port, report) as bench:
        report["source"] = "carla-native"
        bench.set_conditions(plan["surface"])
        for case in plan["cases"]:
            entry = dict(case=case, samples=[], reasons=[], runId=report["runId"], frozenSha256=frozen,
                         startedAt=datetime.now(timezone.utc).isoformat(), productionAccepted=False)
            report["cases"].append(entry)
            ref = refs.get(case["id"])
            start = time.monotonic_ns()
            try:
                bench.run(entry, plan, ref)
            except Exception as error:
                entry["executionError"] = type(error).__name__
                entry["reasons"].append(str(error))
                raise
            finally:
                entry.update(elapsedNs=time.monotonic_ns() - start, endedAt=datetime.now(timezone.utc).isoformat())
                finish_case(entry, ref)
                write(out / (case["id"] + ".json"), encoded(entry))


def history(report):
    """Replot the actual low-speed archive, without inventing missing channels."""
    raw = HISTORY.read_bytes()
    if digest(raw.replace(b"\r\n", b"\n")) != HISTORY_LF_SHA256:
        raise ValueError("历史制动档案摘要不符")
    data = json.loads(raw)
    if (data.get("stage") != "complete" or data["engineVersion"] != "1.0" or data["simulationStepSeconds"] != .05
            or data["stopSpeedThresholdMps"] != .15):
        raise ValueError("历史样本来源不符")
    report.update(source="offline", archiveSha256=digest(raw), archiveLfSha256=HISTORY_LF_SHA256,
                  worldId=data["worldId"], engineVersion=data["engineVersion"])
    report["reasons"].append("2026-12-11 CARLA 原生制动档案。旧试验直接设置初速，首点为车道方向速度，后续为三维速率。缺少独立实测，仅作诊断。")
    for blueprint, item in data["vehicles"].items():
        for factor, trial in item["trials"].items():
            first = trial["startFrame"]
            rows = [dict(tS=0., frame=first, speedMps=trial["initialSpeedMps"], distanceM=0.)]
            for i, sample in enumerate(trial["samples"], 1):
                if sample["frame"] != first + i or not all(math.isfinite(sample[k]) for k in ("distanceM", "speedMps")):
                    raise ValueError("历史轨迹存在缺帧或无效数值")
                rows.append({**sample, "tS": i / 20})
            case = dict(id=f"{blueprint} · 轮胎倍率 {factor}", maneuver="emergency",
                        speedKph=trial["initialSpeedMps"] * 3.6)
            event = dict(initialSpeedKph=case["speedKph"], stopTimeS=trial["stopTimeS"],
                         stoppingDistanceM=trial["stopDistanceM"])
            report["cases"].append(dict(case=case, samples=rows, actorId=trial["actorId"],
                                        evaluation=dict(status="blocked", metrics={}, reasons=[], simulation=event),
                                        reasons=["旧档案取连续 3 帧速度 ≤0.15 m/s 的首帧。新试验要求持续 0.5 s 低于 0.1 m/s，不能合并判定。"]))


def publish(out, report):
    report["endedAt"] = datetime.now(timezone.utc).isoformat()
    write(out / "report.json", encoded(report))
    write(out / "report.html", render_report(report).encode("utf-8"))
    with (out / "traces.csv").open("x", encoding="utf-8-sig", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=("caseId", "source", *SIGNALS), extrasaction="ignore",
                                lineterminator="\n")
        writer.writeheader()
        for entry in report["cases"]:
            for key in ("samples", "reference"):
                for sample in entry.get(key) or []:
                    writer.writerow({**sample, "source": key, "caseId": entry["case"]["id"]})
        stream.flush()
        os.fsync(stream.fileno())
    files = {f.name: profiles._file_hash(f) for f in sorted(out.iterdir()) if f.is_file()}
    return write(out / "manifest.json", encoded(dict(runId=report["runId"], sha256=files,
                                                    productionAccepted=False, status=report["status"])))


def verify_output(folder, checksum):
    path = folder / "manifest.json"
    if path.is_symlink() or profiles._file_hash(path) != checksum:
        raise ValueError("归档清单摘要不符")
    manifest = profiles._read(path)
    files = manifest["sha256"]
    if (not isinstance(files, dict) or not {"report.json", "report.html", "traces.csv"} <= files.keys()
            or {f.name for f in folder.iterdir()} != set(files) | {"manifest.json"}
            or "manifest.json" in files or manifest.get("productionAccepted") is not False
            or manifest.get("status") not in ("blocked", "fail")
            or not re.fullmatch("[0-9a-f]{32}", manifest["runId"])):
        raise ValueError("归档文件集合或状态异常")
    for name, expected in files.items():
        file = folder / name
        if file.is_symlink() or not file.is_file() or profiles._file_hash(file) != expected:
            raise ValueError(f"归档文件核对失败 {name}")
    return manifest


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="mode", required=True)
    verify = sub.add_parser("verify")
    verify.add_argument("--dir", required=True, type=Path)
    verify.add_argument("--manifest-sha256", required=True)
    for name in ("plan", "run", "history", "compare"):
        cmd = sub.add_parser(name)
        cmd.add_argument("--out", required=True, type=Path)
        if name != "history":
            cmd.add_argument("--config", type=Path)
            cmd.add_argument("--profile", type=Path)
        if name == "run":
            cmd.add_argument("--carla-root", type=Path, required=True)
            cmd.add_argument("--port", type=native.host.isolated_port, default=27920)
        if name == "compare":
            cmd.add_argument("--capture", required=True, type=Path)
            cmd.add_argument("--capture-sha256", required=True)
        if name in ("run", "compare"):
            cmd.add_argument("--references", type=Path, required=name == "compare")
            cmd.add_argument("--frozen-sha256", required=True)
    args = parser.parse_args(argv)
    try:
        if args.mode == "verify":
            manifest = verify_output(args.dir, args.manifest_sha256)
            print(json.dumps(dict(integrityVerified=True, runId=manifest["runId"],
                                  status=manifest["status"], productionAccepted=False)))
            return 0
        report = new_report("preflight", uuid.uuid4().hex)
        if args.mode != "history":
            plan = make_plan(profiles._read(args.config) if args.config else {},
                             profiles.verify(args.profile) if args.profile else None)
            frozen = digest(encoded(plan))
            report.update(plan=plan, frozenSha256=frozen)
            if args.mode != "plan" and args.frozen_sha256 != frozen:
                raise ValueError("冻结摘要已变化，禁止运行")
        args.out.mkdir(parents=True, exist_ok=False)
        if args.mode != "history":
            write(args.out / "plan.json", encoded(plan))
            write(args.out / "test-pad.xodr", native.TRACK.encode())
        if args.mode == "plan":
            print(json.dumps(dict(frozenSha256=frozen, count=len(plan["cases"]), productionAccepted=False)))
            return 0
        if args.mode == "history":
            history(report)
        else:
            try:
                run_batch(args, plan, report, args.out)
            except Exception as error:
                report["reasons"].insert(0, f"{type(error).__name__} · {error}")
                report["error"] = str(error)
                if not isinstance(error, native.InsufficientMemory):
                    report["status"] = "fail"
            summarize(report)
        checksum = publish(args.out, report)
        verify_output(args.out, checksum)
        print(json.dumps(dict(runId=report["runId"], status=report["status"],
                              manifestSha256=checksum, productionAccepted=False, error=report.get("error"))))
        return 1 if report["status"] == "fail" else 2
    except (OSError, ValueError, TypeError, KeyError, RuntimeError, OverflowError) as error:
        print(f"dynamics: {error}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
