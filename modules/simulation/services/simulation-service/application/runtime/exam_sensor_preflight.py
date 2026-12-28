"""Prewrite sensor capability/configuration admission using native blueprints.

Only detached ActorBlueprint attributes are changed here. No actor, weather,
settings or world clock can be written. Recommended values are metadata hints,
not numeric limits; explicit supported semantic ranges are validated separately.
"""
from copy import deepcopy
import math
import re

from .exam_frames import COLLISION_SENSOR_ID, SENSOR_IDS
from .official_native_source import blueprint_manifest
from .official_scene_contract import official_hash


_NUMERIC_LIMITS = {
    "sensor_tick": (.05, .05), "channels": (1, 128), "range": (.1, 500.),
    "points_per_second": (1, 2_000_000), "rotation_frequency": (.1, 200.),
    "image_size_x": (1, 4096), "image_size_y": (1, 4096), "fov": (1., 179.),
    "horizontal_fov": (.1, 360.), "vertical_fov": (.1, 180.),
    "upper_fov": (-90., 90.), "lower_fov": (-90., 90.),
    "noise_stddev": (0., 100.), "noise_lat_stddev": (0., 100.), "noise_lon_stddev": (0., 100.),
    "noise_alt_stddev": (0., 100.), "noise_seed": (0, 2**31-1),
    "dropoff_general_rate": (0., 1.), "dropoff_zero_intensity": (0., 1.),
    "dropoff_intensity_limit": (0., 1.), "atmosphere_attenuation_rate": (0., 1.),
    "noise_accel_stddev_x": (0., 100.), "noise_accel_stddev_y": (0., 100.), "noise_accel_stddev_z": (0., 100.),
    "noise_gyro_stddev_x": (0., 100.), "noise_gyro_stddev_y": (0., 100.), "noise_gyro_stddev_z": (0., 100.),
}


def _typed(value, kind):
    kind = kind.rsplit(".", 1)[-1]
    if kind == "Bool":
        if type(value) is bool: return value
        if type(value) is str and value.lower() in {"true", "false"}: return value.lower() == "true"
        raise ValueError("native Bool requires true/false")
    if kind == "Int":
        if type(value) is int: return value
        if type(value) is str and re.fullmatch(r"[+-]?[0-9]+", value): return int(value)
        raise ValueError("native Int requires an exact integer")
    if kind == "Float":
        if type(value) not in (int, float, str): raise ValueError("native Float requires a finite number")
        result = float(value)
        if not math.isfinite(result): raise ValueError("native Float requires a finite number")
        return result
    if kind == "String":
        if type(value) is not str or len(value) > 4096: raise ValueError("bounded native String required")
        return value
    if kind == "RGBColor":
        if type(value) is not str: raise ValueError("native RGBColor requires explicit r,g,b text")
        channels = value.split(",")
        if len(channels) != 3 or any(re.fullmatch(r"[0-9]{1,3}", part) is None or not 0 <= int(part) <= 255 for part in channels):
            raise ValueError("native RGBColor channel out of range")
        return tuple(int(part) for part in channels)
    raise ValueError("native sensor attribute type is unsupported: " + kind)


def _wire(value, kind):
    if kind.rsplit(".", 1)[-1] == "Bool": return "true" if value else "false"
    if kind.rsplit(".", 1)[-1] == "RGBColor": return ",".join(str(channel) for channel in value)
    return str(value)


def _native_attribute_value(attribute, kind):
    kind=kind.rsplit(".",1)[-1]
    method={"Float":"as_float","Int":"as_int","Bool":"as_bool","String":"as_str","RGBColor":"as_color"}[kind]
    reader=getattr(attribute,method,None)
    if not callable(reader):raise ValueError("native sensor attribute typed getter unavailable: "+method)
    value=reader()
    if kind=="RGBColor":return tuple(int(getattr(value,channel)) for channel in ("r","g","b"))
    return _typed(value,kind)


def validate_evaluation_sensor_binding(binding):
    expected = {"collision": {"contractVersion": "aw-hil.evaluation-sensor-binding/1",
                "source": "carla-native-event", "blueprintId": COLLISION_SENSOR_ID,
                "binding": "per-tested-vehicle", "algorithmInput": False}}
    if (type(binding) is not dict or type(binding.get("collision")) is not dict
            or binding["collision"].get("algorithmInput") is not False or binding != expected):
        raise ValueError("frozen collision evaluation source binding is missing or invalid; freeze a new task")
    return deepcopy(binding)


def validate_sensor_configuration(plan, world):
    selected = {selection["inputId"] for obj in plan["objects"] for selection in obj["selectedInputs"]}
    config = plan["sensorConfig"]
    if type(config) is not dict or set(config) - SENSOR_IDS.keys():
        raise ValueError("only supported native sensor configuration keys may be frozen")
    required = selected & SENSOR_IDS.keys()
    if not required <= config.keys(): raise ValueError("selected native sensor lacks frozen configuration")
    library = world.get_blueprint_library()
    rows = []
    for input_id in sorted(config):
        row = config[input_id]
        if type(row) is not dict or set(row) != {"attributes", "mount"} or type(row["attributes"]) is not dict:
            raise ValueError("complete frozen native sensor attributes and mount required: " + input_id)
        attrs, mount = row["attributes"], row["mount"]
        if not attrs or "sensor_tick" not in attrs or len(attrs) > 128:
            raise ValueError("sensor_tick=.05 must be explicitly frozen; runtime defaults cannot replace task configuration")
        if (type(mount) is not dict or not {"x", "y", "z"} <= mount.keys()
                or set(mount) - {"x", "y", "z", "yawRad", "pitchRad", "rollRad"}
                or any(type(value) not in (int, float) or not math.isfinite(value) or abs(value) > (math.pi if key.endswith("Rad") else 100.)
                       for key, value in mount.items())):
            raise ValueError("explicit finite sensor mount in metres/radians required")
        blueprint = library.find(SENSOR_IDS[input_id])
        if blueprint is None or blueprint.id != SENSOR_IDS[input_id]: raise ValueError("native sensor blueprint absent: " + input_id)
        before = blueprint_manifest(blueprint)
        metadata = {attr["id"]: attr for attr in before["attributes"]}
        requested, effective = {}, {}
        for name, value in attrs.items():
            if type(name) is not str or name not in metadata: raise ValueError("unsupported native sensor attribute: " + str(name))
            attr = metadata[name]
            if attr["isModifiable"] is not True: raise ValueError("native sensor attribute is read-only: " + name)
            parsed = _typed(value, attr["type"])
            if attr["type"].rsplit(".",1)[-1] in {"Float", "Int"}:
                if name not in _NUMERIC_LIMITS: raise ValueError("native numeric sensor setting has no verified provider range: " + name)
                low, high = _NUMERIC_LIMITS[name]
                if not low <= parsed <= high: raise ValueError("native sensor setting outside provider range: " + name)
            try:
                blueprint.set_attribute(name, _wire(parsed, attr["type"]))
            except (RuntimeError, ValueError) as exc:
                raise ValueError("native SDK rejected sensor attribute " + name + ": " + str(exc)) from exc
            observed_attribute = next((entry for entry in blueprint if entry.id == name), None)
            native_value = _native_attribute_value(observed_attribute, attr["type"])
            native_type = attr["type"].rsplit(".",1)[-1]
            if (not math.isclose(native_value, parsed, rel_tol=1e-6, abs_tol=1e-8)
                    if native_type == "Float" else native_value != parsed):
                raise ValueError("native SDK changed frozen sensor attribute: " + name)
            requested[name], effective[name] = deepcopy(value), _wire(native_value,attr["type"])
        if "lower_fov" in effective and "upper_fov" in effective and float(effective["lower_fov"]) > float(effective["upper_fov"]):
            raise ValueError("native lidar lower_fov cannot exceed upper_fov")
        if not math.isclose(_typed(effective["sensor_tick"], metadata["sensor_tick"]["type"]), .05, rel_tol=1e-6, abs_tol=1e-8):
            raise ValueError("exact-frame native sensor provider requires frozen 20 Hz")
        rows.append({"inputId": input_id, "blueprintId": blueprint.id, "selected": input_id in required,
            "manifestSha256": official_hash(before), "requestedAttributes": requested,
            "effectiveAttributes": effective, "mount": deepcopy(mount), "worldWritten": False})
    # Evaluation-only native callback. It is frozen separately and never enters
    # an algorithm's selectedInputs or input packet.
    validate_evaluation_sensor_binding(plan.get("evaluationSensors"))
    collision = library.find(COLLISION_SENSOR_ID)
    if collision is None or collision.id != COLLISION_SENSOR_ID:
        raise ValueError("native collision sensor blueprint absent or substituted")
    collision_manifest = blueprint_manifest(collision)
    rows.append({"inputId": "collision", "blueprintId": collision.id, "selected": False,
                 "evaluationOnly": True, "source": "carla-native-event", "algorithmInput": False,
                 "manifestSha256": official_hash(collision_manifest), "requestedAttributes": {},
                 "effectiveAttributes": {}, "mount": {"x": 0., "y": 0., "z": 0.}, "worldWritten": False})
    return {"schemaVersion": "aw-hil.exam-sensor-preflight/1", "sensors": rows,
        "worldWritten": False, "productionAccepted": False}
