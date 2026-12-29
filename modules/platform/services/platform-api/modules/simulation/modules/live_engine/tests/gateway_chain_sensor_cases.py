"""ASGI chain SensorExecutionCases regression mixin; collected by the concrete chain suite."""
from .gateway_chain_fixture import (
    HTTPException,
    JSONResponse,
    SENSOR_REST_RUNTIME,
    copy,
    json,
    jsonable_encoder,
    main,
    meets_realtime_20hz,
    os,
    patch,
    sensor_rest_contract,
)

class SensorExecutionCases:
    def configure_sensor_algorithm(self):
        self.algorithm.update(contract=sensor_rest_contract(), params={"runtime": SENSOR_REST_RUNTIME,
            "endpoint": "http://127.0.0.1:9440/infer", "sensors": ["lidar", "radar"]})
        for sensor_id, kind in enumerate(("lidar", "radar"), 43):
            self.session["sensors"].append({"kind": kind, "sensorId": sensor_id, "parentId": self.session["source"]["egoId"],
                "generation": 2, "frame": self.session["clock"]["frame"], "ageMs": 1, "status": "live"})

    async def test_sensor_registration_versions_the_standard_contract_without_connecting(self):
        self.configure_sensor_algorithm()
        self.stack.enter_context(patch.object(main, "_require_perm", return_value={"id": "isolated-operator"}))
        persistence = self.stack.enter_context(patch.object(main, "_mgmt_persist"))
        self.stack.enter_context(patch.object(main, "_audit"))
        data = {key: self.algorithm[key] for key in ("name", "type", "protocol", "contract", "params")}
        for params in ({**data["params"], "endpoint": "http://example.test/infer"},
                       {**data["params"], "endpoint": "http://localhost/infer"},
                       {**data["params"], "endpoint": "https://example.test/infer?token=x"},
                       {**data["params"], "endpoint": "https://user@example.test/infer"},
                       {**data["params"], "sensors": ["camera"]},
                       {**data["params"], "sensors": ["lidar", "lidar"]}):
            rejected = await main.create_algorithm(None, main.AlgorithmCreate(**{**data, "params": params}))
            self.assertEqual(rejected.status_code, 400)
        wrong_contract = copy.deepcopy(data["contract"])
        del wrong_contract["output"]["plan"]
        rejected = await main.create_algorithm(None, main.AlgorithmCreate(**{**data, "contract": wrong_contract}))
        self.assertEqual(rejected.status_code, 400)
        persistence.assert_not_called()
        saved = (await main.create_algorithm(None, main.AlgorithmCreate(**data)))["data"]
        algorithm_id = saved["id"]
        self.assertEqual(saved["health"], "unverified")
        checked = (await main.health_check_algorithm(None, algorithm_id))["data"]
        self.assertEqual(checked["algorithm"]["health"], "contract_valid")
        rejected = await main.update_algorithm(None, algorithm_id, main.AlgorithmUpdate(protocol="grpc"))
        self.assertEqual(rejected.status_code, 400)
        params = {**data["params"], "endpoint": "https://example.test/infer"}
        saved = (await main.update_algorithm(None, algorithm_id, main.AlgorithmUpdate(params=params, expectedVersion=1)))["data"]
        self.assertEqual((saved["version"], saved["health"]), (2, "unverified"))
        self.assertEqual(main.algorithm_configuration(main.algorithms[algorithm_id])["contract"], sensor_rest_contract())
        self.assertEqual(main.algorithms[algorithm_id]["history"][0]["params"], data["params"])
        self.assertEqual(self.wire.calls, [])

    async def test_sensor_runtime_requires_frozen_sensors_before_a_lease(self):
        self.configure_sensor_algorithm()
        self.session["sensors"].pop()
        self.sensor_capability = True
        record = await self.candidate()
        self.assertFalse(self.checks(record["precheck"])["gateway_algorithm_sensors"]["passed"])
        with self.assertRaises(HTTPException) as error:
            await self.manager.gateway_action("initialize")
        self.assertEqual(error.exception.status_code, 409)
        self.assertEqual(record["state"], "CREATED")
        self.assertFalse(any(method == "POST" for method, _, _ in self.wire.calls))
        self.assertIsNone(self.service.kernel.snapshot()["lease"])

    async def test_sensor_runtime_rejects_older_gateway_before_a_lease(self):
        self.configure_sensor_algorithm()
        record = await self.candidate()
        self.assertTrue(self.checks(record["precheck"])["gateway_algorithm_sensors"]["passed"])
        with self.assertRaises(HTTPException) as error:
            await self.manager.gateway_action("initialize")
        self.assertIn("does not declare the sensor REST runtime", error.exception.detail)
        self.assertEqual(record["state"], "CREATED")
        self.assertTrue(any(method == "GET" and path.endswith("/status") for method, path, _ in self.wire.calls))
        self.assertFalse(any(method == "POST" for method, _, _ in self.wire.calls))
        self.assertIsNone(self.service.kernel.snapshot()["lease"])

    async def test_sensor_runtime_reconciles_applied_frame_and_blocks_advance_after_safe_stop(self):
        self.configure_sensor_algorithm()
        self.sensor_capability = True
        self.sensor_evidence = ["priming", "applied", "safe-stop"]
        record = await self.initialized()
        await self.manager.start_run({})
        with self.assertRaises(HTTPException) as error:
            await self.manager.gateway_action("advance", {"control": {"throttle": .1, "steer": 0., "brake": 0.}})
        self.assertIn("owns this Run's control input", error.exception.detail)
        await self.manager.gateway_action("advance", {})
        self.assertEqual(record["lastSensorAlgorithmDecision"], {"state": "priming", "inputFrame": 101, "outputFrame": 102})
        self.assertFalse(record["gatewayExecution"]["algorithmRuntimeConnected"])
        self.wire.lose = "/api/engine/execution/command"
        with self.assertRaises(HTTPException):
            await self.manager.gateway_action("advance", {})
        await self.manager.reconcile_gateway(record["id"])
        applied = record["lastSensorAlgorithmDecision"]
        self.assertEqual((applied["state"], applied["inputFrame"], applied["outputFrame"]), ("applied", 102, 103))
        self.assertTrue(record["gatewayExecution"]["algorithmRuntimeConnected"])
        await self.manager.gateway_action("advance", {})
        self.assertEqual(record["lastSensorAlgorithmDecision"], {"state": "safe-stop", "reason": "algorithm-response-invalid",
            "inputFrame": 103, "outputFrame": 104})
        self.assertFalse(record["gatewayExecution"]["algorithmRuntimeConnected"])
        with self.assertRaises(HTTPException) as error:
            await self.manager.gateway_action("advance", {})
        self.assertIn("requires stop", error.exception.detail)
        await self.manager.stop_run()
        await self.manager.release_gateway(record["id"])
        self.assertEqual(self.provider_calls, ["initialize", "start", "advance", "advance", "advance", "stop"])
        self.assertIsNone(self.service.kernel.snapshot()["lease"])
        page = (await main.get_replay(record["runId"], fromFrame=0, toFrame=3))["data"]
        self.assertEqual(page["recording"]["sensorAlgorithmCoverage"],
            {"primingFrames": 1, "appliedFrames": 1, "safeStopFrames": 1, "missingFrames": 0})
        evidence = page["frames"][1]["algorithmStep"]["observation"]["sensorAlgorithm"]
        self.assertEqual(evidence["requestId"], applied["requestId"])
        self.assertEqual([row["kind"] for row in evidence["inputSensors"]], ["lidar", "radar"])
        self.assertEqual(page["frames"][2]["recordedFrame"]["control"],
            {"source": "algorithm", "throttle": 0., "steer": 0., "brake": 1.})

    async def test_sensor_runtime_rejects_receipt_with_foreign_observation_clock(self):
        self.configure_sensor_algorithm()
        self.sensor_capability = True
        self.sensor_evidence = ["priming"]
        record = await self.initialized()
        await self.manager.start_run({})
        def wrong_clock(result):
            result["frame"] += 1
            result["recordedFrame"]["frame"] += 1
            result["algorithmStep"]["observation"]["frame"] += 1
        self.sensor_receipt_mutation = wrong_clock
        with self.assertLogs("app.main", level="WARNING"):
            await self.manager.gateway_action("advance", {})
        self.assertEqual(record["lastSensorAlgorithmDecision"]["state"], "invalid-evidence")
        self.assertFalse(record["gatewayExecution"]["algorithmRuntimeConnected"])
        with self.assertRaises(HTTPException) as error:
            await self.manager.gateway_action("advance", {})
        self.assertIn("requires stop", error.exception.detail)

    async def running_sensor_loop(self, evidence):
        self.configure_sensor_algorithm()
        self.sensor_capability = True
        self.sensor_evidence = list(evidence)
        record = await self.initialized()
        await self.manager.start_run({})
        return record

    async def _run_brake_transport(self, *, lose=False, drift=False, timeout=False, disk_full=False):
        """Exercise actual lease, strict replay, confirmation and transport with synthetic trial frames."""
        record = await self.initialized()
        await self.manager.start_run({})
        self.sensor_evidence = ["priming", "applied"]
        self.wire.persistent = True
        self.wire.block_command_response = timeout
        self.wire.writers.clear()
        self.wire.calls.clear()
        if lose:
            self.wire.lose = "/api/engine/execution/command"
        def brake_receipt(result):
            step = result["algorithmStep"]
            step["observation"].pop("sensorAlgorithm")
            step["observation"]["emergencyStop"] = dict(
                phase="accelerate" if self.sensor_evidence else "stopped", clientVersion="1.0", serverVersion="1.0",
                speedMps=0., longitudinalAccelerationMps2=0., distanceM=0., x=0., y=0., z=0., yaw=0.,
                requestedBrake=step["control"]["brake"], reason=None, confirmedControl=step["control"])
            if self.sensor_evidence:
                result["providerTimingMs"] = dict.fromkeys(("admissionAndSettingsMs", "inputSnapshotMs",
                    "algorithmMs", "preWriteChecksMs", "applyControlAndGuardMs", "beforeTickMs",
                    "tickAndSnapshotMs", "sensorConfirmationMs", "readbackMs", "resultMs", "totalMs"), 0.)
        self.sensor_receipt_mutation = brake_receipt
        archive = self.manager._gateway_archive
        original = archive.append
        def checkpoint(*args, **kwargs):
            if disk_full:
                raise OSError("disk full")
            original(*args, **kwargs)
            if drift:
                self.session["source"]["egoId"] += 1
        with patch.object(main.emergency_stop, "selected", return_value=True), \
                patch.object(archive, "append", side_effect=checkpoint):
            self.manager._start_gateway_loop(record, 2, "brakeLoop", "offline transport fixture")
            await self.manager._gateway_loop_task
        return record, archive

    async def test_brake_bound_stream_times_strict_frames_and_closes_before_stop(self):
        with patch.dict(os.environ, AW_HIL_TRACE_CHECKPOINTS="1"), \
                self.assertLogs("app.checkpoint_timing", level="WARNING") as logs:
            record, archive = await self._run_brake_transport()
        loop = record["brakeLoop"]
        self.assertEqual(loop["timingSchemaVersion"], "1.0")
        self.assertEqual((loop["state"], loop["lastError"], loop["completedSteps"]), ("stopped", None, 2))
        self.assertNotIn("algorithmLoop", record)
        self.assertEqual((archive.mode, archive.frames_written), ("strict", 2))
        self.assertEqual(self.provider_calls, ["initialize", "start", "advance", "advance", "stop"])
        self.assertEqual(len(self.wire.writers), 5)  # one stream, four independent stop requests
        self.assertTrue(all(w.closed for w in self.wire.writers))
        self.assertEqual([path.rsplit("/", 1)[-1] for _, path, _ in self.wire.calls],
                         ["session", "status", "command", "status"] * 3)
        trace = json.loads(logs.records[0].getMessage().split(" ", 1)[1])
        self.assertEqual(len(trace["rows"]), 2)
        self.assertIn("gatewayStop", trace["stopMs"])
        self.assertTrue(all("fileSync" in item["stagesMs"] for item in trace["rows"]))
        self.assertEqual([row["providerStatus"] for row in loop["stageTimingsMs"]], ["available", "missing"])
        self.assertIn("transferWaitMs", loop["stageTimingsMs"][0])
        self.assertNotIn("transferWaitMs", loop["stageTimingsMs"][1])
        for row, wall, entry in zip(loop["stageTimingsMs"], loop["stepWallMs"], trace["rows"], strict=True):
            self.assertEqual(row["frame"], entry["frame"])
            self.assertTrue(row["commandId"])
            self.assertLessEqual(row["totalMs"], wall)
            self.assertLessEqual(row["archiveMs"] + row["decisionMs"], row["platformConfirmationMs"] + .002)
        stop = loop["stopTimingsMs"]
        self.assertTrue({"archiveFinishMs", "checkpointMs", "evaluationMs"} <= stop.keys())
        self.assertLessEqual(sum(loop["stepWallMs"]) + stop["totalMs"], loop["totalWallMs"] + .002)
        for row in [*loop["stageTimingsMs"], stop]:
            components = ("observationMs", "leaseMs", "commandMs", "confirmationMs", "platformConfirmationMs")
            self.assertTrue(all(row[key] >= 0 for key in components))
            self.assertLessEqual(sum(row[key] for key in components), row["totalMs"] + .003)

    async def test_brake_stream_lost_response_closes_before_reconciliation_without_resend(self):
        record, _ = await self._run_brake_transport(lose=True)
        self.assertEqual(self.provider_calls.count("advance"), 1)
        self.assertTrue(all(w.closed for w in self.wire.writers))
        self.assertTrue(any("/receipt/" in path for _, path, _ in self.wire.calls))
        self.assertEqual(record["brakeLoop"]["stageTimingsMs"], [])
        self.assertTrue(record["brakeLoop"]["lastError"])

    async def test_brake_stream_timeout_reconciles_original_command_and_never_resends(self):
        record, _ = await self._run_brake_transport(timeout=True)
        posted = [body for method, path, body in self.wire.calls if path.endswith("/command")]
        self.assertEqual(len(posted), 1)
        self.assertEqual(self.provider_calls.count("advance"), 1)
        self.assertIn(("GET", "/api/engine/execution/receipt/" + posted[0]["commandId"], None), self.wire.calls)
        self.assertEqual(record["brakeLoop"]["stageTimingsMs"], [])
        self.assertTrue(record["brakeLoop"]["lastError"])
        self.assertTrue(all(w.closed for w in self.wire.writers))

    async def test_brake_strict_append_failure_stops_before_another_advance(self):
        with self.assertLogs("app.main", level="WARNING"):
            record, archive = await self._run_brake_transport(disk_full=True)
        self.assertEqual(self.provider_calls, ["initialize", "start", "advance", "stop"])
        self.assertEqual(archive.frames_written, 0)
        self.assertEqual(record["brakeProgress"]["phase"], "safe-stop")
        self.assertTrue(record["brakeLoop"]["lastError"])
        self.assertTrue(all(w.closed for w in self.wire.writers))

    async def test_brake_detail_reuses_validated_series_without_bypassing_record_filter(self):
        record, _ = await self._run_brake_transport()
        record["_sa_private"] = "should not be encoded"
        with patch.object(main, "manager", self.manager), \
                patch.object(main, "jsonable_encoder", wraps=jsonable_encoder) as encode:
            response = await main.run_detail_http(record["id"])
        self.assertIsInstance(response, JSONResponse)
        self.assertEqual(encode.call_args.args[0]["data"]["brakeLoop"]["stageTimingsMs"], [])
        body = json.loads(response.body)["data"]
        self.assertNotIn("_sa_private", body)
        self.assertEqual(body["brakeLoop"], record["brakeLoop"])

    async def test_brake_stream_rechecks_current_identity_before_next_command(self):
        record, archive = await self._run_brake_transport(drift=True)
        self.assertEqual(self.provider_calls.count("advance"), 1)
        self.assertEqual(archive.frames_written, 1)
        self.assertEqual(len(record["brakeLoop"]["stageTimingsMs"]), 1)
        self.assertTrue(record["brakeLoop"]["lastError"])
        self.assertTrue(all(w.closed for w in self.wire.writers))

    async def _timed_sensor_batch(self, *, dispatch_ns=0, gap_ns=0, stop_ns=0, reconcile_ns=0):
        """Use the isolated gateway with a controlled clock for §73 measurements only."""
        record = await self.running_sensor_loop(["priming", "applied"])
        now_ns = 0
        gateway_action = self.manager.gateway_action
        record_step = self.manager._record_gateway_loop_step
        reconcile = self.manager.reconcile_gateway

        async def timed_action(action, *args, **kwargs):
            nonlocal now_ns
            now_ns += 10_000_000 if action == "advance" else stop_ns
            return await gateway_action(action, *args, **kwargs)

        def after_confirmation(loop, *args, **kwargs):
            nonlocal now_ns
            confirmed = record_step(loop, *args, **kwargs)
            if loop["completedSteps"] == 1:
                now_ns += gap_ns
                if reconcile_ns:
                    self.wire.lose = "/api/engine/execution/command"
            return confirmed

        async def timed_reconcile(record_id):
            nonlocal now_ns
            now_ns += reconcile_ns
            return await reconcile(record_id)

        with patch.object(main, "perf_counter_ns", side_effect=lambda: now_ns), \
                patch.object(self.manager, "gateway_action", side_effect=timed_action), \
                patch.object(self.manager, "_record_gateway_loop_step", side_effect=after_confirmation), \
                patch.object(self.manager, "reconcile_gateway", side_effect=timed_reconcile):
            await self.manager.start_algorithm_loop(record["id"], 2)
            now_ns += dispatch_ns  # task admitted but not yet scheduled
            await self.manager._gateway_loop_task
        return record["algorithmLoop"]

    async def test_sensor_loop_dispatch_overrun_by_one_ns_fails_even_with_fast_batch(self):
        loop = await self._timed_sensor_batch(dispatch_ns=40_000_001, stop_ns=5_000_000)
        self.assertEqual(loop["stepWallMs"], [50.001, 10.0])
        self.assertEqual(loop["stepP95Ms"], 50.001)
        self.assertEqual(loop["totalWallMs"], 65.0)
        self.assertFalse(meets_realtime_20hz(loop, expected_steps=2, functional_completion=True))

    async def test_sensor_loop_interval_includes_post_confirmation_work(self):
        loop = await self._timed_sensor_batch(gap_ns=55_000_000, stop_ns=5_000_000)
        self.assertEqual(loop["stepWallMs"], [10.0, 65.0])
        self.assertEqual(loop["totalWallMs"], 80.0)
        self.assertFalse(meets_realtime_20hz(loop, expected_steps=2, functional_completion=True))

    async def test_sensor_loop_exact_step_and_batch_limits_pass(self):
        loop = await self._timed_sensor_batch(dispatch_ns=40_000_000, stop_ns=40_000_000)
        self.assertEqual(loop["stepWallMs"], [50.0, 10.0])
        self.assertEqual(loop["totalWallMs"], 100.0)
        self.assertTrue(meets_realtime_20hz(loop, expected_steps=2, functional_completion=True))

    async def test_sensor_loop_stop_pushes_batch_over_limit_by_one_ns(self):
        loop = await self._timed_sensor_batch(stop_ns=80_000_001)
        self.assertEqual(loop["stepWallMs"], [10.0, 10.0])
        self.assertEqual(loop["totalWallMs"], 100.001)
        self.assertFalse(meets_realtime_20hz(loop, expected_steps=2, functional_completion=True))

    async def test_sensor_loop_lost_second_response_times_through_reconciliation_once(self):
        loop = await self._timed_sensor_batch(gap_ns=8_000_000, reconcile_ns=33_000_000)
        self.assertEqual(loop["state"], "reconciled-stop-required")
        self.assertEqual(loop["stepWallMs"], [10.0, 51.0])
        self.assertEqual(loop["totalWallMs"], 61.0)
        self.assertEqual(self.provider_calls, ["initialize", "start", "advance", "advance"])
        self.assertFalse(meets_realtime_20hz(loop, expected_steps=2, functional_completion=True))
        await self.manager.stop_run()
        self.assertEqual(self.provider_calls.count("stop"), 1)

    async def test_checkpoint_profile_is_opt_in_and_tracks_durable_frames_outside_the_record(self):
        record = await self.running_sensor_loop(["priming", "applied", "applied"])
        with patch.dict(os.environ, AW_HIL_TRACE_CHECKPOINTS="1"), self.assertLogs(
                "app.checkpoint_timing", level="WARNING") as logs:
            await self.manager.start_algorithm_loop(record["id"], 3)
            await self.manager._gateway_loop_task
        entry, = logs.records
        trace = json.loads(entry.getMessage().split("CARLA_CHECKPOINT_TIMING ")[1])
        self.assertEqual(trace["runId"], record["runId"])
        replay = self.replay.load(record["runId"])
        self.assertEqual([row["frame"] for row in trace["rows"]], [row["frameId"] for row in replay["frames"]])
        self.assertEqual(set(trace["stopMs"]), {"gatewayStop", "archiveDispatch", "stopMarker",
            "assembleReplay", "saveReplay", "journalCleanup", "archiveResume", "autoEvaluate", "verifyReplay"})
        self.assertTrue(all(value >= 0 for value in trace["stopMs"].values()))
        loop = record["algorithmLoop"]
        self.assertLessEqual(sum(trace["stopMs"].values()) + sum(loop["stepWallMs"]), loop["totalWallMs"] + .003)
        self.assertNotIn("stopMs", json.dumps([record, replay]))
        for row, step in zip(trace["rows"], record["algorithmLoop"]["stageTimingsMs"], strict=True):
            stages = row["stagesMs"]
            self.assertTrue({"workerQueue", "archivePreparation", "encode", "openTemp", "writeFlush",
                             "fileSync", "replace", "resume", "complete"} <= stages.keys())
            self.assertTrue(all(value >= 0 for value in stages.values()))
            self.assertLessEqual(sum(stages.values()), step["platformConfirmationMs"] + .001)
        self.assertNotIn("fileSync", json.dumps([record, replay]))
        self.assertNotIn("commandId", entry.getMessage())

    async def _profile_stop(self, record, requests):
        # Advance only the diagnostic clock. The actual loop still runs the
        # isolated controller, including any rejection and stop confirmation.
        adapter = self.manager._gateway_adapter()
        perform = adapter.perform
        now_ns = 5_000_000_000

        async def timed_action(record, action, *args, **kwargs):
            nonlocal now_ns
            now_ns += {"advance": 13, "pause": 17, "stop": 7}[action] * 1_000_000
            if action in requests:
                self.manager._gateway_loop_requested_action = requests[action]
            return await perform(record, action, *args, **kwargs)

        with patch.dict(os.environ, AW_HIL_TRACE_CHECKPOINTS="1"), \
                patch.object(main.checkpoint_timing, "perf_counter_ns", side_effect=lambda: now_ns), \
                patch.object(adapter, "perform", side_effect=timed_action), \
                self.assertLogs("app.checkpoint_timing", level="WARNING") as logs:
            await self.manager.start_algorithm_loop(record["id"], 2)
            await self.manager._gateway_loop_task
        entry, = logs.records
        return json.loads(entry.getMessage().split("CARLA_CHECKPOINT_TIMING ")[1])

    async def test_stop_profile_starts_at_recovery_stop_after_first_advance_rejection(self):
        record = await self.running_sensor_loop(["priming", "applied"])
        self.provider_rejection = "advance"
        trace = await self._profile_stop(record, {})
        self.assertEqual(self.provider_calls, ["initialize", "start", "advance", "stop"])
        self.assertEqual(record["state"], "STOPPED")
        self.assertIn("fixture_rejected", record["algorithmLoop"]["lastError"])
        self.assertEqual(trace["rows"], [])
        self.assertEqual(trace["stopMs"]["gatewayStop"], 7)

    async def test_stop_profile_excludes_pause_when_stop_requested_during_pause(self):
        record = await self.running_sensor_loop(["priming", "applied"])
        trace = await self._profile_stop(record, {"advance": "pause", "pause": "stop"})
        self.assertEqual(self.provider_calls, ["initialize", "start", "advance", "pause", "stop"])
        self.assertEqual(record["state"], "STOPPED")
        self.assertIsNone(record["algorithmLoop"]["lastError"])
        self.assertEqual(len(trace["rows"]), 1)
        self.assertEqual(trace["stopMs"]["gatewayStop"], 7)

    async def test_polling_preserves_encoded_run_and_does_not_mutate_or_expose_private_fields(self):
        record = await self.running_sensor_loop(["priming", "applied"])
        with patch.dict(os.environ, AW_HIL_TRACE_CHECKPOINTS="0"), self.assertNoLogs("app.checkpoint_timing"):
            await self.manager.start_algorithm_loop(record["id"], 2)
            await self.manager._gateway_loop_task
        record["nested"] = {"_sa_private": "hidden", "name": "车辆"}
        before = copy.deepcopy(record)
        with patch.object(main.uuid, "uuid4", return_value="same-trace"):
            expected = JSONResponse(jsonable_encoder(await main.run_detail(record["id"])))
            response = await main.run_detail_http(record["id"])
        self.assertEqual((response.body, response.headers), (expected.body, expected.headers))
        self.assertNotIn(b"hidden", response.body)
        self.assertEqual(before, record)
        with self.assertRaises(HTTPException) as error:
            await main.run_detail_http("missing")
        self.assertEqual(error.exception.status_code, 404)

    async def test_sensor_loop_strict_admission_owns_steps_and_archives_before_stop(self):
        record = await self.running_sensor_loop(["priming", "applied", "applied"])
        permissions = self.stack.enter_context(patch.object(main, "_require_perm"))
        for body in ({}, {"maxSteps": 1, "override": True}, {"maxSteps": True}, {"maxSteps": 0}, {"maxSteps": 241}):
            with self.assertRaises(HTTPException) as error:
                await main.run_gateway_algorithm_loop(None, record["id"], body)
            self.assertEqual(error.exception.status_code, 400)
        self.assertIsNone(self.manager._gateway_loop_task)
        response = await main.run_gateway_algorithm_loop(None, record["id"], {"maxSteps": 3})
        permissions.assert_called_with(None, "write")
        self.assertEqual(response["data"]["algorithmLoop"]["state"], "running")
        for conflicting in (self.manager.start_algorithm_loop(record["id"], 3),
                self.manager.gateway_action("advance"), self.manager.reconcile_gateway(record["id"])):
            with self.assertRaises(HTTPException) as error:
                await conflicting
            self.assertEqual(error.exception.status_code, 409)
        await self.manager._gateway_loop_task
        loop = (await main.run_detail(record["id"]))["data"]["algorithmLoop"]
        self.assertEqual(record["state"], "STOPPED")
        self.assertEqual((loop["state"], loop["lastError"], loop["completedSteps"]), ("stopped", None, 3))
        self.assertEqual(loop["simulationDurationSec"], .15)
        self.assertEqual(len(loop["stepWallMs"]), 3)
        self.assertEqual(len(loop["stageTimingsMs"]), 3)
        self.assertGreater(loop["stepP95Ms"], 0)
        self.assertGreaterEqual(loop["totalWallMs"], sum(loop["stepWallMs"]))
        self.assertEqual(self.provider_calls, ["initialize", "start", "advance", "advance", "advance", "stop"])
        self.assertIsNotNone(record["gatewayExecution"]["lease"])
        archive = self.replay.load(record["runId"])
        self.assertEqual(archive["frameCount"], 3)
        self.assertEqual(archive["recording"]["sensorAlgorithmCoverage"]["appliedFrames"], 2)
