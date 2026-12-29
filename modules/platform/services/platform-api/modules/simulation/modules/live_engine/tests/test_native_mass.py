"""In-process management → real HTTP parser/lease/provider → isolated fake native actors."""

# Tests and fixtures use their owning module; subprocesses retain the platform
# source root so deployment checks do not select a different data root.
from pathlib import Path as _ModulePath
import sys as _module_sys
_REPOSITORY_ROOT = next(parent for parent in _ModulePath(__file__).resolve().parents if (parent / 'modules/platform/services/platform-api/run.sh').is_file())
_PLATFORM_ROOT = _REPOSITORY_ROOT / "modules/platform/services/platform-api"
for _search in (_REPOSITORY_ROOT, _REPOSITORY_ROOT / "modules/platform/services/platform-api"):
    if str(_search) not in _module_sys.path:
        _module_sys.path.insert(0, str(_search))


import sys as _sys
from pathlib import Path as _Path
_ROOT = _REPOSITORY_ROOT
_sys.path.extend([str(_ROOT / 'modules/simulation/services/simulation-service'), str(_ROOT / 'modules/simulation/services/simulation-service/tests'), str(_ROOT / 'modules/simulation/services/simulation-service/tools')])
from copy import deepcopy
from types import SimpleNamespace as NS
import unittest
from unittest.mock import patch

from fastapi import HTTPException

from app import main, simulation_snapshot
from app.execution_preflight import content_hash
from app.engine_gateway import GatewayOutcomeUnknown
from app.gateway_execution import GatewayExecutionAdapter
from app.carla_run_archive import recover_carla_archives
from app.dynamics_evidence import validate_replay_dynamics
from app.replay_store import JsonFileReplayStore
import modules.platform.modules.tasks.tests.test_simulation_snapshot as fixtures
import modules.simulation.modules.live_engine.tests.test_gateway_execution_chain as chain
import importlib.util as _ilu
def _load_fixture(name):
    _spec = _ilu.spec_from_file_location(name, _ROOT / 'modules/simulation/services/simulation-service/tests' / (name.removeprefix('sim_') + '.py'))
    _mod = _ilu.module_from_spec(_spec); _spec.loader.exec_module(_mod); return _mod
_nm = _load_fixture('sim_test_native_mass'); MassActor, mass_resource = _nm.MassActor, _nm.mass_resource
_nd = _load_fixture('sim_test_native_dynamics'); FULL_PARAMS, ProviderDynamicsActor, v2_resource = _nd.FULL_PARAMS, _nd.ProviderDynamicsActor, _nd.v2_resource


class MassAdmissionTests(unittest.TestCase):
    def test_v2_validation_and_history_preserve_legacy_profile(self):
        config = v2_resource(deepcopy(FULL_PARAMS))["value"]
        self.assertEqual(main._validate_resource_config("vehicle", config), [])
        record = {"version": 2, "config": config, "history": [
            {"version": 1, "config": mass_resource()["value"]}]}
        main._verify_stored_vehicle(record)
        self.assertFalse(record["capabilities"]["nativePhysics"]["applied"])
        for invalid in ({}, {"massKg": True}, {"massKg": 10**500}, {"centerOfMassM": {"z": 6}},
                        {"wheels": [{"position": "FL", "springRate": 1, "radiusM": .3}]},
                        {"wheels": [{"position": "FR", "absEnabled": 0}]},
                        {"wheels": [{"position": "FL", "radiusM": .3}] * 2},
                        {"torqueCurve": [[1000, 2], [1000, 3]]}, {"roadMu": .5}, {"wheelbaseM": 3}):
            with self.subTest(invalid=invalid):
                self.assertTrue(main._validate_resource_config("vehicle", v2_resource(invalid)["value"]))

    def test_supported_mass_contract_and_mixed_parameters(self):
        valid = mass_resource()["value"]
        self.assertEqual(main._validate_resource_config("vehicle", valid), [])
        suv = mass_resource("nissan-patrol", "vehicle.nissan.patrol")["value"]
        self.assertEqual(main._validate_resource_config("vehicle", suv), [])
        for invalid in ({"massKg": True}, {"massKg": -1}, {"massKg": 10001}, {"massKg": float("nan")},
                        {"source": ""}, {"source": "bad\n"}, {"wheelbaseM": 3}, {"blueprintId": "other"}):
            bad = deepcopy(valid)
            bad["nativePhysics"].update(invalid)
            with self.assertRaises(ValueError):
                simulation_snapshot.validate_native_mass(bad)
        with self.assertRaises(ValueError):
            simulation_snapshot.validate_native_mass({**valid, "dynamics": {}})

    def test_missing_or_corrupt_native_receipts_are_uncertain(self):
        resource = mass_resource()
        record = {"executionBinding": {"scene": {"snapshot": {"ego": {"physics": {"massKg": 1500.}}}}}}
        receipt = {"resourceId": resource["id"], "resourceVersion": resource["version"],
                   "resourceSha256": resource["sha256"], "blueprintId": "vehicle.tesla.model3", "state": "applied",
                   "beforeMassKg": 1500., "targetMassKg": 1630., "readbackMassKg": 1630., "driftDetected": False,
                   "preparationFrames": [{"frame": i, "simulationTime": i * .05, "readbackMassKg": 1630.} for i in (1, 2)]}
        GatewayExecutionAdapter._verify_mass_receipt(record, resource, receipt, "applied")
        for invalid in (None, {}, {**receipt, "resourceId": "other"}, {**receipt, "resourceVersion": True},
                        {**receipt, "driftDetected": True}, {**receipt, "readbackMassKg": 1629.},
                        {**receipt, "preparationFrames": []}, {**receipt, "preparationFrames": [
                          receipt["preparationFrames"][0], {**receipt["preparationFrames"][1], "simulationTime": .12}]}):
            with self.assertRaises(GatewayOutcomeUnknown):
                GatewayExecutionAdapter._verify_mass_receipt(record, resource, invalid, "applied")


class MassChainTests(fixtures.SimulationSnapshotTests):
    actor_class = MassActor

    async def asyncSetUp(self):
        await super().asyncSetUp()
        world = self.world = chain.World()
        world.get_map = lambda: NS(name="Town", to_opendrive=lambda: "<OpenDRIVE/>")
        ego = self.ego = self.actor_class(world)
        self.session["source"].update(worldId=str(world.id), egoId=ego.id, cameraId=None)
        self.session["sensors"] = []
        self.session["clock"].update(frame=world.frame, simulationTime=world.sim, ageMs=0)
        self.algorithm.update(params={"gain": .5}, protocol="http", type="control",
                              contract={"input": {"ego": {"type": "object"}}, "output": {"control": {"type": "object"}}})
        gate = chain.MutationGate(lambda: {key: deepcopy(self.session[key]) for key in ("gatewayId", "source", "sensors")})
        provider = chain.CarlaRuntimeProvider(lambda: {"world": world, "ego": ego, "sensors": {}},
            lambda: deepcopy(self.session), gate, lambda: self.service.read_ticket(), control_factory=lambda **values: values)
        self.service = chain.ExecutionService(lambda: deepcopy(self.session), provider, gate, enabled=True)
        self.version["snapshot"] = provider.capture_scene("6b12e73f-5c3d-4c7a-b066-abcc5740c531", "Mass fixture")["snapshot"]
        application = chain.FastAPI()

        @application.get("/api/engine/session")
        async def read_session():
            return deepcopy(self.session)

        application.include_router(chain.create_engine_execution_router(self.service, execution_key=self.key, enabled=True))
        self.wire = chain.AsgiWire(application)
        self.stack.enter_context(patch("asyncio.open_connection", side_effect=self.wire.open))
        row = mass_resource()
        self.ref = {"id": row["id"], "version": row["version"], "type": "vehicle"}
        self.resource = {**self.ref, "config": row["value"], "history": []}
        self.stack.enter_context(patch.dict(main.resources, {row["id"]: self.resource}))

    async def test_frozen_mass_reaches_owned_actor_and_stop_receipt(self):
        task_id = await self.create_task(versions=[self.ref])
        self.resource["config"]["nativePhysics"]["massKg"] = 1990.
        record = await self.create_bound(task_id)
        await self.manager.gateway_action("initialize")
        state = record["gatewayExecution"]
        self.assertEqual(state["lease"]["binding"]["dynamicsResourceHash"], content_hash(mass_resource()))
        self.assertEqual(state["dynamicsReceipts"]["initialize"]["readbackMassKg"], 1630.)
        self.assertEqual(self.world.ticks, 2)
        await self.manager.start_run({})
        await self.manager.gateway_action("advance")
        await self.manager.stop_run()
        self.assertEqual(state["dynamicsReceipts"]["stop"]["readbackMassKg"], 1500.)
        self.assertEqual(self.world.ticks, 5)
        self.assertEqual(self.ego.writes, [1630., 1500.])
        audit = self.replay.load(record["runId"])["recording"]
        self.assertEqual(audit["dynamicsReceipts"], state["dynamicsReceipts"])
        self.assertEqual(audit["start"]["frame"], 102)
        self.assertEqual(audit["end"]["frame"], 103)
        self.assertEqual(audit["observedFrames"], 1)
        pending = {"action": "stop", "command": {"commandId": state["lastReceipt"]["commandId"]}}
        invalid = deepcopy(state["lastReceipt"])
        for row in invalid["result"]["dynamicsReceipt"]["preparationFrames"]:
            row["frame"] += 1
        with self.assertRaises(GatewayOutcomeUnknown):
            self.manager._gateway_adapter()._receipt(invalid, record, pending)
        await self.manager.release_gateway(record["id"])

    async def test_rolled_back_initialization_retains_auditable_rejection(self):
        self.ego.fail.add(1)
        record = await self.create_bound(await self.create_task(versions=[self.ref]))
        with self.assertRaises(HTTPException) as rejection:
            await self.manager.gateway_action("initialize")
        self.assertIn("dynamics_apply_rolled_back", rejection.exception.detail)
        self.assertEqual(record["state"], "FAILED")
        self.assertEqual(record["gatewayExecution"]["dynamicsReceipts"]["initialize"]["state"], "rolled-back")
        self.assertEqual(self.ego.writes, [1630., 1500.])
        self.assertEqual(self.service.kernel.snapshot()["lease"]["phase"], "LEASED")
        await self.manager.release_gateway(record["id"])

    async def test_immediate_stop_preserves_mass_evidence_without_business_frames_after_restart(self):
        record = await self.create_bound(await self.create_task(versions=[self.ref]))
        await self.manager.gateway_action("initialize")
        await self.manager.start_run({})
        # Losing publication must leave the stop marker recoverable even with no frame files.
        with patch("app.carla_run_archive._publish", side_effect=OSError("isolated publication failure")), \
                self.assertLogs("app.main", level="WARNING"):
            await self.manager.stop_run()
        await self.manager.release_gateway(record["id"])
        restarted = JsonFileReplayStore(self.replay.directory)
        recover_carla_archives(restarted)
        replay = restarted.load(record["runId"])
        self.assertEqual(replay["frameCount"], 0)
        self.assertEqual(replay["frames"], [])
        audit = replay["recording"]
        self.assertEqual(audit["start"], audit["end"])
        self.assertEqual(audit["observedFrames"], 0)
        self.assertEqual(audit["dynamicsReceipts"], record["gatewayExecution"]["dynamicsReceipts"])
        self.assertEqual(self.world.ticks, 4)
        self.assertEqual(self.ego.mass, 1500.)

    async def test_unknown_restore_retains_lock_without_resending(self):
        self.ego.fail.add(1)
        self.ego.ignore.add(2)
        record = await self.create_bound(await self.create_task(versions=[self.ref]))
        with self.assertRaises(HTTPException):
            await self.manager.gateway_action("initialize")
        self.assertTrue(record["gatewayOutcomeUnknown"])
        self.assertEqual(self.service.kernel.snapshot()["lease"]["phase"], "UNKNOWN")
        with self.assertRaises(HTTPException):
            await self.manager.reconcile_gateway(record["id"])
        self.assertEqual(self.ego.writes, [1630., 1500.])

    async def test_wrong_blueprint_rejected_before_lease(self):
        self.resource["config"] = mass_resource("nissan-patrol", "vehicle.nissan.patrol")["value"]
        report = await self.preflight(await self.create_task(versions=[self.ref]))
        self.assertFalse(self.checks(report)["simulation_snapshot"]["passed"])
        self.assertFalse(self.ego.writes)
        self.assertIsNone(self.service.kernel.snapshot()["lease"])


for _name in vars(fixtures.SimulationSnapshotTests):
    if _name.startswith("test_"):
        setattr(MassChainTests, _name, None)


class NativeDynamicsChainTests(MassChainTests):
    actor_class = ProviderDynamicsActor

    async def bind_params(self, params):
        self.resource["config"] = v2_resource(params)["value"]
        return await self.create_bound(await self.create_task(versions=[self.ref]))

    async def test_v2_all_fields_frozen_through_http_lease_tick_stop_archive_and_replay(self):
        params = deepcopy(FULL_PARAMS)
        params["centerOfMassM"] = {"z": .17}
        params["wheels"].reverse()
        record = await self.bind_params(params)
        params["massKg"] = 2000  # live catalogue changes must not reach the bound actor
        await self.manager.gateway_action("initialize")
        state = record["gatewayExecution"]
        applied = state["dynamicsReceipts"]["initialize"]
        self.assertEqual(applied["readbackParams"]["massKg"], 1630)
        self.assertEqual(applied["readbackParams"]["centerOfMassM"], {"x": .1, "y": 0, "z": .17})
        self.assertEqual(applied["beforeParams"]["centerOfMassM"]["z"], .05)
        self.assertEqual(self.ego.store.wheels[0].max_brake_torque, 1800)
        await self.manager.start_run({})
        await self.manager.gateway_action("advance")
        await self.manager.stop_run()
        restored = state["dynamicsReceipts"]["stop"]
        self.assertEqual(restored["readbackParams"], applied["beforeParams"])
        self.assertEqual(self.ego.store.wheels[0].max_brake_torque, 1500)
        self.assertEqual(self.world.ticks, 5)
        await self.manager.release_gateway(record["id"])
        replay = JsonFileReplayStore(self.replay.directory).load(record["runId"])
        validate_replay_dynamics(replay)
        self.assertEqual(replay["recording"]["dynamicsReceipts"], state["dynamicsReceipts"])
        for name, corrupt in (
            ("initialize", lambda r: r.pop("beforeParams")),
            ("initialize", lambda r: r["paramsApplied"].pop()),
            ("initialize", lambda r: r["readbackParams"]["centerOfMassM"].update(x=.2)),
            ("initialize", lambda r: r["readbackParams"]["wheels"][0].update(absEnabled=0)),
            ("initialize", lambda r: r["readbackParams"].update(finalRatio=4.1)),
            ("stop", lambda r: r["beforeParams"].update(dragCoefficient=.6)),
            ("stop", lambda r: r["readbackParams"]["wheels"][0].update(radiusM=.3)),
            ("stop", lambda r: r.update(dynamicsSchemaVersion="aw-hil.native-mass/1")),
        ):
            damaged = deepcopy(replay)
            receipt = damaged["recording"]["dynamicsReceipts"][name]
            corrupt(receipt)
            with self.assertRaises(ValueError):
                validate_replay_dynamics(damaged)
            with self.assertRaises(GatewayOutcomeUnknown):
                GatewayExecutionAdapter._verify_mass_receipt(record, state["dynamicsResource"], receipt,
                                                              receipt["state"])

    async def test_v2_unavailable_field_rejects_without_write_or_ambiguous_outcome(self):
        del self.ego.store.wheels[1].abs_enabled
        record = await self.bind_params({"wheels": [{"position": "FR", "absEnabled": False}]})
        with self.assertRaises(HTTPException) as rejection:
            await self.manager.gateway_action("initialize")
        self.assertIn("dynamics_apply_rolled_back", rejection.exception.detail)
        self.assertFalse(self.ego.writes)
        self.assertFalse(self.world.settings.synchronous_mode)
        rolled = record["gatewayExecution"]["dynamicsReceipts"]["initialize"]
        self.assertEqual(rolled["paramsApplied"], [])
        self.assertEqual(rolled["preparationFrames"], [])
        await self.manager.release_gateway(record["id"])

    async def test_v2_no_mass_override_checks_non_mass_drift_and_restoration(self):
        record = await self.bind_params({"dragCoefficient": .36})
        await self.manager.gateway_action("initialize")
        await self.manager.start_run({})
        self.ego.store.drag_coefficient = .45
        before = self.world.ticks
        with self.assertRaises(HTTPException) as rejection:
            await self.manager.gateway_action("advance")
        self.assertIn("dynamics_drift", rejection.exception.detail)
        self.assertEqual(self.world.ticks, before)
        await self.manager.stop_run()
        restored = record["gatewayExecution"]["dynamicsReceipts"]["stop"]
        self.assertTrue(restored["driftDetected"])
        self.assertEqual(restored["readbackParams"], {"dragCoefficient": .3})
        self.assertEqual(restored["readbackMassKg"], 1500.)
        await self.manager.release_gateway(record["id"])


for _name in vars(MassChainTests):
    if _name.startswith("test_"):
        setattr(NativeDynamicsChainTests, _name, None)
