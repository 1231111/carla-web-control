"""Capture real CARLA traffic-light heads instead of substituting pole origins.

``TrafficLight.get_light_boxes()`` returns bounding boxes in CARLA world
coordinates. Their locations must *not* be transformed by the Actor again.
Only static box geometry is cached; the live Actor state is read each call.
No CARLA import, world tick, settings mutation or synthetic lamp geometry.
"""
from __future__ import annotations

import math
import threading


def _xyz(value):
    try:
        result = tuple(float(getattr(value, key)) for key in ("x", "y", "z"))
        return result if all(math.isfinite(v) for v in result) else None
    except (AttributeError, TypeError, ValueError, OverflowError):
        return None


def _rotation(value):
    try:
        result = tuple(float(getattr(value, key)) for key in ("pitch", "yaw", "roll"))
        return result if all(math.isfinite(v) for v in result) else None
    except (AttributeError, TypeError, ValueError, OverflowError):
        return None


class TrafficLightGeometry:
    """Small bounded static-geometry cache, invalidated when a world changes.

    Position/rotation changes invalidate an Actor's cached lamp boxes. An RPC
    failure is not cached, so the next request can recover. Cache entries are
    plain numbers and never retain Actor or CARLA world objects.
    """

    def __init__(self):
        self._boxes = {}
        self._world_key = None
        self._lock = threading.Lock()

    def _read_boxes(self, actor, world_key, transform):
        location, rotation = _xyz(transform.location), _rotation(transform.rotation)
        if location is None or rotation is None:
            return []
        actor_id = getattr(actor, "id", None)
        key = (world_key, actor_id, *location, *rotation)
        with self._lock:
            cached = self._boxes.get(key)
        if cached is not None:
            return cached
        get_boxes = getattr(actor, "get_light_boxes", None)
        if not callable(get_boxes):
            return []
        try:
            source = get_boxes()
        except Exception:
            return []
        boxes = []
        for index, box in enumerate(source or []):
            center = _xyz(getattr(box, "location", None))
            extent = _xyz(getattr(box, "extent", None))
            orientation = _rotation(getattr(box, "rotation", None))
            if (center is None or extent is None or orientation is None
                    or not all(0 < value < 100 for value in extent)):
                continue
            boxes.append({"index": index, "center": center,
                          "extent": extent, "rotation": orientation})
        # Empty/invalid results can recover if a map's streamed geometry loads.
        if boxes:
            with self._lock:
                if self._world_key == world_key:
                    # Remove replaced poses for the same Actor.
                    for existing in list(self._boxes):
                        if existing[:2] == key[:2] and existing != key:
                            self._boxes.pop(existing, None)
                    self._boxes[key] = boxes
                    while len(self._boxes) > 512:
                        self._boxes.pop(next(iter(self._boxes)))
        return boxes

    def snapshot(self, world, ego_transform, *, max_ahead=130.0,
                 max_lateral=90.0):
        """Return one row per real world box, in captured ego planar coords.

        ``up`` is relative to the same ego origin used for fwd/right. ``yaw``
        is a CARLA clockwise angle in degrees relative to ego. Box dimensions
        use CARLA local x/y/z -> length/width/height; all are measured values.
        Fallback rows explicitly identify Actor origins and have no fake size.
        """
        origin = _xyz(getattr(ego_transform, "location", None))
        ego_rotation = _rotation(getattr(ego_transform, "rotation", None))
        if world is None or origin is None or ego_rotation is None:
            return []
        world_key = getattr(world, "id", id(world))
        with self._lock:
            if self._world_key != world_key:
                self._boxes.clear()
                self._world_key = world_key
        angle = math.radians(ego_rotation[1])
        cy, sy = math.cos(angle), math.sin(angle)
        try:
            lights = world.get_actors().filter("traffic.traffic_light*")
        except Exception:
            return []
        result = []
        for actor in lights:
            try:
                transform = actor.get_transform()
                actor_center = _xyz(transform.location)
                actor_rotation = _rotation(transform.rotation)
                if actor_center is None or actor_rotation is None:
                    continue
                state = str(actor.get_state())
                state_name = state.rsplit(".", 1)[-1]
                color = {"Red": "red", "Yellow": "yellow", "Green": "green"}.get(state_name, "off")
                actor_id = actor.id
                boxes = self._read_boxes(actor, world_key, transform)
                candidates = boxes or [{"index": None, "center": actor_center,
                                         "extent": None, "rotation": actor_rotation}]
                for box in candidates:
                    dx, dy = box["center"][0] - origin[0], box["center"][1] - origin[1]
                    fwd, right = dx * cy + dy * sy, -dx * sy + dy * cy
                    if abs(fwd) > max_ahead or abs(right) > max_lateral:
                        continue
                    index, extent = box["index"], box["extent"]
                    result.append({
                        "id": f"{actor_id}:{index if index is not None else 'origin'}",
                        "actor_id": actor_id,
                        "box_index": index,
                        "fwd": round(fwd, 6), "right": round(right, 6),
                        "up": round(box["center"][2] - origin[2], 6),
                        "yaw": round(((box["rotation"][1] - ego_rotation[1] + 180) % 360) - 180, 6),
                        "size": ({"length": round(extent[0] * 2, 6),
                                  "width": round(extent[1] * 2, 6),
                                  "height": round(extent[2] * 2, 6)} if extent else None),
                        "world_location": dict(zip(("x", "y", "z"), box["center"])),
                        "position_source": "carla_light_box" if extent else "actor_origin",
                        "state_source": "CARLA TrafficLight Actor state",
                        "state": state_name, "color": color,
                    })
            except Exception:
                # A destroyed/streamed-out Actor must not discard other lights.
                continue
        result.sort(key=lambda item: (-item["fwd"], item["id"]))
        return result
