"""Actual PID baseline/provider/kernel/gate cycle using isolated native getters."""
from __future__ import annotations

from copy import deepcopy
from types import SimpleNamespace as NS
import unittest
import uuid
import time

from backend.application.runtime.execution_service import ExecutionService
from backend.application.runtime.pid_baseline import CarlaPIDBaseline
from backend.application.runtime.native_scene import _hash
from backend import test_native_scene as native_fixture


def make_chain(brake_plugin_factory=None):
    fixture = native_fixture.NativeSceneTests()
    fixture.setUp()
    target = NS(transform=NS(location=NS(x=10., y=25., z=1.)), road_id=8, lane_id=-1)
    waypoint = NS(next=lambda distance: [target], transform=NS(rotation=NS(yaw=90.)))
    fixture.world.get_map = lambda: NS(name="/Game/Carla/Maps/Town10HD_Opt",
        to_opendrive=lambda: "<OpenDRIVE/>",
        get_waypoint=lambda location, **kwargs: waypoint)
    fixture.world.get_actors = lambda: []
    fixture.ego.is_at_traffic_light = lambda: False
    def controller_factory(ego, **settings):
        return NS(run_step=lambda speed, waypoint: NS(throttle=.2, steer=.01, brake=0.))
    holder = {}
    def session():
        value = deepcopy(fixture.session)
        value["clock"] = {"frame": fixture.world.frame, "simulationTime": fixture.world.sim, "ageMs": 5.}
        return value
    from backend.application.runtime.carla_runtime_provider import CarlaRuntimeProvider
    provider = CarlaRuntimeProvider(lambda: fixture.runtime, session, fixture.gate,
        lambda: holder["service"].read_ticket(), control_factory=lambda **values: NS(**values),
        baseline_factory=lambda world, ego, algorithm: CarlaPIDBaseline(world, ego, algorithm,
            controller_factory=controller_factory,
            brake_plugin=brake_plugin_factory(algorithm) if brake_plugin_factory else None))
    service = ExecutionService(session, provider, fixture.gate, enabled=True)
    holder["service"] = service
    return fixture, service, provider, session


class PIDBaselineChainTests(unittest.IsolatedAsyncioTestCase):
    async def test_capture_initialize_real_baseline_steps_and_restore_through_service_kernel_gate(self):
        fixture, service, provider, read_session = make_chain()
        identity = {key: read_session()[key] for key in ("gatewayId", "source", "sensors")}
        scene = service.capture({"sceneId": str(uuid.uuid4()), "name": "Actual baseline chain", "expectedGateway": identity})["snapshot"]
        algorithm = {"id": "baseline", "version": 1, "type": "control", "protocol": "none",
            "params": {"runtime": "carla-pid-baseline/v1", "targetSpeedKmh": 5., "lookaheadM": 4., "maxSteps": 3}}
        binding = {"runRecordId": "platform-record", "runId": "platform-run", "scenarioVersionId": "native-version",
            "sceneSnapshotHash": _hash(scene), "algorithmVersionId": "baseline@v1", "algorithmSnapshotHash": _hash(algorithm),
            **identity}
        claim = service.lease({"requestId": str(uuid.uuid4()), "binding": binding, "ttl": 30.})
        self.assertEqual(claim["status"], "succeeded")
        lease = claim["lease"]
        async def command(action, payload=None):
            state = service.status()["lease"]["phase"]
            return await service.command({"commandId": str(uuid.uuid4()), "leaseId": lease["leaseId"], "fence": lease["fence"],
                "binding": binding, "action": action, "expectedState": state, "deadlineAt": time.time() + 2., "payload": payload or {}})
        initialized = await command("initialize", {"mode": "bind-existing", "snapshot": scene, "snapshotHash": _hash(scene),
            "algorithmSnapshot": algorithm, "controlPolicy": "external-step"})
        self.assertEqual(initialized["status"], "succeeded", initialized)
        self.assertEqual((await command("start"))["status"], "succeeded")
        previous_frame = fixture.world.frame
        previous_sim = fixture.world.sim
        for index in range(3):
            step = await command("advance")
            self.assertEqual(step["status"], "succeeded", step)
            evidence = step["result"]["algorithmStep"]
            self.assertEqual(evidence["observation"]["frame"], previous_frame + index)
            self.assertEqual(evidence["control"]["throttle"], .2)
            self.assertEqual(step["result"]["frame"], previous_frame + index + 1)
            self.assertAlmostEqual(step["result"]["simulationTime"], previous_sim + (index + 1) * .05)
        refused = await command("advance")
        self.assertEqual((refused["status"], refused["code"]), ("rejected", "baseline_step_limit"))
        stopped = await command("stop")
        self.assertEqual(stopped["status"], "succeeded")
        self.assertEqual(fixture.world.ticks, 3)
        self.assertEqual(len(fixture.ego.controls), 4)  # Three computed commands plus explicit stop brake.
        self.assertEqual(fixture.ego.controls[-1].brake, 1.)
        self.assertFalse(fixture.world.settings.synchronous_mode)
        self.assertFalse(provider.has_active_settings)
        release = service.release({"requestId": str(uuid.uuid4()), "leaseId": lease["leaseId"], "fence": lease["fence"]})
        self.assertEqual(release["status"], "succeeded")
        self.assertFalse(fixture.gate.snapshot()["owned"])


if __name__ == "__main__":
    unittest.main()
