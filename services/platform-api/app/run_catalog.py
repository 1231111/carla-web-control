"""Read-only Run views and bounded import of existing, verified archives. No gateway requests."""
from __future__ import annotations

from copy import deepcopy
import uuid

from fastapi import APIRouter, HTTPException, Query, Request

from .fleet_runs import TERMINAL, is_fleet


MAX_BACKFILL = 16
_ROLES = ("admin", "operator", "viewer")
_BSM = "vutId seq frame timestampMs x y speedMps yawDeg"
_CONTROL = "throttle brake steer"
_STATE = "vutId actorId x y z yawDeg vx vy vz speedMps speedErrorMps acknowledged requestedLaneOffsetM"


def _run_id(value):
    try:
        if type(value) is str and value == str(uuid.UUID(value)):
            return value
    except ValueError:
        pass
    raise HTTPException(422, "需要规范的 Run UUID")


def _pick(row, fields):
    return {k: row[k] for k in fields.split() if k in row}


def _summary(row):
    # Evaluator notes, raw algorithm parameters and endpoint metadata remain private.
    public = _pick(row, "runId taskId mode state frameCount eventCount alertCount archiveSha256 snapshotSha256 productionAccepted")
    public["assets"] = [_pick(asset, "kind id version sha256") for asset in row["assets"]]
    public["metrics"] = [
        {"evaluationId": m["evaluationId"], "metricId": m["metricId"],
         "value": m["value"] if type(m["value"]) in (int, float, bool) else None}
        for m in row["metrics"]]
    return public


def _public_frame(row):
    """Positive field lists keep future transport extensions private by default."""
    if "recordedFrame" in row:
        measurement = row["recordedFrame"]
        result = {"commandId": row["commandId"], "frame": measurement["frame"],
                  "simulationTime": measurement["simulationTime"], "recordedFrame": measurement}
        if "frameId" in row:
            result.update(_pick(row, "frameId simTime ego participants"))
    else:
        result = _pick(row, "step inputFrame frame simulationTime status alerts")
        result["vehicles"] = []
        for vehicle in row["vehicles"]:
            item = _pick(vehicle, _STATE)
            item["command"] = _pick(vehicle["command"],
                "id commandId vutId frame priority action targetSpeedMps followingDistanceM routeOffsetM")
            item["bsm"] = _pick(vehicle["bsm"], _BSM)
            item["ack"] = _pick(vehicle["ack"], "commandId vutId frame applied speedMps")
            for name in ("requestedControl", "control"):
                item[name] = _pick(vehicle[name], _CONTROL)
            result["vehicles"].append(item)
        event = row.get("injection")
        result["injection"] = None if not event else {
            **_pick(event, "kind step value vutId"), "before": _pick(event["before"], _BSM),
            "after": _pick(event["after"], _BSM) if event["after"] is not None else None}
    if "trafficFrame" in row:
        result["trafficFrame"] = row["trafficFrame"]  # Strict exact-field schema in run_traffic.
    return result


def _failure(exc):
    if isinstance(exc, HTTPException):
        return exc
    if isinstance(exc, (KeyError, FileNotFoundError)):
        return HTTPException(404, "未找到指定 Run 或原生帧")
    if isinstance(exc, OSError):
        return HTTPException(503, "统一归档存储暂不可用")
    return HTTPException(409, "归档未封存、证据不完整或完整性校验未通过")


_ERRORS = (KeyError, TypeError, ValueError, IndexError, AttributeError, OSError, HTTPException)


def run_catalog_router(repository, get_replay_store, fleet_runs, get_tasks, get_evaluations,
                       actor_from_request, require_perm, audit, ok):
    router = APIRouter(prefix="/api/v1/runs")

    def reader(request):
        actor = actor_from_request(request)
        if actor.get("role") not in _ROLES:
            raise HTTPException(403, "没有读取 Run 的权限")
        return actor

    def import_one(run_id):
        matches = [task for task in tuple(get_tasks().values()) if run_id in (task.get("runIds") or [])]
        if len(matches) > 1:
            raise ValueError("ambiguous Run ownership")
        owner = deepcopy(matches[0]) if matches else None
        store = get_replay_store()
        if is_fleet(owner):
            try:
                store.load(run_id)
            except FileNotFoundError:
                pass
            else:
                raise ValueError("multiple archives for Run")
            record = fleet_runs.load(owner, run_id)
            if record["state"] not in TERMINAL:
                raise ValueError("fleet Run still active")
            return repository.ingest_fleet(record, owner)
        replay = store.load(run_id)
        if replay.get("runId") != run_id or replay.get("engine") != "carla" or not replay.get("simulationSnapshot"):
            raise ValueError("legacy or mismatched Run")
        snapshot = replay["simulationSnapshot"]
        task_id = snapshot["components"]["task"]["id"]
        if task_id and owner is None and task_id in get_tasks():
            raise ValueError("task does not own this Run")
        # Restore only bound evaluations. Older unbound reports stay in the legacy store.
        reports = [r for r in tuple(get_evaluations().values())
                   if r.get("runId") == run_id and r.get("taskId") == task_id and r.get("status") == "completed"
                   and (r.get("capabilityEvidence") or {}).get("simulationSnapshotHash") == snapshot["sha256"]]
        latest = max(reports, key=lambda r: (r.get("createdAt") or "", r["id"]), default=None)
        return repository.ingest_single(replay, task=owner, evaluation=deepcopy(latest))

    def lookup(request, run_id, query):
        actor = reader(request)
        _run_id(run_id)
        try:
            try:
                return query()
            except KeyError:
                # A missing frame must not trigger a fresh import of an already indexed Run.
                try:
                    repository.summary(run_id)
                except KeyError:
                    import_one(run_id)
                    audit(actor, "index", "run-archive", run_id, "verified-on-read")
                    return query()
                raise
        except _ERRORS as exc:
            raise _failure(exc) from None

    @router.get("")
    def runs(request: Request, taskId: str | None = Query(None, min_length=1, max_length=128),
             offset: int = Query(0, ge=0, lt=2**53), limit: int = Query(100, ge=1, le=500)):
        reader(request)
        try:
            page = repository.runs(task_id=taskId, offset=offset, limit=limit)
            return ok({**page, "runs": [_summary(item) for item in page["runs"]]})
        except _ERRORS as exc:
            raise _failure(exc) from None

    @router.get("/{run_id}/summary")
    def summary(request: Request, run_id: str):
        return ok(lookup(request, run_id, lambda: _summary(repository.summary(run_id))))

    @router.get("/{run_id}/timeline")
    def timeline(request: Request, run_id: str, offset: int = Query(0, ge=0, lt=2**53),
                 limit: int = Query(100, ge=1, le=500)):
        return ok(lookup(request, run_id, lambda: repository.timeline(run_id, offset=offset, limit=limit)))

    @router.get("/{run_id}/frames/{frame}")
    def frame_detail(request: Request, run_id: str, frame: int):
        if not 0 <= frame < 2**53:
            raise HTTPException(422, "原生帧号越界")
        def project():
            identity, row = repository.frame_evidence(run_id, frame)
            return {**_public_frame(row), **identity}
        return ok(lookup(request, run_id, project))

    @router.post("/backfill")
    def backfill(request: Request, body: dict):
        actor = require_perm(request, "write")
        ids = body.get("runIds")
        if set(body) != {"runIds"} or type(ids) is not list or not 1 <= len(ids) <= MAX_BACKFILL:
            raise HTTPException(422, "一次只能指定 1 至 16 个 Run")
        ids = [_run_id(item) for item in ids]
        if len(set(ids)) != len(ids):
            raise HTTPException(422, "Run 编号重复")
        results = []
        for run_id in ids:
            try:
                result = _summary(import_one(run_id))
                item = {"runId": run_id, "indexed": True, "summary": result}
            except _ERRORS as exc:
                error = _failure(exc)
                item = {"runId": run_id, "indexed": False, "code": error.status_code, "message": error.detail}
            audit(actor, "backfill", "run-archive", run_id, "verified" if item["indexed"] else "rejected")
            results.append(item)
        return ok({"requested": len(ids), "indexed": sum(r["indexed"] for r in results), "results": results})

    return router
