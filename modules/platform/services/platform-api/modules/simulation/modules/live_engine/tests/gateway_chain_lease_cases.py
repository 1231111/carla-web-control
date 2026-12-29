"""ASGI chain LeaseRecoveryCases regression mixin; collected by the concrete chain suite."""
from .gateway_chain_fixture import (
    ExecutionService,
    HTTPException,
    MutationGate,
    Path,
    asyncio,
    copy,
    main,
    patch,
)

class LeaseRecoveryCases:
    async def test_p01_advance_reuses_verified_lease_without_per_frame_renewals(self):
        record = await self.initialized()
        await self.manager.start_run({})
        for _ in range(8):
            await self.manager.gateway_action("advance")
        self.assertEqual(self.service.status()["requestCount"], 2)  # acquire + start
        self.service.kernel._lease["expiresMono"] = self.service.kernel._mono() + 4
        await self.manager.gateway_action("advance")
        self.assertEqual(self.service.status()["requestCount"], 3)
        await self.manager.stop_run()
        await self.manager.release_gateway(record["id"])

    async def test_p02_lease_capacity_is_a_definite_refusal_not_an_unknown_write(self):
        record = await self.initialized()
        self.service._capacity = 2  # acquire already consumed the only non-release slot
        with self.assertRaises(HTTPException) as error:
            await self.manager.start_run({})
        self.assertIn("request_capacity", str(error.exception.detail))
        self.assertIn("未受理", str(error.exception.detail))
        self.assertIsNone(record["gatewayExecution"]["pending"])
        self.assertFalse(record.get("gatewayOutcomeUnknown"))
        self.assertEqual(record["state"], "FAILED")
        self.assertTrue(record["failureReport"]["gatewayError"]["requestId"])
        await self.manager.stop_run()
        await self.manager.release_gateway(record["id"])
        self.assertEqual(self.provider_calls, ["initialize", "stop"])
        self.assertIsNone(self.service.status()["lease"])

    async def test_p02_receipt_absence_is_not_protocol_failure(self):
        from app.engine_gateway import EngineGatewayError
        from uuid import uuid4
        for query in ("lease-request", "receipt"):
            ident = str(uuid4())
            with self.assertRaises(EngineGatewayError) as error:
                await self.client.execute_request("GET", f"/api/engine/execution/{query}/{ident}")
            self.assertEqual(error.exception.reason, "receipt_not_found")
            self.assertIn(ident, str(error.exception))
            self.assertIn("回执", str(error.exception))

    async def test_p03_unknown_renewal_missing_receipt_requires_guarded_stop_only(self):
        record = await self.initialized()
        await self.manager.start_run({})
        self.service.kernel._lease["expiresMono"] = self.service.kernel._mono() + 4
        dispatch = self.wire.dispatch
        async def disconnect_before_admission(payload, reader):
            if payload.startswith(b"POST /api/engine/execution/lease/renew "):
                reader.feed_eof()
                return
            await dispatch(payload, reader)
        with patch.object(self.wire, "dispatch", side_effect=disconnect_before_admission):
            with self.assertRaises(HTTPException) as error:
                await self.manager.gateway_action("advance")
        self.assertIn("gateway_outcome_unknown", str(error.exception.detail))
        self.assertTrue(record["gatewayOutcomeUnknown"])
        pending = record["gatewayExecution"]["pending"]["request"]["requestId"]
        with self.assertRaises(HTTPException):
            await self.manager.stop_run()
        await self.manager.reconcile_gateway(record["id"])
        self.assertTrue(record["gatewayExecution"]["recoveryOnly"])
        self.assertEqual(record["gatewayExecution"]["reconcileRenewId"], pending)
        self.assertEqual(record["state"], "FAILED")
        with self.assertRaises(HTTPException):
            await self.manager.gateway_action("advance")
        await self.manager.stop_run()
        await self.manager.stop_run()
        self.assertEqual(record["state"], "FAILED")
        self.assertEqual(record["failureReport"]["recoveryStatus"], "restored")
        self.assertFalse(record["failureReport"]["productionAccepted"])
        await self.manager.release_gateway(record["id"])
        await self.manager.release_gateway(record["id"])
        self.assertIsNone(self.service.status()["lease"])
        self.assertEqual(self.provider_calls, ["initialize", "start", "stop"])

    async def test_p03_renewal_response_loss_reconciles_once_and_does_not_grant_drive(self):
        record = await self.initialized()
        self.wire.lose = "/api/engine/execution/lease/renew"
        with self.assertRaises(HTTPException):
            await self.manager.start_run({})
        self.assertTrue(record["gatewayOutcomeUnknown"])
        await self.manager.reconcile_gateway(record["id"])
        self.assertEqual(record["state"], "FAILED")
        self.assertEqual(self.service.status()["requestCount"], 2)
        self.assertFalse(record["gatewayOutcomeUnknown"])
        self.assertEqual(self.provider_calls, ["initialize"])
        await self.manager.stop_run()
        await self.manager.release_gateway(record["id"])
        self.assertEqual(self.provider_calls, ["initialize", "stop"])

    async def test_expired_lease_after_initialize_recovers_stop_release_and_terminal_report(self):
        record = await self.initialized()
        self.manager._stop_lease_keepalive()
        kernel = self.service.kernel
        kernel._lease["expiresMono"] = kernel._mono() - 1  # long evidence capture
        with self.assertRaises(HTTPException) as refusal:
            await self.manager.start_run({})
        self.assertEqual(record["state"], "FAILED")
        self.assertIn("failureReport", record)
        self.assertIn("lease_expired", str(refusal.exception.detail))
        self.assertEqual(record["failureReport"]["gatewayError"]["code"], "lease_expired")
        self.assertEqual(record["gatewayExecution"]["leaseRemainingMs"], 0)
        self.assertEqual(self.provider_calls, ["initialize"])  # no driving after expiry
        await self.manager.stop_run()  # restricted recovery: restore + release path
        self.assertEqual(record["state"], "FAILED")
        self.assertEqual(kernel.snapshot()["lease"]["phase"], "STOPPED")
        self.assertEqual(record["failureReport"]["recoveryStatus"], "restored")
        self.assertEqual(self.provider_calls, ["initialize", "stop"])
        await self.manager.stop_run()  # idempotent retry, no second provider write
        self.assertEqual(self.provider_calls, ["initialize", "stop"])
        await self.manager.release_gateway(record["id"])
        self.assertIsNone(kernel.snapshot()["lease"])

    async def test_p03_unresolved_provider_stop_fails_business_and_preserves_original_intent(self):
        record = await self.initialized()
        await self.manager.start_run({})
        with patch.object(self.service.provider, "execute", side_effect=RuntimeError("native write interrupted")):
            with self.assertRaises(HTTPException):
                await self.manager.stop_run()
        status = self.service.status()
        self.assertEqual(status["lease"]["phase"], "UNKNOWN")
        self.assertFalse(status["inFlight"])
        state = record["gatewayExecution"]
        pending = copy.deepcopy(state["pending"])
        posts = [row for row in self.wire.calls if row[0] == "POST"]
        with patch.object(self.service, "status", return_value={**status, "inFlight": True}):
            with self.assertRaises(HTTPException):
                await self.manager.reconcile_gateway(record["id"])
        self.assertEqual(record["state"], "RUNNING")
        self.assertNotIn("failureReport", record)
        with self.assertRaisesRegex(HTTPException, "gateway_write_unresolved"):
            await self.manager.reconcile_gateway(record["id"])
        self.assertEqual(record["state"], "FAILED")
        self.assertEqual(state["pending"], pending)
        self.assertTrue(record["gatewayOutcomeUnknown"] and state["recoveryOnly"])
        report = record["failureReport"]
        self.assertTrue(report["recoveryRequired"])
        self.assertFalse(report["leaseReleased"] or report["productionAccepted"])
        self.assertEqual(report["gatewayError"]["code"], "gateway_write_unresolved")
        self.assertEqual(report["gatewayError"]["requestId"], pending["command"]["commandId"])
        restored = main.EngineManager()
        restored.restore_gateway_checkpoint()
        self.assertEqual(restored.run_record["failureReport"], report)
        self.assertEqual(restored.run_record["stateReason"], record["stateReason"])
        self.assertEqual(restored.run_record["gatewayExecution"]["pending"], pending)
        with self.assertRaisesRegex(HTTPException, "gateway_write_unresolved"):
            await restored.reconcile_gateway(record["id"])
        for action in (restored.stop_run(), restored.release_gateway(record["id"]), restored.gateway_action("advance")):
            with self.assertRaises(HTTPException):
                await action
        self.assertEqual([row for row in self.wire.calls if row[0] == "POST"], posts)
        self.assertTrue(self.service.status()["mutationGate"]["owned"])

    async def test_p03_restart_requires_matching_quarantined_owner_without_restoring_authority(self):
        owner_file = Path(self.replay.directory) / "execution-owner.json"
        self.service._owner_file = owner_file
        record = await self.initialized()
        self.manager._stop_lease_keepalive()
        self.wire.lose = "/api/engine/execution/lease/renew"
        with self.assertRaises(HTTPException):
            await self.manager.start_run({})
        state = record["gatewayExecution"]
        pending = copy.deepcopy(state["pending"])
        posts = [row for row in self.wire.calls if row[0] == "POST"]
        from uuid import uuid4
        self.session["gatewayId"] = str(uuid4())
        restarted = ExecutionService(lambda: copy.deepcopy(self.session), self.service.provider,
            MutationGate(lambda: self.session["source"]), enabled=True, owner_file=owner_file)
        owner = restarted.unreconciled_owner
        self.assertEqual(owner["leaseId"], state["lease"]["leaseId"])
        with patch.object(self.service, "status", side_effect=restarted.status):
            for obj, field, wrong in ((owner, "fence", True), (owner, "leaseId", str(uuid4())),
                                      (owner["binding"]["source"], "egoId", 999)):
                with self.subTest(field=field), patch.dict(obj, {field: wrong}):
                    with self.assertRaises(HTTPException) as refused:
                        await self.manager.reconcile_gateway(record["id"])
                    self.assertNotIn("gateway_owner_quarantined", str(refused.exception.detail))
                    self.assertEqual(record["state"], "READY")
                    self.assertEqual(state["pending"], pending)
            with self.assertRaisesRegex(HTTPException, "gateway_owner_quarantined"):
                await self.manager.reconcile_gateway(record["id"])
            self.assertEqual(record["state"], "FAILED")
            report = record["failureReport"]
            self.assertEqual(report["gatewayError"]["code"], "gateway_owner_quarantined")
            self.assertEqual(report["gatewayError"]["requestId"], pending["request"]["requestId"])
            self.assertTrue(report["recoveryRequired"] and not report["leaseReleased"])
            recovered = main.EngineManager()
            recovered.restore_gateway_checkpoint()
            self.assertEqual(recovered.run_record["state"], "FAILED")
            self.assertEqual(recovered.run_record["gatewayExecution"]["pending"], pending)
            with self.assertRaises(HTTPException):
                await recovered.release_gateway(record["id"])
        self.assertTrue(owner_file.exists() and restarted.status()["mutationGate"]["owned"])
        self.assertEqual([row for row in self.wire.calls if row[0] == "POST"], posts)

    async def test_p03_expired_keepalive_before_brake_start_preserves_failure_and_original_exit(self):
        # The terminal admission guard runs before any algorithm-specific
        # preparation check. Use the existing isolated lifecycle fixture.
        record = await self.initialized()
        self.manager._stop_lease_keepalive()
        kernel = self.service.kernel
        kernel._lease["expiresMono"] = kernel._mono() - 1
        with patch("asyncio.sleep") as schedule:
            self.manager._start_lease_keepalive(record)
            await asyncio.wait_for(self.manager._lease_keepalive_task, timeout=2)
        schedule.assert_awaited_once()
        self.assertEqual(record["state"], "FAILED")
        report = copy.deepcopy(record["failureReport"])
        self.assertEqual(report["gatewayError"]["code"], "lease_expired")
        with self.assertRaisesRegex(HTTPException, "lease_expired"):
            await self.manager.start_emergency_stop(record["id"])
        self.assertEqual(record["failureReport"], report)
        self.assertEqual(self.provider_calls, ["initialize"])
        await self.manager.stop_run()
        await self.manager.stop_run()
        await self.manager.release_gateway(record["id"])
        self.assertEqual(record["state"], "FAILED")
        self.assertEqual(record["failureReport"]["recoveryStatus"], "restored")
        self.assertTrue(record["failureReport"]["leaseReleased"])
        self.assertIsNone(self.service.status()["lease"])
        self.assertEqual(self.provider_calls, ["initialize", "stop"])

    async def test_lease_keepalive_renews_ready_lease_before_expiry(self):
        record = await self.initialized()
        self.manager._stop_lease_keepalive()
        kernel = self.service.kernel
        before = kernel._lease["expiresMono"]
        kernel._lease["expiresMono"] = kernel._mono() + 5
        self.assertTrue(await self.manager._gateway_adapter().keepalive(record))
        self.assertGreater(kernel._lease["expiresMono"], before - 25)
        self.assertGreater(record["gatewayExecution"]["leaseRemainingMs"], 20000)
        await self.manager.stop_run()
        await self.manager.release_gateway(record["id"])

    async def test_chain_response_loss_get_receipt_never_reexecutes_provider(self):
        record = await self.initialized()
        self.wire.lose = "/api/engine/execution/command"
        with self.assertRaises(HTTPException): await self.manager.start_run({})
        self.assertEqual(self.provider_calls.count("start"), 1)
        self.assertEqual(record["state"], "READY")
        await self.manager.reconcile_gateway(record["id"])
        self.assertEqual(record["state"], "RUNNING")
        self.assertEqual(self.provider_calls.count("start"), 1)

    async def test_stop_worker_start_failure_preserves_final_slot_for_an_explicit_stop(self):
        self.service._command_capacity = self.service.kernel._capacity = 3
        record = await self.initialized()
        await self.manager.start_run({})
        with patch("threading.Thread.start", side_effect=RuntimeError("worker unavailable")):
            with self.assertRaises(HTTPException) as refused:
                await self.manager.stop_run()
        self.assertIn("command_capacity", str(refused.exception.detail))
        self.assertEqual(self.service.status()["commandCount"], 2)
        self.assertEqual(self.service.status()["receiptCount"], 2)
        self.assertIsNone(record["gatewayExecution"]["pending"])
        self.assertFalse(record.get("gatewayOutcomeUnknown"))
        self.assertEqual(record["state"], "FAILED")  # terminal, recovery stop still allowed
        self.assertIn("failureReport", record)
        self.assertEqual(self.provider_calls, ["initialize", "start"])
        await self.manager.stop_run()
        self.assertEqual(record["state"], "FAILED")
        self.assertEqual(record["failureReport"]["recoveryStatus"], "restored")
        self.assertEqual(self.service.kernel.snapshot()["lease"]["phase"], "STOPPED")
        self.assertEqual(self.provider_calls, ["initialize", "start", "stop"])

    async def test_p03_missing_renewal_never_bypasses_identity_or_inflight_guards(self):
        record = await self.initialized()
        state = record["gatewayExecution"]
        state["recoveryOnly"] = True
        lease = state["lease"]
        source = self.session["source"]
        for obj, key, wrong in ((lease, "leaseId", record["id"]), (lease, "fence", lease["fence"] + 1),
                                (source, "worldId", "999"), (source, "egoId", source["egoId"] + 1)):
            with self.subTest(key=key), patch.dict(obj, {key: wrong}):
                with self.assertRaises(HTTPException) as exc:
                    await self.manager.stop_run()
                self.assertIn(key, str(exc.exception.detail))
                self.assertIn("期望", str(exc.exception.detail))
                self.assertIn("实测", str(exc.exception.detail))
                self.assertEqual(self.provider_calls, ["initialize"])
        status = self.service.status()
        with patch.object(self.service, "status", return_value={**status, "inFlight": True}):
            with self.assertRaisesRegex(HTTPException, "inFlight"):
                await self.manager.stop_run()
        self.assertEqual(self.provider_calls, ["initialize"])
        await self.manager.stop_run()
        await self.manager.release_gateway(record["id"])

    async def test_p03_management_restart_during_renew_and_stop_is_recovery_only(self):
        record = await self.initialized()
        self.manager._stop_lease_keepalive()
        self.wire.lose = "/api/engine/execution/lease/renew"
        with self.assertRaises(HTTPException):
            await self.manager.start_run({})
        recovered = main.EngineManager()
        recovered.restore_gateway_checkpoint()
        self.assertEqual(recovered.run_record["id"], record["id"])
        with self.assertRaises(HTTPException):
            await recovered.start_run({})
        await recovered.reconcile_gateway(record["id"])
        self.wire.lose = "/api/engine/execution/command"
        with self.assertRaises(HTTPException):
            await recovered.stop_run()
        final = main.EngineManager()
        final.restore_gateway_checkpoint()
        await final.reconcile_gateway(record["id"])
        self.assertEqual(final.run_record["state"], "FAILED")
        self.assertEqual(final.run_record["failureReport"]["recoveryStatus"], "restored")
        self.assertFalse(final.run_record["failureReport"]["leaseReleased"])
        self.wire.lose = "/api/engine/execution/lease/release"
        with self.assertRaises(HTTPException):
            await final.release_gateway(record["id"])
        self.assertFalse(final.run_record["failureReport"]["leaseReleased"])
        await final.reconcile_gateway(record["id"])
        self.assertTrue(final.run_record["failureReport"]["leaseReleased"])
        await final.release_gateway(record["id"])
        self.assertEqual(self.provider_calls, ["initialize", "stop"])
        check = main.EngineManager()
        check.restore_gateway_checkpoint()
        self.assertIsNone(check.run_record)

    async def test_p03_checkpoint_write_error_rejects_acquisition_before_send(self):
        record = await self.candidate()
        with patch("app.gateway_recovery.checkpoint", side_effect=OSError("full")):
            with self.assertRaisesRegex(HTTPException, "checkpoint_failed"):
                await self.manager.gateway_action("initialize")
        self.assertEqual(record["state"], "FAILED")
        self.assertFalse(record["failureReport"]["recoveryRequired"])
        self.assertEqual(self.provider_calls, [])
        self.assertIsNone(self.service.status()["lease"])

    async def test_p03_restart_between_steps_recovers_clock_from_last_gateway_receipt(self):
        record = await self.initialized()
        await self.manager.start_run({})
        for _ in range(3):
            await self.manager.gateway_action("advance")
        state = record["gatewayExecution"]
        recovered = main.EngineManager()
        recovered.restore_gateway_checkpoint()
        self.assertNotEqual(recovered.run_record["gatewayExecution"]["clock"], state["clock"])
        status = self.service.status()
        with patch.object(self.service, "status", return_value={**status, "inFlight": True}):
            with self.assertRaisesRegex(HTTPException, "inFlight"):
                await recovered.reconcile_gateway(record["id"])
        self.assertTrue(recovered.run_record["gatewayOutcomeUnknown"])
        result = await recovered.reconcile_gateway(record["id"])
        self.assertEqual(result["gatewayExecution"]["clock"], state["clock"])
        self.assertEqual(result["gatewayExecution"]["lastReceipt"], state["lastReceipt"])
        self.assertEqual(result["state"], "FAILED")
        await recovered.stop_run()
        await recovered.release_gateway(record["id"])
        self.assertEqual(self.provider_calls, ["initialize", "start", "advance", "advance", "advance", "stop"])

    async def test_p03_restart_after_lost_start_cannot_reopen_terminal_or_start_loop(self):
        record = await self.initialized()
        self.manager._stop_lease_keepalive()
        self.wire.lose = "/api/engine/execution/command"
        with self.assertRaises(HTTPException):
            await self.manager.start_run({})
        recovered = main.EngineManager()
        recovered.restore_gateway_checkpoint()
        result = await recovered.reconcile_gateway(record["id"])
        self.assertEqual(result["state"], "FAILED")
        self.assertEqual(result["gatewayExecution"]["confirmedPhase"], "RUNNING")
        self.assertFalse(result["executionReady"])
        self.assertIsNone(recovered._active_gateway_loop())
        with self.assertRaises(HTTPException):
            await recovered.gateway_action("advance")
        await recovered.stop_run()
        await recovered.release_gateway(record["id"])
        self.assertEqual(self.provider_calls, ["initialize", "start", "stop"])

    async def test_p03_release_response_loss_reconciles_to_idempotent_release(self):
        record = await self.initialized()
        await self.manager.stop_run()
        self.wire.lose = "/api/engine/execution/lease/release"
        with self.assertRaises(HTTPException):
            await self.manager.release_gateway(record["id"])
        self.assertTrue(record["gatewayOutcomeUnknown"])
        await self.manager.reconcile_gateway(record["id"])
        self.assertTrue(record["gatewayExecution"]["released"])
        await self.manager.release_gateway(record["id"])
        self.assertIsNone(self.service.status()["lease"])
        self.assertEqual(self.provider_calls, ["initialize", "stop"])

    async def test_p03_late_renewal_returns_to_original_receipt_before_safe_stop(self):
        record = await self.initialized()
        dispatch = self.wire.dispatch
        async def disconnect(payload, reader):
            if payload.startswith(b"POST /api/engine/execution/lease/renew "):
                reader.feed_eof()
                return
            await dispatch(payload, reader)
        with patch.object(self.wire, "dispatch", side_effect=disconnect):
            with self.assertRaises(HTTPException):
                await self.manager.start_run({})
        state = record["gatewayExecution"]
        request = state["pending"]["request"]
        await self.manager.reconcile_gateway(record["id"])
        await self.client.execute_request("POST", "/api/engine/execution/lease/renew", request)
        with self.assertRaisesRegex(HTTPException, "renew_receipt_exists"):
            await self.manager.stop_run()
        self.assertTrue(record["gatewayOutcomeUnknown"])
        self.assertEqual(state["pending"]["request"], request)
        await self.manager.reconcile_gateway(record["id"])
        self.assertNotIn("reconcileRenewId", state)
        await self.manager.stop_run()
        await self.manager.release_gateway(record["id"])
        self.assertEqual(self.provider_calls, ["initialize", "stop"])

    async def test_chain_lease_loss_reconciles_actual_admission_ledger(self):
        record = await self.candidate()
        self.wire.lose = "/api/engine/execution/lease"
        with self.assertRaises(HTTPException): await self.manager.gateway_action("initialize")
        self.assertIsNotNone(self.service.kernel.snapshot()["lease"])
        await self.manager.reconcile_gateway(record["id"])
        await self.manager.gateway_action("initialize")
        self.assertEqual(record["state"], "READY")
        self.assertEqual(self.provider_calls, ["initialize"])
        self.assertEqual(len([row for row in self.wire.calls if row[1] == "/api/engine/execution/lease"]), 1)

    async def test_chain_known_admission_rejection_is_not_unknown_and_calls_no_provider(self):
        record = await self.candidate()
        self.gate._persistent = lambda: True  # isolated legacy-control fixture
        with self.assertRaises(HTTPException): await self.manager.gateway_action("initialize")
        self.assertEqual(record["state"], "FAILED")
        self.assertIsNone(record["gatewayExecution"]["pending"])
        self.assertFalse(record.get("gatewayOutcomeUnknown", False))
        self.assertIsNone(self.service.kernel.snapshot()["lease"])
        self.assertEqual(self.provider_calls, [])

    async def test_chain_status_loss_after_successful_write_retains_command_for_get_reconciliation(self):
        record = await self.initialized()
        original = self.client.execute_request
        committed = False
        async def transport(method, path, payload=None):
            nonlocal committed
            if method == "GET" and path.endswith("/status") and committed:
                committed = False
                from app.engine_gateway import EngineGatewayError
                raise EngineGatewayError("gateway_unreachable", "isolated status read failure")
            result = await original(method, path, payload)
            if method == "POST" and path.endswith("/command"):
                committed = True
            return result
        with patch.object(self.client, "execute_request", side_effect=transport):
            with self.assertRaises(HTTPException): await self.manager.start_run({})
        self.assertTrue(record["gatewayOutcomeUnknown"])
        self.assertEqual(record["gatewayExecution"]["pending"]["kind"], "command")
        self.assertEqual(self.provider_calls.count("start"), 1)
        await self.manager.reconcile_gateway(record["id"])
        self.assertEqual(record["state"], "RUNNING")
        self.assertEqual(self.provider_calls.count("start"), 1)

    async def test_chain_invalid_control_is_rejected_before_any_execution_post(self):
        record = await self.initialized()
        await self.manager.start_run({})
        posts = len([row for row in self.wire.calls if row[0] == "POST"])
        for payload in ({"control": {"throttle": .2}}, {"tick": True},
                {"control": {"throttle": .2, "steer": float("nan"), "brake": 0}},
                {"control": {"throttle": True, "steer": 0, "brake": 0}}):
            with self.assertRaises(HTTPException): await self.manager.gateway_action("advance", payload)
        self.assertEqual(posts, len([row for row in self.wire.calls if row[0] == "POST"]))
        self.assertEqual(self.provider_calls, ["initialize", "start"])
