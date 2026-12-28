"""Exact native-frame observations; truth never enters an algorithm input packet.

CARLA uses X forward/east, Y right/south, Z up. The public exam boundary is
right-handed ENU/world and forward-left-up/body, in metres and radians.
This component has no tick, actor-spawn or control capability.
"""
from __future__ import annotations

from collections import defaultdict
from array import array
from copy import deepcopy
import hashlib
import math
import threading
import time
import sys

from cluster_runtime.input_catalog import CATALOG
from cluster_runtime.safety_observation import (SAFETY_OBSERVATION_VERSION,
    validate_geometry_observation, native_obb, obb_overlap_3d)
from .collision_evidence import CollisionFrameObservations


GROUND_TRUTH_VERSION = "aw-hil.ground-truth/1"
SENSOR_IDS = {"camera_image": "sensor.camera.rgb", "lidar_points": "sensor.lidar.ray_cast",
              "radar_detections": "sensor.other.radar", "gnss": "sensor.other.gnss", "imu": "sensor.other.imu"}
COLLISION_SENSOR_ID = "sensor.other.collision"
ENCODINGS = {"camera_image": "bgra8", "lidar_points": "xyzi-f32le",
             "radar_detections": "velocity-left-azimuth-altitude-depth-f32le"}


class FrameUnavailable(RuntimeError):
    pass


def enu_vector(value):
    result = {"x": float(value.x), "y": -float(value.y), "z": float(value.z)}
    if not all(math.isfinite(item) for item in result.values()):
        raise FrameUnavailable("nonfinite native vector")
    return result


def enu_pose(transform):
    rotation = transform.rotation
    return {"position": enu_vector(transform.location),
            "orientation": {"roll": math.radians(rotation.roll), "pitch": -math.radians(rotation.pitch),
                            "yaw": -math.radians(rotation.yaw)}}


def _rotation(pose):
    r, p, y = (pose["orientation"][k] for k in ("roll", "pitch", "yaw"))
    cr, sr, cp, sp, cy, sy = math.cos(r), math.sin(r), math.cos(p), math.sin(p), math.cos(y), math.sin(y)
    return ((cy*cp, cy*sp*sr-sy*cr, cy*sp*cr+sy*sr),
            (sy*cp, sy*sp*sr+cy*cr, sy*sp*cr-cy*sr), (-sp, cp*sr, cp*cr))


def relative_pose(sensor_pose, body_pose):
    """Rigid sensor-to-body extrinsics, with both input poses in ENU."""
    body, sensor = _rotation(body_pose), _rotation(sensor_pose)
    relative = [[sum(body[k][i]*sensor[k][j] for k in range(3)) for j in range(3)] for i in range(3)]
    delta = [sensor_pose["position"][k]-body_pose["position"][k] for k in ("x", "y", "z")]
    position = dict(zip(("x", "y", "z"), (sum(body[k][i]*delta[k] for k in range(3)) for i in range(3))))
    return {"position": position, "orientation": {
        "roll": math.atan2(relative[2][1], relative[2][2]),
        "pitch": math.asin(max(-1., min(1., -relative[2][0]))),
        "yaw": math.atan2(relative[1][0], relative[0][0])}}


def _body_vector(value, extrinsics):
    matrix = _rotation(extrinsics)
    return dict(zip(("x", "y", "z"), (sum(matrix[i][j]*value[k] for j,k in enumerate(("x","y","z"))) for i in range(3))))


def _convert_binary(key, payload):
    if key == "camera_image":
        return payload
    values = array("f")
    values.frombytes(payload)
    if sys.byteorder != "little": values.byteswap()
    if len(values) % 4 or any(not math.isfinite(v) for v in values):
        raise ValueError("invalid native sensor records")
    # Reflection of sensor Y: lidar points and radar azimuth become left-positive.
    for offset in range(1, len(values), 4): values[offset] = -values[offset]
    if sys.byteorder != "little": values.byteswap()
    return values.tobytes()


def native_ego(actor_snapshot):
    state = enu_pose(actor_snapshot.get_transform())
    state["velocity"] = enu_vector(actor_snapshot.get_velocity())
    state["speedMps"] = math.sqrt(sum(item * item for item in state["velocity"].values()))
    return state


def object_class(actor):
    if actor.type_id.startswith("walker."):
        return "pedestrian"
    if actor.type_id.startswith("vehicle."):
        attrs = actor.attributes
        base = attrs.get("base_type", "")
        if base in {"bicycle", "motorcycle", "bus", "truck"}:
            return base
        return "vehicle"
    return "obstacle"


class NativeFrameCapture:
    """Bounded callback buffer for one frozen run and its owned sensor handles.

    A missing/misaligned sensor is an error. It is never filled from a previous
    callback or from ground truth. The blob sink must durably confirm exact
    bytes before a reference can be delivered to an algorithm.
    """

    def __init__(self, run_id, vehicle_id, ego, sensors, blob_sink, *, capacity=4,
                 expected_collision_source_id=None, geometry_participants=()):
        if not run_id or not vehicle_id or capacity < 2:
            raise ValueError("run, vehicle and bounded buffer required")
        self.run_id, self.vehicle_id, self.ego = run_id, vehicle_id, ego
        self.sensors, self.blob_sink = dict(sensors), blob_sink
        self.geometry_participants = tuple(geometry_participants or ())
        self.capacity = capacity
        self._condition = threading.Condition()
        self._measurements = defaultdict(dict)
        self._collision_observations = CollisionFrameObservations(run_id, vehicle_id, ego.id,
            getattr(self.sensors.get("collision"), "id", None),
            expected_source_id=expected_collision_source_id)
        self._failures = {}
        self._closed = False
        self._floor = -1
        self._listening = set()

    def bind_safety(self, plan, participants):
        """Bind only the pre-frozen semantic roster; native IDs are readbacks."""
        self.safety_plan = deepcopy(plan)
        self.safety_participants = dict(participants)
        self.geometry_participants = tuple({"actorId": pair["participantActorId"],
            "sourceId": pair["sourceId"], "actor": participants[pair["participantActorId"]]}
            for pair in plan["geometry"]["expectedPairs"] if pair["egoActorId"] == self.vehicle_id)

    def observe_geometry(self, world, snapshot):
        frame, seconds = snapshot.frame, snapshot.timestamp.elapsed_seconds
        participants = getattr(self, "safety_participants", {})
        policy = getattr(self, "safety_plan", {}).get("geometry", {})
        factor = policy.get("inflationFactor", 1.0)
        tolerance = policy.get("overlapToleranceM", 1e-7)
        ego_state = snapshot.find(self.ego.id)
        if ego_state is None:
            raise FrameUnavailable("frozen ego missing from geometry snapshot")
        ego_box = native_obb(self.vehicle_id, ego_state, self.ego.bounding_box,
            frame_id=frame, sim_time_sec=seconds, world_id=str(world.id))
        expected_pairs, overlaps, missing = [], [], []
        for participant in self.geometry_participants:
            actor_id, source_id = participant["actorId"], participant["sourceId"]
            expected_pairs.append({"sourceId": source_id, "egoActorId": self.vehicle_id, "participantActorId": actor_id})
            actor = participant["actor"]
            state = snapshot.find(actor.id)
            if state is None:
                missing.append(source_id)
                continue
            other_box = native_obb(actor_id, state, actor.bounding_box,
                frame_id=frame, sim_time_sec=seconds, world_id=str(world.id))
            scaled = []
            for raw_box in (ego_box, other_box):
                box = deepcopy(raw_box)
                box["halfExtents"] = {key:value*factor for key,value in box["halfExtents"].items()}
                scaled.append(box)
            result = obb_overlap_3d(*scaled, tolerance=tolerance)
            overlaps.append({"sourceId": source_id, "egoActorId": self.vehicle_id,
                "participantActorId": actor_id, "egoBox": deepcopy(ego_box), "participantBox": other_box,
                "status": "overlap" if result["overlap"] else "separated", "overlap": result["overlap"],
                "signedGapM": result["signedGapM"], "penetrationDepthM": result["penetrationDepthM"],
                "separatingAxis": result["separatingAxis"], "frameId": frame, "simTimeSec": seconds,
                "source": "carla-native-snapshot.find"})
        geometry = {"contractVersion": SAFETY_OBSERVATION_VERSION, "runId": self.run_id,
            "vehicleId": self.vehicle_id, "frameId": frame, "simTimeSec": seconds,
            "worldId": str(world.id), "source": "carla-native-snapshot.find", "egoBox": ego_box,
            "complete": not missing, "bboxPolicy": {key: deepcopy(value) for key, value in policy.items() if key != "expectedPairs"},
            "expectedPairs": expected_pairs, "overlaps": overlaps, "missingSources": missing,
            "trafficLights": {"expectedSources": [], "observations": [], "missingSources": [], "complete": True},
            "scriptTriggers": {"expectedSources": [], "observations": [], "missingSources": [], "complete": True}}
        if hasattr(self, "safety_plan"):
            from cluster_runtime.exam_contracts import canonical_hash
            geometry["safetyPlanSha256"] = canonical_hash(self.safety_plan)
        return geometry

    def start(self):
        for input_id, sensor in self.sensors.items():
            expected = SENSOR_IDS.get(input_id, "sensor.other.collision" if input_id == "collision" else None)
            if expected is None or sensor.type_id != expected or getattr(sensor.parent, "id", None) != self.ego.id:
                self.close()
                raise FrameUnavailable("sensor type or parent differs from frozen registration")
            sensor.listen(lambda data, key=input_id: self._accept(key, data))
            self._listening.add(input_id)

    def _accept(self, key, data):
        if key == "collision":
            # Native event-only callbacks have no empty/end-of-frame message.
            # Keep late and duplicate callbacks as evidence instead of silently
            # discarding everything at or below the collected frame floor.
            self._collision_observations.observe(data)
            return
        try:
            frame, seconds = data.frame, float(data.timestamp)
            if type(frame) is not int or frame < 0 or not math.isfinite(seconds):
                raise ValueError("invalid native callback clock")
            if key in ENCODINGS:
                payload = bytes(data.raw_data)
                metadata = {"encoding": ENCODINGS[key]}
                if key == "camera_image":
                    metadata.update(width=data.width, height=data.height)
                    if len(payload) != data.width * data.height * 4:
                        raise ValueError("RGB camera payload byte count mismatch")
                elif len(payload) % 16:
                    raise ValueError("native point record is not 16 bytes")
                payload = _convert_binary(key, payload)
                record = (seconds, payload, metadata, enu_pose(data.transform))
            elif key == "gnss":
                record = (seconds, {"latitudeDeg": data.latitude, "longitudeDeg": data.longitude,
                                    "altitudeM": data.altitude}, enu_pose(data.transform))
            elif key == "imu":
                record = (seconds, {"accelerometer": enu_vector(data.accelerometer),
                                    "gyroscope": {"x": -data.gyroscope.x, "y": data.gyroscope.y,
                                                  "z": -data.gyroscope.z}, "compassRad": math.remainder(float(data.compass), 2*math.pi)}, enu_pose(data.transform))
            else:
                raise ValueError("unknown sensor input")
            with self._condition:
                if self._closed or frame <= self._floor:
                    return
                if frame in self._measurements[key]:
                    raise ValueError("duplicate native sensor frame")
                self._measurements[key][frame] = record
                while len(self._measurements[key]) > self.capacity:
                    del self._measurements[key][min(self._measurements[key])]
                self._condition.notify_all()
        except Exception as exc:
            with self._condition:
                self._failures[key] = str(exc)
                self._condition.notify_all()

    def collect(self, world, snapshot, selected_ids, *, timeout=2.0, safety_plan_hash=None):
        frame, seconds = snapshot.frame, snapshot.timestamp.elapsed_seconds
        ego_snapshot = snapshot.find(self.ego.id)
        if world.get_snapshot().frame != frame:
            raise FrameUnavailable("native world advanced outside the sole frame clock")
        if ego_snapshot is None:
            raise FrameUnavailable("frozen ego absent from exact native snapshot")
        selected = set(selected_ids)
        needed = selected & SENSOR_IDS.keys()
        deadline = time.monotonic() + timeout
        with self._condition:
            if frame <= self._floor or self._closed:
                raise FrameUnavailable("repeated, old or closed native frame")
            while any(frame not in self._measurements[key] for key in needed):
                if self._closed or self._failures:
                    raise FrameUnavailable("native sensor failed: " + str(self._failures))
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    raise FrameUnavailable("missing exact sensor frame; stale substitution prohibited")
                self._condition.wait(remaining)
            raw = {key: self._measurements[key].pop(frame) for key in needed}
            self._floor = frame
            for values in self._measurements.values():
                for old in [number for number in values if number <= frame]:
                    values.pop(old, None)
        shared_collision = getattr(self, "shared_collision_frame", None)
        if shared_collision is not None and shared_collision[0] == frame:
            collisions = deepcopy(shared_collision[1])
            collision_receipt = deepcopy(shared_collision[2])
            collision_receipt.pop("sourceReceipts", None)
            collision_receipt["vehicleId"] = self.vehicle_id
        else:
            collisions, collision_receipt = self._collision_observations.frame(frame, seconds)
        ego = native_ego(ego_snapshot)
        algorithm_ego = deepcopy(ego)
        if hasattr(self.ego, "bounding_box"):
            bbox = self.ego.bounding_box
            ego["dimensions"] = {"x": 2. * float(bbox.extent.x),
                                 "y": 2. * float(bbox.extent.y),
                                 "z": 2. * float(bbox.extent.z)}
        # CARLA's actor snapshot is the primary safety source.  Preserve the
        # measured ego bounding-box dimensions and world centre instead of
        # deriving them from a later received row.
        ego_transform = enu_pose(ego_snapshot.get_transform())
        ego_box = getattr(self.ego, "bounding_box", None)
        if ego_box is not None:
            ego_center = enu_vector(ego_box.location)
            ego_rotation = _rotation(ego_transform)
            ego_position = {axis: ego_transform["position"][axis] + sum(ego_rotation[i][j] * ego_center[k]
                for j, k in enumerate(("x", "y", "z"))) for i, axis in enumerate(("x", "y", "z"))}
            ego["dimensions"] = {axis: 2 * float(getattr(ego_box.extent, axis)) for axis in ("x", "y", "z")}
            ego["bboxCenter"] = ego_position
        inputs = {}
        for key, record in raw.items():
            stamp = record[0]
            if abs(stamp - seconds) > 1e-6:
                raise FrameUnavailable("sensor timestamp differs from native snapshot")
            sensor = self.sensors[key]
            if key in ENCODINGS:
                _, payload, meta, pose = record
                digest = hashlib.sha256(payload).hexdigest()
                reference = self.blob_sink(self.run_id, self.vehicle_id, frame, key, payload, meta)
                if (not isinstance(reference, dict) or reference.get("bytes") != len(payload)
                        or reference.get("sha256") != digest or reference.get("encoding") != meta["encoding"]):
                    raise FrameUnavailable("binary persistence receipt does not match source bytes")
                data = reference
            else:
                _, data, pose = record
            observation = {"frameId": frame, "simTimeSec": seconds, "health": "healthy", "data": data,
                           "coordinate": CATALOG[key]["coordinate"], "unit": CATALOG[key]["unit"], "sensorId": str(sensor.id),
                           "extrinsics": relative_pose(pose, enu_pose(ego_snapshot.get_transform())), "source": "carla-native-sensor"}
            if key == "imu":
                observation["data"] = {**data, "accelerometer": _body_vector(data["accelerometer"], observation["extrinsics"]),
                                       "gyroscope": _body_vector(data["gyroscope"], observation["extrinsics"])}
            if key == "camera_image":
                width, height = meta["width"], meta["height"]
                focal = width / (2 * math.tan(math.radians(float(sensor.attributes["fov"])) / 2))
                observation["intrinsics"] = {"fx": focal, "fy": focal, "cx": width / 2, "cy": height / 2}
                observation.update(width=width, height=height)
            inputs[key] = observation
        if "ego_state" in selected:
            inputs["ego_state"] = {"frameId": frame, "simTimeSec": seconds, "health": "healthy", "data": algorithm_ego,
                                   "coordinate": "world", "unit": "m,m/s,rad"}
        objects, signals = [], []
        for actor in world.get_actors():
            state = snapshot.find(actor.id)
            if actor.type_id == "traffic.traffic_light":
                signals.append({"id": str(actor.id), "state": str(actor.get_state()).lower(),
                                "position": enu_vector(actor.get_transform().location)})
            elif state is not None and actor.id != self.ego.id and actor.type_id.startswith(("vehicle.", "walker.")):
                pose = enu_pose(state.get_transform())
                extent = actor.bounding_box.extent
                center = enu_vector(actor.bounding_box.location)
                rotation = _rotation(pose)
                position = {axis: pose["position"][axis] + sum(rotation[i][j]*center[k] for j,k in enumerate(("x","y","z"))) for i,axis in enumerate(("x","y","z"))}
                objects.append({"id": str(actor.id), "class": object_class(actor), "position": position,
                                "dimensions": {"x": 2 * extent.x, "y": 2 * extent.y, "z": 2 * extent.z},
                                "headingRad": pose["orientation"]["yaw"], "velocity": enu_vector(state.get_velocity())})
        geometry = None
        geometry_participants = self.geometry_participants
        if geometry_participants and not hasattr(self, "safety_plan"):
            expected_pairs, overlaps, missing = [], [], []
            ego_box = native_obb(self.vehicle_id, ego_snapshot, self.ego.bounding_box,
                                 frame_id=frame, sim_time_sec=seconds, world_id=str(world.id))
            for participant in geometry_participants:
                actor_id = participant["actorId"]
                source_id = participant["sourceId"]
                expected_pairs.append({"sourceId": source_id, "egoActorId": self.vehicle_id,
                                       "participantActorId": actor_id})
                native_actor = participant["actor"]
                state = snapshot.find(native_actor.id)
                if state is None:
                    missing.append(source_id)
                    continue
                other_box = native_obb(actor_id, state, native_actor.bounding_box,
                                       frame_id=frame, sim_time_sec=seconds, world_id=str(world.id))
                result = obb_overlap_3d(ego_box, other_box)
                overlaps.append({"sourceId": source_id, "egoActorId": self.vehicle_id,
                    "participantActorId": actor_id, "status": "overlap" if result["overlap"] else "separated",
                    "overlap": result["overlap"], "signedGapM": result["signedGapM"],
                    "penetrationDepthM": result["penetrationDepthM"], "separatingAxis": result["separatingAxis"],
                    "frameId": frame, "simTimeSec": seconds, "source": "carla-native-snapshot.find"})
            geometry = {"contractVersion": SAFETY_OBSERVATION_VERSION, "runId": self.run_id,
                "vehicleId": self.vehicle_id, "frameId": frame, "simTimeSec": seconds,
                "source": "carla-native-snapshot.find", "complete": not missing,
                "bboxPolicy": {"kind": "3d-obb-sat", "coordinate": "enu", "toleranceM": 1e-7},
                "expectedPairs": expected_pairs, "overlaps": overlaps, "missingSources": missing,
                "trafficLights": {"expectedSources": [], "observations": [], "missingSources": [], "complete": True},
                "scriptTriggers": {"expectedSources": [], "observations": [], "missingSources": [], "complete": True}}
            if safety_plan_hash:
                geometry["safetyPlanSha256"] = safety_plan_hash
            validate_geometry_observation(geometry)
        if hasattr(self, "safety_plan"):
            geometry = self.observe_geometry(world, snapshot)
        collision_sensor = self.sensors.get("collision")
        # Collision is an event-only callback. Its listener proves connection,
        # not callback-drain completion; zero events never establish coverage.
        collision_complete = collision_receipt["complete"]
        truth = {"contractVersion": GROUND_TRUTH_VERSION, "runId": self.run_id, "vehicleId": self.vehicle_id,
                 "frameId": frame, "simTimeSec": seconds, "ego": ego, "objects": objects,
                 "trafficLights": signals, "collisions": collisions,
                 "coverage": {"objects": {"complete": True, "source": "carla-actor-snapshot"},
                              "ego": {"complete": True, "source": "carla-actor-snapshot"},
                              "trafficLights": {"complete": True, "source": "carla-native-get-state"},
                              "collision": {"complete": collision_complete, "sensorId": getattr(collision_sensor, "id", None),
                                            "reason": "event callback has no native drain watermark",
                                            "receipt": collision_receipt}}}
        if geometry is not None:
            truth["coverage"]["geometry"] = geometry
        truth["coverage"]["objects"]["scope"] = "native-vehicles-and-walkers"
        if world.get_snapshot().frame != frame:
            raise FrameUnavailable("truth/native signal readback crossed a frame boundary")
        return inputs, truth

    def collision_summary(self):
        """Pending terminal callbacks remain available after sensor.stop()."""
        return self._collision_observations.summary()

    def close(self):
        with self._condition:
            self._closed = True
            self._condition.notify_all()
        for key in tuple(self._listening):
            try:
                self.sensors[key].stop()
            finally:
                self._listening.discard(key)
