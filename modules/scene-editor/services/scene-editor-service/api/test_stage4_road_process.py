"""Owned real process faults at the new road tool boundary; no deployed engine."""
import asyncio
from copy import deepcopy
import json
import os
from pathlib import Path
import sys
import threading
import time
from unittest.mock import patch

import httpx
import pytest

from app import roadgen_engine as engine
from app.road_routes import create_road_router
from app.schemas import RoadParameters
from fastapi import FastAPI
from test_tool_process import tree_script, assert_tree_gone


def params(): return RoadParameters(template="straight", lengthM=120.0, laneWidthM=3.5, lanesPerDirection=1)


@pytest.mark.parametrize("versions", [{"node": "v23.0.0", "pyodide": "0.28.3", "roadgen": "0.47.3-dev.3"},
    {"node": "v24.16.0", "pyodide": "wrong", "roadgen": "0.47.3-dev.3"},
    {"node": "v24.16.0", "pyodide": "0.28.3", "roadgen": "wrong"}])
def test_actual_version_mismatch_is_never_ready(versions):
    async def wrong(*args, **kwargs):
        return {"status": "ran", "exitCode": 0, "stdout": json.dumps(versions), "stderr": "", "cleanupConfirmed": True}
    with patch.object(engine, "run_process", side_effect=wrong), pytest.raises(engine.RoadgenUnavailable):
        asyncio.run(engine.probe_async())


def test_nonexistent_node_path_and_changed_release_script_fail_before_ready(tmp_path):
    with patch.object(engine.shutil, "which", return_value=str(tmp_path / "missing.exe")), pytest.raises(engine.RoadgenUnavailable):
        asyncio.run(engine.probe_async())
    real = engine._trusted_files
    def changed():
        home, lock, executable, files = real()
        arbitrary = tmp_path / "release-runner.cjs"; arbitrary.write_text("changed release script")
        files[str(arbitrary)] = "0" * 64
        return home, lock, executable, files
    with patch.object(engine, "_trusted_files", side_effect=changed), pytest.raises(engine.RoadgenUnavailable):
        asyncio.run(engine.probe_async())


def test_output_limit_uses_shared_process_owner_and_reaps_real_process(tmp_path):
    original = engine.run_process; evidence = []
    async def loud(args, cwd, timeout, **kwargs):
        result = await original([sys.executable, "-c", "import os,time;os.write(2,b'x'*600000);time.sleep(60)"],
                                cwd, timeout, **kwargs)
        evidence.append(result); return result
    with patch.object(engine, "run_process", side_effect=loud), pytest.raises(RuntimeError, match="512KiB"):
        asyncio.run(engine.probe_async())
    assert evidence[0]["status"] == "output-limit" and evidence[0]["cleanupConfirmed"]
    assert len(evidence[0]["stderr"]) == 512 * 1024


@pytest.mark.parametrize("kind", ["timeout", "cancel"])
def test_road_timeout_and_cancellation_reap_actual_child_and_grandchild(tmp_path, kind):
    args = tree_script(tmp_path); original = engine.run_process; evidence = []; cancel = threading.Event()
    async def blocked(_args, cwd, timeout, **kwargs):
        result = await original(args, tmp_path, 3.0 if kind == "timeout" else timeout, **kwargs)
        evidence.append(result); return result
    async def run():
        task = asyncio.create_task(engine.probe_async(cancel_event=cancel))
        deadline = time.monotonic() + 4
        while not (tmp_path / "grand.pid").exists() and not task.done() and time.monotonic() < deadline:
            await asyncio.sleep(.01)
        if kind == "cancel": cancel.set()
        with pytest.raises(TimeoutError): await task
    with patch.object(engine, "run_process", side_effect=blocked): asyncio.run(run())
    assert_tree_gone(tmp_path)
    assert evidence[0]["status"] == ("timeout" if kind == "timeout" else "cancelled")
    assert evidence[0]["cleanupConfirmed"]


def test_probe_keeps_one_slot_and_does_not_block_independent_health(tmp_path):
    entered = threading.Event(); original = engine.run_process
    async def blocked(args, cwd, timeout, **kwargs):
        entered.set()
        return await original([sys.executable, "-c", "import time;time.sleep(60)"], cwd, timeout, **kwargs)
    async def run():
        app = FastAPI(); app.include_router(create_road_router("http://isolated.invalid", 15, lambda: None))
        @app.get("/health")
        async def health(): return {"ok": True}
        cancel = threading.Event(); job = asyncio.create_task(engine.probe_async(cancel_event=cancel))
        while not entered.is_set(): await asyncio.sleep(.005)
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://isolated") as client:
            started = time.monotonic(); response = await client.get("/health")
            assert response.json() == {"ok": True} and time.monotonic() - started < .5
        with pytest.raises(engine.RoadgenBusy): await engine.generate_async(params())
        cancel.set()
        with pytest.raises(TimeoutError): await job
    with patch.object(engine, "run_process", side_effect=blocked): asyncio.run(run())


def test_sync_library_refuses_event_loop_instead_of_blocking_api():
    async def run():
        with pytest.raises(RuntimeError, match="generate_async"): engine.generate(params())
    asyncio.run(run())


def test_cleanup_unknown_keeps_exact_directory_and_single_slot(tmp_path):
    owned = []
    async def unknown(args, cwd, *rest, **kwargs):
        owned.append(cwd); (cwd / "retained-evidence").write_text("unknown native owner")
        return {"status": "error", "exitCode": None, "stdout": "", "stderr": "", "cleanupConfirmed": False}
    slot = threading.BoundedSemaphore(1)
    with patch.object(engine, "_SLOTS", slot), patch.object(engine, "run_process", side_effect=unknown):
        with pytest.raises(engine.RoadgenCleanupUnknown) as failure: asyncio.run(engine.probe_async())
        assert failure.value.evidence["directory"] == str(owned[0])
        assert (owned[0] / "retained-evidence").read_text() == "unknown native owner"
        with pytest.raises(engine.RoadgenBusy): asyncio.run(engine.probe_async())
    # This fixture owns no actual process; preserve the returned evidence until
    # the assertion completes, then explicitly clean its known test directory.
    (owned[0] / "retained-evidence").unlink(); owned[0].rmdir()


def test_repeated_cancel_waits_for_slow_validation_before_releasing_slot_and_directory():
    entered, finish = threading.Event(), threading.Event()
    original = engine._finish
    def slow(*args):
        entered.set()
        if not finish.wait(8): raise AssertionError("isolated validation was not released")
        return original(*args)
    async def run():
        task = asyncio.create_task(engine.generate_async(params()))
        while not entered.is_set() and not task.done(): await asyncio.sleep(.01)
        assert entered.is_set()
        task.cancel(); await asyncio.sleep(.01); task.cancel()
        await asyncio.sleep(.02)
        assert not task.done()
        with pytest.raises(engine.RoadgenBusy): await engine.probe_async()
        finish.set()
        with pytest.raises(TimeoutError): await task
        assert (await engine.probe_async())["cleanupConfirmed"]
    try:
        with patch.object(engine, "_finish", side_effect=slow): asyncio.run(run())
    finally: finish.set()
