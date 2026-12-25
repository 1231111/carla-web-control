"""Isolated admission tests. Probe substitutes are never real-tool evidence."""
import asyncio
from hashlib import sha256
import json
from pathlib import Path
from unittest.mock import AsyncMock, patch

import pytest

from app import tool_lock
from app import offline_tool_runner as runner
import threading


@pytest.fixture(autouse=True)
def isolated_process_quota(monkeypatch):
    # Unknown-cleanup tests intentionally keep their slot. Each isolated test
    # receives a new application quota instead of releasing an unknown job.
    slot = threading.Semaphore(1)
    monkeypatch.setattr(tool_lock, "SLOT", slot)
    monkeypatch.setattr(runner, "SLOT", slot)


def fixture_install(tmp_path):
    root = tmp_path / "isolated-install"
    executable = root / "bin" / "esmini.exe"
    executable.parent.mkdir(parents=True)
    executable.write_bytes(b"isolated-non-executable-esmini-fixture")
    dependency = executable.parent / "required.dll"
    dependency.write_bytes(b"isolated-library-fixture")
    rows = [{"path": str(path.relative_to(root)).replace("\\", "/"),
             "bytes": path.stat().st_size, "sha256": sha256(path.read_bytes()).hexdigest()}
            for path in (executable, dependency)]
    lock = {"tool": "esmini", "version": "3.13.0", "platform": "windows-x86_64",
            "executable": "bin/esmini.exe", "requiredFiles": rows,
            "probe": {"args": ["--version"], "expectedText": "esmini GIT TAG: v3.13.0",
                      "expectedRevision": "esmini GIT REV: v3.13.0-isolated-test", "expectedExitCode": 4294967295},
            "recording": {"format": "esmini-csv-3.13.0", "stepS": .05,
                          "maxBytes": 8 * 1024 * 1024, "args": tool_lock.RECORDING_ARGS}}
    lock_path = tmp_path / "isolated-lock.json"
    lock_path.write_text(json.dumps(lock), encoding="utf-8")
    return executable, dependency, lock, lock_path


def probe_result(**changes):
    return {"status": "ran", "exitCode": 4294967295,
            "stdout": "esmini GIT REV: v3.13.0-isolated-test\nesmini GIT TAG: v3.13.0\n", "stderr": "",
            "cleanupConfirmed": True, "durationMs": 1., **changes}


def test_unconfigured_is_not_ready_and_never_spawns(monkeypatch):
    monkeypatch.delenv("ESMINI_BIN", raising=False)
    with patch.object(tool_lock, "run_process", new_callable=AsyncMock) as spawn:
        result = asyncio.run(tool_lock.esmini_status())
    assert result["status"] == "not-configured" and result["passed"] is None
    spawn.assert_not_awaited()


@pytest.mark.parametrize("command", ["esmini", "esmini --version", "python -c pass", '"C:\\fake\\esmini.exe" --version'])
def test_free_commands_and_path_lookup_are_rejected_without_spawning(command, tmp_path, monkeypatch):
    monkeypatch.setenv("ESMINI_BIN", command)
    with patch.object(tool_lock, "run_process", new_callable=AsyncMock) as spawn:
        result = asyncio.run(tool_lock.esmini_status())
    assert result["status"] == "unavailable"
    spawn.assert_not_awaited()


def test_complete_byte_lock_and_real_probe_are_both_required(tmp_path, monkeypatch):
    executable, _, _, lock_path = fixture_install(tmp_path)
    monkeypatch.setenv("ESMINI_BIN", str(executable))
    with patch.object(tool_lock, "LOCK_PATH", lock_path), patch.object(tool_lock, "run_process", new_callable=AsyncMock, return_value=probe_result()) as probe:
        result = asyncio.run(tool_lock.esmini_status())
    assert result["status"] == "ready" and result["version"] == "3.13.0"
    assert result["lockSha256"] == sha256(lock_path.read_bytes()).hexdigest()
    args, kwargs = probe.await_args
    assert args[0] == [str(executable.resolve()), "--version"]
    assert kwargs["timeout"] == 5 and kwargs["max_output"] == 64 * 1024


@pytest.mark.parametrize("failure", ["missing", "modified", "wrong-size", "duplicate", "unlocked-version", "arbitrary-probe"])
def test_installation_or_lock_tampering_fails_before_probe(tmp_path, monkeypatch, failure):
    executable, dependency, lock, lock_path = fixture_install(tmp_path)
    monkeypatch.setenv("ESMINI_BIN", str(executable))
    if failure == "missing":
        dependency.unlink()
    elif failure == "modified":
        dependency.write_bytes(b"changed-library-fixture!")
    elif failure == "wrong-size":
        lock["requiredFiles"][0]["bytes"] += 1
    elif failure == "duplicate":
        lock["requiredFiles"].append(lock["requiredFiles"][0])
    elif failure == "unlocked-version":
        lock["version"] = "unlocked"
    else:
        lock["probe"]["args"] = ["--osc", "caller.xml"]
    lock_path.write_text(json.dumps(lock), encoding="utf-8")
    with patch.object(tool_lock, "LOCK_PATH", lock_path), patch.object(tool_lock, "run_process", new_callable=AsyncMock) as spawn:
        assert asyncio.run(tool_lock.esmini_status())["status"] == "unavailable"
    spawn.assert_not_awaited()


@pytest.mark.parametrize("relative", ["config.yml", "bin/config.yml", "bin/unlocked.dll", "unlocked.dll"])
def test_unlocked_configuration_or_application_library_invalidates_installation(tmp_path, monkeypatch, relative):
    executable, _, _, lock_path = fixture_install(tmp_path)
    monkeypatch.setenv("ESMINI_BIN", str(executable))
    executable.parent.parent.joinpath(*relative.split("/")).write_bytes(b"unlocked")
    with patch.object(tool_lock, "LOCK_PATH", lock_path), patch.object(tool_lock, "run_process", new_callable=AsyncMock) as probe:
        result = asyncio.run(tool_lock.esmini_status())
    assert result["status"] == "unavailable"
    probe.assert_not_awaited()


def test_missing_lock_has_explicit_admission_exception_without_spawn(tmp_path, monkeypatch):
    executable, _, _, lock_path = fixture_install(tmp_path)
    monkeypatch.setenv("ESMINI_BIN", str(executable))
    lock_path.unlink()
    with patch.object(tool_lock, "LOCK_PATH", lock_path), patch.object(tool_lock, "run_process", new_callable=AsyncMock) as probe:
        with pytest.raises(tool_lock.ToolUnavailable, match="上游锁"):
            asyncio.run(tool_lock.nominal_admission())
    probe.assert_not_awaited()


@pytest.mark.parametrize("changes", [
    {"stdout": "different 3.13.0\n"}, {"exitCode": 1}, {"status": "timeout"},
    {"status": "cancelled"}, {"status": "output-limit"}, {"cleanupConfirmed": False},
])
def test_exit_zero_without_locked_version_or_confirmed_cleanup_is_not_ready(tmp_path, monkeypatch, changes):
    executable, _, _, lock_path = fixture_install(tmp_path)
    monkeypatch.setenv("ESMINI_BIN", str(executable))
    with patch.object(tool_lock, "LOCK_PATH", lock_path), patch.object(tool_lock, "run_process", new_callable=AsyncMock, return_value=probe_result(**changes)):
        result = asyncio.run(tool_lock.esmini_status())
    assert result["status"] == "unavailable" and result["passed"] is False


def write_record(work, names=("ego",), *, missing=False, nonfinite=False, short=False):
    """Explicit software fixture, not a real esmini output or execution proof."""
    import csv
    work.joinpath("sim.dat").write_bytes(b"isolated-dat-fixture")
    with work.joinpath("sim.csv").open("w", encoding="utf-8", newline="") as stream:
        writer = csv.writer(stream)
        for line in ["esmini GIT REV: v3.13.0-isolated-test", "esmini GIT TAG: v3.13.0",
                     "esmini GIT BRANCH: isolated-test", "esmini BUILD VERSION: fixture",
                     "Scenario File Name: scene.xosc", "Number of Vehicles: " + str(len(names))]:
            writer.writerow([line])
        header = ["Index [-]", "TimeStamp [s]"]
        for index in range(1, len(names)+1):
            header.extend(f"#{index} {name}" for name in runner.ENTITY_COLUMNS)
        writer.writerow(header + [""])
        for count in range(2 if short else 3):
            row = [count, count*.05]
            for index, name in enumerate(names):
                values = ["0"] * len(runner.ENTITY_COLUMNS)
                values[0], values[1], values[2] = name, str(index), "nan" if nonfinite else "2"
                values[-1] = ""
                row.extend(values)
            writer.writerow(row + ([""] if not missing else []))


def async_fixture():
    from test_xosc_export import payload, rehash
    from app.xosc_export import export_xosc
    value = payload()
    value["document"]["durationS"] = .1
    return export_xosc(rehash(value))[0], bytes.fromhex(value["roadBytes"])


def test_exit_zero_without_records_is_a_failure_and_custom_road_path_is_staged(tmp_path):
    raw, road = async_fixture()
    evidence = {"revision": "esmini GIT REV: v3.13.0-isolated-test"}
    async def execute(args, *, cwd, **kwargs):
        assert cwd.joinpath("scene.xosc").read_bytes() == raw
        assert cwd.joinpath("road.xodr").read_bytes() == road
        assert args[1:2] == ["--osc"] and args[3:] == tool_lock.RECORDING_ARGS
        return {"status": "ran", "exitCode": 0, "cleanupConfirmed": True}
    with patch.object(runner, "admitted_installation", new_callable=AsyncMock, return_value=(tmp_path/"esmini.exe", tmp_path, evidence)), patch.object(runner, "run_process", side_effect=execute):
        result = asyncio.run(runner.run_esmini_async(raw, road))
    assert result["status"] == "invalid-output" and result["passed"] is False
    assert result["cleanupConfirmed"] is True


@pytest.mark.parametrize("fault", ["missing-column", "nonfinite", "duration-short", "wrong-entity"])
def test_invalid_record_cannot_pass_even_if_process_returns_zero(tmp_path, fault):
    raw, road = async_fixture()
    evidence = {"revision": "esmini GIT REV: v3.13.0-isolated-test"}
    async def execute(args, *, cwd, **kwargs):
        write_record(cwd, names=("other",) if fault == "wrong-entity" else ("ego",),
                     missing=fault == "missing-column", nonfinite=fault == "nonfinite", short=fault == "duration-short")
        return {"status": "ran", "exitCode": 0, "cleanupConfirmed": True}
    with patch.object(runner, "admitted_installation", new_callable=AsyncMock, return_value=(tmp_path/"esmini.exe", tmp_path, evidence)), patch.object(runner, "run_process", side_effect=execute):
        result = asyncio.run(runner.run_esmini_async(raw, road))
    assert result["status"] == "invalid-output" and result["passed"] is False


def test_valid_fixture_record_has_finite_time_entities_and_hashes_without_engine_claim(tmp_path):
    raw, road = async_fixture()
    evidence = {"revision": "esmini GIT REV: v3.13.0-isolated-test"}
    phases = []
    async def execute(args, *, cwd, **kwargs):
        write_record(cwd)
        return {"status": "ran", "exitCode": 0, "cleanupConfirmed": True}
    with patch.object(runner, "admitted_installation", new_callable=AsyncMock, return_value=(tmp_path/"esmini.exe", tmp_path, evidence)), patch.object(runner, "run_process", side_effect=execute):
        result = asyncio.run(runner.run_esmini_async(raw, road, phase_callback=phases.append))
    assert result["status"] == "ran" and result["passed"] is True
    assert result["recordValidation"]["frames"] == 3
    assert result["recordValidation"]["endTimeS"] == .1
    assert result["engineVerified"] is False and result["productionAccepted"] is False
    assert phases == ["RUNNING", "VALIDATING"]


def test_same_process_slot_covers_status_probe_and_execution(tmp_path, monkeypatch):
    executable, _, _, lock_path = fixture_install(tmp_path)
    monkeypatch.setenv("ESMINI_BIN", str(executable))
    raw, road = async_fixture()
    evidence = {"revision": "esmini GIT REV: v3.13.0-isolated-test"}
    async def exercise():
        started, finish = asyncio.Event(), asyncio.Event()
        async def execute(args, *, cwd, **kwargs):
            started.set()
            await finish.wait()
            write_record(cwd)
            return {"status": "ran", "exitCode": 0, "cleanupConfirmed": True}
        with patch.object(runner, "admitted_installation", new_callable=AsyncMock, return_value=(executable, tmp_path, evidence)), patch.object(runner, "run_process", side_effect=execute), patch.object(tool_lock, "run_process", new_callable=AsyncMock) as probe:
            task = asyncio.create_task(runner.run_esmini_async(raw, road))
            try:
                await asyncio.wait_for(started.wait(), 2)
                status = await tool_lock.esmini_status()
                second = await runner.run_esmini_async(raw, road)
                assert status["status"] == "busy" and second["status"] == "busy"
                probe.assert_not_awaited()
            finally:
                finish.set()
                result = await asyncio.wait_for(task, 2)
            return result
    assert asyncio.run(exercise())["passed"] is True


def test_byte_admission_does_not_start_a_probe_or_claim_ready(tmp_path, monkeypatch):
    executable, _, _, lock_path = fixture_install(tmp_path)
    monkeypatch.setenv("ESMINI_BIN", str(executable))
    with patch.object(tool_lock, "LOCK_PATH", lock_path), patch.object(tool_lock, "run_process", new_callable=AsyncMock) as probe:
        result = asyncio.run(tool_lock.nominal_admission())
    assert result["status"] == "unprobed" and result["passed"] is None
    probe.assert_not_awaited()


def test_cancellation_during_version_probe_is_cancelled_only_after_confirmed_cleanup(tmp_path):
    raw, road = async_fixture()
    cancelled = threading.Event()
    async def cancel_probe(**kwargs):
        cancelled.set()
        raise tool_lock.ToolUnavailable("fixture probe cancelled", cleanup_confirmed=True)
    with patch.object(runner, "admitted_installation", side_effect=cancel_probe):
        result = asyncio.run(runner.run_esmini_async(raw, road, cancel_event=cancelled))
    assert result["status"] == "cancelled" and result["cleanupConfirmed"] is True
    assert runner.SLOT.acquire(blocking=False)
    runner.SLOT.release()


def test_unconfirmed_probe_cleanup_keeps_global_quota_locked(tmp_path):
    raw, road = async_fixture()
    cancelled = threading.Event()
    async def cancel_probe(**kwargs):
        cancelled.set()
        raise tool_lock.ToolUnavailable("fixture unconfirmed", cleanup_confirmed=False)
    with patch.object(runner, "admitted_installation", side_effect=cancel_probe):
        result = asyncio.run(runner.run_esmini_async(raw, road, cancel_event=cancelled))
    assert result["passed"] is False and result["cleanupConfirmed"] is False
    assert not runner.SLOT.acquire(blocking=False)


def test_unconfirmed_process_cleanup_keeps_artifacts_and_global_quota(tmp_path, monkeypatch):
    raw, road = async_fixture()
    work = tmp_path / "owned-unconfirmed"
    work.mkdir()
    monkeypatch.setattr(runner.tempfile, "mkdtemp", lambda **_: str(work))
    evidence = {"revision": "esmini GIT REV: v3.13.0-isolated-test"}
    with patch.object(runner, "admitted_installation", new_callable=AsyncMock, return_value=(tmp_path/"esmini.exe", tmp_path, evidence)), patch.object(runner, "run_process", new_callable=AsyncMock, return_value={"status": "error", "exitCode": None, "cleanupConfirmed": False}):
        result = asyncio.run(runner.run_esmini_async(raw, road))
    assert result["cleanupConfirmed"] is False and result["passed"] is False
    assert Path(result["preservedArtifactDirectory"]).joinpath("scene.xosc").read_bytes() == raw
    assert not runner.SLOT.acquire(blocking=False)


def test_input_changes_during_process_execution_invalidate_success(tmp_path):
    raw, road = async_fixture()
    evidence = {"revision": "esmini GIT REV: v3.13.0-isolated-test"}
    async def execute(args, *, cwd, **kwargs):
        write_record(cwd)
        cwd.joinpath("road.xodr").write_bytes(b"changed")
        return {"status": "ran", "exitCode": 0, "cleanupConfirmed": True}
    with patch.object(runner, "admitted_installation", new_callable=AsyncMock, return_value=(tmp_path/"esmini.exe", tmp_path, evidence)), patch.object(runner, "run_process", side_effect=execute):
        result = asyncio.run(runner.run_esmini_async(raw, road))
    assert result["status"] == "invalid-output" and "输入原件" in result["detail"]


def test_oversized_record_requests_process_tree_cancellation_before_validation(tmp_path):
    raw, road = async_fixture()
    evidence = {"revision": "esmini GIT REV: v3.13.0-isolated-test"}
    async def execute(args, *, cwd, cancel_event, **kwargs):
        with cwd.joinpath("sim.dat").open("wb") as stream:
            stream.seek(runner.MAX_RECORD_BYTES)
            stream.write(b"x")
        for _ in range(100):
            if cancel_event.is_set():
                return {"status": "cancelled", "exitCode": -1, "cleanupConfirmed": True}
            await asyncio.sleep(.01)
        raise AssertionError("artifact watcher did not cancel the process")
    with patch.object(runner, "admitted_installation", new_callable=AsyncMock, return_value=(tmp_path/"esmini.exe", tmp_path, evidence)), patch.object(runner, "run_process", side_effect=execute):
        result = asyncio.run(runner.run_esmini_async(raw, road))
    assert result["status"] == "output-limit" and result["cleanupConfirmed"] is True


def test_triggered_speed_action_must_appear_in_the_record(tmp_path):
    from test_xosc_export import payload, rehash
    from app.xosc_export import export_xosc
    value = payload()
    value["document"]["durationS"] = .1
    value["document"]["actors"][0]["behaviors"] = [
        {"action": "stop", "trigger": {"type": "time", "value": .05, "comparison": "at-least"}}]
    raw, _ = export_xosc(rehash(value))
    road = bytes.fromhex(value["roadBytes"])
    evidence = {"revision": "esmini GIT REV: v3.13.0-isolated-test"}
    async def execute(args, *, cwd, **kwargs):
        write_record(cwd)  # Fixture falsely keeps speed=2 despite a stop trigger.
        return {"status": "ran", "exitCode": 0, "cleanupConfirmed": True}
    with patch.object(runner, "admitted_installation", new_callable=AsyncMock, return_value=(tmp_path/"esmini.exe", tmp_path, evidence)), patch.object(runner, "run_process", side_effect=execute):
        result = asyncio.run(runner.run_esmini_async(raw, road))
    assert result["status"] == "invalid-output" and "动作" in result["detail"]


@pytest.mark.parametrize("task_cancel", [False, True, "repeated"])
def test_validation_cancellation_waits_for_worker_and_never_publishes_success(tmp_path, task_cancel):
    raw, road = async_fixture()
    evidence = {"revision": "esmini GIT REV: v3.13.0-isolated-test"}
    cancelled, started, finish = threading.Event(), threading.Event(), threading.Event()
    work_path = []
    async def execute(args, *, cwd, **kwargs):
        work_path.append(cwd)
        write_record(cwd)
        return {"status": "ran", "exitCode": 0, "cleanupConfirmed": True}
    def validate(*args):
        started.set()
        assert finish.wait(2), "isolated validation test was not released"
        assert args[0].exists(), "artifact deleted while validation worker still owns it"
        return {"passed": True}
    async def exercise():
        with patch.object(runner, "admitted_installation", new_callable=AsyncMock, return_value=(tmp_path/"esmini.exe", tmp_path, evidence)), patch.object(runner, "run_process", side_effect=execute), patch.object(runner, "validate_record", side_effect=validate):
            task = asyncio.create_task(runner.run_esmini_async(raw, road, cancel_event=cancelled))
            try:
                for _ in range(200):
                    if started.is_set():
                        break
                    await asyncio.sleep(.005)
                assert started.is_set()
                if task_cancel:
                    task.cancel()
                    if task_cancel == "repeated":
                        await asyncio.sleep(.01)
                        task.cancel()
                else:
                    cancelled.set()
                await asyncio.sleep(.02)
                assert not task.done() and work_path[0].exists()
            finally:
                finish.set()
            result = await asyncio.wait_for(task, 2)
            assert not work_path[0].exists()
            return result
    result = asyncio.run(exercise())
    assert result["status"] == "cancelled" and result["passed"] is False and result["cleanupConfirmed"] is True


def test_repeated_task_cancellation_during_process_waits_for_owned_cleanup(tmp_path):
    raw, road = async_fixture()
    evidence = {"revision": "esmini GIT REV: v3.13.0-isolated-test"}
    work_path = []
    async def exercise():
        started, finish = asyncio.Event(), asyncio.Event()
        async def execute(args, *, cwd, cancel_event, **kwargs):
            work_path.append(cwd)
            started.set()
            await finish.wait()
            assert cancel_event.is_set()
            assert cwd.joinpath("scene.xosc").exists()
            return {"status": "cancelled", "exitCode": -1, "cleanupConfirmed": True}
        with patch.object(runner, "admitted_installation", new_callable=AsyncMock, return_value=(tmp_path/"esmini.exe", tmp_path, evidence)), patch.object(runner, "run_process", side_effect=execute):
            task = asyncio.create_task(runner.run_esmini_async(raw, road))
            try:
                await asyncio.wait_for(started.wait(), 2)
                task.cancel()
                await asyncio.sleep(.03)
                task.cancel()
                await asyncio.sleep(.02)
                assert not task.done() and work_path[0].exists()
            finally:
                finish.set()
            return await asyncio.wait_for(task, 2)
    result = asyncio.run(exercise())
    assert result["status"] == "cancelled" and result["cleanupConfirmed"] is True
    assert not work_path[0].exists()


def test_cancel_during_running_phase_cannot_start_a_process(tmp_path):
    raw, road = async_fixture()
    cancelled = threading.Event()
    evidence = {"revision": "esmini GIT REV: v3.13.0-isolated-test"}
    def phase(value):
        if value == "RUNNING":
            cancelled.set()
    with patch.object(runner, "admitted_installation", new_callable=AsyncMock, return_value=(tmp_path/"esmini.exe", tmp_path, evidence)), patch.object(runner, "run_process", new_callable=AsyncMock) as process:
        result = asyncio.run(runner.run_esmini_async(raw, road, cancel_event=cancelled, phase_callback=phase))
    process.assert_not_awaited()
    assert result["status"] == "cancelled" and result["cleanupConfirmed"] is True
