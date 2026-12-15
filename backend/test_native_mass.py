"""Native settings writes end at isolated fake actors. No CARLA client or bootstrap."""
from types import SimpleNamespace as NS
import unittest

from backend.application.runtime.execution_kernel import ExecutionError, ExecutionNotApplied, ExecutionRolledBack
from backend.application.runtime.native_scene import _hash
from backend import test_native_scene as fixtures


def mass_resource(model="tesla-model3", blueprint="vehicle.tesla.model3", mass=1630.):
    config = {"model": model, "nativePhysics": {"schemaVersion": "aw-hil.native-mass/1",
              "blueprintId": blueprint, "massKg": mass, "source": "isolated fixture"}}
    return {"kind": "vehicle", "id": "mass-1", "version": 2, "value": config, "sha256": _hash(config)}


class MassActor(fixtures.Ego):
    def __init__(self, world):
        super().__init__()
        self.world = world
        self.mass = 1500.
        self.writes = []
        self.ignore = set()
        self.fail = set()

    def get_physics_control(self):
        return NS(mass=self.mass, untouched=42)

    def apply_physics_control(self, value):
        if not self.world.settings.synchronous_mode or value.untouched != 42:
            raise AssertionError("invalid write")
        self.writes.append(value.mass)
        if len(self.writes) not in self.ignore:
            self.mass = value.mass
        if len(self.writes) in self.fail:
            raise RuntimeError("isolated SDK write failed after delivery")


class NativeMassTests(unittest.TestCase):
    def setUp(self):
        env = self.env = fixtures.NativeSceneTests()
        env.setUp()
        self.world = env.world
        self.world.get_map = lambda: NS(name="Native", to_opendrive=lambda: "<OpenDRIVE/>")
        self.ego = env.ego = env.runtime["ego"] = MassActor(self.world)
        for actor in env.runtime["sensors"].values():
            actor.parent = self.ego
        self.row = mass_resource()

    def initialize(self, digest=None):
        env = self.env
        snapshot = env.captured()["snapshot"]
        env.binding = {**env.bound(snapshot), "dynamicsResourceHash": digest or _hash(self.row)}
        env.ticket = env.gate.claim("native-platform-record")
        payload = {"mode": "bind-existing", "snapshot": snapshot, "snapshotHash": env.binding["sceneSnapshotHash"],
                   "algorithmSnapshot": env.algorithm, "controlPolicy": "external-step", "dynamicsResource": self.row,
                   "dynamicsPreparation": "owned-braked-frames/v1"}
        return env.provider.execute(binding=env.binding, action="initialize", payload=payload, guard=lambda: None)

    def test_owned_apply_and_restore_account_for_every_braked_preparation_frame(self):
        self.ego.type_id = "vehicle.nissan.patrol"
        self.row = mass_resource("nissan-patrol", self.ego.type_id)
        result = self.initialize()
        self.assertEqual(result["dynamicsReceipt"]["state"], "applied")
        self.assertEqual(result["dynamicsReceipt"]["readbackMassKg"], 1630.)
        self.assertEqual(self.world.ticks, 2)
        self.assertEqual([row["frame"] for row in result["dynamicsReceipt"]["preparationFrames"]], [101, 102])
        self.assertEqual(result["frame"], 102)
        self.env.action("start")
        self.env.action("advance")
        stopped = self.env.action("stop")
        restored = stopped["dynamicsReceipt"]
        self.assertEqual(stopped["frame"], 103)
        self.assertEqual([row["frame"] for row in restored["preparationFrames"]], [104, 105])
        self.assertEqual(restored["state"], "restored")
        self.assertEqual(restored["readbackMassKg"], 1500.)
        self.assertFalse(restored["driftDetected"])
        self.assertEqual(self.ego.writes, [1630., 1500.])
        self.assertEqual(self.world.ticks, 5)
        self.assertTrue(all(control.brake == 1. and control.throttle == 0. for control in self.ego.controls))
        self.assertFalse(self.world.settings.synchronous_mode)

    def test_digest_mismatch_refuses_world_mutations(self):
        with self.assertRaises(ExecutionNotApplied):
            self.initialize("0" * 64)
        self.assertFalse(self.world.applied)
        self.assertFalse(self.ego.writes)

    def test_wrong_actor_refuses_world_mutations(self):
        self.ego.type_id = "vehicle.nissan.patrol"
        with self.assertRaises(ExecutionNotApplied):
            self.initialize()
        self.assertFalse(self.world.applied)
        self.assertFalse(self.ego.writes)

    def test_foreign_change_blocks_advance_and_is_restored_by_stop(self):
        self.initialize()
        self.env.action("start")
        self.ego.mass = 900.
        with self.assertRaisesRegex(ExecutionNotApplied, "drift"):
            self.env.action("advance")
        self.ego.mass = 1630.
        with self.assertRaisesRegex(ExecutionNotApplied, "drift"):
            self.env.action("advance")
        self.assertTrue(self.env.action("stop")["dynamicsReceipt"]["driftDetected"])
        self.assertEqual(self.world.ticks, 4)
        self.assertEqual(self.ego.mass, 1500.)

    def test_delivered_sdk_exception_uses_one_compensating_write(self):
        self.ego.fail.add(1)
        with self.assertRaises(ExecutionRolledBack) as rejected:
            self.initialize()
        self.assertEqual(rejected.exception.receipt["state"], "rolled-back")
        self.assertEqual(self.ego.writes, [1630., 1500.])
        self.assertFalse(self.env.provider.has_active_settings)
        self.assertFalse(self.world.settings.synchronous_mode)
        self.assertEqual(self.world.ticks, 2)

    def test_missing_readback_refuses_start_and_restores_world(self):
        self.ego.ignore.add(1)
        with self.assertRaises(ExecutionRolledBack):
            self.initialize()
        self.assertEqual(self.ego.writes, [1630., 1500.])
        self.assertFalse(self.world.settings.synchronous_mode)

    def test_unconfirmed_restore_keeps_ownership_unknown(self):
        self.ego.fail.add(1)
        self.ego.ignore.add(2)
        with self.assertRaises(ExecutionError) as failure:
            self.initialize()
        self.assertEqual(failure.exception.code, "dynamics_restore_unconfirmed")
        self.assertTrue(self.env.provider.has_active_settings)
        self.assertEqual(self.env.provider._phase, "UNKNOWN")
        self.assertTrue(self.world.settings.synchronous_mode)

    def test_stop_cannot_report_success_when_restore_does_not_match(self):
        self.initialize()
        self.ego.ignore.add(2)
        with self.assertRaises(ExecutionError) as failure:
            self.env.action("stop")
        self.assertEqual(failure.exception.code, "dynamics_restore_unconfirmed")
        self.assertEqual(self.env.provider._phase, "UNKNOWN")
        self.assertTrue(self.world.settings.synchronous_mode)
