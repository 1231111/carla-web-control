"""Tool admission, ownership and bounded results using pure async fixtures."""
from __future__ import annotations

import asyncio
import threading
from uuid import UUID

import pytest

from app.export_contract import ExportError
from app.tool_jobs import ToolJobManager


SHA = "a" * 64
EVIDENCE = {"id": "fixture-tool", "version": "test-only", "sha256": "b" * 64}


async def completed(_cancel, phase):
    phase("VALIDATING")
    return {"status": "ran", "passed": True, "cleanupConfirmed": True, "exitCode": 0}


async def finish(manager, owner, job_id):
    # Yield to real task completion; no wall-clock delays replace state checks.
    for _ in range(30):
        snapshot = manager.get(owner, job_id)
        if snapshot["finishedAt"] is not None:
            return snapshot
        await asyncio.sleep(0)
    raise AssertionError("fixture runner did not complete")


def test_submission_returns_before_runner_and_tracks_until_completion():
    async def check():
        manager = ToolJobManager()
        entered = False
        release = asyncio.Event()

        async def runner(cancel, phase):
            nonlocal entered
            entered = True
            assert isinstance(cancel, threading.Event)
            await release.wait()
            phase("VALIDATING")
            return {"status": "ran", "passed": True, "cleanupConfirmed": True}

        accepted = await manager.submit("owner", runner, SHA, EVIDENCE)
        assert accepted["status"] == "QUEUED" and not entered
        assert str(UUID(accepted["jobId"])) == accepted["jobId"]
        await asyncio.sleep(0)
        assert manager.get("owner", accepted["jobId"])["status"] == "RUNNING"
        assert entered
        release.set()
        result = await finish(manager, "owner", accepted["jobId"])
        assert result["status"] == "SUCCEEDED" and result["cleanupConfirmed"]
        assert result["startedAt"] and result["finishedAt"]
        assert await manager.close() == {"closed": True, "cleanupConfirmed": True}

    asyncio.run(check())


def test_simultaneous_submissions_admit_one_and_have_no_waiting_queue():
    async def check():
        manager = ToolJobManager()
        release = asyncio.Event()
        calls = 0

        async def runner(_cancel, _phase):
            nonlocal calls
            calls += 1
            await release.wait()
            return {"status": "ran", "passed": True, "cleanupConfirmed": True}

        results = await asyncio.gather(*(manager.submit("owner", runner, SHA, EVIDENCE) for _ in range(2)),
                                       return_exceptions=True)
        accepted = next(value for value in results if isinstance(value, dict))
        rejected = next(value for value in results if isinstance(value, ExportError))
        assert (rejected.code, rejected.status) == ("tool_busy", 503)
        await asyncio.sleep(0)
        assert calls == 1
        release.set()
        await finish(manager, "owner", accepted["jobId"])
        assert await manager.close() == {"closed": True, "cleanupConfirmed": True}

    asyncio.run(check())


def test_foreign_owner_cannot_query_cancel_or_discover_job():
    async def check():
        manager = ToolJobManager()
        accepted = await manager.submit("owner", completed, SHA, EVIDENCE)
        for identity in ("other", ""):
            with pytest.raises(ExportError) as query:
                manager.get(identity, accepted["jobId"])
            with pytest.raises(ExportError) as cancel:
                await manager.cancel(identity, accepted["jobId"])
            assert (query.value.code, query.value.status) == (cancel.value.code, cancel.value.status)
            assert query.value.status == 404
        await manager.close()

    asyncio.run(check())


def test_input_and_returned_snapshots_are_isolated_from_mutation():
    async def check():
        manager = ToolJobManager()
        evidence = {"files": [{"sha256": SHA}]}
        accepted = await manager.submit("owner", completed, SHA, evidence)
        evidence["files"][0]["sha256"] = "changed"
        accepted["toolEvidence"]["files"].clear()
        actual = manager.get("owner", accepted["jobId"])
        assert actual["toolEvidence"] == {"files": [{"sha256": SHA}]}
        actual["toolEvidence"].clear()
        assert manager.get("owner", accepted["jobId"])["toolEvidence"]
        assert "owner" not in actual
        await manager.close()

    asyncio.run(check())


def test_cancel_is_intent_until_runner_confirms_cleanup():
    async def check():
        manager = ToolJobManager()
        entered = asyncio.Event()
        cleanup = asyncio.Event()

        async def runner(cancel, _phase):
            entered.set()
            await cleanup.wait()
            assert cancel.is_set()
            return {"status": "cancelled", "passed": False, "cleanupConfirmed": True}

        accepted = await manager.submit("owner", runner, SHA, EVIDENCE)
        await entered.wait()
        cancelled = await manager.cancel("owner", accepted["jobId"])
        assert cancelled["cancelRequested"] and cancelled["status"] == "RUNNING"
        assert (await manager.cancel("owner", accepted["jobId"])) == cancelled
        with pytest.raises(ExportError) as busy:
            await manager.submit("owner", completed, SHA, EVIDENCE)
        assert busy.value.status == 503
        cleanup.set()
        final = await finish(manager, "owner", accepted["jobId"])
        assert final["status"] == "CANCELLED" and final["cleanupConfirmed"]
        assert await manager.cancel("owner", accepted["jobId"]) == final
        second = await manager.submit("owner", completed, SHA, EVIDENCE)
        assert second["jobId"] != accepted["jobId"]
        await manager.close()

    asyncio.run(check())


@pytest.mark.parametrize("result,expected", [
    ({"status": "ran", "passed": True, "cleanupConfirmed": True}, "SUCCEEDED"),
    ({"status": "ran", "passed": False, "cleanupConfirmed": True}, "FAILED"),
    ({"status": "timeout", "passed": False, "cleanupConfirmed": True}, "TIMED_OUT"),
    ({"status": "cancelled", "passed": False, "cleanupConfirmed": True}, "CANCELLED"),
    ({"status": "output-limit", "passed": False, "cleanupConfirmed": True}, "FAILED"),
    ({"status": "ran", "passed": 1, "cleanupConfirmed": True}, "FAILED"),
    ({"status": "error", "passed": True, "cleanupConfirmed": True}, "FAILED"),
    ({"passed": True, "cleanupConfirmed": True}, "FAILED"),
])
def test_terminal_result_mapping_preserves_runner_evidence(result, expected):
    async def check():
        manager = ToolJobManager()

        async def runner(_cancel, phase):
            phase("VALIDATING")
            return result

        accepted = await manager.submit("owner", runner, SHA, EVIDENCE)
        final = await finish(manager, "owner", accepted["jobId"])
        assert final["status"] == expected and final["result"] == result
        await manager.close()

    asyncio.run(check())


@pytest.mark.parametrize("result", [
    {"status": "ran", "passed": True},
    {"status": "cancelled", "passed": False, "cleanupConfirmed": False},
    {"status": "timeout", "passed": False, "cleanupConfirmed": 1},
    "not a structured result",
])
def test_unconfirmed_cleanup_marks_failed_and_blocks_new_admission(result):
    async def check():
        manager = ToolJobManager(ttl=0.01)

        async def runner(_cancel, _phase):
            return result

        accepted = await manager.submit("owner", runner, SHA, EVIDENCE)
        final = await finish(manager, "owner", accepted["jobId"])
        assert final["status"] == "FAILED" and not final["cleanupConfirmed"]
        with pytest.raises(ExportError) as busy:
            await manager.submit("owner", completed, SHA, EVIDENCE)
        assert (busy.value.code, busy.value.status) == ("tool_cleanup_unconfirmed", 503)
        await manager.cancel("owner", accepted["jobId"])
        assert await manager.close() == {"closed": True, "cleanupConfirmed": False}

    asyncio.run(check())


def test_runner_exception_is_not_claimed_as_cleaned_up():
    async def check():
        manager = ToolJobManager()

        async def runner(_cancel, _phase):
            raise RuntimeError("synthetic runner failure")

        accepted = await manager.submit("owner", runner, SHA, EVIDENCE)
        result = await finish(manager, "owner", accepted["jobId"])
        assert result["status"] == "FAILED" and not result["cleanupConfirmed"]
        assert result["result"]["code"] == "runner_failed_without_cleanup_evidence"
        assert await manager.close() == {"closed": True, "cleanupConfirmed": False}

    asyncio.run(check())


def test_validation_phase_cannot_regress_to_running():
    async def check():
        manager = ToolJobManager()
        validated = asyncio.Event()
        release = asyncio.Event()

        async def runner(_cancel, phase):
            phase("VALIDATING")
            phase("RUNNING")
            validated.set()
            await release.wait()
            return {"status": "ran", "passed": True, "cleanupConfirmed": True}

        accepted = await manager.submit("owner", runner, SHA, EVIDENCE)
        await validated.wait()
        assert manager.get("owner", accepted["jobId"])["status"] == "VALIDATING"
        release.set()
        await finish(manager, "owner", accepted["jobId"])
        await manager.close()

    asyncio.run(check())


def test_worker_thread_phase_callback_is_delivered_to_owning_loop():
    async def check():
        manager = ToolJobManager()
        updated = asyncio.Event()
        release = asyncio.Event()

        async def runner(_cancel, phase):
            await asyncio.to_thread(phase, "VALIDATING")
            updated.set()
            await release.wait()
            return {"status": "ran", "passed": True, "cleanupConfirmed": True}

        accepted = await manager.submit("owner", runner, SHA, EVIDENCE)
        await updated.wait()
        assert manager.get("owner", accepted["jobId"])["status"] == "VALIDATING"
        release.set()
        await manager.close()

    asyncio.run(check())


def test_completed_records_are_bounded_by_count_and_ttl():
    async def check():
        now = [0.0]
        manager = ToolJobManager(max_records=2, ttl=10, clock=lambda: now[0])
        ids = []
        for _ in range(3):
            item = await manager.submit("owner", completed, SHA, EVIDENCE)
            ids.append(item["jobId"])
            await finish(manager, "owner", item["jobId"])
            now[0] += 1
        with pytest.raises(ExportError) as missing:
            manager.get("owner", ids[0])
        assert missing.value.status == 404
        assert manager.get("owner", ids[1])["cleanupConfirmed"]
        now[0] = 20
        for job_id in ids:
            with pytest.raises(ExportError):
                manager.get("owner", job_id)
        await manager.close()

    asyncio.run(check())


def test_active_and_unconfirmed_records_do_not_expire():
    async def check():
        now = [0.0]
        manager = ToolJobManager(max_records=0, ttl=1, clock=lambda: now[0])
        release = asyncio.Event()

        async def runner(_cancel, _phase):
            await release.wait()
            return {"status": "error", "passed": False, "cleanupConfirmed": False}

        item = await manager.submit("owner", runner, SHA, EVIDENCE)
        now[0] = 100
        assert manager.get("owner", item["jobId"])["status"] in {"QUEUED", "RUNNING"}
        release.set()
        await finish(manager, "owner", item["jobId"])
        now[0] = 200
        assert not manager.get("owner", item["jobId"])["cleanupConfirmed"]
        await manager.close()

    asyncio.run(check())


def test_large_results_evict_old_records_by_bytes_without_keeping_unbounded_output():
    async def check():
        manager = ToolJobManager(max_bytes=2500)

        async def runner(_cancel, _phase):
            return {"status": "ran", "passed": True, "cleanupConfirmed": True, "stdout": "x" * 1400}

        one = await manager.submit("owner", runner, SHA, EVIDENCE)
        await finish(manager, "owner", one["jobId"])
        two = await manager.submit("owner", runner, SHA, EVIDENCE)
        await finish(manager, "owner", two["jobId"])
        with pytest.raises(ExportError):
            manager.get("owner", one["jobId"])
        assert manager.get("owner", two["jobId"])["status"] == "SUCCEEDED"

        async def huge(_cancel, _phase):
            return {"status": "ran", "passed": True, "cleanupConfirmed": True, "stdout": "x" * 5000}

        three = await manager.submit("owner", huge, SHA, EVIDENCE)
        final = await finish(manager, "owner", three["jobId"])
        assert final["status"] == "FAILED"
        assert final["result"]["code"] == "tool_result_size_limit"
        assert len(final["result"]) < 10
        await manager.close()

    asyncio.run(check())


def test_close_signals_cancel_and_waits_for_cleanup_before_returning():
    async def check():
        manager = ToolJobManager()
        entered = asyncio.Event()
        released = False

        async def runner(cancel, _phase):
            nonlocal released
            entered.set()
            while not cancel.is_set():
                await asyncio.sleep(0)
            released = True
            return {"status": "cancelled", "passed": False, "cleanupConfirmed": True}

        accepted = await manager.submit("owner", runner, SHA, EVIDENCE)
        await entered.wait()
        assert await manager.close() == {"closed": True, "cleanupConfirmed": True}
        assert released
        assert manager.get("owner", accepted["jobId"])["status"] == "CANCELLED"
        with pytest.raises(ExportError) as failure:
            await manager.submit("owner", completed, SHA, EVIDENCE)
        assert failure.value.code == "tool_jobs_closed"

    asyncio.run(check())


def test_oversized_tool_evidence_rejected_before_runner_without_consuming_slot():
    async def check():
        manager = ToolJobManager(max_bytes=1024)
        with pytest.raises(ExportError) as failure:
            await manager.submit("owner", completed, SHA, {"tooLarge": "x" * 1024})
        assert (failure.value.code, failure.value.status) == ("tool_record_size_limit", 413)
        accepted = await manager.submit("owner", completed, SHA, {})
        assert accepted["status"] == "QUEUED"
        final = await finish(manager, "owner", accepted["jobId"])
        assert final["cleanupConfirmed"]
        await manager.close()

    asyncio.run(check())


def test_shutdown_timeout_keeps_active_ownership_and_does_not_cancel_runner_task():
    async def check():
        manager = ToolJobManager(close_timeout=0.01)
        release = asyncio.Event()
        task_cancelled = False

        async def runner(_cancel, _phase):
            nonlocal task_cancelled
            try:
                await release.wait()
            except asyncio.CancelledError:
                task_cancelled = True
                raise
            return {"status": "cancelled", "passed": False, "cleanupConfirmed": True}

        accepted = await manager.submit("owner", runner, SHA, EVIDENCE)
        assert await manager.close() == {"closed": True, "cleanupConfirmed": False}
        state = manager.get("owner", accepted["jobId"])
        assert state["status"] == "FAILED" and not state["cleanupConfirmed"]
        assert state["result"]["code"] == "shutdown_cleanup_unconfirmed" and not task_cancelled
        release.set()
        assert await manager.close() == {"closed": True, "cleanupConfirmed": True}
        assert not task_cancelled

    asyncio.run(check())


@pytest.mark.parametrize("owner,sha,evidence,code", [
    ("invalid user", SHA, EVIDENCE, "identity_required"),
    ("owner", "uppercaseSHA", EVIDENCE, "invalid_input_sha256"),
    ("owner", SHA, {"n": float("nan")}, "invalid_tool_evidence"),
    ("owner", SHA, [], "invalid_tool_job"),
])
def test_invalid_admission_never_starts_runner(owner, sha, evidence, code):
    async def check():
        manager = ToolJobManager()
        with pytest.raises(ExportError) as failure:
            await manager.submit(owner, completed, sha, evidence)
        assert failure.value.code == code
        accepted = await manager.submit("owner", completed, SHA, EVIDENCE)
        assert accepted["status"] == "QUEUED"
        await manager.close()

    asyncio.run(check())
