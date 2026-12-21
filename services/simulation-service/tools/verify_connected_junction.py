"""Compare native CARLA waypoints with a known OpenDRIVE 1.4 junction."""
from __future__ import annotations

import hashlib
import math
from pathlib import Path


FIXTURE = Path(__file__).with_name("fixtures") / "connected-junction-1.4.xodr"


def _arc(s, x, y, hdg, curvature, width, width_gradient=0.):
    theta = hdg + curvature * s
    return (x + (math.sin(theta) - math.sin(hdg)) / curvature + math.sin(theta) * width / 2,
            -y - (math.cos(hdg) - math.cos(theta)) / curvature + math.cos(theta) * width / 2,
            math.degrees(-theta + width_gradient / 2), width)


def geometry(carla, world):
    native_map = world.get_map()
    rows = []
    for road_id, s in ((7, 10.), (7, 40.), (7, 55.), (11, 12.), (12, 12.)):
        if road_id == 7 and s < 30.:
            expected = (100. + s, -100. + 3.25 / 2., 0., 3.25)
        elif road_id == 7:
            expected = _arc(s - 30., 130., 100., 0., .02, 3.25 + .025 * (s - 30.), width_gradient=.025)
        else:
            expected = _arc(s, 178.040178427584, 122.284638615997, .6, -.04 if road_id == 11 else .04, 4.)
        waypoint = native_map.get_waypoint_xodr(road_id, -1, s)
        if waypoint is None:
            raise AssertionError(f"No native waypoint for road {road_id} at s={s}")
        location, rotation = waypoint.transform.location, waypoint.transform.rotation
        x, y, heading, width = expected
        xy_error = math.hypot(location.x - x, location.y - y)
        yaw_error = abs((rotation.yaw - heading + 180.) % 360. - 180.)
        matches = (waypoint.road_id == road_id and waypoint.lane_id == -1 and waypoint.lane_type == carla.LaneType.Driving
                   and waypoint.is_junction == (road_id in {11, 12})
                   and xy_error < .025 and abs(location.z) < .025 and yaw_error < .05
                   and math.isclose(waypoint.lane_width, width, abs_tol=1e-5))
        if not matches:
            raise AssertionError(f"Native road {road_id} s={s} disagreed with OpenDRIVE geometry: "
                                 f"xyz=({location.x}, {location.y}, {location.z}), yaw={rotation.yaw}, "
                                 f"width={waypoint.lane_width}, expected={expected}")
        rows.append({"roadId": road_id, "laneId": -1, "s": s, "xyz": [location.x, location.y, location.z],
                     "laneWidthM": waypoint.lane_width, "yawDeg": rotation.yaw, "junction": waypoint.is_junction,
                     "positionErrorM": xy_error, "yawErrorDeg": yaw_error})

    connections = []
    for road_id, s, distance, edges in (
            (7, 58., 8., {(8, -1)}), (8, 22., 9., {(11, -1), (12, -1)}),
            (11, 13., 7., {(9, -1)}), (12, 13., 7., {(13, -1)})):
        waypoint = native_map.get_waypoint_xodr(road_id, -1, s)
        next_lanes = {(way.road_id, way.lane_id) for way in waypoint.next(distance)}
        if next_lanes != edges:
            raise AssertionError(f"Native successor mismatch for road {road_id}: {next_lanes} != {edges}")
        connections.append({"roadId": road_id, "laneId": -1, "s": s, "distanceM": distance,
                            "successors": [{"roadId": target_road, "laneId": target_lane}
                                           for target_road, target_lane in sorted(next_lanes)]})
    junction = native_map.get_waypoint_xodr(11, -1, 8.).get_junction()
    if junction.id != 10:
        raise AssertionError(f"Unexpected native junction ID {junction.id}")
    outside = native_map.get_waypoint(carla.Location(x=115., y=-110., z=0.),
                                     project_to_road=False, lane_type=carla.LaneType.Driving)
    if outside is not None:
        raise AssertionError("An off-road point projected to the native driving lane")
    return {"map": native_map.name, "sourceSha256": hashlib.sha256(native_map.to_opendrive().encode()).hexdigest(),
            "drivingWaypoints": rows, "connectedSuccessors": connections, "junctionId": junction.id,
            "offRoadRejected": True}
