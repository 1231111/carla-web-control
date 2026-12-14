"""Offline fixture tests for disposable vehicle settings. No network or production writes."""
from copy import deepcopy
import json
from types import SimpleNamespace as NS
import unittest

from scripts import dynamics_physics as physics
from app.vehicle_physics import SCHEMA, seal_profile


def control():
    return NS(mass=1800., center_of_mass=NS(x=0., y=0., z=.3), other="unchanged",
              wheels=[NS(wheel_index=i, wheel_radius=33., wheel_width=21.,
                         friction_force_multiplier=2., max_brake_torque=1500.,
                         max_hand_brake_torque=3000., max_steer_angle=35. if i < 2 else 0.,
                         affected_by_steering=i < 2, affected_by_brake=True,
                         affected_by_handbrake=i >= 2, abs_enabled=True,
                         traction_control_enabled=False, wheel_mass=18.)
                      for i in range(4)])


def profile():
    data = physics._static(control())
    for i, row in enumerate(data["wheels"]):
        row.update(wheelIndex=i, centerWorldM=dict(x=3. if i < 2 else 0., y=.8 if i % 2 else -.8, z=.3))
    data.update(schemaVersion=SCHEMA, centerOfMassM=None, wheelbaseM=3., massKg=1950.,
                source=dict(kind="carla-native", blueprintId="vehicle.test.sedan",
                            gatewayId="11111111-1111-4111-8111-111111111111", worldId="55",
                            actorId=90, engineVersion="1.0", frameStart=1, frameEnd=3,
                            observedAt="2026-12-14T00:00:00Z"))
    return data


class Vehicle:
    def __init__(self):
        self.id = 2
        self.type_id = "vehicle.test.sedan"
        self.is_alive = True
        self.synchronous = True
        self.world = NS(id=2**63, get_settings=lambda: NS(synchronous_mode=self.synchronous))
        self.control = control()
        self.frame = 0
        self.writes = []
        self.pending = None
        self.lag = 1
        self.lost_ack = self.ignore = None

    def get_world(self):
        return self.world

    def get_physics_control(self):
        return deepcopy(self.control)

    def apply_physics_control(self, value):
        self.writes.append(deepcopy(value))
        if len(self.writes) != self.ignore:
            self.pending = self.frame + self.lag, value
        if len(self.writes) == self.lost_ack:
            self.control = value
            raise TimeoutError("application may have succeeded")

    def advance(self):
        self.frame += 1
        if self.pending and self.frame >= self.pending[0]:
            self.control = deepcopy(self.pending[1])
            self.pending = None
        return NS(frame=self.frame, find=lambda actor_id: self if self.id == actor_id else None)


class PhysicsTransactionTests(unittest.TestCase):
    def setUp(self):
        self.vehicle, self.evidence = Vehicle(), {}
        self.original = self.vehicle.get_physics_control()

    def apply(self, overrides=None, source=None, advance=None):
        return physics.applied_physics(self.vehicle, source, overrides, advance or self.vehicle.advance, self.evidence)

    def test_independent_plan_and_profile_round_trip(self):
        source = seal_profile(profile())
        plan = {"centerOfMassSettingM": dict(x=.2, y=-.1, z=.4),
                "wheels": [dict(position="RL", radiusM=.35, frictionMultiplier=1.8, absEnabled=False,
                                maxBrakeTorqueNm=1700., maxHandbrakeTorqueNm=2300.),
                           dict(position="FR", maxSteerAngleDeg=30.)]}
        inputs = deepcopy((source, plan))
        self.vehicle.lag = 3
        with self.apply(plan, source) as active:
            self.assertEqual(self.vehicle.frame, 4)
            self.assertEqual(active["massKg"], 1950.)
            self.assertEqual(active["centerOfMassSettingM"], plan["centerOfMassSettingM"])
            sent = self.vehicle.writes[0]
            self.assertEqual(sent.wheels[2].wheel_radius, 35.)
            self.assertEqual(sent.wheels[2].wheel_mass, 18.)
            self.assertEqual(sent.wheels[2].max_brake_torque, 1700.)
            self.assertEqual(sent.wheels[2].max_hand_brake_torque, 2300.)
            self.assertFalse(sent.wheels[2].abs_enabled)
            self.assertEqual(sent.wheels[1].max_steer_angle, 30.)
            self.assertEqual(sent.wheels[0], self.original.wheels[0])
            self.assertEqual(sent.other, "unchanged")
            self.assertFalse(self.evidence["restoredBaseline"])
            active["massKg"] = 0
        self.assertEqual(self.vehicle.frame, 8)
        self.assertEqual(self.vehicle.control, self.original)
        self.assertEqual((source, plan), inputs)
        self.assertEqual(self.evidence["worldId"], str(2**63))
        self.assertEqual(self.evidence["sourceSha256"], source["sha256"])
        self.assertTrue(self.evidence["applyConfirmed"] and self.evidence["restoredBaseline"])
        self.assertIn("wheels.RL.absEnabled", self.evidence["changedFields"])
        self.assertEqual(self.evidence["applyReadback"][-1]["values"]["massKg"], 1950.)
        self.assertFalse(self.evidence["physicsVerified"])
        json.dumps(self.evidence, allow_nan=False)

    def test_no_configuration_match_does_not_recreate_physics(self):
        with self.apply({"massKg": 1800.}, seal_profile(profile())) as active:
            self.assertEqual(active, self.evidence["baseline"])
        self.assertEqual(self.vehicle.writes, [])
        self.assertTrue(self.evidence["restoredBaseline"])
        self.assertFalse(self.evidence["writeAttempted"] or self.evidence["restoreAttempted"])

    def test_invalid_plans_rejected_before_native_write(self):
        for bad in [
            [], {"massKg": True}, {"massKg": float("nan")}, {"massKg": 10001},
            {"centerOfMassSettingM": dict(x=1, y=2)}, {"centerOfMassSettingM": dict(x=0, y=0, z=11)},
            {"centerOfMassM": dict(x=1, y=0, z=.5)}, {"wheelbaseM": 2.8},
            {"wheels": []}, {"wheels": [{"position": "FL"}]},
            {"wheels": [{"position": "FL", "widthM": .21}]},
            {"wheels": [{"position": "FL", "radiusM": 33.}]},
            {"wheels": [{"position": "FL", "brakeEnabled": 1}]},
            {"wheels": [{"position": "FL", "frictionMultiplier": None}]},
            {"wheels": [{"position": "FL", "maxBrakeTorqueNm": -1}]},
            {"wheels": [{"position": "FL", "absEnabled": True}] * 2},
            {"wheels": [{"position": name, "steeringEnabled": False} for name in ("FL", "FR")]},
            {"wheels": [{"position": name, "brakeEnabled": False} for name in physics.POSITIONS]},
        ]:
            with self.subTest(plan=bad), self.assertRaises(ValueError), self.apply(bad):
                self.fail("invalid plan reached trial")
        self.assertEqual(self.vehicle.writes, [])
        self.assertEqual(self.vehicle.frame, 0)

    def test_digest_blueprint_and_read_only_width(self):
        altered = seal_profile(profile())
        altered["massKg"] = 1200.
        different = profile()
        different["source"]["blueprintId"] = "vehicle.test.other"
        changed_width = profile()
        changed_width["wheels"][1]["widthM"] = .23
        for source in (altered, seal_profile(different), seal_profile(changed_width)):
            with self.assertRaises(ValueError), self.apply(source=source):
                self.fail("invalid profile accepted")
        self.assertEqual(self.vehicle.writes, [])

    def test_uninitialized_wrong_world_or_asynchronous_actor(self):
        self.vehicle.control.wheels[1].wheel_index = 2
        with self.assertRaises(ValueError), self.apply():
            self.fail()
        self.vehicle.control = self.original
        self.vehicle.synchronous = False
        with self.assertRaises(RuntimeError), self.apply():
            self.fail()
        self.assertEqual(self.vehicle.writes, [])

    def test_timeout_after_dispatch_and_case_failure_rollback(self):
        for timeout in (True, False):
            self.vehicle = Vehicle()
            if timeout:
                self.vehicle.lost_ack = 1
            with self.assertRaises(TimeoutError if timeout else LookupError), self.apply({"massKg": 1700.}):
                raise LookupError("trial failed")
            self.assertEqual(self.vehicle.control, self.original)
            self.assertEqual(len(self.vehicle.writes), 2)
            self.assertEqual(self.evidence["applyConfirmed"], not timeout)
            self.assertTrue(self.evidence["restoredBaseline"])

    def test_readback_bounded_and_rollback_failure_is_fatal(self):
        for ignored in (1, 2):
            self.vehicle = Vehicle()
            self.vehicle.ignore = ignored
            with self.assertRaises(RuntimeError), self.apply({"massKg": 1700.}):
                self.assertEqual(ignored, 2)
            self.assertEqual(len(self.vehicle.writes), 2)
            self.assertEqual(self.vehicle.frame, 6)
            self.assertEqual(self.evidence["restoredBaseline"], ignored == 1)
            self.assertEqual("restoreError" in self.evidence, ignored == 2)

    def test_failure_on_configuration_drift_even_when_no_write_requested(self):
        with self.assertRaisesRegex(RuntimeError, "drifted"), self.apply():
            self.vehicle.control.wheels[3].max_brake_torque += 200.
        self.assertEqual(self.vehicle.control, self.original)
        self.assertTrue(self.evidence["restoredBaseline"])
        with self.assertRaisesRegex(ValueError, "service brake"), self.apply():
            for wheel in self.vehicle.control.wheels:
                wheel.affected_by_brake = False
        self.assertEqual(self.vehicle.control, self.original)
        self.assertTrue(self.evidence["restoredBaseline"])

    def test_never_restore_to_replacement_actor(self):
        with self.assertRaisesRegex(RuntimeError, "restoration unconfirmed"), self.apply({"massKg": 1700.}):
            self.vehicle.id += 1
        self.assertEqual(len(self.vehicle.writes), 1)
        self.assertFalse(self.evidence["restoredBaseline"])

    def test_nonconsecutive_advance_aborts_and_restores(self):
        def skip():
            if self.vehicle.frame == 1:
                self.vehicle.frame += 1
            return self.vehicle.advance()

        with self.assertRaisesRegex(RuntimeError, "frame sequence"), self.apply({"massKg": 1700.}, advance=skip):
            self.fail()
        self.assertTrue(self.evidence["restoredBaseline"])
        self.assertEqual(self.vehicle.control, self.original)
