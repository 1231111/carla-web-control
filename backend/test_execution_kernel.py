"""Isolated execution-core tests: no CARLA, bootstrap import, or server startup."""
from __future__ import annotations

import asyncio
from contextvars import ContextVar
from copy import deepcopy
import threading
import time
import unittest
from unittest.mock import patch
import uuid

from backend.application.runtime.execution_kernel import ExecutionError, ExecutionKernel, TRANSITIONS
from backend.application.runtime.serial_worker import SerialWorker


def session():
    return {"gatewayId": str(uuid.uuid4()), "connected": True,
        "source": {"worldId": "18446744073709551615", "egoId": 34, "cameraId": 42},
        "sensors": [{"kind": "camera", "sensorId": 42, "parentId": 34, "generation": 3,
                     "frame": 100, "ageMs": 10, "status": "live"}],
        "clock": {"frame": 100, "simulationTime": 500., "ageMs": 10.},
        "capabilities": {"runLifecycle": True, "pause": True, "synchronousStep": True}}


def binding(value):
    return {"runRecordId": "platform-record", "runId": "platform-execution",
        "scenarioVersionId": "scene-version-1", "sceneSnapshotHash": "a" * 64,
        "algorithmVersionId": "algorithm-id@v2", "algorithmSnapshotHash": "b" * 64,
        "gatewayId": value["gatewayId"], "source": deepcopy(value["source"]),
        "sensors": [{key: row[key] for key in ("kind", "sensorId", "parentId", "generation")}
                    for row in value["sensors"]]}


class Clock:
    def __init__(self):
        self.wall, self.mono = 1000., 10.


class Provider:
    def __init__(self):
        self.calls, self.writes = [], []
        self.entered, self.resume = threading.Event(), threading.Event()
        self.block = False
        self.failure = None

    def capabilities(self):
        return {"runLifecycle": True, "pause": True, "synchronousStep": True}

    def execute(self, *, binding, action, payload, guard):
        self.calls.append((deepcopy(binding), action, deepcopy(payload)))
        self.entered.set()
        if self.block and not self.resume.wait(2):
            raise AssertionError("Test did not release its isolated provider")
        guard()  # The real provider must check at the actual mutation boundary.
        if self.failure:
            raise self.failure
        self.writes.append(action)
        return {"state": TRANSITIONS[action][1], "frame": 101}


class KernelTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.data, self.provider, self.clock = session(), Provider(), Clock()
        self.kernel = self.make_kernel()
        self.bound = binding(self.data)
        self.lease = self.kernel.acquire(self.bound)["lease"]

    async def asyncSetUp(self):
        await self.ready()
        self.provider.calls.clear(); self.provider.writes.clear(); self.provider.entered.clear()

    async def ready(self):
        result = await self.kernel.execute(self.envelope("initialize", "initialize", deadlineAt=time.time() + 1
            if self.kernel._wall is time.time else self.clock.wall + 1))
        self.assertEqual(result["status"], "succeeded")

    def make_kernel(self, **kwargs):
        return ExecutionKernel(lambda: self.data, self.provider, wall_clock=lambda: self.clock.wall,
            monotonic=lambda: self.clock.mono, **kwargs)

    def envelope(self, action="start", command_id="command-1", **changes):
        state = self.kernel.snapshot()["lease"]["phase"]
        return {"commandId": command_id, "leaseId": self.lease["leaseId"], "fence": self.lease["fence"],
            "binding": deepcopy(self.bound), "action": action, "expectedState": state,
            "deadlineAt": self.clock.wall + 1, "payload": {}, **changes}

    def assert_error(self, code, callback):
        with self.assertRaises(ExecutionError) as caught:
            callback()
        self.assertEqual(caught.exception.code, code)

    async def assert_command_error(self, code, command):
        with self.assertRaises(ExecutionError) as caught:
            await self.kernel.execute(command)
        self.assertEqual(caught.exception.code, code)

    async def test_platform_ids_and_binding_are_deep_copied_without_business_run_creation(self):
        self.bound["source"]["egoId"] = 999
        saved = self.kernel.snapshot()["lease"]["binding"]
        self.assertEqual(saved["source"]["egoId"], 34)
        self.bound = saved
        command = self.envelope()
        response = await self.kernel.execute(command)
        self.assertEqual((response["runRecordId"], response["runId"]), ("platform-record", "platform-execution"))
        self.assertEqual(response["leaseConfirmation"], {"leaseId": self.lease["leaseId"], "fence": self.lease["fence"],
            "binding": saved, "phase": "RUNNING", "remainingMs": 5000., "invalidReason": None, "recoveryRequired": False})
        self.assertFalse(self.kernel.snapshot()["inFlight"])
        response["result"]["state"] = "FAKE"
        response["leaseConfirmation"]["binding"]["source"]["egoId"] = 999
        self.assertEqual(self.kernel.receipt("command-1")["result"]["state"], "RUNNING")
        self.assertEqual(self.kernel.receipt("command-1")["leaseConfirmation"]["binding"], saved)
        self.assertEqual(self.kernel.snapshot()["lease"]["phase"], "RUNNING")

    async def test_single_lease_concurrent_claims_have_one_owner_and_monotonic_fence(self):
        self.kernel.release(self.lease["leaseId"], self.lease["fence"])
        def acquire():
            try:
                return self.kernel.acquire(self.bound)["lease"]
            except ExecutionError as exc:
                return exc.code
        results = await asyncio.gather(*[asyncio.to_thread(acquire) for _ in range(8)])
        winners = [item for item in results if isinstance(item, dict)]
        self.assertEqual(len(winners), 1)
        self.assertEqual(results.count("lease_conflict"), 7)
        self.assertGreater(winners[0]["fence"], self.lease["fence"])

    async def test_duplicate_same_body_replays_once_and_changed_body_is_conflict(self):
        command = self.envelope()
        first = await self.kernel.execute(command)
        second = await self.kernel.execute(deepcopy(command))
        self.assertEqual(second["status"], "succeeded")
        self.assertTrue(second["replayed"])
        self.assertEqual(first["result"], second["result"])
        self.assertEqual(first["leaseConfirmation"], second["leaseConfirmation"])
        self.assertEqual(self.provider.writes, ["start"])
        await self.assert_command_error("idempotency_conflict", {**command, "payload": {"new": 1}})
        self.data["connected"] = False
        self.assertTrue((await self.kernel.execute(command))["replayed"], "A historical receipt does not reexecute")
        self.assertEqual(len(self.provider.calls), 1)

    async def test_capacity_is_bounded_without_evicting_ids_and_reserves_stop(self):
        self.kernel = self.make_kernel(receipt_capacity=4)
        self.lease = self.kernel.acquire(self.bound)["lease"]
        await self.ready()
        command = self.envelope()
        await self.kernel.execute(command)
        await self.kernel.execute(self.envelope("pause", "pause"))
        await self.assert_command_error("receipt_capacity", self.envelope("resume", "resume"))
        stop = await self.kernel.execute(self.envelope("stop", "stop"))
        self.assertEqual(stop["status"], "succeeded")
        self.assertEqual(self.kernel.snapshot()["receiptCount"], 4)
        self.assertTrue((await self.kernel.execute(command))["replayed"])
        self.assertEqual(stop["leaseConfirmation"]["phase"], "STOPPED")
        self.assertEqual(self.kernel.release(self.lease["leaseId"], self.lease["fence"]), {"released": True})

    async def test_illegal_state_and_unsupported_capability_never_call_provider(self):
        await self.assert_command_error("illegal_state", self.envelope("pause"))
        await self.assert_command_error("illegal_state", self.envelope(expectedState="RUNNING"))
        self.data["capabilities"]["runLifecycle"] = False
        await self.assert_command_error("unsupported", self.envelope())
        self.assertEqual(self.provider.calls, [])
        self.assertIsNone(self.kernel.snapshot()["lease"]["invalidReason"])
        self.data["capabilities"]["runLifecycle"] = True
        stop = await self.kernel.execute(self.envelope("stop"))
        self.assertEqual(stop["leaseConfirmation"]["phase"], "STOPPED")

    async def test_stale_fence_run_binding_and_bad_identity_are_rejected(self):
        await self.assert_command_error("binding_mismatch", self.envelope(fence=True))
        await self.assert_command_error("binding_mismatch", self.envelope(fence=2))
        wrong = self.envelope(); wrong["binding"]["runId"] = "another-run"
        await self.assert_command_error("binding_mismatch", wrong)
        wrong = self.envelope(); wrong["binding"]["source"]["egoId"] = True
        await self.assert_command_error("invalid_identity", wrong)
        wrong = self.envelope(); wrong["binding"]["algorithmSnapshotHash"] = "not-a-hash"
        await self.assert_command_error("invalid_binding", wrong)
        self.assertEqual(self.provider.writes, [])

    async def test_source_change_invalidates_lease_even_when_original_source_returns(self):
        self.data["sensors"][0]["generation"] += 1
        await self.assert_command_error("source_changed", self.envelope())
        self.data["sensors"][0]["generation"] -= 1
        await self.assert_command_error("lease_invalid", self.envelope())
        self.assertEqual(self.provider.calls, [])

    async def test_gateway_restart_world_reuse_or_disconnect_is_not_the_old_owner(self):
        for mutate in (
            lambda value: value.update(gatewayId=str(uuid.uuid4())),
            lambda value: value["source"].update(worldId="100"),
            lambda value: value["source"].update(egoId=35),
            lambda value: value.update(connected=False),
        ):
            self.data = session(); self.bound = binding(self.data); self.kernel = self.make_kernel()
            self.lease = self.kernel.acquire(self.bound)["lease"]
            await self.ready()
            mutate(self.data)
            expected = ("disconnected" if not self.data["connected"] else
                        "invalid_identity" if self.data["source"]["egoId"] != 34 else "source_changed")
            await self.assert_command_error(expected, self.envelope())
        self.assertTrue(all(action == "initialize" for action in self.provider.writes))

    async def test_lease_expiry_uses_monotonic_and_cannot_be_renewed_after_expiry(self):
        self.clock.wall = 500.  # Wall clock rollback cannot renew an expired world lease.
        self.clock.mono += 6
        self.assert_error("lease_expired", lambda: self.kernel.renew(self.lease["leaseId"], self.lease["fence"]))
        await self.assert_command_error("lease_expired", self.envelope())

    async def test_deadline_is_admission_bounded_and_callback_guard_rechecks_actual_time(self):
        await self.assert_command_error("deadline_expired", self.envelope(deadlineAt=self.clock.wall))
        await self.assert_command_error("deadline_expired", self.envelope(deadlineAt=self.clock.wall + 100))
        self.provider.block = True
        task = asyncio.create_task(self.kernel.execute(self.envelope()))
        await self.wait_entered()
        self.clock.mono += 2
        self.provider.resume.set()
        result = await task
        self.assertEqual(result["status"], "unknown")
        self.assertEqual(result["code"], "deadline_expired")
        self.assertEqual(self.provider.writes, [])

    async def wait_entered(self):
        for _ in range(100):
            if self.provider.entered.is_set():
                return
            await asyncio.sleep(.001)
        self.fail("Isolated provider did not enter")

    async def test_single_inflight_duplicate_pending_and_source_guard_before_actual_write(self):
        self.provider.block = True
        command = self.envelope()
        task = asyncio.create_task(self.kernel.execute(command))
        await self.wait_entered()
        replay = await self.kernel.execute(command)
        self.assertEqual(replay["status"], "pending")
        self.assertTrue(replay["replayed"])
        await self.assert_command_error("busy", self.envelope(command_id="other"))
        self.assert_error("busy", lambda: self.kernel.release(self.lease["leaseId"], self.lease["fence"]))
        self.data["source"]["worldId"] = "99"
        self.provider.resume.set()
        result = await task
        self.assertEqual(result["status"], "unknown")
        self.assertEqual(result["code"], "source_changed")
        self.assertEqual(self.provider.writes, [])

    async def test_actual_write_guard_rejects_capability_revoked_during_native_preparation(self):
        self.provider.block = True
        task = asyncio.create_task(self.kernel.execute(self.envelope()))
        await self.wait_entered()
        self.data["capabilities"]["runLifecycle"] = False
        self.provider.resume.set()
        result = await task
        self.assertEqual((result["status"], result["code"]), ("unknown", "unsupported"))
        self.assertEqual(self.provider.writes, [])

    async def timeout_after_provider_entry(self, command):
        # The worker must cross admission before expiration. Otherwise a busy
        # test host can exercise a different, valid pre-write rejection.
        waiter = self.kernel.submit(command)
        try:
            self.assertTrue(await asyncio.to_thread(self.provider.entered.wait, 1.))
            receipt = await waiter  # Real asyncio timeout, still 30 ms.
            self.clock.mono += .031
            self.assertEqual((receipt["status"], receipt["code"]), ("unknown", "response_deadline"))
            return receipt
        finally:
            waiter.close()

    async def test_waiter_timeout_keeps_native_slot_and_unknown_ownership_until_actual_exit(self):
        self.provider.block = True
        command = self.envelope(deadlineAt=self.clock.wall + .03)
        await self.timeout_after_provider_entry(command)
        self.assertTrue(self.kernel.snapshot()["inFlight"])
        self.assertTrue(self.kernel.snapshot()["lease"]["recoveryRequired"])
        self.assert_error("busy", lambda: self.kernel.acquire(self.bound))
        await self.assert_command_error("busy", self.envelope(command_id="other"))
        self.assertTrue((await self.kernel.execute(command))["replayed"])
        self.provider.resume.set()
        await self.wait_idle()
        self.assertEqual(self.provider.writes, [])
        self.assertEqual(self.kernel.snapshot()["lease"]["phase"], "UNKNOWN")
        self.assert_error("stop_required", lambda: self.kernel.release(self.lease["leaseId"], self.lease["fence"]))

    async def wait_idle(self):
        for _ in range(100):
            if not self.kernel.snapshot()["inFlight"]:
                return
            await asyncio.sleep(.002)
        self.fail("Isolated native task did not complete")

    async def test_cancelled_waiter_cannot_cancel_native_or_open_a_second_slot(self):
        self.provider.block = True
        task = asyncio.create_task(self.kernel.execute(self.envelope()))
        await self.wait_entered()
        task.cancel()
        with self.assertRaises(asyncio.CancelledError):
            await task
        self.assertTrue(self.kernel.snapshot()["inFlight"])
        self.assertEqual(self.kernel.receipt("command-1")["code"], "waiter_cancelled")
        self.provider.resume.set()
        await self.wait_idle()
        self.assertEqual(self.provider.writes, ["start"])
        self.assertEqual(self.kernel.receipt("command-1")["status"], "succeeded")

    async def test_native_failure_is_unknown_not_a_fake_stopped_run(self):
        self.provider.failure = RuntimeError("Native outcome is unknown")
        result = await self.kernel.execute(self.envelope())
        self.assertEqual(result["status"], "unknown")
        self.assertEqual(self.kernel.snapshot()["lease"]["phase"], "UNKNOWN")
        self.assert_error("stop_required", lambda: self.kernel.release(self.lease["leaseId"], self.lease["fence"]))

    async def test_provider_base_exception_after_write_cannot_leave_ready_or_allow_another_start(self):
        for failure in (SystemExit("provider exited"), KeyboardInterrupt("provider interrupted")):
            with self.subTest(failure=type(failure).__name__):
                class FatalProvider(Provider):
                    def execute(self, *, binding, action, payload, guard):
                        guard()
                        self.writes.append(action)
                        if action == "start":
                            raise failure
                        return {"state": TRANSITIONS[action][1]}
                self.provider = FatalProvider()
                self.kernel = self.make_kernel()
                self.lease = self.kernel.acquire(self.bound)["lease"]
                await self.ready()
                self.provider.writes.clear()
                result = await self.kernel.execute(self.envelope())
                self.assertEqual((result["status"], result["code"]), ("unknown", "provider_failed"))
                snapshot = self.kernel.snapshot()
                self.assertFalse(snapshot["inFlight"], "Actual provider thread has finished")
                self.assertEqual(snapshot["lease"]["phase"], "UNKNOWN")
                self.assertTrue(snapshot["lease"]["recoveryRequired"])
                self.assertEqual(self.provider.writes, ["start"])
                await self.assert_command_error("illegal_state", self.envelope(command_id="new-start"))
                self.assert_error("stop_required", lambda: self.kernel.release(self.lease["leaseId"], self.lease["fence"]))
                self.assertEqual(self.provider.writes, ["start"])

    async def test_actual_native_completion_after_waiter_timeout_can_confirm_late_outcome_without_reexecution(self):
        class NativeProvider(Provider):
            def execute(self, *, binding, action, payload, guard):
                guard()
                self.entered.set()
                if not self.resume.wait(2):
                    raise AssertionError("Test native call was not released")
                self.writes.append(action)
                return {"state": TRANSITIONS[action][1]}
        self.provider = NativeProvider()
        self.kernel = self.make_kernel()
        self.lease = self.kernel.acquire(self.bound)["lease"]
        command = self.envelope("initialize", deadlineAt=self.clock.wall + .03)
        response = await self.timeout_after_provider_entry(command)
        self.assertTrue(self.kernel.snapshot()["inFlight"])
        self.provider.resume.set()
        await self.wait_idle()
        completed = self.kernel.receipt(command["commandId"])
        self.assertEqual(completed["status"], "succeeded")
        self.assertTrue(completed["completedAfterDeadline"])
        self.assertNotIn("leaseConfirmation", response)
        self.assertNotIn("leaseConfirmation", completed)
        self.assertEqual(self.kernel.snapshot()["lease"]["phase"], "READY")
        self.assertTrue((await self.kernel.execute(command))["replayed"])
        self.assertEqual(self.provider.writes, ["initialize"])

    async def test_source_change_after_native_write_prevents_confirmation(self):
        original = self.provider.execute

        def change_source(**kwargs):
            result = original(**kwargs)
            self.data["sensors"][0]["generation"] += 1
            return result

        with patch.object(self.provider, "execute", side_effect=change_source), \
                patch.object(self.provider, "close_idle_transport", create=True) as release:
            receipt = await self.kernel.execute(self.envelope())
        release.assert_called_once_with()
        self.assertEqual((receipt["status"], receipt["code"]), ("unknown", "source_changed"))
        self.assertNotIn("leaseConfirmation", receipt)
        self.assertEqual(self.provider.writes, ["start"])
        snapshot = self.kernel.snapshot()
        self.assertFalse(snapshot["inFlight"])
        self.assertEqual(snapshot["lease"]["phase"], "UNKNOWN")
        self.assertTrue(snapshot["lease"]["recoveryRequired"])

    async def test_lease_expiry_after_native_write_keeps_receipt_but_not_current_confirmation(self):
        original = self.provider.execute

        def expire_lease(**kwargs):
            result = original(**kwargs)
            self.clock.mono += 6.
            return result

        with patch.object(self.provider, "execute", side_effect=expire_lease), \
                patch.object(self.provider, "close_idle_transport", create=True) as release:
            receipt = await self.kernel.execute(self.envelope(deadlineAt=self.clock.wall + 9.))
        release.assert_called_once_with()
        self.assertEqual(receipt["status"], "succeeded")
        self.assertFalse(receipt["completedAfterDeadline"])
        self.assertNotIn("leaseConfirmation", receipt)
        self.assertEqual(self.provider.writes, ["start"])
        snapshot = self.kernel.snapshot()
        self.assertFalse(snapshot["inFlight"])
        self.assertEqual(snapshot["lease"]["remainingMs"], 0.)
        self.assertTrue(snapshot["lease"]["recoveryRequired"])

    async def test_clock_deduplicates_real_frame_and_sim_time_without_polling_dt(self):
        observe = lambda: self.kernel.observe_clock(self.lease["leaseId"], self.lease["fence"])
        first = observe()
        self.assertEqual((first["status"], first["elapsedSimulationTime"]), ("advanced", 0.))
        for _ in range(10):
            self.assertEqual(observe()["elapsedSimulationTime"], 0.)
        self.data["clock"].update(frame=102, simulationTime=500.7)
        self.assertAlmostEqual(observe()["elapsedSimulationTime"], .7)
        self.data["clock"].update(frame=101, simulationTime=500.8)
        self.assertEqual(observe()["status"], "regression")
        self.data["clock"].update(frame=103, simulationTime=499.)
        self.assertEqual(observe()["status"], "regression")
        self.data["clock"].update(frame=103, simulationTime=500.7)
        self.assertEqual(observe()["status"], "duplicate")
        self.data["clock"] = {"frame": None, "simulationTime": None, "ageMs": None}
        missing = observe()
        self.assertEqual(missing["status"], "missing")
        self.assertAlmostEqual(missing["elapsedSimulationTime"], .7)
        self.data["clock"] = {"frame": 200, "simulationTime": 600., "ageMs": 5000.}
        self.assertEqual(observe()["status"], "stale")

    async def test_clock_source_cannot_change_between_guard_and_observation(self):
        reads = [0]
        def reader():
            reads[0] += 1
            value = deepcopy(self.data)
            if reads[0] == 4:
                value["source"]["worldId"] = "99"
            return value
        self.kernel = ExecutionKernel(reader, self.provider)
        self.lease = self.kernel.acquire(self.bound)["lease"]  # read 1
        # Authorized read is 2; actual clock read is 3.
        reads[0] = 2
        self.assert_error("source_changed", lambda: self.kernel.observe_clock(self.lease["leaseId"], self.lease["fence"]))

    async def test_mutating_provider_arguments_cannot_rewrite_bound_platform_versions(self):
        class MutatingProvider(Provider):
            def execute(self, *, binding, action, payload, guard):
                guard()
                binding["sceneSnapshotHash"] = "c" * 64
                payload["edited"] = True
                return {"state": TRANSITIONS[action][1]}
        self.kernel = self.make_kernel()
        self.kernel._provider = MutatingProvider()
        self.lease = self.kernel.acquire(self.bound)["lease"]
        await self.ready()
        command = self.envelope()
        await self.kernel.execute(command)
        self.assertEqual(self.kernel.snapshot()["lease"]["binding"]["sceneSnapshotHash"], "a" * 64)
        self.assertEqual(command["payload"], {})

    async def test_lease_is_not_ready_until_provider_initialization_confirms(self):
        self.kernel = self.make_kernel()
        self.lease = self.kernel.acquire(self.bound)["lease"]
        self.assertEqual(self.kernel.snapshot()["lease"]["phase"], "LEASED")
        await self.assert_command_error("illegal_state", self.envelope("start"))
        await self.ready()
        self.assertEqual(self.kernel.snapshot()["lease"]["phase"], "READY")

    async def test_worker_start_failure_keeps_rejected_idempotent_receipt_and_releases_slot(self):
        command = self.envelope()
        with patch("threading.Thread.start", side_effect=RuntimeError("thread unavailable")):
            result = await self.kernel.execute(command)
        self.assertEqual((result["status"], result["code"]), ("rejected", "worker_unavailable"))
        self.assertFalse(self.kernel.snapshot()["inFlight"])
        self.assertTrue((await self.kernel.execute(command))["replayed"])
        self.assertEqual(self.provider.writes, [])

    async def test_continuous_advances_share_one_worker_only_until_pause_or_stop(self):
        workers = []
        original = self.provider.execute

        def record_thread(**kwargs):
            if kwargs["action"] == "advance":
                workers.append(threading.current_thread())
            return original(**kwargs)

        with patch.object(self.provider, "execute", side_effect=record_thread):
            for n, action in enumerate(["start", "advance", "advance", "pause", "resume", "advance", "stop"]):
                command = self.envelope(action, f"step-{n}")
                self.assertEqual((await self.kernel.execute(command))["status"], "succeeded")
                self.assertTrue((await self.kernel.execute(command))["replayed"])
                if action in ("pause", "stop"):
                    await asyncio.to_thread(workers[-1].join, 1.)
                    self.assertFalse(workers[-1].is_alive())
        self.assertEqual(len(workers), 3)
        self.assertIs(workers[0], workers[1])
        self.assertIsNot(workers[1], workers[2])

    async def test_cancelled_advance_keeps_its_slot_and_completes_exactly_once(self):
        await self.kernel.execute(self.envelope("start", "start"))
        self.provider.entered.clear()
        self.provider.block = True
        command = self.envelope("advance", "owned")
        task = asyncio.create_task(self.kernel.execute(command))
        try:
            await self.wait_entered()
            task.cancel()
            with self.assertRaises(asyncio.CancelledError):
                await task
            self.assertEqual(self.kernel.receipt("owned")["code"], "waiter_cancelled")
            await self.assert_command_error("busy", self.envelope("advance", "other"))
            self.assertTrue((await self.kernel.execute(command))["replayed"])
            self.assertEqual(self.provider.writes, ["start"])
        finally:
            self.provider.resume.set()
            await self.wait_idle()
        self.assertEqual(self.provider.writes, ["start", "advance"])
        self.assertNotIn("leaseConfirmation", self.kernel.receipt("owned"))
        self.assertEqual((await self.kernel.execute(self.envelope("stop", "stop")))["status"], "succeeded")

    async def test_advance_start_failure_does_not_consume_a_write_or_poison_next_handoff(self):
        await self.kernel.execute(self.envelope("start", "start"))
        command = self.envelope("advance", "cannot-submit")
        with patch("threading.Thread.start", side_effect=RuntimeError("unavailable")):
            result = await self.kernel.execute(command)
        self.assertEqual((result["status"], result["code"]), ("rejected", "worker_unavailable"))
        self.assertTrue((await self.kernel.execute(command))["replayed"])
        self.assertEqual((await self.kernel.execute(self.envelope("advance", "fresh")))["status"], "succeeded")
        await self.kernel.execute(self.envelope("stop", "stop"))
        self.assertEqual(self.provider.writes, ["start", "advance", "stop"])

    async def test_expiry_before_advance_retires_idle_workers_and_does_not_change_world(self):
        await self.kernel.execute(self.envelope("start", "start"))
        await self.kernel.execute(self.envelope("advance", "a"))
        next_command = self.envelope("advance", "b")
        self.clock.mono += 6.
        with patch.object(self.provider, "close_idle_transport", create=True) as release:
            await self.assert_command_error("lease_expired", next_command)
            release.assert_called_once_with()
        self.assertEqual(self.provider.writes, ["start", "advance"])
        self.assertTrue(self.kernel.snapshot()["lease"]["recoveryRequired"])

    async def test_expired_status_retires_idle_resources_once_without_releasing_ownership(self):
        await self.kernel.execute(self.envelope("start", "start"))
        receipt = await self.kernel.execute(self.envelope("advance", "a"))
        worker = self.kernel._advances._thread
        with patch.object(self.provider, "close_idle_transport", create=True) as release:
            self.clock.mono += 5.
            snapshot = self.kernel.snapshot()
            self.assertEqual(snapshot, self.kernel.snapshot())
            release.assert_called_once_with()
        await asyncio.to_thread(worker.join, 1.)
        self.assertFalse(worker.is_alive())
        self.assertTrue(snapshot["lease"]["recoveryRequired"])
        self.assertEqual(snapshot["lease"]["phase"], "RUNNING")
        self.assertEqual(self.kernel.receipt("a"), receipt)
        self.assert_error("lease_conflict", lambda: self.kernel.acquire(self.bound))
        self.assertEqual(self.provider.writes, ["start", "advance"])

    async def test_expired_status_does_not_close_transport_until_native_job_exits(self):
        await self.kernel.execute(self.envelope("start", "start"))
        self.provider.entered.clear()
        self.provider.block = True
        with patch.object(self.provider, "close_idle_transport", create=True) as release:
            task = asyncio.create_task(self.kernel.execute(self.envelope("advance", "a")))
            try:
                await self.wait_entered()
                self.clock.mono += 5.
                self.assertTrue(self.kernel.snapshot()["inFlight"])
                release.assert_not_called()
            finally:
                self.provider.resume.set()
            result = await task
            self.assertEqual((result["status"], result["code"]), ("unknown", "lease_expired"))
            release.assert_called_once_with()
        self.assertEqual(self.provider.writes, ["start"])

    async def test_confirmed_safety_brake_retires_workers_before_explicit_stop(self):
        await self.kernel.execute(self.envelope("start", "start"))
        await self.kernel.execute(self.envelope("advance", "a"))
        worker = self.kernel._advances._thread
        self.provider.algorithm_stop_required = True
        with patch.object(self.provider, "close_idle_transport", create=True) as release:
            receipt = await self.kernel.execute(self.envelope("advance", "brake"))
            release.assert_called_once_with()
        self.assertEqual(receipt["leaseConfirmation"]["phase"], "RUNNING")
        await asyncio.to_thread(worker.join, 1.)
        self.assertFalse(worker.is_alive())
        self.assertEqual((await self.kernel.execute(self.envelope("stop", "end")))["status"], "succeeded")

    async def test_old_expiry_wakeup_cannot_retire_a_new_runs_worker(self):
        await self.kernel.execute(self.envelope("start", "start"))
        await self.kernel.execute(self.envelope("advance", "a"))
        old_worker = self.kernel._advances._thread
        await self.kernel.execute(self.envelope("stop", "stop"))
        self.kernel.release(self.lease["leaseId"], self.lease["fence"])
        self.clock.mono += 6.
        self.bound["runId"] = "second-run"
        self.lease = self.kernel.acquire(self.bound)["lease"]
        await self.ready()
        await self.kernel.execute(self.envelope("start", "start"))
        await self.kernel.execute(self.envelope("advance", "a"))
        worker = self.kernel._advances._thread
        self.assertIsNot(worker, old_worker)
        with patch.object(self.provider, "close_idle_transport", create=True) as release:
            self.kernel._on_idle_expiry()
            receipt = await self.kernel.execute(self.envelope("advance", "b"))
            self.assertEqual(receipt["runId"], "second-run")
            self.assertIs(worker, self.kernel._advances._thread)
            release.assert_not_called()
        await self.kernel.execute(self.envelope("stop", "stop"))

    async def test_idle_expiry_without_polling_uses_renewed_deadline(self):
        self.kernel = ExecutionKernel(lambda: self.data, self.provider, wall_clock=lambda: self.clock.wall)
        self.lease = self.kernel.acquire(self.bound, ttl=10.)["lease"]
        await self.ready()
        await self.kernel.execute(self.envelope("start", "start"))
        await self.kernel.execute(self.envelope("advance", "a"))
        retired = threading.Event()
        worker = self.kernel._advances._thread
        with patch.object(self.provider, "close_idle_transport", create=True, side_effect=retired.set):
            self.kernel.renew(self.lease["leaseId"], self.lease["fence"], ttl=.05)
            self.assertTrue(await asyncio.to_thread(retired.wait, 1.))
        await asyncio.to_thread(worker.join, 1.)
        self.assertFalse(worker.is_alive())
        self.assertTrue(self.kernel.snapshot()["lease"]["recoveryRequired"])
        self.assertEqual(self.provider.writes, ["initialize", "start", "advance"])


    async def test_expired_lease_owner_can_only_safe_stop_restore_and_release(self):
        self.clock.mono += 3600  # initialized, then long evidence capture
        snap = self.kernel.snapshot()["lease"]
        self.assertTrue(snap["recoveryRequired"])
        self.assertEqual(snap["phase"], "READY")
        # Driving and renewal stay forbidden after expiry.
        await self.assert_command_error("lease_expired", self.envelope("start", "expired-start"))
        self.assert_error("lease_expired", lambda: self.kernel.renew(self.lease["leaseId"], self.lease["fence"]))
        stop = self.envelope("stop", "expired-stop")
        result = await self.kernel.execute(stop)
        self.assertEqual(result["status"], "succeeded")
        self.assertEqual(result["result"]["state"], "STOPPED")
        self.assertTrue(result["recovery"]["expiredLease"])
        self.assertEqual(self.provider.writes, ["stop"])
        # Idempotent replay: same command does not write twice.
        replay = await self.kernel.execute(deepcopy(stop))
        self.assertTrue(replay["replayed"])
        self.assertEqual(self.provider.writes, ["stop"])
        self.kernel.release(self.lease["leaseId"], self.lease["fence"])
        self.assertIsNone(self.kernel.snapshot()["lease"])

    async def test_expired_recovery_rejects_wrong_fence_and_changed_world(self):
        self.clock.mono += 3600
        bad = self.envelope("stop", "expired-stop-bad-fence", fence=self.lease["fence"] + 1)
        await self.assert_command_error("binding_mismatch", bad)
        self.data["source"]["worldId"] = "999"
        await self.assert_command_error("source_changed", self.envelope("stop", "expired-stop-world"))
        self.assertEqual(self.provider.writes, [])


class SerialWorkerTests(unittest.TestCase):
    def test_closing_during_handoff_keeps_admitted_cleanup_and_isolates_context(self):
        worker = SerialWorker("isolated-handoff")
        self.addCleanup(worker.close)
        entered, release, finished = threading.Event(), threading.Event(), threading.Event()
        value = ContextVar("test_handoff", default=None)
        seen = []

        def first():
            value.set("previous")
            entered.set()
            release.wait(2.)

        def next_job():
            seen.append(value.get())
            finished.set()

        worker.submit(first)
        try:
            self.assertTrue(entered.wait(1.))
            # Model the narrow interval after the previous completion has
            # woken a waiter, but before its worker returns to wait_for.
            worker.submit(next_job)
            with self.assertRaises(RuntimeError):
                worker.submit(next_job)
            worker.close()
            self.assertFalse(finished.is_set())
        finally:
            release.set()
        self.assertTrue(finished.wait(1.))
        self.assertEqual(seen, [None])


class UnsupportedAndValidationTests(unittest.TestCase):
    def test_default_provider_never_admits_execution_or_reads_real_session(self):
        def forbidden():
            self.fail("Unsupported provider must reject before reading a session")
        kernel = ExecutionKernel(forbidden)
        with self.assertRaises(ExecutionError) as caught:
            kernel.acquire(binding(session()))
        self.assertEqual(caught.exception.code, "unsupported")
        self.assertIsNone(kernel.snapshot()["lease"])

    def test_invalid_ttl_and_binding_are_rejected_without_new_entities(self):
        value, provider = session(), Provider()
        kernel = ExecutionKernel(lambda: value, provider)
        for ttl in (True, 0, -1, 100, float("inf")):
            with self.assertRaises(ExecutionError):
                kernel.acquire(binding(value), ttl=ttl)
        for change in ({"runId": None}, {"algorithmSnapshotHash": "a"}, {"newRun": {}}):
            with self.assertRaises(ExecutionError):
                kernel.acquire({**binding(value), **change})
        self.assertIsNone(kernel.snapshot()["lease"])


if __name__ == "__main__":
    unittest.main()
