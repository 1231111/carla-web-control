"""车辆几何回读单元测试：轴距/轮距计算、质心高度、字段映射、异常降级。"""
import math
import unittest
from types import SimpleNamespace as NS

from application.runtime.vehicle_geometry import (
    GeometryReadbackCache,
    compute_geometry,
    read_geometry,
)


def wheel(index, x, y, z=0.35, radius_cm=35.0, friction=1.0, brake=1500.0, steer=40.0):
    return NS(
        wheel_index=index,
        location=NS(x=x, y=y, z=z),
        wheel_radius=radius_cm,
        friction_force_multiplier=friction,
        max_brake_torque=brake,
        max_steer_angle=steer,
        affected_by_steering=index < 2,
    )


def physics(**overrides):
    # 轴距 2.87 m（x ±1.435），前轮距 1.58 m，后轮距 1.60 m，轮心高 0.35 m。
    base = dict(
        mass=1611.0,
        center_of_mass=NS(x=0.1, y=0.0, z=0.05),
        wheels=[
            wheel(0, 1.435, -0.79),
            wheel(1, 1.435, 0.79),
            wheel(2, -1.435, -0.80),
            wheel(3, -1.435, 0.80),
        ],
    )
    base.update(overrides)
    return NS(**base)


EXTENT = NS(x=2.345, y=0.925, z=0.72)


class ComputeGeometryTest(unittest.TestCase):
    def test_physx_wheel_world_positions_and_radii_use_centimeters(self):
        data = physics(gear_switch_time=.4, use_gear_autobox=True)
        for w in data.wheels:
            w.position = NS(**{k: v * 100 for k, v in vars(w.location).items()})
            w.radius, w.tire_friction, w.max_handbrake_torque = 35., 2., 2600.
            del w.location, w.wheel_index, w.wheel_radius, w.friction_force_multiplier
        result = compute_geometry(bbox_extent=EXTENT, physics=data, ego_location=NS(x=0., y=0., z=.45))
        self.assertEqual(result["wheelbase_m"], 2.87)
        self.assertEqual(result["cg_height_m"], .5)
        self.assertEqual(result["tire_friction_per_wheel"], [2.] * 4)
        self.assertTrue(result["dynamics"]["use_automatic_gears"])
        self.assertEqual(result["dynamics"]["gear_change_time_s"], .4)
        self.assertEqual(result["dynamics"]["wheels"][0]["max_handbrake_torque_nm"], 2600.)
        self.assertIsNone(result["dynamics"]["wheels"][0]["abs_enabled"])

    def test_wheelbase_and_tracks_from_wheel_centers(self):
        result = compute_geometry(
            bbox_extent=EXTENT, physics=physics(),
            ego_location=NS(x=10.0, y=20.0, z=0.45), frame_id=123,
        )
        self.assertIsNotNone(result)
        self.assertEqual(result["wheelbase_m"], 2.87)
        self.assertEqual(result["front_track_m"], 1.58)
        self.assertEqual(result["rear_track_m"], 1.60)
        self.assertEqual(result["length_m"], 4.69)
        self.assertEqual(result["width_m"], 1.85)
        self.assertEqual(result["height_m"], 1.44)
        self.assertEqual(result["source"], "carla_physics_control")
        self.assertEqual(result["source_label"], "引擎回读")
        self.assertEqual(result["frame_id"], 123)

    def test_rotated_vehicle_same_geometry(self):
        # 车辆转 90°：轮心世界坐标旋转后轴距/轮距不变。
        rotated = physics(wheels=[
            wheel(0, 0.79, 1.435), wheel(1, -0.79, 1.435),
            wheel(2, 0.80, -1.435), wheel(3, -0.80, -1.435),
        ])
        result = compute_geometry(bbox_extent=EXTENT, physics=rotated,
                                  ego_location=NS(x=0.0, y=0.0, z=0.45))
        self.assertEqual(result["wheelbase_m"], 2.87)
        self.assertEqual(result["front_track_m"], 1.58)

    def test_cg_height_above_ground_contact(self):
        # 原点 z=0.45 + 质心偏移 0.05 - 接地 0.0 = 0.50 m。
        result = compute_geometry(bbox_extent=EXTENT, physics=physics(),
                                  ego_location=NS(x=0.0, y=0.0, z=0.45))
        self.assertEqual(result["cg_height_m"], 0.5)

    def test_field_mapping(self):
        result = compute_geometry(bbox_extent=EXTENT, physics=physics(),
                                  ego_location=NS(x=0.0, y=0.0, z=0.45))
        self.assertEqual(result["tire_radius_m"], 0.35)
        self.assertEqual(result["max_steer_angle_deg"], 40.0)
        self.assertEqual(result["max_brake_torque_nm"], 1500.0)
        self.assertEqual(result["tire_friction_multiplier"], 1.0)
        self.assertEqual(result["tire_friction_per_wheel"], [1.0, 1.0, 1.0, 1.0])
        self.assertEqual(result["mass_kg"], 1611.0)

    def test_missing_or_bad_data_returns_none(self):
        self.assertIsNone(compute_geometry(bbox_extent=EXTENT, physics=physics(wheels=[])))
        bad_order = physics()
        bad_order.wheels[0].wheel_index = 3
        self.assertIsNone(compute_geometry(bbox_extent=EXTENT, physics=bad_order))
        nan_wheel = physics()
        nan_wheel.wheels[1].location = NS(x=math.nan, y=0.0, z=0.35)
        self.assertIsNone(compute_geometry(bbox_extent=EXTENT, physics=nan_wheel))
        self.assertIsNone(compute_geometry(bbox_extent=None, physics=physics()))

    def test_implausible_cg_height_is_none_not_fabricated(self):
        result = compute_geometry(
            bbox_extent=EXTENT,
            physics=physics(center_of_mass=NS(x=0.0, y=0.0, z=9.0)),
            ego_location=NS(x=0.0, y=0.0, z=0.45),
        )
        self.assertIsNone(result["cg_height_m"])
        self.assertEqual(result["wheelbase_m"], 2.87)


class ReadGeometryTest(unittest.TestCase):
    def actor(self):
        transform = NS(
            location=NS(x=0.0, y=0.0, z=0.45),
            get_forward_vector=lambda: NS(x=1.0, y=0.0, z=0.0),
            get_right_vector=lambda: NS(x=0.0, y=1.0, z=0.0),
            get_up_vector=lambda: NS(x=0.0, y=0.0, z=1.0),
        )
        return NS(
            id=7, type_id="vehicle.tesla.model3",
            bounding_box=NS(extent=EXTENT),
            get_physics_control=lambda: physics(),
            get_transform=lambda: transform,
        )

    def test_read_geometry_from_actor(self):
        result = read_geometry(self.actor(), frame_id=42)
        self.assertEqual(result["wheelbase_m"], 2.87)
        self.assertEqual(result["cg_height_m"], 0.5)
        self.assertEqual(result["frame_id"], 42)

    def test_read_failure_returns_none(self):
        actor = self.actor()
        actor.get_physics_control = lambda: (_ for _ in ()).throw(RuntimeError("rpc down"))
        self.assertIsNone(read_geometry(actor))

    def test_cache_avoids_repeat_rpc_within_ttl(self):
        calls = []
        actor = self.actor()
        original = actor.get_physics_control
        actor.get_physics_control = lambda: calls.append(1) or original()
        cache = GeometryReadbackCache(ttl_seconds=60)
        first = cache.get(actor, frame_id=1)
        second = cache.get(actor, frame_id=2)
        self.assertEqual(len(calls), 1)
        self.assertIs(first, second)




class DynamicsReadbackTest(unittest.TestCase):
    def full_physics(self):
        result = physics(
            drag_coefficient=0.3, max_rpm=6000.0,
            torque_curve=[NS(x=1000.0, y=200.0), NS(x=3000.0, y=400.0)],
            final_ratio=3.5, forward_gear_ratios=[3.0, 2.0], reverse_gear_ratios=[3.2],
            use_automatic_gears=True, gear_change_time=0.4, rev_up_moi=1.2,
            steering_curve=[NS(x=0.0, y=1.0), NS(x=100.0, y=0.5)],
        )
        for item in result.wheels:
            item.max_hand_brake_torque = 800.0
            item.affected_by_brake = True
            item.affected_by_handbrake = item.wheel_index >= 2
            item.affected_by_engine = item.wheel_index >= 2
            item.abs_enabled = True
            item.traction_control_enabled = False
            item.cornering_stiffness = 12.0
            item.spring_rate = 30000.0
            item.suspension_damping_ratio = 0.7
            item.wheel_width = 24.5
        return result

    def test_full_dynamics_readback(self):
        result = compute_geometry(bbox_extent=EXTENT, physics=self.full_physics(),
                                  ego_location=NS(x=0.0, y=0.0, z=0.45))
        dynamics = result["dynamics"]
        self.assertEqual(dynamics["mass_kg"], 1611.0)
        self.assertEqual(dynamics["center_of_mass_m"], {"x": 0.1, "y": 0.0, "z": 0.05})
        self.assertEqual(dynamics["drag_coefficient"], 0.3)
        self.assertEqual(dynamics["max_rpm"], 6000.0)
        self.assertEqual(dynamics["max_torque_nm"], 400.0)
        self.assertEqual(dynamics["torque_curve"], [[1000.0, 200.0], [3000.0, 400.0]])
        self.assertEqual(dynamics["final_ratio"], 3.5)
        self.assertEqual(dynamics["forward_gear_ratios"], [3.0, 2.0])
        self.assertEqual(dynamics["reverse_gear_ratios"], [3.2])
        self.assertIs(dynamics["use_automatic_gears"], True)
        self.assertEqual(dynamics["gear_change_time_s"], 0.4)
        self.assertEqual(dynamics["rev_up_moi"], 1.2)
        self.assertEqual(dynamics["steering_curve"], [[0.0, 1.0], [100.0, 0.5]])
        self.assertEqual([row["position"] for row in dynamics["wheels"]],
                         ["FL", "FR", "RL", "RR"])
        fl = dynamics["wheels"][0]
        self.assertEqual(fl["friction_multiplier"], 1.0)
        self.assertEqual(fl["radius_m"], 0.35)
        self.assertEqual(fl["max_steer_angle_deg"], 40.0)
        self.assertEqual(fl["max_brake_torque_nm"], 1500.0)
        self.assertEqual(fl["max_handbrake_torque_nm"], 800.0)
        self.assertIs(fl["steering_enabled"], True)
        self.assertIs(fl["handbrake_enabled"], False)
        self.assertIs(fl["abs_enabled"], True)
        self.assertIs(fl["traction_control_enabled"], False)
        self.assertEqual(fl["cornering_stiffness"], 12.0)
        self.assertEqual(fl["spring_rate"], 30000.0)
        self.assertEqual(fl["suspension_damping_ratio"], 0.7)
        self.assertEqual(fl["wheel_width_m"], 0.245)

    def test_missing_dynamics_fields_are_null_not_fabricated(self):
        result = compute_geometry(bbox_extent=EXTENT, physics=physics(),
                                  ego_location=NS(x=0.0, y=0.0, z=0.45))
        dynamics = result["dynamics"]
        self.assertEqual(dynamics["mass_kg"], 1611.0)
        self.assertIsNone(dynamics["drag_coefficient"])
        self.assertIsNone(dynamics["max_torque_nm"])
        self.assertIsNone(dynamics["torque_curve"])
        self.assertIsNone(dynamics["use_automatic_gears"])
        self.assertIsNone(dynamics["wheels"][0]["abs_enabled"])
        self.assertIsNone(dynamics["wheels"][0]["cornering_stiffness"])
        self.assertIsNone(dynamics["wheels"][0]["wheel_width_m"])
        self.assertEqual(dynamics["wheels"][0]["radius_m"], 0.35)

if __name__ == "__main__":
    unittest.main()
