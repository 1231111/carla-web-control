"""Read-only CARLA world-truth alignment capture; never captures point clouds.

Run from repository root:
  .venv312/Scripts/python.exe modules/simulation/services/simulation-service/tools/verify_lidar_world_alignment.py
Only getters are used. No bootstrap import, actor spawn/listen, tick, settings
mutation or service startup. The resulting truth snapshot is for static QA.
"""
from __future__ import annotations

import argparse
from datetime import datetime, timezone
import json
import math
from pathlib import Path
import statistics
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import carla
from infrastructure.carla.camera_geometry import CameraGeometry
from infrastructure.carla.opendrive_geometry import OpenDriveGeometry
from infrastructure.carla.traffic_light_geometry import TrafficLightGeometry


def vector(value, keys=("x", "y", "z")):
    return {key: float(getattr(value, key)) for key in keys}


def pose(transform):
    return {"location": vector(transform.location),
            "rotation": vector(transform.rotation, ("pitch", "yaw", "roll"))}


def actor_data(actor, frame):
    captured = frame.find(actor.id)
    if captured is None:
        return None
    transform, velocity = captured.get_transform(), captured.get_velocity()
    speed = math.sqrt(velocity.x ** 2 + velocity.y ** 2 + velocity.z ** 2)
    result = {"id": actor.id, "type": actor.type_id, **pose(transform),
              "speed_mps": speed, "speed_kmh": speed * 3.6,
              "pose_source": "CARLA WorldSnapshot ActorSnapshot",
              "attributes": dict(actor.attributes)}
    try:
        box = actor.bounding_box
        result["bounding_box"] = {**pose(box), "extent": vector(box.extent)}
        result["size"] = {"length": box.extent.x * 2, "width": box.extent.y * 2,
                          "height": box.extent.z * 2}
    except Exception as error:
        result["bounding_box_error"] = str(error)
    return result


def waypoint_errors(carla_map, geometry):
    roads = {road.road_id: road for road in geometry.roads}
    rows = []
    for waypoint in carla_map.generate_waypoints(22):
        if waypoint.lane_id not in (-1, 1):
            continue
        road = roads.get(waypoint.road_id)
        section = road.section_at(waypoint.s) if road else None
        if section is None:
            continue
        x, y, heading = road.frame_at(waypoint.s)
        offset = section.lane_offset_at(waypoint.s)
        total = 0.0
        for lane in section.left if waypoint.lane_id > 0 else section.right:
            width = lane.width_at(waypoint.s - section.s)
            if lane.lane_id == waypoint.lane_id:
                lateral = offset + (total + width / 2) * (1 if waypoint.lane_id > 0 else -1)
                break
            total += width
        else:
            continue
        original = [x - math.sin(heading) * lateral, y + math.cos(heading) * lateral]
        corrected = [original[0], -original[1]]
        actual = [waypoint.transform.location.x, waypoint.transform.location.y]
        rows.append({"road_id": waypoint.road_id, "lane_id": waypoint.lane_id, "s": waypoint.s,
                     "actual_carla": actual, "parsed_opendrive": original,
                     "corrected_carla": corrected,
                     "before_error_m": math.dist(original, actual),
                     "after_error_m": math.dist(corrected, actual)})
    return {"sample_count": len(rows), "spacing_m": 22, "lane_ids": [-1, 1],
            "before_error_m": {"median": statistics.median(row["before_error_m"] for row in rows),
                               "max": max(row["before_error_m"] for row in rows)},
            "after_error_m": {"median": statistics.median(row["after_error_m"] for row in rows),
                              "max": max(row["after_error_m"] for row in rows)},
            "samples": rows}


def crosswalk_check(points, geometry):
    rings, pending = [], []
    for point in points:
        xy = (point.x, point.y)
        if len(pending) >= 3 and math.dist(xy, pending[0]) <= .01:
            rings.append(pending)
            pending = []
        else:
            pending.append(xy)
    output = geometry._crosswalk_quads(points, lambda x, y: (x, y), lambda f, r: True)
    errors = [math.dist([round(value, 2) for value in original], emitted)
              for ring, quad in zip(rings, output) for original, emitted in zip(ring, quad["polygon"])]
    return {"native_points": len(points), "closed_rings": len(rings), "output_rings": len(output),
            "tail_points": len(pending), "ordered_rounded_corner_error_max_m": max(errors, default=0),
            "native_rings_world": rings, "rendered_rings_world": output}


def bounds(points):
    return {"fwd_min": min(p[0] for p in points), "fwd_max": max(p[0] for p in points),
            "right_min": min(p[1] for p in points), "right_max": max(p[1] for p in points)} if points else None


def capture(host, port, ego_id, output):
    client = carla.Client(host, port)
    client.set_timeout(10)
    world = client.get_world()
    frame = world.get_snapshot()
    actors = world.get_actors()
    ego = next((actor for actor in actors if actor.id == ego_id), None)
    if ego is None or frame.find(ego_id) is None:
        raise RuntimeError(f"Requested ego {ego_id} is absent; no guessed replacement used")
    ego_transform = frame.find(ego_id).get_transform()
    ego_row = actor_data(ego, frame)
    nearby = []
    sensors = []
    camera = None
    for actor in actors:
        if actor.type_id.startswith("sensor."):
            parent = actor.parent
            if parent is not None and parent.id == ego_id:
                sensors.append({"id": actor.id, "type": actor.type_id,
                                "parent_actor_id": parent.id, "attributes": dict(actor.attributes)})
                if actor.type_id == "sensor.camera.rgb":
                    camera = actor
            continue
        if actor.id == ego_id or not actor.type_id.startswith(("vehicle.", "walker.", "traffic.")):
            continue
        captured = frame.find(actor.id)
        if captured is None:
            continue
        location = captured.get_transform().location
        if math.hypot(location.x - ego_transform.location.x, location.y - ego_transform.location.y) <= 95:
            row = actor_data(actor, frame)
            if row is not None:
                nearby.append(row)
    camera_profile = CameraGeometry().profile(camera, ego, world.id, frame_snapshot=frame,
                                               ego_transform=ego_transform)
    carla_map = world.get_map()
    geometry = OpenDriveGeometry(carla_map.to_opendrive(), carla_map.name)
    crosswalks = carla_map.get_crosswalks()
    road = geometry.snapshot(ego_transform.location.x, ego_transform.location.y,
                             ego_transform.rotation.yaw, max_ahead=90, max_behind=45,
                             max_lateral=60, crosswalk_world_points=crosswalks)
    lights = TrafficLightGeometry().snapshot(world, ego_transform)
    road.update({"ok": True, "ego": ego_row, "traffic_lights": lights,
                 "frame_id": frame.frame, "simulation_time": frame.timestamp.elapsed_seconds})
    captured_at = datetime.now(timezone.utc).isoformat()
    metadata = {"source": "read-only real CARLA world truth snapshot; no LiDAR measurement captured",
                "captured_at_utc": captured_at, "map": carla_map.name, "world_id": world.id,
                "frame_id": frame.frame, "simulation_time": frame.timestamp.elapsed_seconds,
                "host": host, "port": port,
                "synchronization": {"ego_and_actor_poses": "same WorldSnapshot frame",
                    "road_geometry": "static map, anchored to captured ego",
                    "traffic_light_geometry_and_state": "static real get_light_boxes and live getter state queried after frame capture; not frame-synchronized",
                    "camera": "actual sensor intrinsics and measured rigid mount; see mount_source"},
                "read_only": True, "point_cloud_captured": False}
    snapshot = {**metadata, "ego": ego_row, "actors": nearby, "road": road,
                "traffic_lights": lights, "camera_geometry": camera_profile, "attached_sensors": sensors}
    lane_errors = waypoint_errors(carla_map, geometry)
    native_crosswalks = crosswalk_check(crosswalks, geometry)
    crossing_bounds = [bounds(crossing["polygon"]) for crossing in road["crosswalks"]]
    front = [item for item in crossing_bounds if item and item["fwd_max"] > 0]
    forward_lights = [light for light in lights if light["fwd"] > 0]
    yaw = math.radians(ego_transform.rotation.yaw)
    forward_actors = []
    for actor in nearby:
        dx = actor["location"]["x"] - ego_transform.location.x
        dy = actor["location"]["y"] - ego_transform.location.y
        fwd, right = dx * math.cos(yaw) + dy * math.sin(yaw), -dx * math.sin(yaw) + dy * math.cos(yaw)
        if fwd > 0:
            forward_actors.append({"id": actor["id"], "type": actor["type"], "fwd": fwd, "right": right})
    report = {**metadata, "ego": ego_row, "camera_geometry": camera_profile,
              "counts": {"surfaces": len(road["surfaces"]), "markings": len(road["markings"]),
                         "crosswalks": len(road["crosswalks"]), "actors": len(nearby),
                         "traffic_light_heads": sum(light["position_source"] == "carla_light_box" for light in lights),
                         "traffic_light_origin_fallbacks": sum(light["position_source"] != "carla_light_box" for light in lights)},
              "waypoint_alignment": lane_errors, "native_crosswalk_alignment": native_crosswalks,
              "current_intersection": {"forward_crosswalk_bounds_local_m": front,
                                       "forward_traffic_light_heads_local_m": forward_lights,
                                       "forward_actor_origins_local_m": forward_actors},
              "snapshot_file": "world-snapshot.json"}
    output.mkdir(parents=True, exist_ok=True)
    for name, payload in (("world-snapshot.json", snapshot), ("world-alignment.json", report)):
        (output / name).write_text(json.dumps(payload, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    summary = {key: report[key] for key in ("source", "captured_at_utc", "map", "frame_id", "counts", "snapshot_file")}
    summary["waypoint_alignment"] = {key: value for key, value in lane_errors.items() if key != "samples"}
    summary["native_crosswalk_alignment"] = {key: value for key, value in native_crosswalks.items() if "rings_world" not in key}
    summary["output_directory"] = str(output.resolve())
    print(json.dumps(summary, indent=2, ensure_ascii=False))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=2000)
    parser.add_argument("--ego-id", type=int, default=1198)
    parser.add_argument("--output", type=Path, default=Path(__file__).resolve().parents[5] /
                        "docs/verification/lidar-alignment-2026-12-02")
    options = parser.parse_args()
    capture(options.host, options.port, options.ego_id, options.output)
