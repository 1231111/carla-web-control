"""车辆几何/物理参数引擎回读。

从自车 Actor 的物理控制（get_physics_control）与包围盒读取真实数值：
包围盒长宽高、四轮位置算轴距/前轮距/后轮距、质心高度、轮胎半径、
最大转向角、最大制动扭矩、轮胎摩擦系数、试验质量。

只读不写；读不到或数值不合理时返回 None，前端如实显示未接入，不造假。
物理控制是 RPC，调用方应缓存（见 GeometryReadbackCache），不要逐帧读。
"""
from __future__ import annotations

import math
import threading
import time
from typing import Any

from .physics_fields import native_value

POSITIONS = ("front_left", "front_right", "rear_left", "rear_right")
WHEEL_POSITIONS = ("FL", "FR", "RL", "RR")


def _num(value: Any) -> float | None:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    value = float(value)
    return value if math.isfinite(value) else None


def _xyz(value: Any) -> tuple[float, float, float] | None:
    parts = tuple(_num(getattr(value, axis, None)) for axis in "xyz")
    return parts if all(part is not None for part in parts) else None  # type: ignore[return-value]


def _dist(a: tuple[float, float, float], b: tuple[float, float, float]) -> float:
    return math.dist(a, b)


def _mid(a: tuple[float, float, float], b: tuple[float, float, float]) -> tuple[float, float, float]:
    return tuple((x + y) / 2 for x, y in zip(a, b))  # type: ignore[return-value]


def _rounded(value: Any, digits: int = 6) -> float | None:
    number = _num(value)
    return round(number, digits) if number is not None else None


def _bool_or_none(value: Any) -> bool | None:
    return value if type(value) is bool else None


def _curve_readback(value: Any) -> list[list[float]] | None:
    """曲线回读 [[x, y], ...]；字段缺失/为空/点不合法时 None，不造假。"""
    if not isinstance(value, (list, tuple)) or not value:
        return None
    points = []
    for point in value:
        if isinstance(point, (list, tuple)) and len(point) == 2:
            x, y = _num(point[0]), _num(point[1])
        else:
            x, y = _num(getattr(point, "x", None)), _num(getattr(point, "y", None))
        if x is None or y is None:
            return None
        points.append([round(x, 6), round(y, 6)])
    return points


def _ratios_readback(value: Any) -> list[float] | None:
    if not isinstance(value, (list, tuple)) or not value:
        return None
    ratios = [_num(item) for item in value]
    return [round(item, 6) for item in ratios] if all(item is not None for item in ratios) else None  # type: ignore[arg-type]


def compute_dynamics(physics: Any, wheels: list) -> dict:
    """动力学全参数引擎回读；缺失字段为 null。

    cornering_stiffness / spring_rate / suspension_damping_ratio /
    wheel_width_m 为蓝图只读值（apply 不写），仅回读显示。
    wheel_radius / wheel_width 引擎单位为 cm，回读换算为 m。
    """
    torque_curve = _curve_readback(getattr(physics, "torque_curve", None))
    com = _xyz(getattr(physics, "center_of_mass", None))
    wheel_rows = []
    for position, wheel in zip(WHEEL_POSITIONS, wheels):
        radius_cm = _num(native_value(wheel, "wheel_radius"))
        width_cm = _num(getattr(wheel, "wheel_width", None))
        wheel_rows.append({
            "position": position,
            "friction_multiplier": _rounded(native_value(wheel, "friction_force_multiplier")),
            "radius_m": round(radius_cm / 100.0, 6) if radius_cm is not None else None,
            "max_steer_angle_deg": _rounded(getattr(wheel, "max_steer_angle", None)),
            "max_brake_torque_nm": _rounded(getattr(wheel, "max_brake_torque", None)),
            "max_handbrake_torque_nm": _rounded(native_value(wheel, "max_hand_brake_torque")),
            "steering_enabled": _bool_or_none(getattr(wheel, "affected_by_steering", None)),
            "brake_enabled": _bool_or_none(getattr(wheel, "affected_by_brake", None)),
            "handbrake_enabled": _bool_or_none(getattr(wheel, "affected_by_handbrake", None)),
            "engine_enabled": _bool_or_none(getattr(wheel, "affected_by_engine", None)),
            "abs_enabled": _bool_or_none(getattr(wheel, "abs_enabled", None)),
            "traction_control_enabled": _bool_or_none(getattr(wheel, "traction_control_enabled", None)),
            "cornering_stiffness": _rounded(getattr(wheel, "cornering_stiffness", None)),
            "spring_rate": _rounded(getattr(wheel, "spring_rate", None)),
            "suspension_damping_ratio": _rounded(getattr(wheel, "suspension_damping_ratio", None)),
            "wheel_width_m": round(width_cm / 100.0, 6) if width_cm is not None else None,
        })
    mass = _num(getattr(physics, "mass", None))
    return {
        "mass_kg": round(mass, 3) if mass is not None and mass > 0 else None,
        "center_of_mass_m": (
            {"x": round(com[0], 6), "y": round(com[1], 6), "z": round(com[2], 6)}
            if com is not None else None
        ),
        "drag_coefficient": _rounded(getattr(physics, "drag_coefficient", None)),
        "max_rpm": _rounded(getattr(physics, "max_rpm", None)),
        "max_torque_nm": (_rounded(physics.max_torque) if hasattr(physics, "max_torque")
                          else max(point[1] for point in torque_curve) if torque_curve else None),
        "torque_curve": torque_curve,
        "final_ratio": _rounded(getattr(physics, "final_ratio", None)),
        "forward_gear_ratios": _ratios_readback(getattr(physics, "forward_gear_ratios", None)),
        "reverse_gear_ratios": _ratios_readback(getattr(physics, "reverse_gear_ratios", None)),
        "use_automatic_gears": _bool_or_none(native_value(physics, "use_automatic_gears")),
        "gear_change_time_s": _rounded(native_value(physics, "gear_change_time")),
        "rev_up_moi": _rounded(getattr(physics, "rev_up_moi", None)),
        "steering_curve": _curve_readback(getattr(physics, "steering_curve", None)),
        "wheels": wheel_rows,
    }


def compute_geometry(
    *,
    bbox_extent: Any,
    physics: Any,
    ego_location: Any = None,
    basis: tuple[Any, Any, Any] | None = None,
    frame_id: int | None = None,
) -> dict | None:
    """由包围盒 extent 与物理控制对象计算几何回读字典；关键字段缺失返回 None。"""
    extent = _xyz(bbox_extent)
    wheels = list(getattr(physics, "wheels", None) or [])
    if extent is None or len(wheels) != 4:
        return None
    centers: list[tuple[float, float, float]] = []
    radii: list[float] = []
    friction: list[float] = []
    brake_torque: list[float] = []
    steer_angles: list[float] = []
    for index, wheel in enumerate(wheels):
        wheel_index = getattr(wheel, "wheel_index", index)
        if wheel_index != index:
            return None
        center = _xyz(getattr(wheel, "location", None))
        if not hasattr(wheel, "location"):
            # CARLA 0.9.16 returns PhysX wheel world coordinates in centimetres.
            legacy = _xyz(getattr(wheel, "position", None))
            center = tuple(axis / 100.0 for axis in legacy) if legacy is not None else None
        radius_cm = _num(native_value(wheel, "wheel_radius"))
        if center is None or radius_cm is None or radius_cm <= 0:
            return None
        centers.append(center)
        radii.append(radius_cm / 100.0)
        factor = _num(native_value(wheel, "friction_force_multiplier"))
        if factor is not None:
            friction.append(factor)
        torque = _num(getattr(wheel, "max_brake_torque", None))
        if torque is not None:
            brake_torque.append(torque)
        if getattr(wheel, "affected_by_steering", True):
            angle = _num(getattr(wheel, "max_steer_angle", None))
            if angle is not None and angle > 0:
                steer_angles.append(angle)

    front_mid = _mid(centers[0], centers[1])
    rear_mid = _mid(centers[2], centers[3])
    wheelbase = _dist(front_mid, rear_mid)
    front_track = _dist(centers[0], centers[1])
    rear_track = _dist(centers[2], centers[3])
    if not (0.5 < wheelbase < 10 and 0.5 < front_track < 4 and 0.5 < rear_track < 4):
        return None

    # 质心高度：质心设定值是相对 Actor 原点的偏移，经车体基向量转到世界系，
    # 再减去四轮接地点平均高度（轮心 z - 半径），得到离地高度。
    cg_height: float | None = None
    com = _xyz(getattr(physics, "center_of_mass", None))
    origin = _xyz(ego_location) if ego_location is not None else None
    if com is not None and origin is not None:
        if basis is not None:
            vectors = [_xyz(vector) for vector in basis]
            if all(vector is not None for vector in vectors):
                world_z = origin[2] + sum(com[i] * vectors[i][2] for i in range(3))  # type: ignore[index]
            else:
                world_z = origin[2] + com[2]
        else:
            world_z = origin[2] + com[2]
        ground_z = sum(center[2] - radius for center, radius in zip(centers, radii)) / 4
        height = world_z - ground_z
        if 0.05 < height < 2.5:
            cg_height = round(height, 3)

    mass = _num(getattr(physics, "mass", None))
    return {
        "source": "carla_physics_control",
        "source_label": "引擎回读",
        "frame_id": frame_id,
        "length_m": round(extent[0] * 2, 3),
        "width_m": round(extent[1] * 2, 3),
        "height_m": round(extent[2] * 2, 3),
        "wheelbase_m": round(wheelbase, 3),
        "front_track_m": round(front_track, 3),
        "rear_track_m": round(rear_track, 3),
        "cg_height_m": cg_height,
        "tire_radius_m": round(sum(radii) / len(radii), 3),
        "max_steer_angle_deg": round(max(steer_angles), 2) if steer_angles else None,
        "max_brake_torque_nm": round(max(brake_torque), 1) if brake_torque else None,
        "tire_friction_multiplier": (
            round(sum(friction) / len(friction), 3) if len(friction) == 4 else None
        ),
        "tire_friction_per_wheel": [round(value, 3) for value in friction] if len(friction) == 4 else None,
        "mass_kg": round(mass, 1) if mass is not None and mass > 0 else None,
        "dynamics": compute_dynamics(physics, wheels),
    }


def read_geometry(actor: Any, transform: Any = None, frame_id: int | None = None) -> dict | None:
    """读一次自车几何回读；任何异常都返回 None，不影响状态接口其余字段。"""
    try:
        if transform is None:
            transform = actor.get_transform()
        basis = None
        try:
            basis = (
                transform.get_forward_vector(),
                transform.get_right_vector(),
                transform.get_up_vector(),
            )
        except Exception:
            basis = None
        return compute_geometry(
            bbox_extent=actor.bounding_box.extent,
            physics=actor.get_physics_control(),
            ego_location=transform.location,
            basis=basis,
            frame_id=frame_id,
        )
    except Exception:
        return None


class GeometryReadbackCache:
    """按 Actor 缓存几何回读，默认 2 秒刷新一次，避免状态接口逐帧 RPC。"""

    def __init__(self, ttl_seconds: float = 2.0):
        self.ttl = ttl_seconds
        self._lock = threading.Lock()
        self._key: tuple[Any, Any] | None = None
        self._value: dict | None = None
        self._at = 0.0

    def get(self, actor: Any, transform: Any = None, frame_id: int | None = None) -> dict | None:
        key = (getattr(actor, "id", None), getattr(actor, "type_id", None))
        now = time.monotonic()
        with self._lock:
            if key == self._key and now - self._at < self.ttl:
                return self._value
        value = read_geometry(actor, transform=transform, frame_id=frame_id)
        with self._lock:
            self._key, self._value, self._at = key, value, now
        return value
