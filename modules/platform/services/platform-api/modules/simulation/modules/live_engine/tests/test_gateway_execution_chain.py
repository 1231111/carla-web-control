"""Actual controller/kernel/manager integration using isolated native fixtures."""
from .gateway_chain_fixture import (
    AsgiWire,
    CarlaRuntimeProvider,
    Ego,
    ExecutionService,
    FastAPI,
    GatewayExecutionTests,
    HTTPException,
    MutationDenied,
    MutationGate,
    World,
    copy,
    create_engine_execution_router,
    isolated_provider,
    main,
    os,
    patch,
    unittest,
)

from .gateway_chain_lease_cases import LeaseRecoveryCases
from .gateway_chain_sensor_cases import SensorExecutionCases
from .gateway_chain_wal_cases import WalEvidenceCases

class ActualGatewayChainTests(GatewayExecutionTests):
    def test_recovery_checkpoint_atomically_replaces_while_previous_reader_is_open(self):
        from app import gateway_recovery
        state = {"pending": {"requestId": "first"}}
        row = {"gatewayExecution": state}
        gateway_recovery.checkpoint(self.replay, row)
        path = gateway_recovery._path(self.replay)
        with open(path, "rb", opener=gateway_recovery._checkpoint_fd) as reader:
            previous = path.read_bytes()
            state["pending"]["requestId"] = "next"
            gateway_recovery.checkpoint(self.replay, row)
            current = gateway_recovery.load(self.replay)
            self.assertEqual("next", current["gatewayExecution"]["pending"]["requestId"])
            self.assertEqual(reader.read(), previous)
        self.assertEqual(list(path.parent.iterdir()), [path])

    @unittest.skipUnless(os.name == "nt", "Windows exclusive delete sharing")
    def test_exclusive_windows_reader_blocks_publication_and_preserves_prior_proof(self):
        from app import gateway_recovery
        row = {"gatewayExecution": {"pending": {"requestId": "before"}}}
        gateway_recovery.checkpoint(self.replay, row)
        path = gateway_recovery._path(self.replay)
        with path.open("rb") as reader:
            before = reader.read()
            row["gatewayExecution"]["pending"]["requestId"] = "after"
            with self.assertRaises(PermissionError):
                gateway_recovery.checkpoint(self.replay, row)
        self.assertEqual(before, path.read_bytes())
        self.assertEqual(list(path.parent.iterdir()), [path])
        self.assertEqual(gateway_recovery.load(self.replay)["gatewayExecution"]["pending"]["requestId"], "before")

    async def asyncSetUp(self):
        await super().asyncSetUp()
        gate = MutationGate(lambda: self.session["source"])
        self.provider_calls = []
        self.provider_rejection = None
        self.provider_rejection_code = "fixture_rejected"
        self.collision_fixture = False
        self.collision_event = None
        self.raw_sensor_fixture = False
        self.sensor_capability = False
        self.sensor_evidence = []
        self.sensor_receipt_mutation = None
        self.service = ExecutionService(lambda: copy.deepcopy(self.session), isolated_provider(self, gate), gate, enabled=True)
        self.gate = gate
        application = FastAPI()
        @application.get("/api/engine/session")
        async def session(): return copy.deepcopy(self.session)
        self.key = "isolated-fixture-execution-key-0123456789abcdef"
        application.include_router(create_engine_execution_router(self.service, execution_key=self.key, enabled=True))
        self.wire = AsgiWire(application)
        self.stack.enter_context(patch("asyncio.open_connection", side_effect=self.wire.open))
        self.stack.enter_context(patch.dict("os.environ", {"AW_HIL_CARLA_EXECUTION_KEY": self.key}))
        self.client.timeout = 1.0

    async def test_chain_actual_controller_kernel_manager_confirm_and_release(self):
        record = await self.initialized()
        self.assertEqual(record["state"], "READY")
        self.assertEqual(self.service.kernel.snapshot()["lease"]["phase"], "READY")
        with self.assertRaises(MutationDenied):
            with self.gate.legacy(): pass
        await self.manager.start_run({})
        await self.manager.gateway_action("advance", {"control": {"throttle": .1, "steer": -.1, "brake": 0}})
        await self.manager.pause_run()
        await self.manager.step_once()
        await self.manager.resume_run()
        self.session["clock"]["ageMs"] = 9000  # stale telemetry still permits identity-bound stop
        await self.manager.stop_run()
        self.session["clock"]["ageMs"] = 0
        await self.manager.release_gateway(record["id"])
        self.assertEqual(self.provider_calls, ["initialize", "start", "advance", "pause", "step", "resume", "stop"])
        self.assertIsNone(self.service.kernel.snapshot()["lease"])
        with self.gate.legacy(): pass
        self.assertEqual(record["state"], "STOPPED")
        self.assertAlmostEqual(record["gatewayExecution"]["clock"]["simulationTime"], 5.2)
        self.assertIsNone(self.manager._active_gateway_loop())
        self.assertFalse(record["executionReady"])












































































    async def test_chain_native_provider_default_collector_rejects_unproven_scene_before_writes(self):
        # Use the actual production provider and its actual default collector;
        # deliberately do not inject a matching fictional preparation profile.
        world, ego = World(), Ego()
        self.session["source"].update(worldId=str(world.id), egoId=ego.id, cameraId=None)
        self.session["sensors"] = []
        self.session["clock"].update(frame=world.frame, simulationTime=world.sim, ageMs=0)
        gate = MutationGate(lambda: {key: copy.deepcopy(self.session[key]) for key in ("gatewayId", "source", "sensors")})
        service = None
        provider = CarlaRuntimeProvider(lambda: {"world": world, "ego": ego, "sensors": {}},
            lambda: copy.deepcopy(self.session), gate, lambda: service.read_ticket(),
            control_factory=lambda **values: values)
        service = ExecutionService(lambda: copy.deepcopy(self.session), provider, gate, enabled=True)
        application = FastAPI()
        @application.get("/api/engine/session")
        async def read_session(): return copy.deepcopy(self.session)
        application.include_router(create_engine_execution_router(service, execution_key=self.key, enabled=True))
        native_wire = AsgiWire(application)
        with patch("asyncio.open_connection", side_effect=native_wire.open):
            record = await self.candidate()
            with self.assertRaises(HTTPException) as error:
                await self.manager.gateway_action("initialize")
        self.assertIn("scene_preparation_failed", str(error.exception.detail))
        self.assertEqual(record["state"], "FAILED")
        self.assertFalse(record.get("gatewayOutcomeUnknown", False))
        self.assertEqual(service.kernel.snapshot()["lease"]["phase"], "LEASED")
        self.assertEqual(world.applied, [])
        self.assertEqual(world.ticks, 0)
        self.assertEqual(ego.controls, [])
        self.assertFalse(provider.has_active_settings)
        self.assertIsNone(record["runId"])

    async def test_chain_frozen_frame_age_does_not_block_initialized_external_step_or_release(self):
        record = await self.initialized()
        self.session["clock"]["ageMs"] = 9000
        await self.manager.start_run({})
        await self.manager.pause_run()
        await self.manager.step_once()
        await self.manager.resume_run()
        await self.manager.gateway_action("advance", {})
        await self.manager.stop_run()
        await self.manager.release_gateway(record["id"])
        self.assertEqual(record["state"], "STOPPED")
        self.assertIsNone(self.service.kernel.snapshot()["lease"])
        lease_posts = [body for method, path, body in self.wire.calls if method == "POST" and path.endswith(("/lease", "/lease/renew"))]
        self.assertTrue(lease_posts)
        self.assertTrue(all(body["ttl"] == 30.0 for body in lease_posts))
        self.assertEqual(self.provider_calls, ["initialize", "start", "pause", "step", "resume", "advance", "stop"])

    async def test_chain_lost_stop_response_reconciles_and_releases_with_frozen_clock(self):
        record = await self.initialized()
        await self.manager.start_run({})
        self.session["clock"]["ageMs"] = 9000
        self.wire.lose = "/api/engine/execution/command"
        with self.assertRaises(HTTPException): await self.manager.stop_run()
        posts = len([row for row in self.wire.calls if row[0] == "POST"])
        self.assertTrue(record["gatewayOutcomeUnknown"])
        self.assertEqual(self.provider_calls.count("stop"), 1)
        await self.manager.reconcile_gateway(record["id"])
        self.assertEqual(record["state"], "STOPPED")
        self.assertEqual(posts, len([row for row in self.wire.calls if row[0] == "POST"]))
        await self.manager.release_gateway(record["id"])
        self.assertIsNone(record["gatewayExecution"]["lease"])

    async def test_raw_archive_is_published_from_reconciled_stop_even_without_ego_checkpoint(self):
        self.raw_sensor_fixture = True
        record = await self.initialized()
        await self.manager.start_run({})
        await self.manager.gateway_action("advance", {})
        self.wire.lose = "/api/engine/execution/command"
        with self.assertRaises(HTTPException):
            await self.manager.stop_run()
        self.replay.save.assert_not_called()
        await self.manager.reconcile_gateway(record["id"])
        self.assertEqual(record["state"], "STOPPED")
        self.assertEqual(self.provider_calls.count("stop"), 1)
        self.auto_evaluate.assert_awaited_once()
        page = (await main.get_replay(record["runId"], fromFrame=0, toFrame=0))["data"]
        self.assertEqual(page["frames"], [])
        self.assertEqual(page["gaps"][0]["fromFrameId"], page["gaps"][0]["toFrameId"])
        self.assertEqual(page["recording"]["rawSensorArchive"], record["rawSensorArchive"])
        self.assertEqual(page["recording"]["rawSensorArchive"]["sensors"][0]["sampleCount"], 1)
        self.assertTrue(page["recording"]["rawSensors"])

    async def test_chain_new_initialize_still_rejects_stale_clock_before_acquiring(self):
        record = await self.candidate()
        self.session["clock"]["ageMs"] = 9000
        with self.assertRaises(HTTPException): await self.manager.gateway_action("initialize")
        self.assertEqual(record["state"], "CREATED")
        self.assertFalse(any(method == "POST" for method, _, _ in self.wire.calls))

    async def test_chain_full_admission_ledger_does_not_block_reserved_stop_and_release(self):
        self.service._capacity = 3  # acquire + one renewal fill normal slots
        record = await self.initialized()
        await self.manager.start_run({})
        self.assertEqual(self.service.status()["requestCount"], 2)
        renewals = len([row for row in self.wire.calls if row[1].endswith("/lease/renew")])
        await self.manager.stop_run()
        self.assertEqual(record["state"], "STOPPED")
        self.assertEqual(self.provider_calls, ["initialize", "start", "stop"])
        self.assertEqual(renewals, len([row for row in self.wire.calls if row[1].endswith("/lease/renew")]))
        self.assertFalse(record["gatewayOutcomeUnknown"])
        await self.manager.release_gateway(record["id"])
        self.assertEqual(self.service.status()["requestCount"], 3)
        self.assertIsNone(self.service.kernel.snapshot()["lease"])


# Fixture consumers inspect this concrete class's own cases to avoid collecting
# them again in subclasses. Preserve that contract while cases have one source.
for _cases in (LeaseRecoveryCases, SensorExecutionCases, WalEvidenceCases):
    for _name, _method in vars(_cases).items():
        if not _name.startswith('__'):
            setattr(ActualGatewayChainTests, _name, _method)
for _name in list(vars(GatewayExecutionTests)):
    if _name.startswith("test_"):
        setattr(ActualGatewayChainTests, _name, None)
