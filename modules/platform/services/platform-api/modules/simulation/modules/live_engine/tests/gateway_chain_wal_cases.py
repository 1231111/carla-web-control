"""ASGI chain WalEvidenceCases regression mixin; collected by the concrete chain suite."""
from .gateway_chain_fixture import (
    Event,
    HTTPException,
    asyncio,
    carla_run_archive,
    collision_event,
    main,
    meets_realtime_20hz,
    patch,
)

class WalEvidenceCases:
    async def test_sensor_loop_realtime_wal_keeps_timing_and_publication_separate(self):
        record = await self.running_sensor_loop(["priming", "applied", "applied"])
        await self.manager.start_algorithm_loop(record["id"], 3, "realtime-wal")
        await self.manager._gateway_loop_task
        loop = record["algorithmLoop"]
        self.assertEqual(loop["archiveMode"], "realtime-wal")
        self.assertEqual(loop["stepWallMs"], [])
        self.assertEqual(len(loop["walStepWallMs"]), 3)
        self.assertIsNone(loop["lastError"])
        self.assertEqual(loop["wal"]["accepted"], 3)
        self.assertEqual(loop["wal"]["synced"], 3)
        self.assertEqual(loop["wal"]["pending"], 0)
        self.assertFalse(loop["wal"]["failed"])
        self.assertTrue(loop["wal"]["published"])
        replay = self.replay.load(record["runId"])
        self.assertEqual(replay["recording"]["archiveMode"], "realtime-wal")
        self.assertEqual(replay["recording"]["walSeal"]["count"], 3)
        self.assertFalse(meets_realtime_20hz(loop, expected_steps=3, functional_completion=True))

    async def test_wal_admission_rejects_unknown_modes_and_prior_strict_step(self):
        record = await self.running_sensor_loop(["priming", "applied"])
        with patch.object(main, "_require_perm"):
            for mode in ("realtime", True, None, [], "STRICT"):
                with self.assertRaises(HTTPException) as caught:
                    await main.run_gateway_algorithm_loop(None, record["id"], {"maxSteps": 1, "archiveMode": mode})
                self.assertEqual(caught.exception.status_code, 400)
        await self.manager.gateway_action("advance", {})
        with self.assertLogs("app.main", level="WARNING"), self.assertRaises(HTTPException):
            await self.manager.start_algorithm_loop(record["id"], 1, "realtime-wal")
        await self.manager.start_algorithm_loop(record["id"], 1)
        await self.manager._gateway_loop_task
        self.assertNotIn("walSeal", self.replay.load(record["runId"])["recording"])

    async def test_wal_pause_drains_and_locks_mode_until_same_run_stop(self):
        record = await self.running_sensor_loop(["priming", "applied", "applied", "applied"])
        def pause_once(result):
            self.manager._gateway_loop_requested_action = "pause"
            self.sensor_receipt_mutation = None
        self.sensor_receipt_mutation = pause_once
        with patch.object(main, "_require_perm"):
            await main.run_gateway_algorithm_loop(None, record["id"], {"maxSteps": 4, "archiveMode": "realtime-wal"})
        await self.manager._gateway_loop_task
        paused = record["algorithmLoop"]
        self.assertEqual((paused["state"], paused["wal"]["synced"], paused["wal"]["published"]), ("paused", 1, False))
        self.replay.save.assert_not_called()
        await self.manager.step_once()
        self.assertEqual(paused["wal"]["synced"], 2)
        await self.manager.resume_run()
        with self.assertLogs("app.main", level="WARNING"), self.assertRaises(HTTPException):
            await self.manager.start_algorithm_loop(record["id"], 2)
        await self.manager.start_algorithm_loop(record["id"], 2, "realtime-wal")
        await self.manager._gateway_loop_task
        loop = record["algorithmLoop"]
        self.assertEqual((loop["completedSteps"], loop["wal"]["synced"], loop["lastError"]), (2, 4, None))
        self.assertEqual(self.replay.load(record["runId"])["frameCount"], 4)

    async def test_wal_full_stops_before_next_advance_and_drains_accepted_receipts(self):
        record = await self.running_sensor_loop(["priming", "applied"])
        archive = self.manager._gateway_archive
        def block_next(result):
            self.stack.enter_context(patch.object(archive.wal, "check_ready", side_effect=OSError("queue full")))
        self.sensor_receipt_mutation = block_next
        await self.manager.start_algorithm_loop(record["id"], 2, "realtime-wal")
        await self.manager._gateway_loop_task
        self.assertEqual(self.provider_calls, ["initialize", "start", "advance", "stop"])
        loop = record["algorithmLoop"]
        self.assertEqual((record["state"], loop["checkpointFailures"], loop["wal"]["synced"]), ("STOPPED", 1, 1))
        self.assertIn("queue full", loop["lastError"])
        self.assertEqual(self.replay.load(record["runId"])["frameCount"], 1)

    async def test_wal_failed_append_never_publishes_a_missing_confirmed_step(self):
        record = await self.running_sensor_loop(["priming", "applied", "applied"])
        archive = self.manager._gateway_archive
        def fail_second(result):
            if result["frame"] == 103:
                self.stack.enter_context(patch("app.carla_wal._write_once", side_effect=OSError("disk full")))
        self.sensor_receipt_mutation = fail_second
        with self.assertLogs("app.main", level="WARNING"):
            await self.manager.start_algorithm_loop(record["id"], 3, "realtime-wal")
            await self.manager._gateway_loop_task
        loop = record["algorithmLoop"]
        self.assertTrue(loop["wal"]["failed"])
        self.assertFalse(loop["wal"]["published"])
        self.assertEqual((loop["completedSteps"], loop["wal"]["accepted"]), (2, 1))
        self.assertEqual(self.provider_calls, ["initialize", "start", "advance", "advance", "stop"])
        self.assertTrue((archive.directory / "stop.json").is_file())
        with self.assertLogs("app.carla_run_archive", level="WARNING"):
            carla_run_archive.recover_carla_archives(self.replay)
        self.replay.save.assert_not_called()

    async def test_wal_unknown_advance_is_reconciled_once_and_never_retried(self):
        record = await self.running_sensor_loop(["priming", "applied"])
        self.wire.lose = "/api/engine/execution/command"
        await self.manager.start_algorithm_loop(record["id"], 2, "realtime-wal")
        await self.manager._gateway_loop_task
        loop = record["algorithmLoop"]
        self.assertEqual((loop["state"], loop["wal"]["synced"]), ("reconciled-stop-required", 1))
        await self.manager.stop_run()
        self.assertTrue(loop["wal"]["published"])
        self.assertEqual(self.provider_calls, ["initialize", "start", "advance", "stop"])

    async def test_wal_shutdown_waits_for_an_in_flight_receipt_before_closing(self):
        record = await self.running_sensor_loop(["priming", "applied"])
        archive = self.manager._gateway_archive
        entered, release = asyncio.Event(), Event()
        event_loop = asyncio.get_running_loop()
        append = archive.append
        def hold(receipt, **options):
            event_loop.call_soon_threadsafe(entered.set)
            if not release.wait(5):
                raise RuntimeError("checkpoint not released")
            return append(receipt, **options)
        with patch.object(archive, "append", side_effect=hold):
            await self.manager.start_algorithm_loop(record["id"], 2, "realtime-wal")
            try:
                await asyncio.wait_for(entered.wait(), 5)
                shutdown = asyncio.create_task(self.manager.shutdown_wal())
                await asyncio.sleep(0)
                self.assertEqual(self.manager._gateway_loop_requested_action, "stop")
                self.assertFalse(shutdown.done())
            finally:
                release.set()
            await shutdown
        self.assertEqual(self.provider_calls, ["initialize", "start", "advance", "stop"])
        self.assertTrue(record["algorithmLoop"]["wal"]["published"])
        self.assertEqual(self.replay.load(record["runId"])["frameCount"], 1)
        self.assertFalse(archive.wal._worker.is_alive())

    async def test_wal_cancelled_admission_stop_preserves_publication_failure(self):
        record = await self.running_sensor_loop(["priming"])
        archive = self.manager._gateway_archive
        bind = archive.bind_mode
        event_loop = asyncio.get_running_loop()
        entered, release = asyncio.Event(), Event()
        def hold(mode):
            bind(mode)
            event_loop.call_soon_threadsafe(entered.set)
            if not release.wait(5):
                raise RuntimeError("admission not released")
        with patch.object(archive, "bind_mode", side_effect=hold):
            task = asyncio.create_task(self.manager.start_algorithm_loop(record["id"], 1, "realtime-wal"))
            try:
                await asyncio.wait_for(entered.wait(), 5)
                task.cancel()
                await asyncio.sleep(0)
                self.assertTrue(self.manager._gateway_action_busy)
            finally:
                release.set()
            with self.assertRaises(asyncio.CancelledError):
                await task
        self.assertIsNone(record.get("algorithmLoop"))
        with self.assertRaises(HTTPException):
            await self.manager.gateway_action("advance", {})
        with patch.object(self.replay, "save", side_effect=OSError("offline")), \
                self.assertLogs("app.main", level="WARNING"):
            await self.manager.stop_run()
        self.assertEqual(self.provider_calls, ["initialize", "start", "stop"])
        self.assertEqual(record["state"], "STOPPED")
        self.assertIn("WAL", record["replayNote"])
        self.assertTrue((archive.directory / "stop.json").exists())
        self.assertFalse(archive.wal._worker.is_alive())

    async def test_wal_unavailable_at_admission_does_not_fall_back_to_strict(self):
        record = await self.running_sensor_loop(["priming"])
        with patch.object(carla_run_archive, "FrameWal", side_effect=OSError("failed")), \
                self.assertLogs("app.main", level="WARNING"), self.assertRaises(HTTPException):
            await self.manager.start_algorithm_loop(record["id"], 1, "realtime-wal")
        with self.assertRaises(HTTPException):
            await self.manager.gateway_action("advance", {})
        with self.assertLogs("app.main", level="WARNING"):
            await self.manager.stop_run()
        self.assertEqual(self.provider_calls, ["initialize", "start", "stop"])
        self.replay.save.assert_not_called()

    async def test_extended_sensor_loop_reserves_stop_in_both_ledgers_before_admission(self):
        self.service.kernel._capacity = 512
        self.service._command_capacity = 2048
        record = await self.running_sensor_loop(["priming"])
        self.assertEqual(record["algorithmLoopMaxSteps"], 240)
        status = self.service.status
        for values in ({"receiptCount": 272}, {"commandCount": 1808},
                       {"receiptCount": True}, {"commandCount": 2049}):
            with patch.object(self.service, "status", side_effect=lambda: {**status(), **values}):
                before = len(self.wire.calls)
                with self.assertRaises(HTTPException) as error:
                    await self.manager.start_algorithm_loop(record["id"], 240)
                self.assertIn("budget" if values in ({"receiptCount": 272}, {"commandCount": 1808}) else "capacity counters",
                              error.exception.detail)
            self.assertEqual([method for method, _, _ in self.wire.calls[before:]], ["GET"])
            self.assertNotIn("algorithmLoop", record)
        with patch.object(self.service, "status", side_effect=lambda: {**status(), "receiptCount": 271, "commandCount": 1807}):
            await self.manager.start_algorithm_loop(record["id"], 240)
            await self.manager.stop_run()
        self.assertEqual(record["algorithmLoop"]["maxSteps"], 240)
        self.assertEqual(self.provider_calls, ["initialize", "start", "stop"])

    async def test_loop_budget_admission_requires_the_current_confirmed_healthy_owner(self):
        record = await self.running_sensor_loop(["priming"])
        status = self.service.status
        for mutate in (
            lambda value: value.update(inFlight=True),
            lambda value: value["lease"].update(phase="PAUSED"),
            lambda value: value["lease"].update(remainingMs=0),
            lambda value: value["lease"].update(recoveryRequired=True),
            lambda value: value["lease"].update(fence=value["lease"]["fence"] + 1),
        ):
            def rejected_status():
                value = status()
                mutate(value)
                return value
            with patch.object(self.service, "status", side_effect=rejected_status):
                before = len(self.wire.calls)
                with self.assertRaises(HTTPException) as error:
                    await self.manager.start_algorithm_loop(record["id"], 1)
                self.assertEqual(error.exception.status_code, 409)
            self.assertEqual([method for method, _, _ in self.wire.calls[before:]], ["GET"])
            self.assertNotIn("algorithmLoop", record)
            self.assertFalse(record.get("gatewayOutcomeUnknown", False))
        self.assertEqual(self.provider_calls, ["initialize", "start"])

    async def test_old_gateway_keeps_sixty_steps_and_independent_confirmation(self):
        self.service.kernel._capacity = 512
        self.service._command_capacity = 2048
        status = self.service.status
        def old_status():
            value = status()
            value["providerCapabilities"].pop("confirmedCommandLease", None)
            return value
        with patch.object(self.service, "status", side_effect=old_status):
            record = await self.running_sensor_loop(["priming", "applied"])
            self.assertEqual(record["algorithmLoopMaxSteps"], 60)
            with self.assertRaises(HTTPException) as error:
                await self.manager.start_algorithm_loop(record["id"], 61)
            self.assertIn("at most 60", error.exception.detail)
            self.assertEqual(self.provider_calls, ["initialize", "start"])
            await self.manager.start_algorithm_loop(record["id"], 2)
            await self.manager._gateway_loop_task
        self.assertEqual(record["algorithmLoop"]["completedSteps"], 2)
        self.assertFalse(record["gatewayExecution"].get("confirmedCommandLease", False))

    async def test_algorithm_loop_admission_claims_local_slot_before_reading_gateway_budget(self):
        record = await self.running_sensor_loop(["priming"])
        entered, release = asyncio.Event(), asyncio.Event()
        transport = self.client.execute_request
        async def hold_status(method, path, data=None):
            if method == "GET" and path.endswith("/status") and not entered.is_set():
                entered.set()
                await release.wait()
            return await transport(method, path, data)
        with patch.object(self.client, "execute_request", side_effect=hold_status):
            admission = asyncio.create_task(self.manager.start_algorithm_loop(record["id"], 1))
            try:
                await asyncio.wait_for(entered.wait(), 2)
                with self.assertRaises(HTTPException):
                    await self.manager.start_algorithm_loop(record["id"], 1)
                with self.assertRaises(HTTPException):
                    await self.manager.gateway_action("advance")
                self.assertEqual(self.provider_calls, ["initialize", "start"])
            finally:
                release.set()
            await admission
            await self.manager._gateway_loop_task
        self.assertEqual(record["algorithmLoop"]["completedSteps"], 1)

    async def test_sensor_loop_stops_after_confirmed_full_brake_or_invalid_evidence(self):
        record = await self.running_sensor_loop(["priming", "applied", "safe-stop", "applied"])
        await self.manager.start_algorithm_loop(record["id"], 4)
        await self.manager._gateway_loop_task
        self.assertEqual(record["state"], "STOPPED")
        self.assertEqual(record["lastSensorAlgorithmDecision"]["state"], "safe-stop")
        self.assertEqual(record["algorithmLoop"]["lastError"], "algorithm-response-invalid")
        self.assertEqual(record["algorithmLoop"]["completedSteps"], 3)
        self.assertEqual(self.provider_calls[-2:], ["advance", "stop"])
        self.assertEqual(self.sensor_evidence, ["applied"])

    async def test_loop_stops_after_durable_collision_frame_and_publishes_native_event(self):
        self.collision_fixture = True
        record = await self.running_sensor_loop(["priming", "applied", "applied"])
        def mark_collision(result):
            if result["frame"] == 103:
                result["collisionStopRequired"] = True
        self.sensor_receipt_mutation = mark_collision
        await self.manager.start_algorithm_loop(record["id"], 3)
        await self.manager._gateway_loop_task
        self.assertEqual(record["state"], "STOPPED")
        self.assertEqual(self.provider_calls, ["initialize", "start", "advance", "advance", "stop"])
        self.assertEqual(record["algorithmLoop"]["lastError"], "native_collision_stop_required")
        self.assertTrue(record["collisionStopRequired"])
        self.assertEqual(record["collisionEvidence"]["sampleCount"], 1)
        replay = self.replay.load(record["runId"])
        self.assertEqual([frame["frameId"] for frame in replay["frames"]], [102, 103])
        self.assertEqual(replay["events"][0]["frame"], 103)

    async def test_collision_rejection_latches_manual_commands_without_losing_explicit_stop(self):
        record = await self.running_sensor_loop(["priming", "applied"])
        await self.manager.gateway_action("advance", {})
        self.provider_rejection = "advance"
        self.provider_rejection_code = "native_collision_stop_required"
        for _ in range(2):
            with self.assertRaises(HTTPException) as error:
                await self.manager.gateway_action("advance", {})
            self.assertIn("native_collision_stop_required", error.exception.detail)
        self.assertTrue(record["collisionStopRequired"])
        self.assertEqual(record["state"], "RUNNING")
        self.assertEqual(self.provider_calls.count("advance"), 2)
        await self.manager.stop_run()
        self.assertEqual(record["state"], "STOPPED")

    async def test_loop_stops_once_when_a_late_collision_rejects_the_next_advance(self):
        self.collision_fixture = True
        record = await self.running_sensor_loop(["priming", "applied", "applied"])
        def report_collision_on_next_command(result):
            self.provider_rejection = "advance"
            self.provider_rejection_code = "native_collision_stop_required"
            self.collision_event = collision_event(result["frame"], result["simulationTime"])
        self.sensor_receipt_mutation = report_collision_on_next_command
        await self.manager.start_algorithm_loop(record["id"], 3)
        await self.manager._gateway_loop_task
        self.assertEqual(record["state"], "STOPPED")
        self.assertEqual(self.provider_calls, ["initialize", "start", "advance", "advance", "stop"])
        self.assertTrue(record["collisionStopRequired"])
        self.assertEqual(record["algorithmLoop"]["completedSteps"], 1)
        self.assertIn("native_collision_stop_required", record["algorithmLoop"]["lastError"])
        self.assertEqual(record["collisionEvidence"]["sampleCount"], 1)

    async def test_sensor_loop_invalid_evidence_prevents_further_steps_and_restores(self):
        record = await self.running_sensor_loop(["priming", "applied"])
        def corrupt_result(result):
            result["algorithmStep"]["observation"]["simulationTime"] -= .4
        self.sensor_receipt_mutation = corrupt_result
        with self.assertLogs("app.main", level="WARNING"):
            await self.manager.start_algorithm_loop(record["id"], 2)
            await self.manager._gateway_loop_task
        self.assertEqual(record["state"], "STOPPED")
        self.assertEqual(record["lastSensorAlgorithmDecision"]["state"], "invalid-evidence")
        self.assertEqual(record["algorithmLoop"]["completedSteps"], 1)
        self.assertEqual(self.provider_calls, ["initialize", "start", "advance", "stop"])

    async def test_sensor_loop_reconciles_lost_advance_and_requires_explicit_stop(self):
        record = await self.running_sensor_loop(["priming", "applied"])
        self.wire.lose = "/api/engine/execution/command"
        await self.manager.start_algorithm_loop(record["id"], 2)
        await self.manager._gateway_loop_task
        loop = record["algorithmLoop"]
        self.assertEqual((loop["state"], loop["completedSteps"], loop["simulationDurationSec"]),
            ("reconciled-stop-required", 1, .05))
        self.assertEqual(self.provider_calls, ["initialize", "start", "advance"])
        with self.assertRaises(HTTPException):
            await self.manager.start_algorithm_loop(record["id"], 1)
        with self.assertRaises(HTTPException):
            await self.manager.gateway_action("advance")
        await self.manager.stop_run()
        self.assertEqual(record["state"], "STOPPED")
        self.assertEqual(self.replay.load(record["runId"])["frameCount"], 1)

    async def test_loop_known_stop_rejection_never_retries_the_stop(self):
        record = await self.running_sensor_loop(["priming", "applied"])
        self.provider_rejection = "stop"
        await self.manager.start_algorithm_loop(record["id"], 2)
        await self.manager._gateway_loop_task
        self.assertEqual(record["algorithmLoop"]["state"], "failed")
        self.assertIn("fixture_rejected", record["algorithmLoop"]["lastError"])
        self.assertEqual(self.provider_calls.count("stop"), 1)
        self.assertFalse(record.get("gatewayOutcomeUnknown", False))
        self.assertEqual(record["state"], "FAILED")

    async def test_sensor_loop_flushes_in_flight_checkpoint_before_operator_stop(self):
        record = await self.running_sensor_loop(["priming", "applied"])
        entered, thread_release = asyncio.Event(), Event()
        event_loop = asyncio.get_running_loop()
        archive = self.manager._gateway_archive
        append = archive.append
        def hold_checkpoint(receipt, **options):
            event_loop.call_soon_threadsafe(entered.set)
            if not thread_release.wait(5):
                raise RuntimeError("fixture never released checkpoint")
            return append(receipt, **options)
        with patch.object(archive, "append", side_effect=hold_checkpoint):
            await self.manager.start_algorithm_loop(record["id"], 2)
            try:
                await asyncio.wait_for(entered.wait(), timeout=5)
                stop = asyncio.create_task(self.manager.stop_run())
                await asyncio.sleep(0)
                self.assertFalse(stop.done())
                self.assertEqual(self.provider_calls, ["initialize", "start", "advance"])
                self.assertEqual(record["algorithmLoop"]["completedSteps"], 0)
            finally:
                thread_release.set()
            await stop
        self.assertEqual(record["state"], "STOPPED")
        self.assertEqual(record["algorithmLoop"]["completedSteps"], 1)
        self.assertEqual(self.provider_calls, ["initialize", "start", "advance", "stop"])
        self.assertEqual(self.replay.load(record["runId"])["frameCount"], 1)

    async def test_sensor_loop_requires_journal_and_stops_after_a_durable_checkpoint_failure(self):
        record = await self.running_sensor_loop(["priming", "applied", "applied"])
        archive = self.manager._gateway_archive
        self.manager._gateway_archive = None
        with self.assertRaises(HTTPException) as error:
            await self.manager.start_algorithm_loop(record["id"], 3)
        self.assertIn("native replay journal", error.exception.detail)
        self.assertEqual(self.provider_calls, ["initialize", "start"])
        self.manager._gateway_archive = archive
        write = carla_run_archive.write_replay_json
        def fail_second_frame(path, value):
            if path.name.startswith("frame-") and value["recordedFrame"]["frame"] == 103:
                raise OSError("isolated disk failure")
            write(path, value)
        with patch.object(carla_run_archive, "write_replay_json", side_effect=fail_second_frame), \
                self.assertLogs("app.main", level="WARNING"):
            await self.manager.start_algorithm_loop(record["id"], 3)
            await self.manager._gateway_loop_task
        self.assertEqual(record["state"], "STOPPED")
        loop = record["algorithmLoop"]
        self.assertEqual((loop["completedSteps"], loop["checkpointFailures"]), (2, 1))
        self.assertIn("missing its durable replay checkpoint", loop["lastError"])
        self.assertIn("evidence incomplete", record["replayNote"])
        self.assertEqual(self.provider_calls, ["initialize", "start", "advance", "advance", "stop"])
        replay = self.replay.load(record["runId"])
        self.assertEqual([frame["frameId"] for frame in replay["frames"]], [102])
        self.assertEqual(replay["gaps"][0]["fromFrameId"], 103)
        self.assertEqual(replay["recording"]["sensorAlgorithmCoverage"]["missingFrames"], 1)

    async def test_stop_publication_failure_disqualifies_timing_but_preserves_stop_and_recovery(self):
        record = await self.running_sensor_loop(["priming", "applied"])
        archive = self.manager._gateway_archive
        with patch.object(self.replay, "save", side_effect=OSError("publication failure")), \
                self.assertLogs("app.main", level="WARNING"):
            await self.manager.start_algorithm_loop(record["id"], 2)
            await self.manager._gateway_loop_task
        loop = record["algorithmLoop"]
        self.assertEqual((record["state"], loop["state"], loop["completedSteps"]), ("STOPPED", "stopped", 2))
        self.assertEqual(loop["checkpointFailures"], 0)
        self.assertIn("without a published", loop["lastError"])
        self.assertTrue((archive.directory / "stop.json").exists())
        carla_run_archive.recover_carla_archives(self.replay)
        self.assertEqual(self.replay.load(record["runId"])["frameCount"], 2)
        self.assertEqual(self.provider_calls, ["initialize", "start", "advance", "advance", "stop"])

    async def test_missing_checkpoint_at_stop_cannot_pass_timing_with_complete_step_count(self):
        record = await self.running_sensor_loop(["priming", "applied", "applied"])
        archive = self.manager._gateway_archive
        finish = archive.finish

        def lose_middle_frame(*args, **kwargs):
            sorted(archive.directory.glob("frame-*.json"))[1].unlink()
            return finish(*args, **kwargs)

        with patch.object(archive, "finish", side_effect=lose_middle_frame), self.assertLogs("app.main", level="WARNING"):
            await self.manager.start_algorithm_loop(record["id"], 3)
            await self.manager._gateway_loop_task
        self.assertEqual(record["algorithmLoop"]["completedSteps"], 3)
        self.assertIn("incomplete CARLA replay", record["algorithmLoop"]["lastError"])
        self.assertEqual(self.replay.load(record["runId"])["frameCount"], 2)
        self.assertEqual(record["state"], "STOPPED")
        self.assertEqual(self.provider_calls.count("stop"), 1)

    async def test_resumed_batch_checks_all_confirmed_frames_across_pause(self):
        record = await self.running_sensor_loop(["priming", "applied", "applied"])
        await self.manager.gateway_action("advance", {})
        await self.manager.pause_run()
        await self.manager.resume_run()
        await self.manager.start_algorithm_loop(record["id"], 2)
        await self.manager._gateway_loop_task
        self.assertEqual(record["algorithmLoop"]["completedSteps"], 2)
        self.assertIsNone(record["algorithmLoop"]["lastError"])
        self.assertEqual(self.replay.load(record["runId"])["frameCount"], 3)
