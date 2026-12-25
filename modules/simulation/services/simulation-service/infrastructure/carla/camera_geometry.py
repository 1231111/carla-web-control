"""Read-only, cached camera intrinsics and rigid mount geometry.

Profiles use actual sensor attributes and verified ego parenting. Existing
cameras can recover their mount with full CARLA rotation matrices; no default
resolution, field of view or mount is substituted for missing measurements.
"""
from __future__ import annotations

import math
import threading
from copy import deepcopy


def _pose(transform):
    try:
        p = tuple(float(getattr(transform.location, k)) for k in ("x", "y", "z"))
        r = tuple(float(getattr(transform.rotation, k)) for k in ("pitch", "yaw", "roll"))
        if not all(math.isfinite(v) for v in (*p, *r)):
            return None
        pitch, yaw, roll = map(math.radians, r)
        cp, sp, cy, sy, cr, sr = math.cos(pitch), math.sin(pitch), math.cos(yaw), math.sin(yaw), math.cos(roll), math.sin(roll)
        matrix = ((cp * cy, cy * sp * sr - sy * cr, -cy * sp * cr - sy * sr),
                  (cp * sy, sy * sp * sr + cy * cr, -sy * sp * cr + cy * sr),
                  (sp, -cp * sr, cp * cr))
        return p, r, matrix
    except (AttributeError, ValueError, TypeError, OverflowError):
        return None


def relative_camera_mount(camera_transform, ego_transform):
    camera, ego = _pose(camera_transform), _pose(ego_transform)
    if camera is None or ego is None:
        return None
    position, _, a = camera
    origin, _, b = ego
    delta = [position[i] - origin[i] for i in range(3)]
    local = [sum(b[k][i] * delta[k] for k in range(3)) for i in range(3)]
    rotation = [[sum(b[k][i] * a[k][j] for k in range(3)) for j in range(3)] for i in range(3)]
    pitch = math.asin(max(-1.0, min(1.0, rotation[2][0])))
    if abs(math.cos(pitch)) > 1e-7:
        yaw, roll = math.atan2(rotation[1][0], rotation[0][0]), math.atan2(-rotation[2][1], rotation[2][2])
    else:
        yaw, roll = math.atan2(-rotation[0][1], rotation[1][1]), 0.0
    return {"location": dict(zip(("x", "y", "z"), local)),
            "rotation": dict(zip(("pitch", "yaw", "roll"), map(math.degrees, (pitch, yaw, roll))))}


def _mount_dict(transform):
    parsed = _pose(transform)
    return ({"location": dict(zip(("x", "y", "z"), parsed[0])),
             "rotation": dict(zip(("pitch", "yaw", "roll"), parsed[1]))} if parsed else None)


class CameraGeometry:
    def __init__(self):
        self._profiles = {}
        self._mounts = {}
        self._lock = threading.Lock()

    def register_mount(self, camera, ego, transform, world_key):
        """Remember an actual transform passed to spawn_actor, never a preset guess."""
        mount = _mount_dict(transform)
        if camera is None or ego is None or mount is None:
            return
        key = (world_key, camera.id, ego.id)
        with self._lock:
            self._mounts[key] = mount
            self._profiles.pop(key, None)
            while len(self._mounts) > 16:
                self._mounts.pop(next(iter(self._mounts)))

    def profile(self, camera, ego, world_key, *, frame_snapshot=None, ego_transform=None):
        if camera is None or ego is None:
            return None
        key = (world_key, getattr(camera, "id", None), getattr(ego, "id", None))
        if None in key[1:]:
            return None
        with self._lock:
            cached = self._profiles.get(key)
            mount = deepcopy(self._mounts.get(key))
        if cached is not None:
            return deepcopy(cached)
        try:
            parent = camera.parent
            if parent is None or parent.id != ego.id:
                return None
            attributes = camera.attributes
            width, height = int(attributes["image_size_x"]), int(attributes["image_size_y"])
            fov = float(attributes["fov"])
            if width <= 0 or height <= 0 or not math.isfinite(fov) or not 0 < fov < 180:
                return None
            source = "spawn_actor_mount" if mount else "measured_relative_transform"
            if mount is None:
                camera_frame = frame_snapshot.find(camera.id) if frame_snapshot is not None else None
                if camera_frame is not None and ego_transform is not None:
                    mount = relative_camera_mount(camera_frame.get_transform(), ego_transform)
                else:
                    # One initial recovery only; later profile reads require no
                    # sensor transform RPC. Do not combine a live sensor pose
                    # with a historic ego pose when sensors are absent in frames.
                    mount = relative_camera_mount(camera.get_transform(), ego.get_transform())
            if mount is None:
                return None
            result = {"camera_id": camera.id, "parent_actor_id": ego.id,
                      "mount": mount, "width": width, "height": height, "fov": fov,
                      "mount_source": source, "coordinate_system": "CARLA ego local x-forward y-right z-up; degrees"}
        except Exception:
            return None
        with self._lock:
            self._profiles[key] = result
            while len(self._profiles) > 16:
                self._profiles.pop(next(iter(self._profiles)))
        return deepcopy(result)
