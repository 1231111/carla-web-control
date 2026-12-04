"""Capture existing CARLA transforms for offline coordinate regression.

Read-only RPCs only: no sensor listen/spawn, world tick, settings change, or
vehicle control. This fixture contains real transform/bbox metadata, never
LiDAR returns. Test probe points must remain explicitly labelled synthetic.
"""
from __future__ import annotations

import argparse
from datetime import datetime, timezone
import json
import math
from pathlib import Path

import carla


def xyz(value):
    return {key: getattr(value, key) for key in ("x", "y", "z")}


def pose(transform):
    return {"location": xyz(transform.location), "rotation": {
        key: getattr(transform.rotation, key) for key in ("pitch", "yaw", "roll")}}


def relative_pose(child, parent):
    a, b = parent.get_inverse_matrix(), child.get_matrix()
    m = [[sum(a[row][k] * b[k][column] for k in range(4)) for column in range(4)] for row in range(4)]
    return {"location": {"x": m[0][3], "y": m[1][3], "z": m[2][3]}, "rotation": {
        "yaw": math.degrees(math.atan2(m[1][0], m[0][0])),
        "pitch": math.degrees(math.asin(max(-1, min(1, m[2][0])))),
        "roll": math.degrees(math.atan2(-m[2][1], m[2][2]))}}


def capture(host, port):
    client = carla.Client(host, port)
    client.set_timeout(8)
    world = client.get_world()
    snapshot = world.get_snapshot()
    actors = list(world.get_actors())
    vehicles = [actor for actor in actors if actor.type_id.startswith("vehicle.")]
    sensors = [actor for actor in actors if actor.type_id.startswith("sensor.")]
    attached = [sensor.parent for sensor in sensors if sensor.parent is not None and sensor.parent.type_id.startswith("vehicle.")]
    ego = next((actor for actor in vehicles if actor.attributes.get("role_name") in ("hero", "ego", "ego_vehicle")), None)
    ego = ego or (attached[0] if attached else vehicles[0] if vehicles else None)
    if ego is None:
        raise RuntimeError("read-only capture found no existing ego vehicle")

    def transform(actor):
        item = snapshot.find(actor.id)
        return item.get_transform() if item is not None else actor.get_transform()

    ego_transform = transform(ego)
    ego_data = {"id": ego.id, "type": ego.type_id, **pose(ego_transform),
                "matrix": ego_transform.get_matrix(), "inverse_matrix": ego_transform.get_inverse_matrix()}
    sensor_data = []
    camera_geometry = None
    for sensor in sensors:
        parent = sensor.parent
        if parent is None or parent.id != ego.id:
            continue
        sensor_transform = transform(sensor)
        item = {"id": sensor.id, "type": sensor.type_id, "parent_actor_id": parent.id,
                **pose(sensor_transform), "matrix": sensor_transform.get_matrix(),
                "inverse_matrix": sensor_transform.get_inverse_matrix(),
                "mount": relative_pose(sensor_transform, ego_transform)}
        sensor_data.append(item)
        if sensor.type_id == "sensor.camera.rgb":
            attributes = sensor.attributes
            camera_geometry = {"mount": item["mount"], "width": int(attributes["image_size_x"]),
                               "height": int(attributes["image_size_y"]), "fov": float(attributes["fov"])}
    others = []
    for actor in actors:
        if actor.id == ego.id or not actor.type_id.startswith(("vehicle.", "walker.", "traffic.")):
            continue
        actor_transform = transform(actor)
        dx = actor_transform.location.x - ego_transform.location.x
        dy = actor_transform.location.y - ego_transform.location.y
        if math.hypot(dx, dy) > 120:
            continue
        box = actor.bounding_box
        item = {"id": actor.id, "type": actor.type_id, **pose(actor_transform),
                "matrix": actor_transform.get_matrix(),
                "bounding_box": {**pose(carla.Transform(box.location, box.rotation)), "extent": xyz(box.extent)}}
        others.append(item)
        if len(others) == 16:
            break
    return {"source": "read-only CARLA world snapshot transforms and existing actor bounding boxes; no measured point returns",
            "captured_at": datetime.now(timezone.utc).isoformat(), "map": world.get_map().name,
            "frame": snapshot.frame, "simulation_time": snapshot.timestamp.elapsed_seconds,
            "read_only_operations": ["get_world", "get_snapshot", "get_actors", "get_map", "existing actor metadata"],
            "ego": ego_data, "sensors": sensor_data, "camera_geometry": camera_geometry, "actors": others}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=2000)
    parser.add_argument("--output", type=Path, default=Path(__file__).parent / "fixtures" / "carla-alignment-transforms.json")
    args = parser.parse_args()
    result = capture(args.host, args.port)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({"fixture": str(args.output.resolve()), "frame": result["frame"],
                      "ego": result["ego"]["id"], "sensors": len(result["sensors"]), "actors": len(result["actors"])}))
