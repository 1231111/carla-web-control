"""Validate an explicit handoff manifest without mutating a CARLA world.

The caller must stop the previous listener owner before binding callbacks.
There is deliberately no discovery by role, nearest vehicle or actor type.
"""
from __future__ import annotations

from copy import deepcopy
import json
import logging
import os
from pathlib import Path
from tempfile import NamedTemporaryFile
from threading import Lock

from .ego_preference import remember_verified_manifest

logger = logging.getLogger(__name__)

SENSOR_TYPES = {"camera": "sensor.camera.rgb", "lidar": "sensor.lidar.ray_cast",
                "radar": "sensor.other.radar", "gnss": "sensor.other.gnss", "imu": "sensor.other.imu"}

def _active_stop(state):
    if not getattr(state, "emergency_stop_active", False):
        return None
    return {"reason": state.emergency_stop_reason, "actor_id": getattr(state, "emergency_stop_actor", None)}


def resolve_existing_session(world, manifest, *, sensor_configs, stream_config):
    if not isinstance(manifest, dict) or manifest.get("version") != 1:
        raise ValueError("Resume manifest version must be 1")
    if not isinstance(manifest.get("world_id"), int) or manifest["world_id"] != world.id:
        raise ValueError("Resume world ID does not match the running CARLA world")
    if manifest.get("sensor_configs") != sensor_configs:
        raise ValueError("Resume sensor configuration differs from persisted settings")
    if manifest.get("stream_config") != stream_config:
        raise ValueError("Resume stream configuration differs from persisted settings")
    used_ids = set()

    def resolve(record, label, *, expected_type=None, parent_id=None):
        if not isinstance(record, dict) or not isinstance(record.get("id"), int) or isinstance(record["id"], bool):
            raise ValueError(f"Resume {label} requires an explicit integer Actor ID")
        if record["id"] in used_ids:
            raise ValueError("Resume manifest contains duplicate Actor IDs")
        used_ids.add(record["id"])
        actor = world.get_actor(record["id"])
        if actor is None or not actor.is_alive:
            raise ValueError(f"Resume {label} Actor is missing or dead")
        if not isinstance(record.get("type_id"), str) or record["type_id"] != actor.type_id:
            raise ValueError(f"Resume {label} Actor type does not match")
        if expected_type is not None and actor.type_id != expected_type:
            raise ValueError(f"Resume {label} is not the expected sensor type")
        if label == "ego" and not actor.type_id.startswith("vehicle."):
            raise ValueError("Resume ego must be a vehicle")
        if parent_id is not None:
            parent = actor.parent
            if (record.get("parent_id") != parent_id or parent is None or parent.id != parent_id):
                raise ValueError(f"Resume {label} parent does not match the given ego")
        attributes = record.get("attributes", {})
        if not isinstance(attributes, dict):
            raise ValueError(f"Resume {label} attributes must be an object")
        for key, value in attributes.items():
            if str(actor.attributes.get(key)) != str(value):
                raise ValueError(f"Resume {label} attribute {key} changed")
        return actor

    spectator = manifest.get("mode", "ego") == "spectator"
    if manifest.get("mode", "ego") not in {"ego", "spectator"}:
        raise ValueError("Unknown resume mode")
    if spectator and (manifest.get("ego") is not None or manifest.get("collision") is not None
                      or manifest.get("sensors") != {}):
        raise ValueError("Spectator sessions cannot own an ego or vehicle sensors")
    ego = None if spectator else resolve(manifest.get("ego"), "ego")
    stop = manifest.get("safety_stop")
    if stop is not None:
        if (ego is None or not isinstance(stop, dict) or not isinstance(stop.get("reason"), str)
                or not stop["reason"].strip() or (stop.get("actor_id") is not None
                and (type(stop["actor_id"]) is not int or stop["actor_id"] < 0))):
            raise ValueError("Invalid safety stop for this resume session")
    anchor = resolve(manifest.get("camera_anchor"), "camera anchor", expected_type="sensor.other.gnss") if spectator else None
    if spectator and (anchor.parent is not None or manifest["camera_anchor"].get("parent_id") is not None):
        raise ValueError("Spectator camera anchor must have no parent")
    if not sensor_configs.get("camera", {}).get("enabled", True):
        raise ValueError("Resume manifest cannot bind a disabled camera")
    camera = resolve(manifest.get("camera"), "camera", expected_type=SENSOR_TYPES["camera"],
                     parent_id=(anchor if spectator else ego).id)
    # Exact actual camera attributes are required, not only screenshot metadata.
    required = {"image_size_x", "image_size_y", "fov", "sensor_tick"}
    if not required.issubset(manifest["camera"].get("attributes", {})):
        raise ValueError("Resume camera requires dimensions/FOV/tick attributes")
    expected = {"image_size_x": int(stream_config["width"]), "image_size_y": int(stream_config["height"]),
                "fov": float(stream_config["fov"]), "sensor_tick": 1.0 / float(stream_config["fps"])}
    for key, value in expected.items():
        if abs(float(camera.attributes[key]) - value) > 1e-6:
            raise ValueError(f"Resume camera {key} differs from stream settings")
    source = manifest.get("sensors")
    if not isinstance(source, dict):
        raise ValueError("Resume sensors must be a named object")
    sensors = {}
    for kind, record in source.items():
        if kind not in SENSOR_TYPES or kind == "camera" or not sensor_configs.get(kind, {}).get("enabled", False):
            raise ValueError(f"Resume {kind} is unsupported or disabled")
        sensors[kind] = resolve(record, kind, expected_type=SENSOR_TYPES[kind], parent_id=ego.id)
    for kind, config in sensor_configs.items():
        if not spectator and kind in SENSOR_TYPES and kind != "camera" and config.get("enabled", False) and kind not in sensors:
            raise ValueError(f"Resume enabled {kind} is missing from the manifest")
    collision = manifest.get("collision")
    if collision is not None:
        collision = resolve(collision, "collision", expected_type="sensor.other.collision", parent_id=ego.id)
    # Recheck identity after validation RPCs; a concurrent external map load
    # cannot be silently accepted by the caller as the original session.
    if world.id != manifest["world_id"]:
        raise ValueError("Resume world changed while validating Actors")
    return {"ego": ego, "camera": camera, "sensors": sensors, "collision": collision, "camera_anchor": anchor}


def actor_record(actor):
    if actor is None or not actor.is_alive:
        raise ValueError("Session Actor is absent")
    parent = actor.parent
    return {"id": actor.id, "type_id": actor.type_id, "parent_id": parent.id if parent else None,
            "attributes": dict(actor.attributes)}


def save_manifest(path, manifest):
    """Publish a complete validated document atomically for a future launcher."""
    path = Path(path)
    raw = (json.dumps(manifest, ensure_ascii=False, indent=2) + "\n").encode()
    if len(raw) > 65536:
        raise ValueError("Resume manifest exceeds 64 KiB")
    path.parent.mkdir(parents=True, exist_ok=True)
    with NamedTemporaryFile(dir=path.parent, delete=False) as draft:
        try:
            draft.write(raw)
            draft.close()
            os.replace(draft.name, path)
        finally:
            Path(draft.name).unlink(missing_ok=True)


class SessionCheckpoint:
    """Write only complete gateway-owned Actor sets, outside simulation frames."""
    def __init__(self, path, *, can_publish=None):
        self.path = path
        self.can_publish = can_publish
        self.saved = None
        self._lock = Lock()

    def update(self, state):
        if not self.path:
            return
        with self._lock:
            self._publish(state)

    def _publish(self, state):
        if state.world is None or state.camera is None:
            return
        world, ego, camera = state.world, state.ego, state.camera
        if self.can_publish and not self.can_publish(world):
            return
        anchor, collision = state.camera_anchor, state.collision_sensor
        sensors = dict(state.sensor_actors)
        if ego is None and anchor is None:
            return
        configs, stream = deepcopy(state.sensors), deepcopy(state.stream_config)
        stop = _active_stop(state)
        ids = (world.id, *(getattr(actor, "id", None) for actor in (ego, anchor, camera, collision)),
               tuple(sorted((kind, actor.id) for kind, actor in sensors.items())), configs, stream, stop)
        if ids == self.saved:
            return
        manifest = {"version": 1, "world_id": world.id, "ego": actor_record(ego) if ego else None,
                    "camera": actor_record(camera), "collision": actor_record(collision) if collision else None,
                    "sensors": {kind: actor_record(actor) for kind, actor in sensors.items()},
                    "sensor_configs": configs, "stream_config": stream}
        if ego is None:
            manifest.update(mode="spectator", camera_anchor=actor_record(anchor))
        if stop is not None:
            manifest["safety_stop"] = stop
        resolve_existing_session(world, manifest, sensor_configs=configs, stream_config=stream)
        if (state.world is not world or state.ego is not ego or state.camera is not camera
                or state.collision_sensor is not collision or state.camera_anchor is not anchor
                or state.sensor_actors != sensors or state.sensors != configs or state.stream_config != stream
                or _active_stop(state) != stop):
            return
        if self.can_publish and not self.can_publish(world):
            return
        save_manifest(self.path, manifest)
        self.saved = ids
        try:
            remember_verified_manifest(self.path, manifest)
        except (OSError, ValueError) as exc:
            logger.warning("CARLA session saved, but ego preference could not be updated: %s", exc)
