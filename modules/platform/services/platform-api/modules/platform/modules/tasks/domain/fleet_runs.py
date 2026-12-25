"""Task-bound multi-VUT execution. The platform has no CARLA handles or VUT keys."""
from __future__ import annotations

import asyncio
import copy
from datetime import datetime, timezone
import http.client
import hmac
import json
import logging
import os
from pathlib import Path
import re
import tempfile
import threading
import time
import uuid

from fastapi import APIRouter, HTTPException, Request, Query

from modules.simulation.api.ports import capability_registry as _port_simulation_capability_registry
registry_snapshot = _port_simulation_capability_registry.registry_snapshot
from modules.platform.modules.tasks.domain.execution_preflight import content_hash
from modules.platform.modules.tasks.domain.fleet_evidence import evaluate, fleet_traffic_coverage, require, snapshot, validate_source, verify_snapshot
from modules.platform.modules.system.api.ports import management_store as _port_system_management_store
default_management_dir = _port_system_management_store.default_management_dir

logger = logging.getLogger("app.fleet_runs")
BAD = (ValueError, KeyError, TypeError, AttributeError, OverflowError, OSError, http.client.HTTPException)
TERMINAL = ("STOPPED", "FAILED")
_file_lock = threading.Lock()


def receipt_mac(receipt):
    key = os.environ.get("AW_HIL_FLEET_KEY", "")
    require(re.fullmatch("[!-~]{32,4096}", key), "缺少归档核验凭据")
    # The authenticated framesSha256 is recomputed over every archived frame in evaluate().
    fields = {k: v for k, v in receipt.items() if k not in ("frames", "receiptMac")}
    message = ("aw-hil.fleet-receipt/1:" + content_hash(fields)).encode()
    return hmac.new(key.encode(), message, "sha256").hexdigest()


def verify_receipt(receipt):
    tag = receipt.get("receiptMac")
    require(isinstance(tag, str) and hmac.compare_digest(receipt_mac(receipt), tag), "四车封存认证失败")


def is_fleet(task):
    cfg = (task or {}).get("executionConfig") or {}
    return bool(task and ("fleetSnapshot" in (task.get("frozenInputs") or {})
                         or cfg.get("mode") == "multi-vut" and ("cloudControl" in cfg or "bsm" in cfg)))


def request_engine(path, body=None):
    key = os.environ.get("AW_HIL_FLEET_KEY", "")
    url = os.environ.get("AW_HIL_CARLA_GATEWAY_URL", "http://127.0.0.1:8001")
    require(os.environ.get("AW_HIL_FLEET_GATEWAY_URL", url) == url,
            "单车和四车必须使用同一仿真运行时")
    match = re.fullmatch(r"http://127\.0\.0\.1:([1-9][0-9]{0,4})", url)
    require(os.environ.get("AW_HIL_ENABLE_FLEET") == "1" and match and re.fullmatch("[!-~]{32,4096}", key),
            "未部署隔离四车网关")
    conn = http.client.HTTPConnection("127.0.0.1", int(match[1]), timeout=7.)
    try:
        raw = json.dumps(body, allow_nan=False).encode() if body is not None else None
        conn.request("POST" if body is not None else "GET", "/api/engine/fleet/" + path, raw,
                     headers={"X-AIStar-Execution-Key": key, "Content-Type": "application/json"})
        response = conn.getresponse()
        if response.status != 200:
            raise ValueError("gateway did not confirm operation")
        payload = response.read(4 * 1024 * 1024 + 1)
        require(len(payload) <= 4 * 1024 * 1024, "gateway response too large")
        result = json.loads(payload)
        require(type(result) is dict, "invalid gateway response")
        return result
    finally:
        conn.close()


def _store(path, record):
    path.parent.mkdir(exist_ok=True, parents=True)
    with tempfile.NamedTemporaryFile("w", encoding="utf8", delete=False, dir=path.parent) as tmp:
        try:
            json.dump({"data": record, "sha256": content_hash(record)}, tmp, allow_nan=False)
            tmp.flush()
            os.fsync(tmp.fileno())
        except Exception:
            tmp.close()
            Path(tmp.name).unlink(missing_ok=True)
            raise
    pending = Path(tmp.name)
    try:
        # Windows readers may briefly deny replacement. Retry only the rename
        # of these already-synced bytes, never an engine request or a new write.
        for attempt in range(6):
            try:
                with _file_lock:
                    pending.replace(path)
                return
            except PermissionError as exc:
                if getattr(exc, "winerror", None) not in (5, 32, 33) or attempt == 5:
                    raise
                time.sleep(.005 * 2**attempt)
    finally:
        pending.unlink(missing_ok=True)


def _now():
    return datetime.now(timezone.utc).isoformat()


class FleetRuns:
    def __init__(self, *, directory=None, send=request_engine, repository=None):
        self.repository = repository
        self.directory = Path(directory) if directory else default_management_dir() / "fleet-runs"
        self.send = send
        self.watchers = {}
        self.locks = {}

    async def readiness(self):
        try:
            source = await asyncio.to_thread(self.send, "readiness")
            validate_source(source)
            return {k: source[k] for k in ("ready", "reason", "mode", "worldId", "gatewayId", "map",
                                           "cloudVersion", "policyVersion", "scenarioVersionId")}
        except BAD:
            return {"ready": False, "reason": "隔离四车服务未就绪，请检查专用空世界、云控部署与运行锁"}

    async def freeze(self, task, dynamics=None):
        source = await self.readiness()
        if not source["ready"]:
            raise HTTPException(409, source["reason"])
        try:
            return snapshot(task, source, registry_snapshot(), dynamics)
        except BAD as exc:
            raise HTTPException(400, str(exc) if "动力学" in str(exc) else
                                "无效的地图版本、车辆、云控策略或隔离注入参数") from exc

    async def preflight(self, task):
        frozen = (task.get("frozenInputs") or {}).get("fleetSnapshot") or {}
        if not frozen.get("dynamicsBinding"):
            return {"ready": False, "binding": None,
                    "reason": "该四车任务未绑定逐车动力学档案（历史任务），"
                              "请按 V1-V4 绑定档案后重新创建任务"}
        try:
            verify_snapshot(frozen, task)
            current = await self.freeze(task)
            require(frozen["sha256"] == current["sha256"], "source changed")
            return {"ready": True, "reason": "", "binding": {"simulationSnapshot": current}}
        except (*BAD, HTTPException):
            return {"ready": False, "reason": "任务、注册表、地图或隔离网关身份已变化，或世界正在运行", "binding": None}

    def path(self, run_id):
        require(str(uuid.UUID(run_id)) == run_id, "invalid run id")
        return self.directory / (run_id + ".json")

    def load(self, task, run_id):
        try:
            require(task["runIds"] == [run_id], "task reference mismatch")
            with _file_lock:
                encoded = self.path(run_id).read_bytes()
            raw = json.loads(encoded)
            record = raw["data"]
            snap = record["simulationSnapshot"]
            verify_snapshot(snap, task)
            require(record["state"] in (*TERMINAL, "CREATED", "RUNNING", "UNKNOWN")
                    and record["productionAccepted"] is False, "invalid fleet state or acceptance claim")
            if record["state"] not in TERMINAL:
                require(record["report"] is None and "archive" not in record and "endedAt" not in record,
                        "archived record cannot become active")
            if record["state"] == "CREATED":
                require(record["completedSteps"] == 0 and "requestedAt" not in record and "stopRequested" not in record,
                        "submitted Run cannot become a draft")
            require(raw["sha256"] == content_hash(record) and record["runId"] == record["id"] == run_id
                    and record["taskId"] == task["id"] and task["runSnapshotHashes"][run_id] == snap["sha256"],
                    "broken fleet Run binding")
            if record["state"] in TERMINAL:
                receipt = record["archive"]
                verify_receipt(receipt)
                require(record["state"] == receipt["state"] and record["completedSteps"] == len(receipt["frames"])
                        and record["reason"] == receipt["reason"]
                        and record["report"] == evaluate(run_id, snap, receipt), "report mismatch")
            return record
        except BAD as exc:
            raise HTTPException(409, "四车 Run 归档缺失或完整性核验失败") from exc

    @staticmethod
    def view(record):
        return {k: v for k, v in record.items() if k != "archive"}

    def task_states(self, task):
        rows = []
        for run_id in task["runIds"]:
            try:
                rec = self.load(task, run_id)
                complete = (rec.get("report") or {}).get("complete") is True
                state = "COMPLETED" if complete else rec["state"]
                rows.append({"runId": run_id, "state": state if state != "UNKNOWN" else "unknown",
                             "frames": rec["completedSteps"], "scenarioId": task["scenarioVersionId"],
                             "dataStatus": "complete" if complete else "incomplete"})
            except HTTPException:
                rows.append({"runId": run_id, "state": "unknown", "dataStatus": "incomplete"})
        return rows

    async def create(self, task, expected, persist):
        frozen = (task.get("frozenInputs") or {}).get("fleetSnapshot") or {}
        if not frozen.get("dynamicsBinding"):
            raise HTTPException(409, "该四车任务未绑定逐车动力学档案（历史任务），"
                                     "禁止新建 Run，请按 V1-V4 绑定档案后重新创建任务")
        if not expected or task["status"] == "cancelled":
            raise HTTPException(409, "请先预检四车任务")
        if not task["runIds"]:
            check = await self.preflight(task)
            if not check["ready"] or check["binding"]["simulationSnapshot"]["sha256"] != expected:
                raise HTTPException(409, "多车任务已变化，需重新预检")
        # No await between the second existence test and durable task binding.
        if task["runIds"]:
            record = self.load(task, task["runIds"][0])
            if record["simulationSnapshot"]["sha256"] != expected:
                raise HTTPException(409, "已绑定不同快照")
            return self.view(record)
        run_id = str(uuid.uuid4())
        record = {"id": run_id, "runId": run_id, "taskId": task["id"], "state": "CREATED", "createdAt": _now(),
                  "simulationSnapshot": task["frozenInputs"]["fleetSnapshot"], "reason": "", "completedSteps": 0,
                  "productionAccepted": False, "report": None}
        _store(self.path(run_id), record)
        previous = copy.deepcopy(task)
        task.update(runIds=[run_id], runSnapshotHashes={run_id: expected}, status="submitted", updatedAt=_now())
        persist("test-tasks", task["id"], previous)
        return record

    async def refresh(self, task, run_id):
        async with self.locks.setdefault(run_id, asyncio.Lock()):
            record = await asyncio.to_thread(self.load, task, run_id)
            if record["state"] not in ("RUNNING", "UNKNOWN"):
                return record
            before = record["state"], record["reason"], record["completedSteps"]
            try:
                data = await asyncio.to_thread(self.send, run_id)
                snap = record["simulationSnapshot"]
                require(data["runId"] == run_id and data["snapshotHash"] == snap["sha256"]
                        and data["state"] in (*TERMINAL, "RUNNING", "UNKNOWN")
                        and type(data["completedSteps"]) is int and record["completedSteps"] <= data["completedSteps"]
                        <= snap["executionConfig"]["cloudControl"]["steps"], "invalid gateway receipt")
                if data["state"] in TERMINAL:
                    verify_receipt(data)
                    report = evaluate(run_id, snap, data)
                    record.update(report=report, archive=data, endedAt=_now())
                record.update(state=data["state"], reason=data["reason"], completedSteps=data["completedSteps"])
            except BAD:
                logger.warning("Fleet receipt not confirmed for %s", run_id, exc_info=True)
                record.update(state="UNKNOWN", reason="执行或证据未确认，仅可查询原 Run")
            if before != (record["state"], record["reason"], record["completedSteps"]):
                await asyncio.to_thread(_store, self.path(run_id), record)
            if record["state"] in TERMINAL and self.repository is not None:
                try:
                    await asyncio.to_thread(self.repository.ingest_fleet, record, task)
                except (ValueError, OSError, TypeError, KeyError):
                    logger.exception("Run index publication failed for %s", run_id)
                    record["repositoryError"] = "统一目录写入未确认，源归档保留，请按 Run 回填"
                    await asyncio.to_thread(_store, self.path(run_id), record)
            return record

    async def _watch(self, task, run_id):
        try:
            for _ in range(600):
                await asyncio.sleep(.5)
                record = await self.refresh(task, run_id)
                if record["state"] in TERMINAL:
                    return
        except Exception:
            logger.exception("Four-VUT readback failed, no execution retry")
        finally:
            self.watchers.pop(run_id, None)

    async def command(self, task, run_id, action):
        async with self.locks.setdefault(run_id, asyncio.Lock()):
            record = self.load(task, run_id)
            snap = record["simulationSnapshot"]
            if action == "start":
                if record["state"] != "CREATED" or task["status"] != "submitted":
                    raise HTTPException(409, "本 Run 已提交，请只读核对")
                if not (await self.preflight(task))["ready"]:
                    raise HTTPException(409, "四车启动前复核未通过")
                body = {"simulationSnapshot": snap}
            elif action == "stop" and record["state"] == "RUNNING" and not record.get("stopRequested"):
                body = {}
                record["stopRequested"] = True
            else:
                raise HTTPException(409, "当前 Run 不允许该操作")
            # If the process exits after dispatch, restart performs GET by Run ID only.
            record.update(state="UNKNOWN", reason="等待网关确认", requestedAt=_now())
            _store(self.path(run_id), record)
            try:
                receipt = await asyncio.to_thread(self.send, run_id + "/" + action, body)
                require(receipt["runId"] == run_id, "gateway Run mismatch")
                if action == "start":
                    require(receipt["snapshotHash"] == snap["sha256"] and receipt["state"] == "RUNNING",
                            "unexpected gateway result")
                    record.update(state="RUNNING", reason="")
                else:
                    require(receipt["stopRequested"] is True, "stop unconfirmed")
                    record.update(reason="已请求停止，等待恢复回读")
                _store(self.path(run_id), record)
            except BAD:
                pass  # Command outcome unknown. Do not reissue it.
            if run_id not in self.watchers:
                self.watchers[run_id] = asyncio.create_task(self._watch(task, run_id))
            return self.view(record)


def fleet_router(service, get_tasks, require_perm, audit, ok):
    router = APIRouter(prefix="/api/v1/cloud-control")

    def lookup(run_id):
        for task in get_tasks().values():
            if is_fleet(task) and run_id in task.get("runIds", []):
                return task
        raise HTTPException(404, "未找到四车 Run")

    @router.get("/readiness")
    async def ready():
        return ok(await service.readiness())

    @router.get("/runs")
    def runs():
        items = [service.view(service.load(t, rid)) for t in list(get_tasks().values())
                 if is_fleet(t) for rid in t["runIds"]]
        return ok({"runs": sorted(items, key=lambda r: r["createdAt"], reverse=True)})

    @router.get("/runs/{run_id}")
    async def detail(run_id: str):
        return ok(service.view(await service.refresh(lookup(run_id), run_id)))

    @router.get("/runs/{run_id}/replay")
    async def replay(run_id: str, offset: int = Query(0, ge=0), limit: int = Query(25, ge=1, le=240)):
        record = await service.refresh(lookup(run_id), run_id)
        if record["state"] not in TERMINAL:
            raise HTTPException(409, "四车归档尚未封存")
        archive = record["archive"]
        traffic = fleet_traffic_coverage(record["simulationSnapshot"], archive)
        return ok({"frames": archive["frames"][offset:offset+limit], "total": record["completedSteps"],
                   **({"trafficCoverage": traffic} if traffic is not None else {}),
                   "report": record["report"], "simulationSnapshot": record["simulationSnapshot"],
                   "preparation": archive["preparation"], "cleanup": archive["cleanup"]})

    @router.post("/runs/{run_id}/{action}")
    async def command(request: Request, run_id: str, action: str, body: dict):
        actor = require_perm(request, "write")
        if action not in ("start", "stop") or body:
            raise HTTPException(400, "仅允许操作已冻结的四车任务")
        task = lookup(run_id)
        audit(actor, action, "fleet-run", run_id, task["id"])
        return ok(await service.command(task, run_id, action))

    return router
