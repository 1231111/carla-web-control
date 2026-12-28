"""Versioned input catalogue and pure selection/observation validation metadata."""
from __future__ import annotations
from copy import deepcopy
import math
from .exam_contracts import (OBJECT_TYPES, HEADER_FIELDS, ContractError, binary_ref, bounded_json, contract_for,
                             fail, identifier, keys, no_ground_truth, number, objects, trajectory, vector)

CATALOG_VERSION = "aw-hil.input-catalog/1"
_SENSOR_TYPES = ("perception", "end_to_end")
_DEFS = (
 ("camera_image", "相机图像", "binary", "pixel", "sensor", 120., "bgra8/rgb8/jpeg", _SENSOR_TYPES),
 ("lidar_points", "激光雷达点云", "binary", "m", "sensor", 200., "xyzi-f32le", _SENSOR_TYPES),
 ("radar_detections", "毫米波雷达", "binary", "m,m/s,rad", "sensor", 200., "velocity-left-azimuth-altitude-depth-f32le", _SENSOR_TYPES),
 ("ultrasonic_range", "近距离测距", "ranges", "m", "vehicle", 100., "range-list/1", _SENSOR_TYPES),
 ("gnss", "卫星定位", "gnss", "deg,m", "world", 200., "gnss/1", ("localization",)),
 ("imu", "惯导", "imu", "m/s2,rad/s", "vehicle", 1000., "imu/1", ("localization",)),
 ("wheel_speeds", "轮速", "wheel-speeds", "m/s", "vehicle", 1000., "wheel-speeds/1", ("localization", "control")),
 ("steering_angle", "转角", "scalar", "rad", "vehicle", 1000., "scalar/1", ("localization", "control")),
 ("ego_state", "自车观测状态（非评价真值）", "ego", "m,m/s,rad", "world", 200., "ego-state/1", ("perception", "planning", "control", "end_to_end")),
 ("map_lanes", "地图版本与车道", "map", "m", "world", 200., "map-lanes/1", ("localization", "planning", "end_to_end")),
 ("route_waypoints", "路线点", "route", "m", "world", 200., "route/1", ("planning", "control", "end_to_end")),
 ("traffic_light_observation", "交通灯观测（非真值）", "lights", "m", "world", 200., "lights/1", ("planning",)),
 ("perception_objects", "上游感知对象", "objects", "m,m/s,rad", "world", 200., "perception/1", ("planning",)),
 ("localization_pose", "上游定位状态", "localization", "m,m/s,rad", "world", 200., "localization/1", ("planning", "control")),
 ("planning_trajectory", "上游规划轨迹", "planning", "m,m/s,rad", "world", 200., "planning/1", ("control",)),
 ("cloud_bsm", "四车BSM", "bsm", "m,m/s,rad", "world", 200., "cloud-bsm/1", ("cloud_control",)),
 ("target_speed", "目标速度", "scalar", "m/s", "vehicle", 200., "scalar/1", ("planning", "control", "end_to_end")),
 ("obstacle_distance", "观测障碍距离", "scalar", "m", "vehicle", 200., "scalar/1", ("control",)),
 ("constraints", "运行限幅与冲突区", "constraints", "m,m/s,rad", "world", 200., "constraints/1", ("planning", "control", "cloud_control")),
)
CATALOG = {r[0]: dict(inputId=r[0], name=r[1], type=r[2], unit=r[3], coordinate=r[4], frequencyHz=r[5],
                     format=r[6], applicableTypes=list(r[7]), isGroundTruth=False) for r in _DEFS}
for _id, _name in (("gt_objects", "目标真值，仅评价"), ("gt_ego", "自车真值，仅评价"), ("gt_traffic_lights", "灯态真值，仅评价")):
    CATALOG[_id] = dict(inputId=_id, name=_name, type="ground-truth", unit="m,m/s,rad", coordinate="world",
                        frequencyHz=200., format="aw-hil.ground-truth/1", applicableTypes=[], isGroundTruth=True)


def get_input_catalog():
    return deepcopy(list(CATALOG.values()))

def validate_selected_inputs(object_type, selections, available_inputs=None):
    contract_for(object_type)
    if type(selections) is not list or not 1 <= len(selections) <= len(_DEFS): fail("invalid_selection", "select bounded inputs")
    available = set(available_inputs) if available_inputs is not None else set(CATALOG)
    result, seen = [], set()
    for row in selections:
        keys(row, {"inputId", "frequencyHz", "required"}, field="selected input")
        key = row["inputId"]
        if key not in CATALOG: fail("unknown_input", str(key))
        definition = CATALOG[key]
        if definition["isGroundTruth"]: fail("ground_truth_forbidden", key)
        if key in seen: fail("duplicate_input", key)
        seen.add(key)
        if object_type not in definition["applicableTypes"]: fail("incompatible_input", key + " -> " + object_type)
        number(row["frequencyHz"], .1, definition["frequencyHz"], "frequencyHz")
        if type(row["required"]) is not bool: fail("invalid_selection", "required must be bool")
        if row["required"] and key not in available: fail("input_unavailable", key)
        if row["required"] and isinstance(available_inputs, dict) and key in available_inputs:
            capacity = available_inputs[key]
            if isinstance(capacity, dict):
                if capacity.get("available") is False: fail("input_unavailable", key)
                capacity = capacity.get("frequencyHz")
            number(capacity, .1, definition["frequencyHz"], "available frequencyHz")
            if row["frequencyHz"] > capacity: fail("input_frequency_unavailable", key)
        result.append(deepcopy(row))
    required = {r["inputId"] for r in result if r["required"]}
    groups = {"perception": ({"camera_image", "lidar_points", "radar_detections", "ultrasonic_range"},),
              "localization": ({"gnss", "imu", "wheel_speeds", "steering_angle"},),
              "planning": ({"ego_state", "localization_pose"}, {"perception_objects"}, {"route_waypoints"}),
              "control": ({"ego_state", "localization_pose"}, {"planning_trajectory", "target_speed"}),
              "end_to_end": ({"camera_image", "lidar_points", "radar_detections", "ultrasonic_range"},),
              "cloud_control": ({"cloud_bsm"},)}[object_type]
    if any(not required.intersection(group) for group in groups): fail("invalid_input_combination", object_type + " lacks required source group")
    return sorted(result, key=lambda r: r["inputId"])

def _ego(data):
    keys(data, {"position", "orientation", "velocity", "speedMps"}, field="ego state")
    vector(data["position"]); vector(data["velocity"])
    keys(data["orientation"], {"roll", "pitch", "yaw"}, field="orientation")
    for v in data["orientation"].values(): number(v, -math.pi, math.pi, "angle rad")
    number(data["speedMps"], 0, 150, "speedMps")

def validate_input_value(input_id, observation, frame):
    if input_id not in CATALOG or CATALOG[input_id]["isGroundTruth"]: fail("ground_truth_forbidden", input_id)
    keys(observation, {"frameId", "simTimeSec", "health", "data", "coordinate", "unit"},
         {"sensorId", "intrinsics", "extrinsics", "width", "height", "source", "fixture"}, field=input_id)
    if observation["frameId"] != frame["frameId"] or observation["simTimeSec"] != frame["simTimeSec"]: fail("input_frame_mismatch", input_id)
    if observation["health"] not in {"healthy", "missing", "failed"}: fail("invalid_health", input_id)
    definition = CATALOG[input_id]
    if observation["coordinate"] != definition["coordinate"] or observation["unit"] != definition["unit"]: fail("input_units", input_id)
    no_ground_truth(observation)
    if observation["health"] != "healthy":
        if observation["data"] is not None: fail("invalid_health", "unhealthy inputs must not carry stale data")
        return observation
    data = observation["data"]; kind = definition["type"]
    if kind == "binary":
        binary_ref(data)
        if input_id == "camera_image" and data["bytes"] == 0: fail("invalid_reference", "camera cannot be empty")
        if "width" in observation: number(observation["width"], 1, 16384)
        if "height" in observation: number(observation["height"], 1, 16384)
    elif kind == "ego": _ego(data)
    elif kind == "scalar": number(data, -math.pi if input_id == "steering_angle" else 0, math.pi if input_id == "steering_angle" else 1e6)
    elif kind == "objects": objects(data)
    elif kind == "localization":
        keys(data, {"pose", "velocityMps", "confidence"}, field=input_id)
        from .exam_contracts import pose
        pose(data["pose"]); vector(data["velocityMps"]); number(data["confidence"], 0, 1)
    elif kind == "planning":
        keys(data, {"behavior", "trajectory", "targetSpeedMps"}, field=input_id)
        trajectory(data["trajectory"]); number(data["targetSpeedMps"], 0, 150); identifier(data["behavior"])
    elif kind == "route":
        if type(data) is not list or not 1 <= len(data) <= 4096: fail("invalid_route", input_id)
        for p in data: vector(p)
    elif kind == "gnss":
        keys(data, {"latitudeDeg", "longitudeDeg", "altitudeM"}, field=input_id)
        number(data["latitudeDeg"], -90, 90); number(data["longitudeDeg"], -180, 180); number(data["altitudeM"])
    elif kind == "imu":
        keys(data, {"accelerometer", "gyroscope", "compassRad"}, field=input_id)
        vector(data["accelerometer"]); vector(data["gyroscope"]); number(data["compassRad"], -math.pi, math.pi)
    elif kind in {"ranges", "wheel-speeds"}:
        if type(data) is not list or not 1 <= len(data) <= 32: fail("invalid_ranges", input_id)
        for v in data: number(v, 0, 1000)
    elif kind == "map":
        keys(data, {"mapId", "version", "sha256"}, {"lanes", "georeference"}, field=input_id)
        identifier(data["mapId"]); identifier(data["version"])
        if type(data["sha256"]) is not str or len(data["sha256"]) != 64 or any(c not in "0123456789abcdef" for c in data["sha256"]): fail("invalid_map", input_id)
        if "lanes" in data and (type(data["lanes"]) is not list or len(data["lanes"]) > 2048): fail("invalid_map", "lanes")
        if "georeference" in data:
            geo = data["georeference"]
            keys(geo, {"latitudeDeg", "longitudeDeg", "altitudeM", "latitudePerMeterEast", "latitudePerMeterNorth", "longitudePerMeterEast", "longitudePerMeterNorth"}, field="map georeference")
            number(geo["latitudeDeg"], -90, 90); number(geo["longitudeDeg"], -180, 180); number(geo["altitudeM"])
            for key in ("latitudePerMeterEast", "latitudePerMeterNorth", "longitudePerMeterEast", "longitudePerMeterNorth"): number(geo[key], -.01, .01, key)
            determinant = geo["latitudePerMeterEast"] * geo["longitudePerMeterNorth"] - geo["latitudePerMeterNorth"] * geo["longitudePerMeterEast"]
            if abs(determinant) < 1e-16: fail("invalid_map", "degenerate georeference plane")
    elif kind == "lights":
        if type(data) is not list or len(data) > 256: fail("invalid_lights", input_id)
        for r in data:
            keys(r, {"id", "state", "position"}, {"stopLines"}, field="light"); identifier(r["id"]); vector(r["position"])
            if r["state"] not in {"red", "yellow", "green", "unknown", "off"}: fail("invalid_lights", "state")
            if "stopLines" in r:
                lines=r["stopLines"]
                if type(lines) is not list or len(lines)>16:fail("invalid_lights","bounded stop-line list required")
                seen=set()
                for line in lines:
                    keys(line,{"id","start","end","approachYawDeg"},field="observed stop line")
                    identifier(line["id"])
                    if line["id"] in seen:fail("invalid_lights","duplicate stop-line identity")
                    seen.add(line["id"])
                    vector(line["start"]);vector(line["end"])
                    yaw=math.radians(number(line["approachYawDeg"],-180,180,"approachYawDeg"))
                    dx,dy=line["end"]["x"]-line["start"]["x"],line["end"]["y"]-line["start"]["y"]
                    length=math.hypot(dx,dy)
                    if not .1<=length<=100 or abs(line["end"]["z"]-line["start"]["z"])>2:fail("invalid_lights","nondegenerate road stop-line geometry required")
                    if abs((dx*math.cos(yaw)+dy*math.sin(yaw))/length)>.1:fail("invalid_lights","stop line must be perpendicular to approach")
    elif kind == "bsm":
        keys(data, {"vehicles", "conflictZones", "constraints"}, field="cloud BSM")
        if type(data["vehicles"]) is not list or len(data["vehicles"]) != 4: fail("invalid_bsm", "exactly four VUTs")
        ids = set()
        for v in data["vehicles"]:
            keys(v, {"vehicleId", "position", "speedMps", "headingRad", "intent", "sequence"}, field="BSM vehicle")
            identifier(v["vehicleId"]); vector(v["position"]); number(v["speedMps"], 0, 150); number(v["headingRad"], -math.pi, math.pi)
            if v["vehicleId"] in ids or type(v["sequence"]) is not int or not 0 <= v["sequence"] < 2**53: fail("invalid_bsm", "identity/sequence")
            ids.add(v["vehicleId"]); identifier(v["intent"])
    elif kind == "constraints":
        if type(data) is not dict or len(data) > 32: fail("invalid_constraints", input_id)
    bounded_json(observation)
    return observation

def select_frame_inputs(frame, object_type, selections):
    from .exam_contracts import validate_input_frame
    selected = validate_selected_inputs(object_type, selections)
    keys(frame, HEADER_FIELDS | {"inputs"}, field="source frame")
    # A source sensor package must itself be truth-free, even if the offending key was unselected.
    no_ground_truth(frame)
    picked = {**{k: frame[k] for k in HEADER_FIELDS}, "contractVersion": contract_for(object_type),
              "inputs": {r["inputId"]: deepcopy(frame["inputs"][r["inputId"]]) for r in selected if r["inputId"] in frame["inputs"]}}
    return validate_input_frame(picked, object_type, selected)

def fixed_check_frame(object_type, selections):
    """Explicit protocol fixture; not an engine observation or accepted Run evidence."""
    selected = validate_selected_inputs(object_type, selections)
    v = {"x": 0., "y": 0., "z": 0.}
    ego = {"position": v, "orientation": {"roll": 0., "pitch": 0., "yaw": 0.}, "velocity": v, "speedMps": 0.}
    point = {"timeSec": 0., "positionM": v, "headingRad": 0., "speedMps": 0.}
    data = {"camera_image": {"uri": "urn:aw-hil:health-fixture:camera", "bytes": 4, "sha256": "0" * 64, "encoding": "bgra8"},
            "lidar_points": {"uri": "urn:aw-hil:health-fixture:lidar", "bytes": 16, "sha256": "0" * 64, "encoding": "xyzi-f32le"},
            "radar_detections": {"uri": "urn:aw-hil:health-fixture:radar", "bytes": 16, "sha256": "0" * 64, "encoding": "velocity-left-azimuth-altitude-depth-f32le"},
            "ultrasonic_range": [1.], "gnss": {"latitudeDeg": 0., "longitudeDeg": 0., "altitudeM": 0.},
            "imu": {"accelerometer": v, "gyroscope": v, "compassRad": 0.}, "wheel_speeds": [0., 0., 0., 0.],
            "steering_angle": 0., "ego_state": ego, "map_lanes": {"mapId": "fixture", "version": "1", "sha256": "0" * 64},
            "route_waypoints": [v], "traffic_light_observation": [], "perception_objects": [],
            "localization_pose": {"pose": {"positionM": v, "orientationRad": v}, "velocityMps": v, "confidence": 1.},
            "planning_trajectory": {"behavior": "stop", "trajectory": [point], "targetSpeedMps": 0.},
            "target_speed": 0., "obstacle_distance": 100., "constraints": {},
            "cloud_bsm": {"vehicles": [{"vehicleId": "fixture-vut-" + str(i), "position": v, "speedMps": 0., "headingRad": 0., "intent": "stop", "sequence": 0} for i in range(4)], "conflictZones": [], "constraints": {}}}
    frame = {"contractVersion": contract_for(object_type), "runId": "health-fixture", "vehicleId": "fixture-vehicle", "frameId": 1, "simTimeSec": 0., "deadlineMs": 1000.,
             "inputs": {r["inputId"]: {"frameId": 1, "simTimeSec": 0., "health": "healthy", "data": deepcopy(data[r["inputId"]]),
                        "coordinate": CATALOG[r["inputId"]]["coordinate"], "unit": CATALOG[r["inputId"]]["unit"], "fixture": True} for r in selected}}
    from .exam_contracts import validate_input_frame
    return validate_input_frame(frame, object_type, selected)
