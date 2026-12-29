"""Native dynamics v2 transaction at isolated fake actors. No CARLA client."""
from copy import deepcopy
from types import SimpleNamespace as NS
import unittest

from application.runtime.execution_kernel import ExecutionError, ExecutionNotApplied
from application.runtime.native_dynamics import prepare_dynamics, validate_params
from application.runtime.native_mass import NativeMass, prepare_mass
from application.runtime.native_scene import NATIVE_SCHEMA, _hash
from tests import test_native_scene as fixtures


class Vector2D:
    def __init__(self, x=0.0, y=0.0):
        self.x, self.y = x, y


def wheel(index, **overrides):
    base = dict(
        wheel_index=index,
        location=NS(x=1.4 if index < 2 else -1.4, y=-0.8 if index % 2 == 0 else 0.8, z=0.35),
        friction_force_multiplier=1.0, wheel_radius=35.0, max_steer_angle=40.0,
        max_brake_torque=1500.0, max_hand_brake_torque=800.0,
        affected_by_steering=index < 2, affected_by_brake=True,
        affected_by_handbrake=index >= 2, affected_by_engine=index >= 2,
        abs_enabled=True, traction_control_enabled=True,
        cornering_stiffness=12.0, spring_rate=30000.0,
        suspension_damping_ratio=0.7, wheel_width=24.5,
    )
    base.update(overrides)
    return NS(**base)


def physics(**overrides):
    base = dict(
        mass=1500.0, center_of_mass=NS(x=0.1, y=0.0, z=0.05), drag_coefficient=0.3,
        max_rpm=6000.0,
        torque_curve=[Vector2D(1000., 200.), Vector2D(3000., 400.), Vector2D(6000., 300.)],
        final_ratio=3.5, forward_gear_ratios=[3.0, 2.0, 1.4], reverse_gear_ratios=[3.2],
        use_automatic_gears=True, gear_change_time=0.4, rev_up_moi=1.2,
        steering_curve=[Vector2D(0., 1.0), Vector2D(100., 0.5)],
        wheels=[wheel(i) for i in range(4)], untouched=42,
    )
    base.update(overrides)
    return NS(**base)


class DynamicsActor:
    type_id = "vehicle.tesla.model3"

    def __init__(self, store=None):
        self.store = store if store is not None else physics()
        self.writes = []

    def get_physics_control(self):
        return deepcopy(self.store)

    def apply_physics_control(self, value):
        assert value.untouched == 42
        self.writes.append(deepcopy(value))
        self.store = deepcopy(value)


def resource(native_physics):
    config = {"model": "tesla-model3", "nativePhysics": native_physics}
    return {"kind": "vehicle", "id": "dyn-1", "version": 3, "value": config, "sha256": _hash(config)}


def v2_resource(params):
    return resource({"schemaVersion": "aw-hil.native-dynamics/2",
                     "blueprintId": "vehicle.tesla.model3", "source": "isolated fixture",
                     "params": params})


def prepare(row, ego, before_mass=1500.0):
    snapshot = {"schemaVersion": NATIVE_SCHEMA, "map": {"opendriveSha256": "a" * 64},
                "ego": {"typeId": "vehicle.tesla.model3", "physics": {"massKg": before_mass}}}
    binding = {"dynamicsResourceHash": _hash(row)}
    payload = {"snapshot": snapshot, "dynamicsResource": row,
               "dynamicsPreparation": "owned-braked-frames/v1"}
    return prepare_dynamics(binding, payload, ego)


FULL_PARAMS = {
    "massKg": 1630.0,
    "centerOfMassM": {"x": 0.2, "y": -0.05, "z": 0.1},
    "dragCoefficient": 0.25,
    "maxRpm": 7000.0,
    "torqueCurve": [[800., 180.], [3500., 450.], [7000., 320.]],
    "finalRatio": 3.9,
    "forwardGearRatios": [3.4, 2.2, 1.5, 1.0],
    "reverseGearRatios": [3.6],
    "useAutomaticGears": False,
    "gearChangeTimeS": 0.25,
    "revUpMoi": 0.9,
    "steeringCurve": [[0., 1.0], [60., 0.7], [160., 0.35]],
    "wheels": [
        {"position": "FL", "frictionMultiplier": 1.2, "radiusM": 0.36, "maxSteerAngleDeg": 38.0,
         "maxBrakeTorqueNm": 1800.0, "maxHandbrakeTorqueNm": 0.0, "steeringEnabled": True,
         "brakeEnabled": True, "handbrakeEnabled": False, "engineEnabled": False,
         "absEnabled": False, "tractionControlEnabled": False},
        {"position": "RR", "frictionMultiplier": 0.9, "radiusM": 0.37, "maxSteerAngleDeg": 0.0,
         "maxBrakeTorqueNm": 1600.0, "maxHandbrakeTorqueNm": 900.0, "steeringEnabled": False,
         "brakeEnabled": True, "handbrakeEnabled": True, "engineEnabled": True,
         "absEnabled": True, "tractionControlEnabled": True},
    ],
}

EXTRA_PARAMS = {
    "idleRpm": 700.0, "engineBrakeEffect": .75, "revDownRate": 700.0,
    "differentialType": 1, "frontRearSplit": .6,
    "changeUpRpm": 5000.0, "changeDownRpm": 1500.0, "transmissionEfficiency": .92,
    "chassisWidthM": 1.9, "chassisHeightM": 1.45, "downforceCoefficient": .4,
    "dragAreaM2": 2.6, "inertiaTensorScale": {"x": 1.1, "y": 1.2, "z": .9},
    "sleepThresholdMps": .15, "sleepSlopeLimit": .8,
}


def extended_physics():
    return physics(idle_rpm=500.0, brake_effect=1.0, rev_down_rate=600.0,
        differential_type=3, front_rear_split=.5, change_up_rpm=4500.0,
        change_down_rpm=2000.0, transmission_efficiency=.9, chassis_width=180.0,
        chassis_height=140.0, downforce_coefficient=.3, drag_area=0.0,
        inertia_tensor_scale=NS(x=1.0, y=1.0, z=1.0), sleep_threshold=10.0,
        sleep_slope_limit=.866)


class ValidateParamsTests(unittest.TestCase):
    def test_additional_parameters_validate_units_vectors_and_enum(self):
        self.assertEqual(validate_params(deepcopy(EXTRA_PARAMS)), EXTRA_PARAMS)
        for patch in ({"differentialType": True}, {"differentialType": 1.0}, {"differentialType": 4},
                      {"frontRearSplit": 1.01}, {"transmissionEfficiency": -.1},
                      {"chassisWidthM": 0}, {"chassisHeightM": -1}, {"dragAreaM2": float("inf")},
                      {"sleepThresholdMps": -1}, {"sleepSlopeLimit": 1.01},
                      {"inertiaTensorScale": {"x": 1, "y": 1}},
                      {"inertiaTensorScale": {"x": 1, "y": 1, "z": 0}},
                      {"idleRpm": 6000, "maxRpm": 5000},
                      {"changeUpRpm": 1500, "changeDownRpm": 2000}):
            with self.subTest(patch=patch), self.assertRaises(ValueError):
                validate_params(patch)

    def test_sparse_params_normalized(self):
        self.assertEqual(validate_params({"massKg": 1600}), {"massKg": 1600.0})
        self.assertEqual(validate_params({}), {})

    def test_out_of_range_and_unknown_rejected(self):
        bad = [
            {"massKg": 0}, {"massKg": 10001}, {"massKg": True}, {"massKg": float("nan")},
            {"dragCoefficient": 2.1}, {"dragCoefficient": -0.1},
            {"maxRpm": 0}, {"maxRpm": 30001}, {"maxTorqueNm": 0}, {"maxTorqueNm": 10001},
            {"finalRatio": 0}, {"finalRatio": 20.1},
            {"forwardGearRatios": []}, {"forwardGearRatios": [1.0] * 13},
            {"forwardGearRatios": [0.0]}, {"reverseGearRatios": [21.0]},
            {"gearChangeTimeS": 5.1}, {"revUpMoi": -1}, {"revUpMoi": 101},
            {"centerOfMassM": {"x": 5.1, "y": 0, "z": 0}},
            {"centerOfMassM": {}}, {"centerOfMassM": {"w": 0}},
            {"useAutomaticGears": 1},
            {"torqueCurve": [[1000., 200.]]},
            {"torqueCurve": [[1000., 200.], [1000., 300.]]},
            {"torqueCurve": [[3000., 200.], [1000., 300.]]},
            {"torqueCurve": [[0., 0.], [30001., 10.]]},
            {"torqueCurve": [[0., 0.], [1000., 10001.]]},
            {"steeringCurve": [[401., 1.0]]}, {"steeringCurve": [[0., 2.1]]},
            {"steeringCurve": []},
            {"wheels": []},
            {"wheels": [{"position": "XX", "frictionMultiplier": 1.0}]},
            {"wheels": [{"position": "FL", "frictionMultiplier": 10.1}]},
            {"wheels": [{"position": "FL", "radiusM": 0}]},
            {"wheels": [{"position": "FL", "radiusM": 2.1}]},
            {"wheels": [{"position": "FL", "maxSteerAngleDeg": 91}]},
            {"wheels": [{"position": "FL", "maxBrakeTorqueNm": 100001}]},
            {"wheels": [{"position": "FL", "maxHandbrakeTorqueNm": -1}]},
            {"wheels": [{"position": "FL", "absEnabled": 0}]},
            {"wheels": [{"position": "FL", "unknown": 1}]},
            {"wheels": [{"position": "FL", "frictionMultiplier": 1.0},
                        {"position": "FL", "frictionMultiplier": 0.5}]},
            {"unknownParam": 1},
        ]
        for params in bad:
            with self.subTest(params=params):
                with self.assertRaises(ValueError):
                    validate_params(params)

    def test_read_only_wheel_values_accepted_and_dropped(self):
        params = validate_params({"wheels": [{"position": "FL", "corneringStiffness": 99.0,
                                              "frictionMultiplier": 1.1}]})
        self.assertEqual(params, {"wheels": [{"position": "FL", "frictionMultiplier": 1.1}]})


class TransactionTests(unittest.TestCase):
    def setUp(self):
        self.ego = DynamicsActor()
        self.frames = iter([(101, 500.05), (102, 500.10), (103, 500.15), (104, 500.20),
                            (105, 500.25), (106, 500.30), (107, 500.35), (108, 500.40)])
        self.advance = lambda: next(self.frames)
        self.guard = lambda: None

    def test_v2_full_params_apply_verify_drift_restore(self):
        tx = prepare(v2_resource(deepcopy(FULL_PARAMS)), self.ego)
        receipt = tx.apply(self.ego, self.guard, self.advance)
        self.assertEqual(receipt["state"], "applied")
        self.assertEqual(receipt["beforeMassKg"], 1500.0)
        self.assertEqual(receipt["targetMassKg"], 1630.0)
        self.assertEqual(receipt["readbackMassKg"], 1630.0)
        self.assertEqual(receipt["dynamicsSchemaVersion"], "aw-hil.native-dynamics/2")
        self.assertIn("massKg", receipt["paramsApplied"])
        self.assertIn("wheels.FL.frictionMultiplier", receipt["paramsApplied"])
        self.assertIn("wheels.RR.absEnabled", receipt["paramsApplied"])
        readback = receipt["readbackParams"]
        self.assertEqual(readback["torqueCurve"], FULL_PARAMS["torqueCurve"])
        self.assertEqual(readback["steeringCurve"], FULL_PARAMS["steeringCurve"])
        self.assertEqual(readback["forwardGearRatios"], FULL_PARAMS["forwardGearRatios"])
        self.assertEqual(readback["centerOfMassM"], FULL_PARAMS["centerOfMassM"])
        self.assertIs(readback["useAutomaticGears"], False)
        fl = readback["wheels"][0]
        self.assertEqual(fl["position"], "FL")
        self.assertAlmostEqual(fl["radiusM"], 0.36)
        self.assertIs(fl["absEnabled"], False)
        # Engine-space mapping actually landed on the actor store.
        store = self.ego.store
        self.assertEqual(store.wheels[0].wheel_radius, 36.0)
        self.assertEqual(store.wheels[3].max_hand_brake_torque, 900.0)
        self.assertTrue(all(isinstance(p, Vector2D) for p in store.torque_curve))
        self.assertEqual(len(receipt["preparationFrames"]), 2)

        tx.verify(self.ego)
        self.ego.store.wheels[0].friction_force_multiplier = 0.5  # foreign change
        with self.assertRaises(ExecutionNotApplied):
            tx.verify(self.ego)
        self.assertTrue(tx.drift)
        with self.assertRaises(ExecutionNotApplied):  # drift latches
            tx.verify(self.ego)

        restored = tx.restore(self.ego, self.guard, self.advance)
        self.assertEqual(restored["state"], "restored")
        self.assertTrue(restored["driftDetected"])
        self.assertEqual(restored["readbackMassKg"], 1500.0)
        self.assertEqual(restored["readbackParams"]["massKg"], 1500.0)
        self.assertEqual(self.ego.store.mass, 1500.0)
        self.assertEqual(self.ego.store.wheels[0].friction_force_multiplier, 1.0)
        self.assertEqual(self.ego.store.drag_coefficient, 0.3)
        self.assertEqual([p.y for p in self.ego.store.torque_curve], [200., 400., 300.])
        self.assertEqual(len(self.ego.writes), 2)

    def test_additional_parameters_apply_and_restore_in_native_units(self):
        self.ego = DynamicsActor(extended_physics())
        before = deepcopy(self.ego.store)
        tx = prepare(v2_resource(deepcopy(EXTRA_PARAMS)), self.ego)
        receipt = tx.apply(self.ego, self.guard, self.advance)
        self.assertEqual(receipt["readbackParams"], EXTRA_PARAMS)
        self.assertEqual(set(receipt["paramsApplied"]), set(EXTRA_PARAMS))
        self.assertEqual(self.ego.store.chassis_width, 190.0)
        self.assertEqual(self.ego.store.chassis_height, 145.0)
        self.assertEqual(self.ego.store.sleep_threshold, 15.0)
        self.assertEqual(self.ego.store.differential_type, 1)
        self.assertEqual(self.ego.store.inertia_tensor_scale.y, 1.2)
        tx.verify(self.ego)
        self.ego.store.front_rear_split = .2
        with self.assertRaises(ExecutionNotApplied):
            tx.verify(self.ego)
        restored = tx.restore(self.ego, self.guard, self.advance)
        self.assertEqual(restored["readbackParams"], receipt["beforeParams"])
        for field in ("chassis_width", "chassis_height", "sleep_threshold", "differential_type",
                      "idle_rpm", "front_rear_split"):
            self.assertEqual(getattr(self.ego.store, field), getattr(before, field))
        self.assertEqual(self.ego.store.inertia_tensor_scale.z, before.inertia_tensor_scale.z)

    def test_missing_additional_native_field_is_rejected_before_write(self):
        self.ego = DynamicsActor(extended_physics())
        del self.ego.store.drag_area
        tx = prepare(v2_resource({"massKg": 1600., "dragAreaM2": 2.0}), self.ego)
        with self.assertRaises(ExecutionError) as caught:
            tx.apply(self.ego, self.guard, self.advance)
        self.assertEqual(caught.exception.code, "dynamics_field_unavailable")
        self.assertEqual(self.ego.writes, [])

    def test_unconfirmed_additional_field_write_can_restore_original_control(self):
        class IgnoredFieldActor(DynamicsActor):
            def apply_physics_control(self, value):
                super().apply_physics_control(value)
                self.store.front_rear_split = .5

        self.ego = IgnoredFieldActor(extended_physics())
        tx = prepare(v2_resource(deepcopy(EXTRA_PARAMS)), self.ego)
        with self.assertRaises(ExecutionError) as caught:
            tx.apply(self.ego, self.guard, self.advance)
        self.assertEqual(caught.exception.code, "dynamics_readback_failed")
        restored = tx.restore(self.ego, self.guard, self.advance, rollback=True)
        self.assertEqual(restored["state"], "rolled-back")
        self.assertEqual(self.ego.store.idle_rpm, 500.)
        self.assertEqual(self.ego.store.chassis_width, 180.)
        self.assertEqual(self.ego.store.sleep_threshold, 10.)
        self.assertEqual(self.ego.store.inertia_tensor_scale.z, 1.)

    def test_sparse_rpm_change_retains_unspecified_native_parameters(self):
        self.ego = DynamicsActor(extended_physics())
        tx = prepare(v2_resource({"idleRpm": 700.}), self.ego)
        receipt = tx.apply(self.ego, self.guard, self.advance)
        self.assertEqual(receipt["readbackParams"], {"idleRpm": 700.})
        self.assertEqual(self.ego.store.max_rpm, 6000.)
        self.assertEqual(self.ego.store.change_up_rpm, 4500.)

    def test_v2_without_mass_keeps_mass_receipt_compatible(self):
        tx = prepare(v2_resource({"dragCoefficient": 0.5}), self.ego)
        receipt = tx.apply(self.ego, self.guard, self.advance)
        self.assertEqual(receipt["beforeMassKg"], 1500.0)
        self.assertEqual(receipt["targetMassKg"], 1500.0)
        self.assertEqual(receipt["readbackParams"], {"dragCoefficient": 0.5})
        self.assertEqual(receipt["paramsApplied"], ["dragCoefficient"])

    def test_partial_center_of_mass_keeps_other_axes(self):
        tx = prepare(v2_resource({"centerOfMassM": {"z": 0.2}}), self.ego)
        receipt = tx.apply(self.ego, self.guard, self.advance)
        self.assertEqual(receipt["readbackParams"]["centerOfMassM"],
                         {"x": 0.1, "y": 0.0, "z": 0.2})
        tx.restore(self.ego, self.guard, self.advance)
        self.assertEqual(self.ego.store.center_of_mass.z, 0.05)

    def test_max_torque_scales_existing_curve_peak(self):
        tx = prepare(v2_resource({"maxTorqueNm": 600.0}), self.ego)
        receipt = tx.apply(self.ego, self.guard, self.advance)
        self.assertEqual(receipt["readbackParams"]["maxTorqueNm"], 600.0)
        self.assertEqual([(p.x, p.y) for p in self.ego.store.torque_curve],
                         [(1000., 300.), (3000., 600.), (6000., 450.)])
        tx.restore(self.ego, self.guard, self.advance)
        self.assertEqual([p.y for p in self.ego.store.torque_curve], [200., 400., 300.])

    def test_torque_curve_wins_over_max_torque(self):
        params = {"maxTorqueNm": 999.0, "torqueCurve": [[0., 100.], [5000., 500.]]}
        tx = prepare(v2_resource(params), self.ego)
        receipt = tx.apply(self.ego, self.guard, self.advance)
        self.assertNotIn("maxTorqueNm", receipt["paramsApplied"])
        self.assertEqual(receipt["readbackParams"]["torqueCurve"], [[0., 100.], [5000., 500.]])

    def test_missing_engine_field_fails_without_write(self):
        store = physics()
        del store.rev_up_moi  # older engine build without the field
        self.ego = DynamicsActor(store)
        tx = prepare(v2_resource({"revUpMoi": 2.0, "massKg": 1600.0}), self.ego)
        with self.assertRaises(ExecutionError) as caught:
            tx.apply(self.ego, self.guard, self.advance)
        self.assertEqual(caught.exception.code, "dynamics_field_unavailable")
        self.assertFalse(self.ego.writes)
        # Provider rollback path: restore without an attempted write confirms baseline.
        rolled = tx.restore(self.ego, self.guard, self.advance, rollback=True)
        self.assertEqual(rolled["state"], "rolled-back")
        self.assertEqual(rolled["readbackMassKg"], 1500.0)

    def test_missing_wheel_field_fails_without_write(self):
        store = physics()
        del store.wheels[1].abs_enabled
        self.ego = DynamicsActor(store)
        tx = prepare(v2_resource({"wheels": [{"position": "FR", "absEnabled": False}]}), self.ego)
        with self.assertRaises(ExecutionError) as caught:
            tx.apply(self.ego, self.guard, self.advance)
        self.assertEqual(caught.exception.code, "dynamics_field_unavailable")
        self.assertFalse(self.ego.writes)

    def test_v1_mass_archive_still_compatible(self):
        row = resource({"schemaVersion": "aw-hil.native-mass/1",
                        "blueprintId": "vehicle.tesla.model3", "massKg": 1630.0,
                        "source": "isolated fixture"})
        snapshot = {"schemaVersion": NATIVE_SCHEMA, "map": {"opendriveSha256": "a" * 64},
                    "ego": {"typeId": "vehicle.tesla.model3", "physics": {"massKg": 1500.0}}}
        payload = {"snapshot": snapshot, "dynamicsResource": row,
                   "dynamicsPreparation": "owned-braked-frames/v1"}
        tx = prepare_mass({"dynamicsResourceHash": _hash(row)}, payload, self.ego)
        receipt = tx.apply(self.ego, self.guard, self.advance)
        self.assertEqual(receipt["readbackMassKg"], 1630.0)
        self.assertEqual(receipt["paramsApplied"], ["massKg"])
        self.assertEqual(receipt["readbackParams"], {"massKg": 1630.0})
        restored = tx.restore(self.ego, self.guard, self.advance)
        self.assertEqual(restored["readbackMassKg"], 1500.0)
        # Legacy constructor signature kept.
        legacy = NativeMass(row, 1500.0, 1630.0, "vehicle.tesla.model3")
        self.assertEqual(legacy.target, 1630.0)

    def test_invalid_v2_resource_rejected_before_mutation(self):
        for params in ({}, {"massKg": -1}, {"unknown": 1}, "not-a-dict",
                       {"wheels": [{"position": "FL"}]},
                       {"wheels": [{"position": "FL", "springRate": 1, "radiusM": .35}]}):
            with self.subTest(params=params):
                with self.assertRaises(ExecutionNotApplied):
                    prepare(v2_resource(params), self.ego)
        self.assertFalse(self.ego.writes)

    def test_legacy_sdk_units_and_field_names_are_symmetric(self):
        store = self.ego.store
        del store.gear_change_time, store.use_automatic_gears
        store.gear_switch_time, store.use_gear_autobox = .3, True
        for w in store.wheels:
            del w.wheel_index, w.friction_force_multiplier, w.wheel_radius, w.max_hand_brake_torque
            w.radius, w.tire_friction, w.max_handbrake_torque = 33., 2., 1500.
        params = {"gearChangeTimeS": .4, "useAutomaticGears": False, "wheels": [
            {"position": "RR", "radiusM": .35, "frictionMultiplier": 1.8, "maxHandbrakeTorqueNm": 1200.}]}
        tx = prepare(v2_resource(params), self.ego)
        receipt = tx.apply(self.ego, self.guard, self.advance)
        self.assertEqual(receipt["readbackParams"], params)
        self.assertEqual(self.ego.store.wheels[3].radius, 35.)
        self.assertEqual(self.ego.store.wheels[0].radius, 33.)
        tx.verify(self.ego)
        restored = tx.restore(self.ego, self.guard, self.advance)
        self.assertEqual(restored["readbackParams"], receipt["beforeParams"])
        self.assertEqual(self.ego.store.wheels[3].radius, 33.)

    def test_chaos_peak_uses_max_torque_and_preserves_torque_curve(self):
        self.ego.store.max_torque = 300.
        before = [(p.x, p.y) for p in self.ego.store.torque_curve]
        tx = prepare(v2_resource({"maxTorqueNm": 630.}), self.ego)
        receipt = tx.apply(self.ego, self.guard, self.advance)
        self.assertEqual(receipt["beforeParams"], {"maxTorqueNm": 300.})
        self.assertEqual(self.ego.store.max_torque, 630.)
        self.assertEqual([(p.x, p.y) for p in self.ego.store.torque_curve], before)
        tx.restore(self.ego, self.guard, self.advance)
        self.assertEqual(self.ego.store.max_torque, 300.)

    def test_no_resource_returns_none(self):
        self.assertIsNone(prepare_dynamics({}, {"snapshot": {}}, self.ego))

    def test_target_version_and_capability_second_gate(self):
        def row(target, params):
            return resource({"schemaVersion": "aw-hil.native-dynamics/2",
                             "blueprintId": "vehicle.tesla.model3", "source": "fixture",
                             "targetCarlaVersion": target, "params": params})

        def attempt(native, server):
            snapshot = {"schemaVersion": NATIVE_SCHEMA, "map": {"opendriveSha256": "a" * 64},
                        "ego": {"typeId": "vehicle.tesla.model3", "physics": {"massKg": 1500.0}}}
            return prepare_dynamics({"dynamicsResourceHash": _hash(native)},
                                    {"snapshot": snapshot, "dynamicsResource": native,
                                     "dynamicsPreparation": "owned-braked-frames/v1"},
                                    self.ego, server)

        with self.assertRaises(ExecutionNotApplied) as raised:
            attempt(row("0.9.16", {"massKg": 1600.0}), "1.0.0")
        self.assertEqual(raised.exception.code, "dynamics_version_mismatch")
        with self.assertRaises(ExecutionNotApplied) as raised:
            attempt(row("0.9.16", {"dragCoefficient": 0.3}), "0.9.16")
        self.assertEqual(raised.exception.code, "dynamics_capability_blocked")
        self.assertIn("需真机核验", str(raised.exception))
        with self.assertRaises(ExecutionNotApplied) as raised:
            attempt(row("1.0", {"massKg": 1600.0}), None)
        self.assertEqual(raised.exception.code, "dynamics_version_unverified")
        tx = attempt(row("0.9.16", {"massKg": 1600.0}), "0.9.16")
        receipt = tx.apply(self.ego, self.guard, self.advance)
        self.assertEqual(receipt["targetCarlaVersion"], "0.9.16")
        self.assertEqual(receipt["carlaServerVersion"], "0.9.16")
        self.assertEqual(self.ego.writes[-1].mass, 1600.0)


class ProviderDynamicsActor(fixtures.Ego):
    def __init__(self, world):
        super().__init__()
        self.world = world
        self.store = physics()
        self.writes = []

    def get_physics_control(self):
        return deepcopy(self.store)

    def apply_physics_control(self, value):
        if not self.world.settings.synchronous_mode:
            raise AssertionError("write outside owned synchronous settings")
        self.writes.append(deepcopy(value))
        self.store = deepcopy(value)


class ProviderIntegrationTests(unittest.TestCase):
    def test_v2_full_params_through_provider_apply_and_stop_restore(self):
        env = fixtures.NativeSceneTests()
        env.setUp()
        env.world.get_map = lambda: NS(name="Native", to_opendrive=lambda: "<OpenDRIVE/>")
        ego = env.ego = env.runtime["ego"] = ProviderDynamicsActor(env.world)
        for actor in env.runtime["sensors"].values():
            actor.parent = ego
        row = v2_resource(deepcopy(FULL_PARAMS))
        snapshot = env.captured()["snapshot"]
        env.binding = {**env.bound(snapshot), "dynamicsResourceHash": _hash(row)}
        env.ticket = env.gate.claim("native-platform-record")
        payload = {"mode": "bind-existing", "snapshot": snapshot,
                   "snapshotHash": env.binding["sceneSnapshotHash"],
                   "algorithmSnapshot": env.algorithm, "controlPolicy": "external-step",
                   "dynamicsResource": row, "dynamicsPreparation": "owned-braked-frames/v1"}
        result = env.provider.execute(binding=env.binding, action="initialize",
                                      payload=payload, guard=lambda: None)
        receipt = result["dynamicsReceipt"]
        self.assertEqual(receipt["state"], "applied")
        self.assertEqual(receipt["readbackMassKg"], 1630.0)
        self.assertEqual(receipt["readbackParams"]["finalRatio"], 3.9)
        env.action("start")
        env.action("advance")
        stopped = env.action("stop")
        self.assertEqual(stopped["dynamicsReceipt"]["state"], "restored")
        self.assertEqual(stopped["dynamicsReceipt"]["readbackMassKg"], 1500.0)
        self.assertEqual(ego.store.mass, 1500.0)
        self.assertEqual(ego.store.wheels[0].friction_force_multiplier, 1.0)
        self.assertFalse(env.world.settings.synchronous_mode)


if __name__ == "__main__":
    unittest.main()
