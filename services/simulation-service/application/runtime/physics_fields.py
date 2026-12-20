"""Equivalent SDK property names used for native readback and writes.

The 0.9 tire factor remains a per-wheel setting, never measured road μ.
Missing features such as per-wheel ABS have no fallback.
"""

_LEGACY = {
    "wheel_radius": "radius",                       # centimetres in both SDKs
    "friction_force_multiplier": "tire_friction",
    "max_hand_brake_torque": "max_handbrake_torque",
    "use_automatic_gears": "use_gear_autobox",
    "gear_change_time": "gear_switch_time",
}


def native_field(obj, name):
    return name if hasattr(obj, name) else _LEGACY.get(name, name)


def native_value(obj, name):
    return getattr(obj, native_field(obj, name), None)
