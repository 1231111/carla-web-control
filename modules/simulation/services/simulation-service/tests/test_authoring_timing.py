"""Preparation response waits never shorten native authority deadlines."""
import asyncio
import threading
import time
import unittest
from unittest.mock import patch
import uuid

from application.runtime.authoring_run_contract_v1 import AUTHORING_PREPARATION_LIMITS
from application.runtime.execution_kernel import ExecutionError, ExecutionKernel
import test_authoring_inputs as fixture
from test_execution_kernel import binding, session, Provider as OrdinaryProvider


class AuthoringTimingTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.resumes = []
        await fixture.CoordinationTests.asyncSetUp(self)

    async def asyncTearDown(self):
        for resume in self.resumes: resume.set()
        await self.wait_idle()

    identity = fixture.CoordinationTests.identity
    adopt = fixture.CoordinationTests.adopt
    stage = fixture.CoordinationTests.stage
    command = fixture.CoordinationTests.command
    confirm_original = fixture.CoordinationTests.confirm_original

    def block(self, *, after=False):
        entered, resume = threading.Event(), threading.Event()
        original = self.provider.execute
        def execute(**kwargs):
            result = original(**kwargs) if after else None
            entered.set()
            if not resume.wait(5):
                raise AssertionError("Isolated preparation worker was not released")
            return result if after else original(**kwargs)
        self.provider.execute = execute
        self.resumes.append(resume)
        return entered, resume

    async def wait_idle(self):
        for _ in range(200):
            if not self.service.kernel.snapshot()["inFlight"]:
                return
            await asyncio.sleep(.005)
        self.fail("Isolated preparation worker did not finish")

    async def test_real_response_budget_returns_pending_but_original_id_completes_once(self):
        self.stage(); entered, resume = self.block()
        command = self.command("initialize", "LEASED")
        command["deadlineAt"] = time.time() + 89
        started = time.monotonic()
        result = await self.service.command(command)
        elapsed = time.monotonic() - started
        self.assertTrue(entered.is_set())
        self.assertEqual("pending", result["status"], result)
        self.assertGreaterEqual(elapsed, 1.4)
        self.assertLess(elapsed, 2.0)
        self.assertTrue(self.service.kernel.snapshot()["inFlight"])
        self.assertTrue(self.gate.snapshot()["owned"])
        replay = await self.service.command(command)
        self.assertEqual(("pending", True), (replay["status"], replay["replayed"]))
        self.assertEqual("pending", self.service.receipt(command["commandId"])["status"])
        owner = {"leaseId": self.lease["leaseId"], "fence": self.lease["fence"]}
        self.assertEqual("busy", self.service.release({"requestId": str(uuid.uuid4()), **owner})["code"])
        resume.set(); await self.wait_idle()
        final = self.service.receipt(command["commandId"])
        self.assertEqual("succeeded", final["status"], final)
        self.assertEqual(4, len(final["result"]["sourceHandoffs"]))
        self.assertEqual(1, len(self.provider.calls))

    async def test_cancelled_http_waiter_retains_pending_and_authority_until_original_completes(self):
        self.stage(); entered, resume = self.block()
        command = self.command("initialize", "LEASED")
        waiter = asyncio.create_task(self.service.command(command))
        self.assertTrue(await asyncio.to_thread(entered.wait, 1))
        waiter.cancel()
        with self.assertRaises(asyncio.CancelledError): await waiter
        self.assertEqual("pending", self.service.receipt(command["commandId"])["status"])
        self.assertTrue(self.service.kernel.snapshot()["inFlight"])
        resume.set(); await self.wait_idle()
        self.assertEqual("succeeded", self.service.receipt(command["commandId"])["status"])
        self.assertEqual(1, len(self.provider.calls))

    async def test_actual_deadline_marks_unknown_and_full_late_proof_never_grants_ready(self):
        self.stage(); entered, resume = self.block(after=True)
        command = self.command("initialize", "LEASED")
        command["deadlineAt"] = time.time() + 1.0
        class DormantTimer:
            # A delayed timer cannot postpone externally observed deadlines.
            def __init__(self, *args, **kwargs): pass
            def start(self): pass
            def cancel(self): pass
        with patch.dict(AUTHORING_PREPARATION_LIMITS, responseWaitSeconds=.02), patch("application.runtime.execution_kernel.threading.Timer", DormantTimer):
            result = await self.service.command(command)
        self.assertEqual("pending", result["status"])
        self.assertTrue(await asyncio.to_thread(entered.wait, .8))
        await asyncio.sleep(max(0, command["deadlineAt"] - time.time()) + .03)
        unknown = self.service.receipt(command["commandId"])
        self.assertEqual(("unknown", "response_deadline"), (unknown["status"], unknown["code"]))
        self.assertTrue(self.service.kernel.snapshot()["inFlight"])
        self.assertTrue(self.gate.snapshot()["owned"])
        resume.set(); await self.wait_idle()
        final = self.service.receipt(command["commandId"])
        self.assertEqual(("unknown", "preparation_confirmation_late"), (final["status"], final["code"]))
        self.assertEqual("UNKNOWN", self.service.status()["lease"]["phase"])
        self.assertNotIn("leaseConfirmation", final)
        self.assertEqual(4, len(self.service.status()["lease"]["sourceHandoffs"]))

    async def test_complete_late_cleanup_is_reported_without_granting_driving_authority(self):
        self.stage()
        self.assertEqual("succeeded", (await self.service.command(self.command("initialize", "LEASED")))["status"])
        entered, resume = self.block(after=True)
        command = self.command("stop", "READY"); command["deadlineAt"] = time.time() + 1.0
        with patch.dict(AUTHORING_PREPARATION_LIMITS, responseWaitSeconds=.02):
            self.assertEqual("pending", (await self.service.command(command))["status"])
        self.assertTrue(await asyncio.to_thread(entered.wait, .8))
        await asyncio.sleep(max(0, command["deadlineAt"] - time.time()) + .03)
        self.assertEqual("unknown", self.service.receipt(command["commandId"])["status"])
        resume.set(); await self.wait_idle()
        final = self.service.receipt(command["commandId"])
        self.assertEqual("succeeded", final["status"], final)
        self.assertTrue(final["completedAfterDeadline"])
        self.assertIn("cleanupHandoff", final["result"])
        self.assertNotIn("leaseConfirmation", final)
        self.assertEqual("STOPPED", self.service.status()["lease"]["phase"])
        self.assertEqual("succeeded", self.service.release({"requestId": str(uuid.uuid4()),
            "leaseId": self.lease["leaseId"], "fence": self.lease["fence"]})["status"])

    async def test_authoring_limits_do_not_expand_ordinary_lease_or_command_limits(self):
        # Renewal uses the existing exact owner, never a new or inferred lease.
        result = self.service.renew({"requestId": str(uuid.uuid4()), "leaseId": self.lease["leaseId"],
            "fence": self.lease["fence"], "ttl": 120})
        self.assertEqual("succeeded", result["status"])
        self.assertGreater(result["lease"]["remainingMs"], 119000)
        self.assertEqual("rejected", self.service.renew({"requestId": str(uuid.uuid4()), "leaseId": self.lease["leaseId"],
            "fence": self.lease["fence"], "ttl": 121})["status"])
        ordinary_session = session()
        kernel = ExecutionKernel(lambda: ordinary_session, OrdinaryProvider())
        with self.assertRaises(ExecutionError) as raised: kernel.acquire(binding(ordinary_session), ttl=120)
        self.assertEqual("invalid_ttl", raised.exception.code)
        # Unsupported long stop/start admission fails before any provider call.
        self.stage()
        for action, seconds in (("initialize", 91), ("stop", 31)):
            if action == "stop":
                await self.confirm_original(self.command("initialize", "LEASED"))
            command = self.command(action, "LEASED" if action == "initialize" else "READY")
            command["deadlineAt"] = time.time() + seconds
            result = await self.service.command(command)
            self.assertEqual(("rejected", "deadline_expired"), (result["status"], result["code"]))

    async def test_proven_pure_precheck_refusal_can_release_but_cannot_initialize_again(self):
        from application.runtime.execution_kernel import ExecutionNotApplied
        self.stage(); calls = []
        self.provider.has_authoring_custody = False
        def refuse(**kwargs):
            calls.append(kwargs["action"])
            raise ExecutionNotApplied("fixture_plan_budget", "Known precheck refusal; no native write")
        self.provider.execute = refuse
        result = await self.service.command(self.command("initialize", "LEASED"))
        self.assertEqual(("rejected", "fixture_plan_budget"), (result["status"], result["code"]))
        again = await self.service.command(self.command("initialize", "LEASED"))
        self.assertEqual("preparation_already_started", again["code"])
        self.assertEqual(["initialize"], calls)
        released = self.service.release({"requestId": str(uuid.uuid4()), "leaseId": self.lease["leaseId"], "fence": self.lease["fence"]})
        self.assertEqual("succeeded", released["status"], released)
        self.assertFalse(self.gate.snapshot()["owned"])

    async def test_zero_handoffs_alone_never_proves_native_write_absence(self):
        self.stage(); self.provider.has_authoring_custody = True
        def unknown(**kwargs): raise RuntimeError("Native generation outcome unknown before first handoff")
        self.provider.execute = unknown
        result = await self.service.command(self.command("initialize", "LEASED"))
        self.assertEqual("unknown", result["status"])
        self.assertEqual([], self.service.status()["lease"]["sourceHandoffs"])
        released = self.service.release({"requestId": str(uuid.uuid4()), "leaseId": self.lease["leaseId"], "fence": self.lease["fence"]})
        self.assertEqual("rejected", released["status"])
        self.assertTrue(self.gate.snapshot()["owned"])


if __name__ == "__main__": unittest.main()
