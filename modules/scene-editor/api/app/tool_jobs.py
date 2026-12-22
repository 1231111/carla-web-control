"""One owned offline tool job, no waiting queue, and bounded result retention.

Instantiate once per application lifespan. The runner owns native-process
cleanup and must return ``cleanupConfirmed=True`` only after that ownership
has been fully released. An exception or unconfirmed cleanup keeps admission
blocked; a cancellation request alone never releases the active slot.
"""
from __future__ import annotations

import asyncio
from collections import OrderedDict
from dataclasses import dataclass
from datetime import datetime, timezone
import json
import math
import re
import threading
import time
from typing import Awaitable, Callable
from uuid import uuid4

from .export_contract import ExportError, canonical_bytes


Runner = Callable[[threading.Event, Callable[[str], None]], Awaitable[dict]]
TERMINAL = frozenset({"SUCCEEDED", "FAILED", "TIMED_OUT", "CANCELLED"})
OWNER = re.compile(r"^[A-Za-z0-9_][A-Za-z0-9_.:@-]{0,127}$")
SHA = re.compile(r"^[0-9a-f]{64}$")


def _utc():
    return datetime.now(timezone.utc).isoformat()


def _copy(value):
    return json.loads(canonical_bytes(value))


@dataclass
class _Job:
    owner: str
    snapshot: dict
    cancelled: threading.Event
    finished: float | None = None


class ToolJobManager:
    def __init__(self, *, max_records=64, ttl=3600, max_bytes=8 * 1024 * 1024,
                 close_timeout=15, clock=time.monotonic):
        if type(max_records) is not int or max_records < 0:
            raise ValueError("terminal record limit must be a non-negative integer")
        if type(max_bytes) is not int or max_bytes <= 0:
            raise ValueError("record byte limit must be a positive integer")
        if any(not isinstance(value, (int, float)) or not math.isfinite(value) or value <= 0
               for value in (ttl, close_timeout)):
            raise ValueError("retention and shutdown deadlines must be positive and finite")
        self._max_records, self._ttl, self._max_bytes = max_records, ttl, max_bytes
        self._close_timeout, self._clock = close_timeout, clock
        self._jobs: OrderedDict[str, _Job] = OrderedDict()
        self._tasks: dict[str, asyncio.Task] = {}
        self._active: str | None = None
        self._closed = False
        self._loop: asyncio.AbstractEventLoop | None = None
        self._thread_id: int | None = None

    def _check_loop(self):
        loop = asyncio.get_running_loop()
        if self._loop is None:
            self._loop = loop
            self._thread_id = threading.get_ident()
        elif self._loop is not loop:
            raise RuntimeError("tool manager must belong to one application event loop")
        return loop

    def _evictable(self, job_id, job):
        return (job_id != self._active and job.snapshot["status"] in TERMINAL
                and job.snapshot["cleanupConfirmed"] is True)

    def _size(self):
        # Include ownership, which is retained internally but never returned.
        return sum(len(canonical_bytes({"owner": job.owner, **job.snapshot}))
                   for job in self._jobs.values())

    def _prune(self, *, preserve=None):
        now = self._clock()
        for job_id, job in list(self._jobs.items()):
            if (job_id != preserve and self._evictable(job_id, job)
                    and job.finished is not None and now - job.finished >= self._ttl):
                del self._jobs[job_id]
        candidates = [job_id for job_id, job in self._jobs.items()
                      if self._evictable(job_id, job)]
        while len(candidates) > self._max_records or self._size() > self._max_bytes:
            victim = next((job_id for job_id in candidates if job_id != preserve), None)
            if victim is None:
                break
            del self._jobs[victim]
            candidates.remove(victim)

    def _owned(self, owner, job_id):
        self._prune()
        job = self._jobs.get(job_id)
        if job is None or job.owner != owner:
            raise ExportError("tool_job_not_found", "工具作业不存在或当前用户不可访问", status=404)
        return job

    async def submit(self, owner: str, runner: Runner, input_sha: str, tool_evidence: dict) -> dict:
        loop = self._check_loop()
        self._prune()
        if self._closed:
            raise ExportError("tool_jobs_closed", "工具服务正在关闭，不接受新作业", status=503)
        if self._active is not None:
            blocked = self._jobs[self._active].snapshot["status"] in TERMINAL
            raise ExportError("tool_cleanup_unconfirmed" if blocked else "tool_busy",
                              "先前工具清理未确认，禁止启动新作业" if blocked else "工具执行槽繁忙，没有等待队列",
                              status=503)
        if not isinstance(owner, str) or not OWNER.fullmatch(owner):
            raise ExportError("identity_required", "工具作业需要有效用户身份", status=401)
        if not isinstance(input_sha, str) or not SHA.fullmatch(input_sha):
            raise ExportError("invalid_input_sha256", "工具输入摘要必须是小写 SHA-256", status=422)
        if not callable(runner) or type(tool_evidence) is not dict:
            raise ExportError("invalid_tool_job", "工具执行器或锁定证据无效", status=422)
        try:
            evidence = _copy(tool_evidence)
        except (ValueError, UnicodeError, RecursionError, OverflowError) as exc:
            raise ExportError("invalid_tool_evidence", "工具锁定证据必须是有限 JSON", status=422) from exc
        job_id = str(uuid4())
        snapshot = {"jobId": job_id, "status": "QUEUED", "createdAt": _utc(),
                    "startedAt": None, "finishedAt": None, "inputSha256": input_sha,
                    "toolEvidence": evidence, "cancelRequested": False,
                    "cleanupConfirmed": False, "result": None}
        # Admission reserves enough bytes for a bounded failure receipt too;
        # otherwise near-limit evidence could make the final record unbounded.
        minimal_terminal = {**snapshot, "status": "FAILED", "startedAt": _utc(), "finishedAt": _utc(),
                            "result": {"status": "error", "passed": False, "cleanupConfirmed": False,
                                       "code": "runner_cancelled_without_cleanup_evidence"}}
        if len(canonical_bytes({"owner": owner, **minimal_terminal})) > self._max_bytes:
            raise ExportError("tool_record_size_limit", "工具作业登记超过字节上限", status=413)
        self._jobs[job_id] = _Job(owner, snapshot, threading.Event())
        self._active = job_id  # No await precedes admission; a second submit cannot queue.
        self._prune(preserve=job_id)
        task = loop.create_task(self._run(job_id, runner), name="scene-tool-" + job_id)
        self._tasks[job_id] = task
        task.add_done_callback(lambda completed: self._done(job_id, completed))
        return _copy(snapshot)

    def _done(self, job_id, task):
        self._tasks.pop(job_id, None)
        if not task.cancelled():
            task.exception()  # Retrieve unexpected task failures; never abandon ownership silently.

    def _phase(self, job_id, phase):
        job = self._jobs.get(job_id)
        if job is None or job.snapshot["status"] in TERMINAL:
            return
        phase = str(phase).upper()
        if phase not in ("RUNNING", "VALIDATING"):
            raise ValueError("runner may only report RUNNING or VALIDATING")
        if phase == "VALIDATING" or job.snapshot["status"] != "VALIDATING":
            job.snapshot["status"] = phase

    async def _run(self, job_id, runner):
        job = self._jobs[job_id]
        job.snapshot.update(status="RUNNING", startedAt=_utc())

        def phase(value):
            # Worker-thread adapters can safely report a phase as well.
            if threading.get_ident() == self._thread_id:
                self._phase(job_id, value)
            else:
                assert self._loop is not None
                self._loop.call_soon_threadsafe(self._phase, job_id, value)

        try:
            result = await runner(job.cancelled, phase)
        except asyncio.CancelledError:
            result = {"status": "cancelled", "passed": False, "cleanupConfirmed": False,
                      "code": "runner_cancelled_without_cleanup_evidence"}
        except Exception:
            result = {"status": "error", "passed": False, "cleanupConfirmed": False,
                      "code": "runner_failed_without_cleanup_evidence"}
        cleanup = type(result) is dict and result.get("cleanupConfirmed") is True
        if type(result) is not dict:
            result = {"status": "error", "passed": False, "cleanupConfirmed": False,
                      "code": "invalid_tool_result"}
        try:
            result = _copy(result)
        except (ValueError, UnicodeError, RecursionError, OverflowError):
            result = {"status": "error", "passed": False, "cleanupConfirmed": cleanup,
                      "code": "invalid_tool_result"}
        state = str(result.get("status", "")).upper().replace("-", "_")
        if not cleanup:
            terminal = "FAILED"
        elif state in ("TIMEOUT", "TIMED_OUT"):
            terminal = "TIMED_OUT"
        elif state in ("CANCELLED", "CANCELED"):
            terminal = "CANCELLED"
        elif state in ("RAN", "SUCCESS", "SUCCEEDED", "COMPLETED") and result.get("passed") is True:
            terminal = "SUCCEEDED"
        else:
            terminal = "FAILED"
        job.snapshot.update(status=terminal, finishedAt=_utc(), cleanupConfirmed=cleanup, result=result)
        if len(canonical_bytes({"owner": job.owner, **job.snapshot})) > self._max_bytes:
            job.snapshot.update(status="FAILED", result={"status": "error", "passed": False,
                                                        "cleanupConfirmed": cleanup,
                                                        "code": "tool_result_size_limit"})
        job.finished = self._clock()
        if cleanup:
            self._active = None
        self._prune(preserve=job_id)

    def get(self, owner: str, job_id: str) -> dict:
        return _copy(self._owned(owner, job_id).snapshot)

    async def cancel(self, owner: str, job_id: str) -> dict:
        self._check_loop()
        job = self._owned(owner, job_id)
        if job.snapshot["status"] not in TERMINAL:
            job.snapshot["cancelRequested"] = True
            job.cancelled.set()
        return _copy(job.snapshot)

    async def close(self) -> dict:
        self._check_loop()
        self._closed = True
        for job_id, task in self._tasks.items():
            if not task.done():
                job = self._jobs[job_id]
                job.snapshot["cancelRequested"] = True
                job.cancelled.set()
        tasks = list(self._tasks.values())
        if tasks:
            _done, pending = await asyncio.wait(tasks, timeout=self._close_timeout)
            if pending and self._active is not None:
                job = self._jobs[self._active]
                job.snapshot.update(status="FAILED", finishedAt=_utc(), cleanupConfirmed=False,
                                    result={"status": "error", "passed": False, "cleanupConfirmed": False,
                                            "code": "shutdown_cleanup_unconfirmed"})
                job.finished = self._clock()
        return {"closed": True, "cleanupConfirmed": self._active is None}
