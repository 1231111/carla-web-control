"""P18 数据中心：编目/索引、关联链、归档/保留/清理、导出的纯逻辑。

本模块不依赖 FastAPI（便于单元测试直接调用），只操作调用方传入的
上下文 dict（各域现有记录的内存视图）与 replay 加载回调。

设计要点（A127 起，均为我方提议）：
- 索引由各域现有文件派生（场景、回放、Run 历史、测评、审计），不重复
  复制原始数据：编目条目只存指针（source）与摘要（size/count/
  completeness），查询时现场派生，永不过期。
- Run 记录与 run_history 仅存内存（P13），后端重启后丢失；回放归档、
  测评记录、场景文件重启后仍在。编目如实反映当前内存 + 文件状态。
- 归档记录是清单（manifest）：记录 Run 的数据指针、每项大小与
  sha256 校验和、保留截止时间；不复制回放帧（帧仍在回放文件里，
  归档只做完整性锚点）。清理只删归档清单与过期导出作业文件，永不删
  原始场景/回放/测评记录。
- 导出行数上限 EXPORT_MAX_ROWS=10000（轨迹/指标/日志类导出超限时
  截断并在 missing[] 注明）；导出作业文件保留 EXPORT_JOB_RETENTION_DAYS=30
  天；归档默认保留 DEFAULT_RETENTION_DAYS=90 天。
- PDF 导出只用标准库手写最小合法 PDF（无 reportlab/fpdf，不新装依
  赖）：WinAnsi Helvetica 只支持 ASCII，PDF 正文用英文与 ASCII 标识
  （指标 id、判定、规则版本），中文全量内容见 JSON 导出。
"""

from __future__ import annotations

import csv
import hashlib
import io
import json
from datetime import datetime, timezone

from modules.data_storage.modules.data_center.contracts.carla_raw_sensors import raw_sensor_coverage, raw_sensor_samples
from modules.simulation.api.ports import carla_collision_evidence as _port_simulation_carla_collision_evidence
native_collision_count = _port_simulation_carla_collision_evidence.native_collision_count

CATALOG_CATEGORIES = (
    "Scene", "Vehicle", "Control", "Trajectory", "Sensor",
    "Event", "Log", "Metric", "Report",
)

EXPORT_FORMATS = ("json", "csv", "scenario", "trajectory", "metrics", "logs", "pdf")

EXPORT_MAX_ROWS = 10000
EXPORT_JOB_RETENTION_DAYS = 30
DEFAULT_RETENTION_DAYS = 90

CATALOG_PAGE_LIMIT_DEFAULT = 50
CATALOG_PAGE_LIMIT_MAX = 200


def _parse_iso(value: str | None):
    """Parse an ISO datetime (accepts trailing Z); None/invalid -> None."""
    if not value:
        return None
    try:
        return datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except ValueError:
        return None


def _iso(value) -> str | None:
    if value is None:
        return None
    if isinstance(value, datetime):
        return value.astimezone(timezone.utc).isoformat()
    return str(value)


def _json_size(record) -> int | None:
    try:
        return len(json.dumps(record, ensure_ascii=False))
    except (TypeError, ValueError):
        return None


def _sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _sha256_json(record) -> str | None:
    try:
        return _sha256_bytes(
            json.dumps(record, ensure_ascii=False, sort_keys=True).encode("utf-8"))
    except (TypeError, ValueError):
        return None


# ---------------------------------------------------------------------------
# 编目与索引
# ---------------------------------------------------------------------------

def build_catalog(ctx: dict) -> list[dict]:
    """从各域现有记录派生九类编目条目（只存指针与摘要，不复制数据）。

    ctx 键：scenarios / projects / test_tasks / resources / algorithms /
    run_history / live_run / replays（回放摘要列表）/ evaluations /
    metric_latest / audit_logs / sizes（可选：source -> 文件字节数）。
    """
    scenarios = ctx.get("scenarios") or {}
    projects = ctx.get("projects") or {}
    test_tasks = ctx.get("test_tasks") or {}
    resources = ctx.get("resources") or {}
    algorithms = ctx.get("algorithms") or {}
    run_history = ctx.get("run_history") or []
    live_run = ctx.get("live_run")
    replays = ctx.get("replays") or []
    evaluations = ctx.get("evaluations") or {}
    metric_latest = ctx.get("metric_latest") or {}
    audit_logs = ctx.get("audit_logs") or []
    sizes = ctx.get("sizes") or {}

    entries: list[dict] = []

    def add(category, entry_id, source, created_at, *, project_id=None,
            task_id=None, run_id=None, size=None, count=None,
            completeness="complete"):
        entries.append({
            "id": entry_id, "category": category,
            "projectId": project_id, "taskId": task_id, "runId": run_id,
            "source": source, "createdAt": created_at, "size": size,
            "count": count, "completeness": completeness,
        })

    # Scene：每场景一条（版本数 = 场景文件内版本记录数）。
    for sc in scenarios.values():
        versions = sc.get("versions") or []
        add("Scene", f"scene:{sc.get('id')}", f"scenarios/{sc.get('id')}",
            sc.get("createdAt"), project_id=sc.get("projectId"),
            size=_json_size(sc), count=len(versions))
    # Vehicle / Sensor：每条车辆 / 传感器资源一条。
    for res in resources.values():
        kind = res.get("type")
        if kind == "vehicle":
            add("Vehicle", f"vehicle:{res.get('id')}",
                f"resources/{res.get('id')}", res.get("createdAt"),
                size=_json_size(res), count=1)
        elif kind == "sensor":
            add("Sensor", f"sensor:{res.get('id')}",
                f"resources/{res.get('id')}", res.get("createdAt"),
                size=_json_size(res), count=1)
    # Control / Trajectory / Event：每终态执行一条（Run 历史 + live 记录）。
    # BSM 汇总进 Sensor（bsmCount 为真实施测车辆数）。
    seen_runs: set[str] = set()
    hist_entries = list(run_history)
    if live_run and live_run.get("runId"):
        hist_entries.append({
            "runId": live_run.get("runId"),
            "scenarioId": live_run.get("scenarioId"),
            "startedAt": live_run.get("createdAt"),
            "endedAt": None, "frames": None,
            "simulationTime": None, "collisions": None, "nearMisses": None,
            "bsmCount": None, "bsmVutCount": None,
            "runRecordId": live_run.get("id"),
            "runState": live_run.get("state"),
        })
    replay_by_run = {r.get("runId"): r for r in replays}
    for h in hist_entries:
        run_id = h.get("runId")
        if not run_id or run_id in seen_runs:
            continue
        seen_runs.add(run_id)
        task = _task_for_run(run_id, test_tasks)
        task_id = task.get("id") if task else None
        project_id = task.get("projectId") if task else None
        created = h.get("endedAt") or h.get("startedAt")
        if ((replay_by_run.get(run_id) or {}).get("recording") or {}).get("source") != "carla-gateway":
            add("Control", f"control:{run_id}", f"run-history/{run_id}",
                created, project_id=project_id, task_id=task_id, run_id=run_id,
                size=_json_size(h), count=1)
        bsm_count = h.get("bsmCount")
        if isinstance(bsm_count, int) and bsm_count > 0:
            add("Sensor", f"sensor-bsm:{run_id}", f"run-history/{run_id}",
                created, project_id=project_id, task_id=task_id,
                run_id=run_id, count=bsm_count,
                completeness="complete")
    # Trajectory / Event：每条回放归档一条（重启后仍在，是轨迹事实来源）。
    for rep in replays:
        run_id = rep.get("runId")
        if not run_id:
            continue
        task = _task_for_run(run_id, test_tasks)
        task_id = task.get("id") if task else None
        project_id = task.get("projectId") if task else None
        created = rep.get("createdAt")
        size = sizes.get(f"replays/{run_id}")
        recording = rep.get("recording") or {}
        native = recording.get("source") == "carla-gateway"
        partial = bool(rep.get("truncated") or rep.get("gapCount"))
        if native and recording.get("issuedControlFrames"):
            add("Control", f"control:{run_id}", f"replays/{run_id}",
                created, project_id=project_id, task_id=task_id, run_id=run_id,
                size=size, count=recording["issuedControlFrames"], completeness="partial")
        raw_samples = raw_sensor_samples(recording) if native else 0
        if raw_samples:
            add("Sensor", f"sensor-raw:{run_id}", f"replays/{run_id}#rawSensorArchive",
                created, project_id=project_id, task_id=task_id, run_id=run_id,
                count=raw_samples, completeness="complete" if raw_sensor_coverage(recording) == "complete" else "partial")
        add("Trajectory", f"trajectory:{run_id}", f"replays/{run_id}",
            created, project_id=project_id, task_id=task_id, run_id=run_id,
            size=size, count=rep.get("frameCount") or 0,
            completeness="partial" if partial or native else "complete")
        collisions = native_collision_count(recording) if native else None
        if not native or collisions:
            add("Event", f"events:{run_id}", f"replays/{run_id}",
                created, project_id=project_id, task_id=task_id, run_id=run_id,
                size=size, count=collisions if native else rep.get("eventCount"),
                completeness="partial" if native or partial else "complete")
    # Log：每条审计日志一条（内存最新 1000 条，P16 上限）。
    for entry in audit_logs:
        add("Log", f"log:{entry.get('id')}",
            f"audit-logs/{entry.get('id')}", entry.get("createdAt"),
            size=_json_size(entry), count=1)
    # Metric：每指标定义（最新版）一条。
    for mid, rec in metric_latest.items():
        add("Metric", f"metric:{mid}", f"metrics/{mid}",
            rec.get("createdAt"), size=_json_size(rec), count=1)
    # Report：每条测评记录一条。
    for ev in evaluations.values():
        metrics = ev.get("metrics") or []
        verdict = ev.get("verdict")
        add("Report", f"report:{ev.get('id')}",
            f"evaluations/{ev.get('id')}", ev.get("createdAt"),
            task_id=ev.get("taskId"), run_id=ev.get("runId"),
            size=_json_size(ev), count=len(metrics),
            completeness="partial" if verdict == "incomplete" else "complete")
    entries.sort(key=lambda e: e.get("createdAt") or "", reverse=True)
    return entries


def _task_for_run(run_id: str, test_tasks: dict) -> dict | None:
    for task in test_tasks.values():
        if run_id in (task.get("runIds") or []):
            return task
    return None


def filter_catalog(entries: list[dict], *, category: str | None = None,
                   project_id: str | None = None,
                   task_id: str | None = None,
                   run_id: str | None = None,
                   from_iso: str | None = None,
                   to_iso: str | None = None) -> list[dict]:
    """按类别/项目/任务/Run/时间范围过滤编目（时间按 createdAt）。"""
    start = _parse_iso(from_iso)
    end = _parse_iso(to_iso)
    out = []
    for e in entries:
        if category and e.get("category") != category:
            continue
        if project_id and e.get("projectId") != project_id:
            continue
        if task_id and e.get("taskId") != task_id:
            continue
        if run_id and e.get("runId") != run_id:
            continue
        if start or end:
            created = _parse_iso(e.get("createdAt"))
            if created is None:
                continue
            if created.tzinfo is None:
                created = created.replace(tzinfo=timezone.utc)
            if start and created < start:
                continue
            if end and created > end:
                continue
        out.append(e)
    return out


def paginate(items: list, limit: int, offset: int) -> tuple[list, int]:
    """分页（limit 钳制 1..200，offset >= 0）；返回（当页，总数）。"""
    limit = max(1, min(int(limit), CATALOG_PAGE_LIMIT_MAX))
    offset = max(0, int(offset))
    return items[offset:offset + limit], len(items)


def catalog_overview(entries: list[dict]) -> dict:
    """九类计数与总量（数据总览用）。"""
    counts = {c: 0 for c in CATALOG_CATEGORIES}
    total_size = 0
    for e in entries:
        counts[e["category"]] = counts.get(e["category"], 0) + 1
        if isinstance(e.get("size"), int):
            total_size += e["size"]
    return {"counts": counts, "total": len(entries),
            "totalSize": total_size}


# ---------------------------------------------------------------------------
# 关联链
# ---------------------------------------------------------------------------

def build_lineage(run_id: str, ctx: dict) -> dict | None:
    """任一 Run 的完整关联链；缺失环节标 missing，不编造。

    Run 的事实来源优先级：live 记录 > run_history > 回放归档（重启后
    仍可用）。三者皆无 → 返回 None（调用方答 404）。
    ctx 除 build_catalog 的键外另需：replay_loader(runId) -> 记录或 None、
    scenario_versions（可选：scenarioId -> 版本记录列表）。
    """
    live_run = ctx.get("live_run")
    run_history = ctx.get("run_history") or []
    test_tasks = ctx.get("test_tasks") or {}
    projects = ctx.get("projects") or {}
    scenarios = ctx.get("scenarios") or {}
    algorithms = ctx.get("algorithms") or {}
    evaluations = ctx.get("evaluations") or {}
    replay_loader = ctx.get("replay_loader")

    record = None
    history = None
    if live_run and live_run.get("runId") == run_id:
        record = live_run
    if record is None:
        history = next((h for h in run_history if h.get("runId") == run_id),
                       None)
    replay = None
    if replay_loader is not None:
        try:
            replay = replay_loader(run_id)
        except (FileNotFoundError, ValueError):
            replay = None
    if record is None and history is None and replay is None:
        if not any(e.get("runId") == run_id for e in evaluations.values()):
            return None
    recording = (replay or {}).get("recording") or {}
    native = recording.get("source") == "carla-gateway"

    links: list[dict] = []

    def link(key, label, status, ref=None, detail=""):
        links.append({"key": key, "label": label, "status": status,
                      "id": ref, "detail": detail})

    # Task / Project
    task = _task_for_run(run_id, test_tasks)
    if task:
        link("task", "任务", "present", task.get("id"),
             task.get("name") or "")
        project = projects.get(task.get("projectId") or "")
        if project:
            link("project", "项目", "present", project.get("id"),
                 project.get("name") or "")
        else:
            link("project", "项目", "missing", None,
                 "任务未归属项目" if not task.get("projectId")
                 else f"项目不存在：{task.get('projectId')}")
    else:
        link("task", "任务", "missing", None, "无任务绑定该 Run")
        link("project", "项目", "missing", None, "无任务，故无项目")
    # Run
    state = (record or {}).get("state") or (history or {}).get("runState") \
        or (replay or {}).get("terminalState") or "未知"
    link("run", "Run", "present", run_id, f"状态：{state}")
    # 场景快照
    scenario_id = (record or {}).get("scenarioId") \
        or (history or {}).get("scenarioId") \
        or (replay or {}).get("scenarioId")
    scenario = scenarios.get(scenario_id) if scenario_id else None
    snapshot_hash = (record or {}).get("snapshotHash") \
        or (replay or {}).get("snapshotHash")
    if scenario:
        version = (record or {}).get("version") or (replay or {}).get("version")
        detail = f"{scenario.get('name') or scenario_id}"
        if version:
            detail += f"（版本 {version}）"
        if snapshot_hash:
            detail += f"，快照 {snapshot_hash[:12]}"
        link("scenarioSnapshot", "场景快照", "present", scenario_id, detail)
    else:
        link("scenarioSnapshot", "场景快照", "missing", scenario_id,
             "场景记录不存在" if scenario_id else "Run 未绑定场景")
    # 算法版本
    algo_ref = recording.get("algorithmVersionId") if native else (record or {}).get("algorithmVersionId")
    if algo_ref:
        algo_id = str(algo_ref).split("@")[0]
        algo = algorithms.get(algo_id)
        if native:
            snapshot_hash = recording.get("algorithmSnapshotHash")
            link("algorithmVersion", "算法版本", "present", algo_ref,
                 f"Run 绑定 {algo_ref}" + (f"，快照 {snapshot_hash[:12]}" if snapshot_hash else ""))
        elif algo:
            link("algorithmVersion", "算法版本", "present", algo_ref,
                 f"{algo.get('name') or algo_id}（{algo_ref}）")
        else:
            link("algorithmVersion", "算法版本", "missing", algo_ref,
                 f"算法记录不存在：{algo_id}")
    else:
        link("algorithmVersion", "算法版本", "missing", None, "Run 未绑定算法")
    # 引擎版本
    engine = (record or {}).get("engine") or (replay or {}).get("engine")
    engine_version = (record or {}).get("engineVersion")
    if engine:
        link("engineVersion", "引擎版本", "present", engine,
             f"引擎 {engine}" + (f"，版本 {engine_version}"
                                if engine_version else "（版本未记录）"))
    else:
        link("engineVersion", "引擎版本", "missing", None, "引擎信息缺失")
    # 车辆 / 传感器（取自场景快照；快照缺失时一并缺失）
    snapshot = None
    if scenario:
        snapshot = scenario.get("snapshot") or {}
        versions = scenario.get("versions") or []
        if versions:
            snapshot = (versions[-1].get("snapshot") or snapshot)
    if native:
        source = (recording.get("gateway") or {}).get("source") or {}
        ego = source.get("egoId")
        model = recording.get("egoBlueprint")
        link("vehicles", "车辆", "present" if ego is not None else "missing", str(ego) if ego is not None else None,
             f"CARLA 自车 {ego}" + (f"（{model}）" if model else ""))
        raw_samples = raw_sensor_samples(recording)
        raw_coverage = raw_sensor_coverage(recording)
        if raw_samples:
            detail = f"同一 Run 原始传感器样本 {raw_samples} 份"
            if raw_coverage == "failed":
                detail += "，归档失败，仅部分样本可读"
            elif raw_coverage == "partial":
                detail += "，覆盖不完整"
            link("sensors", "传感器", "present", run_id, detail)
        else:
            detail = "此 Run 未归档可读的原始传感器数据"
            if recording.get("rawSensorArchiveError") == "invalid_summary":
                detail += "，清单校验失败"
            elif raw_coverage == "failed":
                detail += "，清单封存失败"
            link("sensors", "传感器", "missing", None, detail)
    elif snapshot:
        ego = snapshot.get("egoVehicle") or {}
        model = ego.get("model") or ego.get("id") or "ego"
        link("vehicles", "车辆", "present", None, f"自车模型：{model}")
        sensors = snapshot.get("sensors") or []
        link("sensors", "传感器", "present" if sensors else "missing",
             None, f"{len(sensors)} 个传感器" if sensors else "快照无传感器")
    else:
        link("vehicles", "车辆", "missing", None, "无场景快照")
        link("sensors", "传感器", "missing", None, "无场景快照")
    # 事件（回放归档的事件表）
    if native:
        collisions = native_collision_count(recording)
        link("events", "事件", "present" if collisions else "missing", None,
             f"已确认 {collisions} 条原生碰撞事件（稀疏覆盖）" if collisions is not None
             else "此 CARLA Run 缺可核验的原生碰撞证据")
    elif replay is not None:
        events = replay.get("events") or []
        link("events", "事件", "present", None, f"{len(events)} 条事件")
    else:
        link("events", "事件", "missing", None, "无回放归档")
    # 指标 / 测评 / 报告
    evals = [e for e in evaluations.values() if e.get("runId") == run_id]
    if evals:
        latest = max(evals, key=lambda e: e.get("createdAt") or "")
        metrics = latest.get("metrics") or []
        trial = latest.get("emergencyStop") or {}
        conclusion = (f"制动专项 {trial['status']} · 通用评测仅供参考 {latest.get('verdict')}"
                      if trial.get("runId") == run_id and trial.get("status") else f"结论 {latest.get('verdict')}")
        link("metrics", "指标", "present", latest.get("id"),
             f"{len(metrics)} 项指标（规则 {latest.get('ruleVersion')}）")
        link("evaluation", "测评", "present", latest.get("id"),
             f"{conclusion}（{latest.get('createdAt') or ''}）")
        link("report", "报告", "present", latest.get("id"),
             f"测评报告（规则 {latest.get('ruleVersion')}，"
             f"{conclusion}）")
    else:
        link("metrics", "指标", "missing", None, "该 Run 尚未测评")
        link("evaluation", "测评", "missing", None, "该 Run 尚未测评")
        link("report", "报告", "missing", None, "该 Run 尚未测评")
    return {"runId": run_id, "links": links,
            "missingCount": sum(1 for l in links if l["status"] == "missing")}


# ---------------------------------------------------------------------------
# 范围解析与导出
# ---------------------------------------------------------------------------

def resolve_scope(scope: dict, ctx: dict) -> tuple[list[str], list[str]]:
    """把导出范围解析为执行 runId 列表；无法解析的部分进 missing。

    scope：{runId? | taskId? | from?/to?}，三者皆无 = 全部终态 Run。
    已知 Run = Run 历史 / live 记录 / 回放归档 / 测评记录中出现者。
    """
    run_history = ctx.get("run_history") or []
    live_run = ctx.get("live_run")
    replays = ctx.get("replays") or []
    evaluations = ctx.get("evaluations") or {}
    test_tasks = ctx.get("test_tasks") or {}

    known: set[str] = set()
    for h in run_history:
        if h.get("runId"):
            known.add(h["runId"])
    if live_run and live_run.get("runId"):
        known.add(live_run["runId"])
    for r in replays:
        if r.get("runId"):
            known.add(r["runId"])
    for e in evaluations.values():
        if e.get("runId"):
            known.add(e["runId"])

    missing: list[str] = []
    run_id = scope.get("runId")
    task_id = scope.get("taskId")
    from_iso = scope.get("from")
    to_iso = scope.get("to")
    if run_id:
        if run_id in known:
            return [run_id], missing
        missing.append(f"Run 不存在：{run_id}")
        return [], missing
    if task_id:
        task = test_tasks.get(task_id)
        if not task:
            missing.append(f"任务不存在：{task_id}")
            return [], missing
        wanted = [r for r in (task.get("runIds") or []) if r in known]
        for r in (task.get("runIds") or []):
            if r not in known:
                missing.append(f"任务的 Run 无记录：{r}")
        return wanted, missing
    # 时间范围 / 全部：按终态时间（历史 endedAt、回放 createdAt、
    # 测评 createdAt）过滤。
    start = _parse_iso(from_iso)
    end = _parse_iso(to_iso)

    def in_range(ts):
        created = _parse_iso(ts)
        if created is None:
            return start is None and end is None
        if created.tzinfo is None:
            created = created.replace(tzinfo=timezone.utc)
        if start and created < start:
            return False
        if end and created > end:
            return False
        return True

    wanted: set[str] = set()
    for h in run_history:
        if h.get("runId") and in_range(h.get("endedAt") or h.get("startedAt")):
            wanted.add(h["runId"])
    for r in replays:
        if r.get("runId") and in_range(r.get("createdAt")):
            wanted.add(r["runId"])
    for e in evaluations.values():
        if e.get("runId") and in_range(e.get("createdAt")):
            wanted.add(e["runId"])
    return sorted(wanted), missing


def _run_view(run_id: str, ctx: dict) -> dict:
    """一 Run 的聚合视图：记录/历史/回放摘要/测评/任务/场景。"""
    live_run = ctx.get("live_run")
    run_history = ctx.get("run_history") or []
    replays = ctx.get("replays") or []
    evaluations = ctx.get("evaluations") or {}
    test_tasks = ctx.get("test_tasks") or {}
    scenarios = ctx.get("scenarios") or {}
    record = live_run if (live_run and live_run.get("runId") == run_id) else None
    history = next((h for h in run_history if h.get("runId") == run_id), None)
    replay = next((r for r in replays if r.get("runId") == run_id), None)
    evals = [e for e in evaluations.values() if e.get("runId") == run_id]
    evals.sort(key=lambda e: e.get("createdAt") or "")
    task = _task_for_run(run_id, test_tasks)
    scenario_id = (record or {}).get("scenarioId") \
        or (history or {}).get("scenarioId") \
        or (replay or {}).get("scenarioId")
    scenario = scenarios.get(scenario_id) if scenario_id else None
    return {"runId": run_id, "record": record, "history": history,
            "replay": replay, "evaluations": evals, "task": task,
            "scenario": scenario, "scenarioId": scenario_id}


def build_export(scope: dict, fmt: str, ctx: dict,
                 trace_id: str) -> tuple[str, str, bytes, list[str], int]:
    """生成一次导出：返回（文件名，media_type，内容，missing，记录数）。

    只含真实记录；缺失项进 missing，不补造。行数超 EXPORT_MAX_ROWS 时
    截断并在 missing 注明（轨迹/指标/日志类）。
    """
    if fmt not in EXPORT_FORMATS:
        raise ValueError(f"unsupported export format: {fmt}")
    run_ids, missing = resolve_scope(scope, ctx)
    missing = list(missing)
    now = ctx.get("now") or datetime.now(timezone.utc).isoformat()
    views = [_run_view(r, ctx) for r in run_ids]
    replay_loader = ctx.get("replay_loader")

    if fmt == "json":
        bundle = {
            "format": "aw-hil-data-export", "formatVersion": 1,
            "generatedAt": now, "traceId": trace_id,
            "scope": scope, "missing": missing,
            "runs": [_export_run_json(v) for v in views],
        }
        content = json.dumps(bundle, ensure_ascii=False, indent=2).encode("utf-8")
        return "data-export.json", "application/json", content, missing, len(views)
    if fmt == "csv":
        entries = build_catalog(ctx)
        entries = [e for e in entries
                   if (not run_ids or e.get("runId") in run_ids)
                   and (not scope.get("taskId") or e.get("taskId") == scope.get("taskId"))]
        buf = io.StringIO()
        w = csv.writer(buf)
        w.writerow(["id", "category", "projectId", "taskId", "runId",
                    "source", "createdAt", "size", "count", "completeness"])
        for e in entries[:EXPORT_MAX_ROWS]:
            w.writerow([e["id"], e["category"], e.get("projectId") or "",
                        e.get("taskId") or "", e.get("runId") or "",
                        e["source"], e.get("createdAt") or "",
                        e.get("size") if e.get("size") is not None else "",
                        e.get("count") if e.get("count") is not None else "",
                        e["completeness"]])
        if len(entries) > EXPORT_MAX_ROWS:
            missing.append(f"编目行超上限 {EXPORT_MAX_ROWS}，已截断")
        return "data-catalog.csv", "text/csv", buf.getvalue().encode("utf-8"), \
            missing, min(len(entries), EXPORT_MAX_ROWS)
    if fmt == "scenario":
        docs = []
        for v in views:
            sc = v["scenario"]
            if sc is None:
                missing.append(f"Run {v['runId']} 的场景记录缺失")
                continue
            docs.append({"runId": v["runId"], "scenario": sc})
        bundle = {"format": "aw-hil-scenario-export", "formatVersion": 1,
                  "generatedAt": now, "traceId": trace_id,
                  "scenarios": docs, "missing": missing}
        content = json.dumps(bundle, ensure_ascii=False, indent=2).encode("utf-8")
        return "scenarios.json", "application/json", content, missing, len(docs)
    if fmt == "trajectory":
        buf = io.StringIO()
        w = csv.writer(buf)
        w.writerow(["runId", "frameId", "simTime", "egoX", "egoY", "egoYaw",
                    "egoSpeed", "egoAccel", "npcCount"])
        rows = 0
        for v in views:
            if rows >= EXPORT_MAX_ROWS:
                missing.append(f"轨迹行超上限 {EXPORT_MAX_ROWS}，已截断")
                break
            record = None
            if replay_loader is not None:
                try:
                    record = replay_loader(v["runId"])
                except (FileNotFoundError, ValueError):
                    record = None
            if record is None:
                missing.append(f"Run {v['runId']} 无回放归档，轨迹缺失")
                continue
            for fr in (record.get("frames") or []):
                if rows >= EXPORT_MAX_ROWS:
                    missing.append(f"轨迹行超上限 {EXPORT_MAX_ROWS}，已截断")
                    break
                ego = fr.get("ego") or {}
                w.writerow([v["runId"], fr.get("frameId"),
                            fr.get("simTime"), ego.get("x"), ego.get("y"),
                            ego.get("yaw"), ego.get("speed"),
                            ego.get("accel"),
                            len(fr.get("npcs") or [])])
                rows += 1
        return "trajectory.csv", "text/csv", buf.getvalue().encode("utf-8"), \
            missing, rows
    if fmt == "metrics":
        buf = io.StringIO()
        w = csv.writer(buf)
        w.writerow(["runId", "metricId", "metricName", "ruleVersion",
                    "value", "unit", "threshold", "rule", "result",
                    "dataStatus", "detail"])
        rows = 0
        for v in views:
            if not v["evaluations"]:
                missing.append(f"Run {v['runId']} 尚未测评，指标缺失")
                continue
            latest = v["evaluations"][-1]
            for m in (latest.get("metrics") or []):
                if rows >= EXPORT_MAX_ROWS:
                    missing.append(f"指标行超上限 {EXPORT_MAX_ROWS}，已截断")
                    break
                w.writerow([v["runId"], m.get("metricId"), m.get("name"),
                            latest.get("ruleVersion"), m.get("value"),
                            m.get("unit"), m.get("threshold"), m.get("rule"),
                            m.get("result"), m.get("dataStatus"),
                            m.get("detail") or ""])
                rows += 1
        return "metrics.csv", "text/csv", buf.getvalue().encode("utf-8"), \
            missing, rows
    if fmt == "logs":
        events: list[dict] = []
        for v in views:
            record = None
            if replay_loader is not None:
                try:
                    record = replay_loader(v["runId"])
                except (FileNotFoundError, ValueError):
                    record = None
            if record is None:
                missing.append(f"Run {v['runId']} 无回放归档，事件缺失")
                continue
            for e in (record.get("events") or []):
                events.append({"runId": v["runId"], **e})
        audit_logs = ctx.get("audit_logs") or []
        if run_ids:
            wanted = set(run_ids)
            task_ids = {v["task"].get("id") for v in views if v["task"]}
            project_ids = {v["task"].get("projectId") for v in views
                           if v["task"] and v["task"].get("projectId")}
            audit_logs = [a for a in audit_logs
                          if a.get("entityId") in wanted
                          or a.get("entityId") in task_ids
                          or a.get("entityId") in project_ids]
        bundle = {"format": "aw-hil-log-export", "formatVersion": 1,
                  "generatedAt": now, "traceId": trace_id,
                  "events": events, "auditLogs": audit_logs,
                  "missing": missing}
        content = json.dumps(bundle, ensure_ascii=False, indent=2).encode("utf-8")
        return "logs.json", "application/json", content, missing, \
            len(events) + len(audit_logs)
    # fmt == "pdf": 测评报告 PDF（标准库手写，见 build_evaluation_pdf）。
    sections: list[tuple[str, list[str]]] = []
    evaluated = [v for v in views if v["evaluations"]]
    if not evaluated:
        for v in views:
            missing.append(f"Run {v['runId']} 尚未测评，报告缺失")
        sections.append(("Evaluation report (no data)", [
            "No evaluation data in the selected scope.",
            f"Runs in scope: {len(views)}.",
            "Missing items are listed below (see missing[] in the export job).",
        ]))
    for v in evaluated[:10]:
        latest = v["evaluations"][-1]
        trial = latest.get("emergencyStop") or {}
        verdicts = ([f"Emergency stop: {trial['status']}", f"General rules, reference only: {latest.get('verdict')}",
                     "Production acceptance: false"]
                    if trial.get("runId") == v["runId"] and trial.get("status")
                    else [f"Verdict: {latest.get('verdict')}"])
        lines = [
            f"Run: {v['runId']}",
            f"Task: {(v['task'] or {}).get('id') or 'none'}",
            f"Scenario: {v['scenarioId'] or 'missing'}",
            f"Rule version: {latest.get('ruleVersion')}",
            *verdicts,
            f"Evaluated at: {latest.get('createdAt')}",
            "",
            "Metrics (metricId | value | threshold | result | data):",
        ]
        for m in (latest.get("metrics") or []):
            lines.append(
                f"{m.get('metricId')} | {m.get('value')} {m.get('unit') or ''} "
                f"| {m.get('rule')} {m.get('threshold')} | {m.get('result')} "
                f"| {m.get('dataStatus')}")
        comp = latest.get("completeness") or {}
        lines.append("")
        lines.append("Completeness:")
        for key, entry in comp.items():
            lines.append(f"{key}: {entry.get('status')} - "
                         f"{entry.get('detail') or ''}")
        angle = latest.get("bodyVelocityAngle")
        if angle:
            lines.extend(["", "Body velocity angle (CARLA actor-origin estimate, right positive)",
                          f"Forward only, longitudinal >= {angle['minimumAbsLongitudinalMps']} m/s. Diagnostic: {angle['status']}",
                          f"Forward frames: {angle['forwardFrames']} | reverse: {angle['reverseFrames']}",
                          f"Stationary: {angle['stationaryFrames']} | low longitudinal: {angle['lowLongitudinalFrames']}",
                          f"Missing: {angle['missingFrames']} | invalid: {angle['invalidFrames']}"])
            if angle["peakAbsDeg"] is not None:
                lines.append(f"Peak abs: {angle['peakAbsDeg']:.4f} deg at frame {angle['peakFrame']} | RMS: {angle['rmsDeg']:.4f} deg")
            lines.append("CG sideslip unavailable: actor velocity reference point unverified.")
        dynamics = latest.get("dynamicsReceipts")
        dyn_report = latest.get("dynamicsReport")
        if dyn_report:
            # PDF font is ASCII-only: parameter keys + units here, Chinese
            # labels stay in the JSON/API dynamicsReport.
            lines.extend(["", f"Native dynamics | status {dyn_report['status']} | "
                              "baseline | target | readback | restored"])
            for vehicle in dyn_report["vehicles"]:
                lines.append(f"{vehicle['vehicleKey']} | {vehicle['blueprintId']} | "
                             f"{vehicle['resourceId']} v{vehicle['resourceVersion']} | "
                             f"targetCarlaVersion {vehicle['targetCarlaVersion']}")
                for param in vehicle["parameters"]:
                    lines.append(f"  {param['key']} ({param['unit']}) | {param['baseline']} | "
                                 f"{param['target']} | {param['readback']} | {param['restored']}")
            lines.append("Calibration not established | productionAccepted=false")
        elif dynamics:
            applied, restored = dynamics["initialize"], dynamics["stop"]
            lines.extend(["", f"Native mass (kg) | {applied['blueprintId']} | v{applied['resourceVersion']}",
                          f"Before: {applied['beforeMassKg']} | Target: {applied['targetMassKg']}",
                          f"Applied: {applied['readbackMassKg']} | Restored: {restored['readbackMassKg']}",
                          f"Drift: {restored['driftDetected']} | Calibration not established"])
        traffic = latest.get("trafficCoverage")
        if traffic:
            lines.extend(["", f"Native traffic | {traffic['status']} | seed {traffic['plan']['seed']}",
                          f"Observed {traffic['observedFrames']} / {traffic['expectedFrames']} frames",
                          f"Selected {traffic['selectedCount']} / {traffic['actorCount']} | active frames {traffic['activeFrames']}",
                          f"Cleanup restored {traffic['restored']} | productionAccepted=false",
                          f"Plan SHA256 {traffic['planSha256']}", f"Evidence SHA256 {traffic['evidenceSha256']}"])
            for actor in traffic["actors"]:
                lines.extend([f"{actor['id']} | {actor['blueprint']} | actor {actor['actorId']} | {actor['behavior']}",
                              f"Draw {actor['draw']} | selected {actor['selected']} | active {actor['activeSteps']} / {actor['expectedActiveSteps']}"])
        faults = latest.get("sensorFaultCoverage")
        if faults:
            plan = faults["plan"]
            lines.extend(["", f"Sensor input fault: {plan['kind']} | {plan['effect']} | {faults['status']}",
                          f"Start step: {plan['startStep']} | scheduled: {faults['scheduledSteps']} | reached: {faults['reachedSteps']}",
                          f"Observed: {faults['observedSteps']} | missing: {faults['missingSteps']}",
                          f"Input or timing changed: {faults['changedSteps']} | unchanged: {faults['unchangedSteps']}",
                          f"Intercepted: {faults['interceptedSteps']} | delivered: {faults['deliveredSteps']} | safety stop: {faults['safeStopSteps']}",
                          f"Plan SHA256: {faults['planSha256']}", f"Evidence SHA256: {faults['evidenceSha256']}"])
            if "maxRangeM" in plan:
                lines.append(f"Range limit: {plan['maxRangeM']} m")
            if "halfAngleDeg" in plan:
                lines.append(f"Front occlusion half-angle: {plan['halfAngleDeg']} deg")
            if "delayMs" in plan:
                lines.append(f"Requested delivery delay: {plan['delayMs']} ms. Original deadline retained.")
            if plan["effect"] == "freeze":
                lines.append("Frozen measurement source: previous input before onset, with current clock.")
            if "rangeScale" in plan:
                lines.append(f"Range scale: {plan['rangeScale']}")
            if "transmission" in plan:
                lines.append(f"Synthetic LiDAR intensity transmission: {plan['transmission']}")
            lines.append("Isolated algorithm input test only. No sensor calibration or production acceptance.")
        evidence = latest.get("capabilityEvidence")
        if evidence:
            registry = evidence["registry"]
            lines.extend(["", f"Run snapshot: {evidence['simulationSnapshotHash']}",
                          f"Rule source: {evidence['ruleSource']}",
                          f"Capabilities: {registry['version']} | productionAccepted={registry['productionAccepted']}",
                          f"SHA256: {registry['sha256']}", "Clause | status | evidence level | path"])
            lines.extend(f"{item['clause']} | {item['status']} | {item['evidenceLevel']} | {item['productPath']}"
                         for item in registry["capabilities"])
        else:
            lines.append("Run capability evidence unavailable")
        sections.append((f"Evaluation {latest.get('id')}", lines))
    if len(evaluated) > 10:
        missing.append(f"测评报告超 10 条，仅导出前 10 条")
    content = build_pdf_document("AW-HIL Evaluation Report", sections, now)
    return "evaluation-report.pdf", "application/pdf", content, missing, \
        len(evaluated)


def _export_run_json(view: dict) -> dict:
    """一 Run 的 JSON 导出体：记录/历史/回放摘要/测评/场景指针。"""
    return {
        "runId": view["runId"],
        "record": view["record"],
        "history": view["history"],
        "replaySummary": ({
            "frameCount": len((view["replay"] or {}).get("frames") or [])
            if isinstance(view["replay"], dict) and "frames" in view["replay"]
            else (view["replay"] or {}).get("frameCount"),
            "durationSec": (view["replay"] or {}).get("durationSec"),
            "terminalState": (view["replay"] or {}).get("terminalState"),
            "truncated": (view["replay"] or {}).get("truncated"),
            **({"recording": view["replay"]["recording"]} if view["replay"].get("recording") else {}),
        } if view["replay"] else None),
        "taskId": (view["task"] or {}).get("id"),
        "scenarioId": view["scenarioId"],
        "evaluations": view["evaluations"],
        "dynamicsReport": next((e["dynamicsReport"] for e in view["evaluations"]
                                if e.get("dynamicsReport")), None),
    }


# ---------------------------------------------------------------------------
# 归档清单与清理
# ---------------------------------------------------------------------------

def build_archive_record(run_id: str, policy: dict | None, ctx: dict,
                         now_iso: str) -> dict:
    """为一终态 Run 建归档清单（指针 + 大小 + sha256，不复制帧数据）。"""
    view = _run_view(run_id, ctx)
    items: list[dict] = []
    if view["history"] is not None:
        items.append({"category": "Control", "source": f"run-history/{run_id}",
                      "size": _json_size(view["history"]),
                      "sha256": _sha256_json(view["history"])})
    if view["replay"] is not None:
        rep = view["replay"]
        recording = rep.get("recording") or {}
        native = recording.get("source") == "carla-gateway"
        if native and recording.get("issuedControlFrames"):
            items.append({"category": "Control", "source": f"replays/{run_id}",
                          "size": None, "sha256": None, "frameCount": recording["issuedControlFrames"],
                          "completeness": "partial"})
        raw_samples = raw_sensor_samples(recording) if native else 0
        if raw_samples:
            raw_coverage = raw_sensor_coverage(recording)
            items.append({"category": "Sensor", "source": f"replays/{run_id}#rawSensorArchive",
                          "size": None, "sha256": None, "sampleCount": raw_samples,
                          "completeness": "complete" if raw_coverage == "complete" else "partial",
                          "archiveStatus": raw_coverage})
        items.append({"category": "Trajectory",
                      "source": f"replays/{run_id}",
                      "size": (ctx.get("sizes") or {}).get(f"replays/{run_id}"),
                      "sha256": None,
                      "frameCount": rep.get("frameCount"),
                      "truncated": bool(rep.get("truncated"))})
        collisions = native_collision_count(recording) if native else None
        if not native or collisions:
            items.append({"category": "Event", "source": f"replays/{run_id}",
                          "size": (ctx.get("sizes") or {}).get(f"replays/{run_id}"),
                          "sha256": None,
                          "eventCount": collisions if native else rep.get("eventCount"),
                          **({"completeness": "partial"} if native else {})})
    for ev in view["evaluations"]:
        items.append({"category": "Report",
                      "source": f"evaluations/{ev.get('id')}",
                      "size": _json_size(ev),
                      "sha256": _sha256_json(ev),
                      "evaluationId": ev.get("id"),
                      "verdict": ev.get("verdict")})
    retention = (policy or {}).get("retentionDays") or DEFAULT_RETENTION_DAYS
    try:
        retention = int(retention)
    except (TypeError, ValueError):
        retention = DEFAULT_RETENTION_DAYS
    archived_at = datetime.fromisoformat(now_iso.replace("Z", "+00:00"))
    from datetime import timedelta
    retain_until = archived_at + timedelta(days=retention)
    return {
        "runId": run_id,
        "policyId": (policy or {}).get("id"),
        "taskId": (view["task"] or {}).get("id"),
        "scenarioId": view["scenarioId"],
        "archivedAt": now_iso,
        "retainUntil": retain_until.astimezone(timezone.utc).isoformat(),
        "retentionDays": retention,
        "items": items,
        "status": "archived",
    }


def cleanup_impact(archives: list[dict], export_jobs: list[dict],
                   now_iso: str, archive_sizes: dict | None = None) -> dict:
    """清理影响汇总：过期归档清单 + 过期/失败导出作业（文件大小为实测值）。"""
    now = _parse_iso(now_iso) or datetime.now(timezone.utc)
    expired_archives = []
    for a in archives:
        until = _parse_iso(a.get("retainUntil"))
        if until is not None and until <= now:
            expired_archives.append(a)
    expired_jobs = []
    for j in export_jobs:
        if j.get("status") == "failed":
            expired_jobs.append(j)
            continue
        created = _parse_iso(j.get("createdAt"))
        if created is None:
            continue
        if created.tzinfo is None:
            created = created.replace(tzinfo=timezone.utc)
        from datetime import timedelta
        if created + timedelta(days=EXPORT_JOB_RETENTION_DAYS) <= now:
            expired_jobs.append(j)
    sizes = archive_sizes or {}
    archive_bytes = sum(
        int(sizes.get(a.get("id")) or 0) for a in expired_archives)
    job_bytes = sum(int(j.get("fileSize") or 0) for j in expired_jobs)
    return {
        "archives": {"count": len(expired_archives),
                     "bytes": archive_bytes,
                     "ids": [a.get("id") for a in expired_archives]},
        "exportJobs": {"count": len(expired_jobs),
                       "bytes": job_bytes,
                       "ids": [j.get("id") for j in expired_jobs]},
        "totalCount": len(expired_archives) + len(expired_jobs),
        "totalBytes": archive_bytes + job_bytes,
    }


# ---------------------------------------------------------------------------
# 最小合法 PDF（标准库手写，无新依赖）
# ---------------------------------------------------------------------------

def _pdf_escape(text: str) -> str:
    """PDF 字面字符串转义并规约到 ASCII（WinAnsi Helvetica 无中文）。"""
    out = []
    for ch in str(text):
        if ch in ("(", ")", "\\"):
            out.append("\\" + ch)
        elif ord(ch) < 32 or ord(ch) > 126:
            out.append("?")
        else:
            out.append(ch)
    return "".join(out)


def build_pdf_document(title: str, sections: list[tuple[str, list[str]]],
                       generated_at: str) -> bytes:
    """生成多页最小合法 PDF（Helvetica，A4 纵向近似 Letter 尺寸）。"""
    lines: list[tuple[str, bool]] = [(title, True),
                                     (f"Generated at: {generated_at}", False),
                                     ("", False)]
    for heading, body in sections:
        lines.append((heading, True))
        for line in body:
            lines.append((line, False))
        lines.append(("", False))
    per_page = 44
    pages: list[list[tuple[str, bool]]] = [
        lines[i:i + per_page] for i in range(0, len(lines), per_page)] or [[
            (title, True)]]
    # 对象编号：1 目录，2 页面树，3 字体，之后每页两个对象（页 + 内容流）。
    objects: list[bytes] = []
    page_obj_ids = [4 + 2 * i for i in range(len(pages))]
    catalog = ("<< /Type /Catalog /Pages 2 0 R >>").encode("ascii")
    kids = " ".join(f"{pid} 0 R" for pid in page_obj_ids)
    pages_obj = (f"<< /Type /Pages /Kids [{kids}] /Count {len(pages)} >>"
                 ).encode("ascii")
    font_obj = ("<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica "
                "/Encoding /WinAnsiEncoding >>").encode("ascii")
    objects.append(catalog)   # 1
    objects.append(pages_obj)  # 2
    objects.append(font_obj)   # 3
    for i, page_lines in enumerate(pages):
        content_lines = ["BT /F1 11 Tf 14 TL"]
        y = 740
        content_lines.append(f"48 {y} Td")
        for text, is_heading in page_lines:
            size = 14 if is_heading else 11
            content_lines.append(f"/F1 {size} Tf ({_pdf_escape(text)}) Tj T*")
        content_lines.append("ET")
        stream = "\n".join(content_lines).encode("ascii")
        page_obj = (f"<< /Type /Page /Parent 2 0 R "
                    f"/MediaBox [0 0 612 792] /Resources "
                    f"<< /Font << /F1 3 0 R >> >> "
                    f"/Contents {4 + 2 * i + 1} 0 R >>").encode("ascii")
        stream_obj = (f"<< /Length {len(stream)} >>\nstream\n".encode("ascii")
                      + stream + b"\nendstream")
        objects.append(page_obj)
        objects.append(stream_obj)
    out = bytearray(b"%PDF-1.4\n")
    offsets = [0]
    for idx, obj in enumerate(objects, start=1):
        offsets.append(len(out))
        out += f"{idx} 0 obj\n".encode("ascii") + obj + b"\nendobj\n"
    xref_pos = len(out)
    out += f"xref\n0 {len(objects) + 1}\n".encode("ascii")
    out += b"0000000000 65535 f \n"
    for off in offsets[1:]:
        out += f"{off:010d} 00000 n \n".encode("ascii")
    out += (f"trailer\n<< /Size {len(objects) + 1} /Root 1 0 R >>\n"
            f"startxref\n{xref_pos}\n%%EOF\n").encode("ascii")
    return bytes(out)
