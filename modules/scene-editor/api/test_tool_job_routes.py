"""HTTP job lifecycle over an immutable platform fixture and async runners.

No native tool or live service runs here. Timing observations characterize
this isolated ASGI fixture only; they are not production performance claims.
"""
from __future__ import annotations

import asyncio
from contextlib import contextmanager
from copy import deepcopy
import json
import threading
import time
from xml.etree import ElementTree as ET

from fastapi.testclient import TestClient
import httpx
import pytest

from app import export_routes, main, roadgen_validate, site
from app.export_contract import digest_bytes
from app.tool_lock import ToolUnavailable
from app.xosc_validation import validate_xosc
from test_authoritative_export import (IDENTITY, REFERENCE, ROAD_RAW, Platform, envelope)
from test_xosc_export import payload as export_fixture


SUBMIT = "/api/v1/scene-export/esmini"
JOBS = "/api/v1/scene-editor/tool-jobs/"
HEADERS = dict(IDENTITY)
OTHER = {"X-AW-User": "another-fixture-user", "Authorization": "Bearer isolated-fixture"}


class ControlledRunner:
    def __init__(self, *, cleanup=True):
        self.started = threading.Event()
        self.release = threading.Event()
        self.finished = threading.Event()
        self.cancel_seen = threading.Event()
        self.calls = []
        self.cleanup = cleanup

    async def __call__(self, xosc, road, *, cancel_event, phase_callback):
        self.calls.append((xosc, road))
        self.started.set()
        try:
            while not self.release.is_set():
                if cancel_event.is_set():
                    self.cancel_seen.set()
                    return {"status": "cancelled", "passed": False, "cleanupConfirmed": self.cleanup,
                            "detail": "isolated async fixture; no process created"}
                await asyncio.sleep(0.002)
            phase_callback("VALIDATING")
            return {"status": "ran", "passed": True, "cleanupConfirmed": self.cleanup,
                    "exitCode": 0, "tool": {"id": "fixture-only", "version": "not-a-real-tool"},
                    "inputSha256": digest_bytes(xosc), "engineVerified": False}
        finally:
            self.finished.set()


@contextmanager
def running_api(monkeypatch, runner, *, configured=True, production_wrapper=False):
    fixture = Platform()
    catalog = export_fixture()
    fixture.asset["openScenario"] = deepcopy(catalog["assets"]["ego"]["openScenario"])
    fixture.document["environment"] = deepcopy(catalog["document"]["environment"])
    fixture.freeze()
    source_calls = []

    def handler(request):
        if request.url.path == "/api/v1/scenarios":
            source_calls.append(request)
            return envelope({"items": [{"id": REFERENCE["scenarioId"], "name": "隔离权威场景"}]})
        return fixture(request)

    monkeypatch.setattr(main, "_transport", httpx.MockTransport(handler))
    monkeypatch.setattr(roadgen_validate, "inspect_xodr", lambda *_args: None)
    monkeypatch.setattr(export_routes, "run_esmini_async", runner)

    async def nominal_fixture():
        return {"version": "fixture-only-not-a-tool", "lockSha256": "f" * 64,
                "admissionScope": "isolated API test; not real version admission"}

    monkeypatch.setattr(export_routes, "nominal_admission", nominal_fixture)
    if configured:
        # This string selects only the route branch. The patched runner never
        # loads a tool lock or spawns a process, so it proves no tool readiness.
        monkeypatch.setenv("ESMINI_BIN", "isolated-route-fixture-not-an-executable")
    else:
        monkeypatch.setenv("ESMINI_BIN", "")
    with TestClient(site.app if production_wrapper else main.app) as client:
        yield client, fixture, source_calls


def await_terminal(client, job, timeout=2):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        response = client.get(job["statusUrl"], headers=HEADERS)
        assert response.status_code == 200
        result = response.json()
        if result["finishedAt"] is not None:
            return result
        threading.Event().wait(0.002)
    raise AssertionError("isolated job did not reach a terminal state")


def submit(client):
    response = client.post(SUBMIT, json=REFERENCE, headers=HEADERS)
    assert response.status_code == 202, response.text
    job = response.json()
    assert job["statusUrl"] == JOBS + job["jobId"]
    assert job["cancelUrl"] == job["statusUrl"] + "/cancel"
    assert job["status"] == "QUEUED"
    return job


def test_authoritative_submit_202_can_be_read_then_succeed(monkeypatch):
    runner = ControlledRunner()
    with running_api(monkeypatch, runner) as (client, platform, _source_calls):
        job = submit(client)
        assert runner.started.wait(1)
        state = client.get(job["statusUrl"], headers=HEADERS).json()
        assert state["status"] == "RUNNING" and state["inputSha256"] == job["inputSha256"]
        assert state["result"] is None and state["cleanupConfirmed"] is False
        xosc, road = runner.calls[0]
        assert road == ROAD_RAW
        assert digest_bytes(xosc) == job["inputSha256"]
        validation = validate_xosc(xosc)
        assert validation["structuralPassed"] and validation["xsdPassed"]
        assert ET.fromstring(xosc).find("RoadNetwork/LogicFile").get("filepath") == "road.xodr"
        assert all(request.method == "GET" for request in platform.calls)
        runner.release.set()
        result = await_terminal(client, job)
        assert result["status"] == "SUCCEEDED" and result["cleanupConfirmed"]
        assert result["result"]["engineVerified"] is False
        assert result["result"]["tool"]["id"] == "fixture-only"
    assert main.app.state.scene_tool_shutdown == {"closed": True, "cleanupConfirmed": True}


def test_cancel_is_owned_idempotent_and_releases_slot_only_after_confirmed_cleanup(monkeypatch):
    runner = ControlledRunner()
    with running_api(monkeypatch, runner) as (client, _platform, _source_calls):
        job = submit(client)
        assert runner.started.wait(1)
        intent = client.post(job["cancelUrl"], headers=HEADERS)
        assert intent.status_code == 200 and intent.json()["cancelRequested"] is True
        result = await_terminal(client, job)
        assert runner.cancel_seen.is_set()
        assert result["status"] == "CANCELLED" and result["cleanupConfirmed"]
        assert client.post(job["cancelUrl"], headers=HEADERS).json() == result
        second = submit(client)
        assert second["jobId"] != job["jobId"]
        client.post(second["cancelUrl"], headers=HEADERS)
        assert await_terminal(client, second)["cleanupConfirmed"]


def test_query_and_cancel_foreign_job_are_indistinguishable_from_unknown(monkeypatch):
    runner = ControlledRunner()
    with running_api(monkeypatch, runner) as (client, _platform, _source_calls):
        job = submit(client)
        for method, url in [("GET", job["statusUrl"]), ("POST", job["cancelUrl"])]:
            foreign = client.request(method, url, headers=OTHER)
            unknown = client.request(method, JOBS + "unknown" + ("/cancel" if method == "POST" else ""),
                                     headers=OTHER)
            assert foreign.status_code == unknown.status_code == 404
            assert foreign.json() == unknown.json()
            assert job["jobId"] not in foreign.text
        client.post(job["cancelUrl"], headers=HEADERS)
        await_terminal(client, job)


@pytest.mark.parametrize("target", ["submit", "read", "cancel"])
@pytest.mark.parametrize("headers", [[], [(b"authorization", b"Bearer isolated-fixture")],
                                     [*IDENTITY, (b"x-aw-user", b"duplicate")],
                                     [*IDENTITY, (b"authorization", b"Bearer duplicate")]])
def test_missing_or_duplicate_identity_is_401(monkeypatch, target, headers):
    runner = ControlledRunner()
    with running_api(monkeypatch, runner) as (client, platform, _source_calls):
        method, url = {"submit": ("POST", SUBMIT), "read": ("GET", JOBS + "unknown"),
                       "cancel": ("POST", JOBS + "unknown/cancel")}[target]
        response = client.request(method, url, json=REFERENCE if target == "submit" else None, headers=headers)
        assert response.status_code == 401 and response.json()["code"] == "identity_required"
        assert platform.calls == [] and runner.calls == []


def test_double_submission_has_one_runner_and_no_waiting_queue(monkeypatch):
    runner = ControlledRunner()
    with running_api(monkeypatch, runner) as (client, _platform, _source_calls):
        job = submit(client)
        assert runner.started.wait(1)
        busy = client.post(SUBMIT, json=REFERENCE, headers=HEADERS)
        assert busy.status_code == 503 and busy.json()["code"] == "tool_busy"
        assert len(runner.calls) == 1
        client.post(job["cancelUrl"], headers=HEADERS)
        await_terminal(client, job)


def test_unconfirmed_cleanup_fails_and_blocks_future_submissions(monkeypatch):
    runner = ControlledRunner(cleanup=False)
    runner.release.set()
    with running_api(monkeypatch, runner) as (client, _platform, _source_calls):
        job = submit(client)
        result = await_terminal(client, job)
        assert result["status"] == "FAILED" and result["cleanupConfirmed"] is False
        blocked = client.post(SUBMIT, json=REFERENCE, headers=HEADERS)
        assert blocked.status_code == 503 and blocked.json()["code"] == "tool_cleanup_unconfirmed"
    assert main.app.state.scene_tool_shutdown == {"closed": True, "cleanupConfirmed": False}


def test_main_lifespan_shutdown_cancels_owned_job_and_waits_for_cleanup(monkeypatch):
    runner = ControlledRunner()
    with running_api(monkeypatch, runner) as (client, _platform, _source_calls):
        job = submit(client)
        assert runner.started.wait(1)
    assert runner.cancel_seen.is_set() and runner.finished.is_set()
    assert main.app.state.scene_tool_shutdown == {"closed": True, "cleanupConfirmed": True}
    assert main.app.state.scene_tool_jobs.get("fixture-operator", job["jobId"])["status"] == "CANCELLED"


def test_unconfigured_tool_is_501_without_platform_read_or_runner(monkeypatch):
    runner = ControlledRunner()
    with running_api(monkeypatch, runner, configured=False) as (client, platform, _source_calls):
        response = client.post(SUBMIT, json=REFERENCE, headers=HEADERS)
        assert response.status_code == 501 and response.json()["code"] == "tool_not_configured"
        assert platform.calls == [] and runner.calls == []


def test_unlocked_tool_is_501_without_platform_read_or_runner(monkeypatch):
    runner = ControlledRunner()

    async def reject():
        raise ToolUnavailable("isolated missing lock")

    with running_api(monkeypatch, runner) as (client, platform, _source_calls):
        monkeypatch.setattr(export_routes, "nominal_admission", reject)
        response = client.post(SUBMIT, json=REFERENCE, headers=HEADERS)
        assert response.status_code == 501 and response.json()["code"] == "tool_not_admitted"
        assert platform.calls == [] and runner.calls == []


def test_production_wrapper_owns_the_same_api_manager_and_cancel_lifecycle(monkeypatch):
    runner = ControlledRunner()
    monkeypatch.delenv("SCENE_EDITOR_STATIC_DIR", raising=False)
    with running_api(monkeypatch, runner, production_wrapper=True) as (client, _platform, _source_calls):
        # No static build is configured; API requests still use the mounted
        # child's one lifespan-owned manager, without a separately started API.
        manager = main.app.state.scene_tool_jobs
        assert site.api is main.app
        assert client.get("/compose").status_code == 404
        assert client.get(JOBS + "missing", headers=HEADERS).status_code == 404
        assert client.post(JOBS + "missing/cancel", headers=HEADERS).status_code == 404
        job = submit(client)
        assert main.app.state.scene_tool_jobs is manager
        assert runner.started.wait(1)
        state = client.get(job["statusUrl"], headers=HEADERS)
        assert state.status_code == 200 and state.json()["status"] == "RUNNING"
        assert client.post(job["cancelUrl"], headers=HEADERS).status_code == 200
        final = await_terminal(client, job)
        assert final["status"] == "CANCELLED" and final["cleanupConfirmed"]
    assert main.app.state.scene_tool_jobs is manager
    assert main.app.state.scene_tool_shutdown == {"closed": True, "cleanupConfirmed": True}


def test_production_wrapper_shutdown_cancels_the_same_active_manager(monkeypatch):
    runner = ControlledRunner()
    monkeypatch.delenv("SCENE_EDITOR_STATIC_DIR", raising=False)
    with running_api(monkeypatch, runner, production_wrapper=True) as (client, _platform, _source_calls):
        manager = main.app.state.scene_tool_jobs
        job = submit(client)
        assert runner.started.wait(1)
        assert client.get(job["statusUrl"], headers=HEADERS).status_code == 200
    assert main.app.state.scene_tool_jobs is manager
    assert runner.cancel_seen.is_set() and runner.finished.is_set()
    assert main.app.state.scene_tool_shutdown == {"closed": True, "cleanupConfirmed": True}
    final = manager.get("fixture-operator", job["jobId"])
    assert final["status"] == "CANCELLED" and final["cleanupConfirmed"]


def test_three_second_async_job_keeps_health_and_scene_reads_responsive(monkeypatch, capsys):
    started, finished = threading.Event(), threading.Event()

    async def runner(_xosc, _road, *, cancel_event, phase_callback):
        started.set()
        begin = time.monotonic()
        try:
            while time.monotonic() - begin < 3:
                if cancel_event.is_set():
                    return {"status": "cancelled", "passed": False, "cleanupConfirmed": True}
                await asyncio.sleep(0.005)
            phase_callback("VALIDATING")
            return {"status": "ran", "passed": True, "cleanupConfirmed": True,
                    "fixtureDurationMs": (time.monotonic() - begin) * 1000}
        finally:
            finished.set()

    with running_api(monkeypatch, runner) as (client, _platform, source_calls):
        job = submit(client)
        assert started.wait(1)
        before = time.perf_counter()
        health = client.get("/health")
        health_ms = (time.perf_counter() - before) * 1000
        before = time.perf_counter()
        scenes = client.get("/api/v1/scenarios", headers=HEADERS)
        scene_ms = (time.perf_counter() - before) * 1000
        assert health.status_code == scenes.status_code == 200
        assert health.json()["status"] == "ok" and source_calls
        assert not finished.is_set(), "reads waited for the three-second fixture job"
        result = await_terminal(client, job, timeout=4)
        assert result["status"] == "SUCCEEDED"
        print(json.dumps({"scope": "isolated-ASGI-async-runner-fixture", "liveRequests": 0,
                          "toolProcesses": 0, "healthMs": round(health_ms, 3), "sceneGetMs": round(scene_ms, 3),
                          "jobMs": round(result["result"]["fixtureDurationMs"], 3)}))
    output = capsys.readouterr().out
    assert '"healthMs"' in output and '"sceneGetMs"' in output
    # Echo the observation under pytest -s or --capture=tee-sys for evidence.
    print(output.strip())
