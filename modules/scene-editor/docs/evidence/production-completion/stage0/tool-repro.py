"""Reproduce stage-0 tool/deployment defects without contacting live services.

Run with the scene-editor development venv, from any directory. JSON lines on
stdout are evidence of the *baseline defects*, not passing product gates. All
tool processes are mocks; ASGI calls stay in memory, and all temporary files
are owned by existing tempfile contexts. No CARLA or platform connection is
made. Exit 0 means every listed baseline defect was observed.
"""
from __future__ import annotations

import asyncio
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
import importlib.util
import io
import json
import os
from pathlib import Path
import subprocess
import sys
import threading
import time
from unittest.mock import MagicMock, patch


EDITOR = Path(__file__).resolve().parents[4]
API = EDITOR / "api"
sys.path.insert(0, str(API))

import httpx
from starlette.requests import Request
import uvicorn

from app import export_routes, import_routes, main, offline_tool_runner, tool_routes
from app.xosc_export import export_xosc
from test_xosc_export import payload


results: list[dict] = []


def emit(probe: str, fault: bool, **evidence):
    result = {"probe": probe, "baselineDefectObserved": bool(fault), **evidence}
    results.append(result)
    print(json.dumps(result, ensure_ascii=True, sort_keys=True), flush=True)


def process_fixture():
    process = MagicMock()
    process.stdout = io.BytesIO()
    process.stderr = io.BytesIO()
    process.poll.return_value = 0
    process.returncode = 0
    return process


def probe_completion(raw: bytes):
    with patch.dict(os.environ, {"ESMINI_BIN": sys.executable}):
        with patch.object(offline_tool_runner.subprocess, "Popen", return_value=process_fixture()):
            result = offline_tool_runner.run_esmini(raw)
    emit("EX-04-exit-zero-without-replay-evidence", result["passed"] is True,
         status=result["status"], passed=result["passed"],
         stdoutBytes=len(result["stdout"]), stderrBytes=len(result["stderr"]),
         realProcessesCreated=0)


def probe_single_slot(raw: bytes):
    barrier = threading.Barrier(2)
    lock = threading.Lock()
    launches = 0

    def launch(*_args, **_kwargs):
        nonlocal launches
        with lock:
            launches += 1
        barrier.wait(timeout=2)
        return process_fixture()

    with patch.dict(os.environ, {"ESMINI_BIN": sys.executable}):
        with patch.object(offline_tool_runner.subprocess, "Popen", side_effect=launch):
            with ThreadPoolExecutor(max_workers=2) as pool:
                jobs = [pool.submit(offline_tool_runner.run_esmini, raw) for _ in range(2)]
                values = [job.result(timeout=3) for job in jobs]
    emit("EX-04-no-process-wide-single-slot", launches == 2,
         simultaneousLaunches=launches, bothPassed=all(v["passed"] for v in values),
         realProcessesCreated=0)


def probe_ready():
    with patch.dict(os.environ, {"ESMINI_BIN": sys.executable}):
        with patch.object(tool_routes, "_roadgen_status", return_value={}):
            with patch.object(tool_routes, "_blender_status", return_value={}):
                row = next(r for r in tool_routes.tools_status() if r.get("id") == "esmini")
    emit("EX-05-unpinned-python-is-esmini-ready", row["status"] == "ready" and row["version"] is None,
         configuredProgram="Python interpreter, not esmini", tool=row,
         versionProbeCalls=0, realProcessesCreated=0)


async def probe_event_loop(raw: bytes):
    def fixture_tool(*_args):
        time.sleep(0.15)
        return {"status": "fixture", "passed": False}

    with patch.object(export_routes, "run_esmini", side_effect=fixture_tool):
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=main.app),
                                     base_url="http://in-memory-test") as client:
            started = time.perf_counter()
            job = asyncio.create_task(client.post("/api/v1/scene-export/esmini",
                                                 json={"xoscBytesHex": raw.hex()}))
            await asyncio.sleep(0.01)
            delay_ms = (time.perf_counter() - started) * 1000
            response = await job
    emit("EX-04-event-loop-blocked", delay_ms >= 100 and response.status_code == 200,
         scheduledHeartbeatMs=10, measuredHeartbeatMs=round(delay_ms, 3),
         fixtureToolMs=150, httpStatus=response.status_code, networkRequests=0)


async def probe_body_buffering():
    cases = [
        ("export", export_routes.create_export_router(), "/api/v1/scene-export/bundle", 5, 4 * 1024 * 1024),
        ("import", import_routes.create_import_router(), "/api/v1/scene-import/validate", 6, 8 * 1024 * 1024),
    ]
    for name, router, path, count, limit in cases:
        received = 0

        async def receive():
            nonlocal received
            received += 1
            return {"type": "http.request", "body": b"x" * (2 * 1024 * 1024),
                    "more_body": received < count}

        request = Request({"type": "http", "method": "POST", "path": path,
                           "headers": [], "query_string": b""}, receive)
        endpoint = next(r.endpoint for r in router.routes if r.path == path)
        response = await endpoint(request)
        buffered = len(getattr(request, "_body", b""))
        emit("EX-06-" + name + "-entire-oversized-body-buffered",
             received == count and buffered > limit,
             chunksConsumed=received, chunksAvailable=count,
             bufferedBytes=buffered, configuredLimitBytes=limit,
             httpStatus=response.status_code, networkRequests=0)


def probe_worker_configuration():
    paths = ["deploy/start_scene_editor.bat", "deploy/start_scene_editor.sh", "deploy/Dockerfile"]
    missing = [name for name in paths if "--workers" not in (EDITOR / name).read_text(encoding="utf-8")]
    with patch.dict(os.environ, {"WEB_CONCURRENCY": "3"}):
        worker_count = uvicorn.Config("app.site:app").workers
    emit("DEP-01-worker-count-inherited-from-environment", len(missing) == len(paths) and worker_count == 3,
         launchersWithoutExplicitWorkers=missing, WEB_CONCURRENCY="3",
         resolvedWorkerCount=worker_count, serverStarted=False)


def probe_package_members():
    spec = importlib.util.spec_from_file_location("stage0_editor_package", EDITOR / "tools/editor.py")
    editor = importlib.util.module_from_spec(spec)
    assert spec and spec.loader
    spec.loader.exec_module(editor)
    for kind in ("source", "runtime"):
        names = {name for name, _data in editor.files(kind)}
        included = "tools/carla_import_verify.py" in names
        emit("DEP-02-" + kind + "-verification-script-missing", not included,
             packageKind=kind, fileCount=len(names), verificationScriptIncluded=included,
             archiveWritten=False)


async def async_probes(raw: bytes):
    await probe_event_loop(raw)
    await probe_body_buffering()


def run():
    commit = subprocess.run(["git", "rev-parse", "HEAD"], cwd=EDITOR,
                            capture_output=True, text=True, timeout=5, check=True).stdout.strip()
    print(json.dumps({"scope": "stage-0 baseline defect reproduction",
                      "utc": datetime.now(timezone.utc).isoformat(), "commit": commit,
                      "python": sys.version.split()[0], "liveServiceRequests": 0,
                      "realToolProcessesCreated": 0}, sort_keys=True), flush=True)
    raw, _manifest = export_xosc(payload())
    probe_completion(raw)
    probe_single_slot(raw)
    probe_ready()
    asyncio.run(async_probes(raw))
    probe_worker_configuration()
    probe_package_members()
    all_observed = all(item["baselineDefectObserved"] for item in results)
    print(json.dumps({"summary": "baseline defects, not product acceptance",
                      "probes": len(results), "allBaselineDefectsObserved": all_observed},
                     sort_keys=True), flush=True)
    return 0 if all_observed else 1


if __name__ == "__main__":
    raise SystemExit(run())
