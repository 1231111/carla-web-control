"""Read stable SDK lane samples without spawning, ticking or changing settings."""
from hashlib import sha256
import math

from cluster_runtime.native_map_geometry import CONTRACT, MAX_POINTS, source_hash, validate_map_geometry


def finite(value):
    if type(value) not in (int, float) or not math.isfinite(value) or abs(value) > 1_000_000:
        raise ValueError('Native map geometry contains a nonfinite or oversized value')
    return float(value)


def point(location, right, offset):
    return [finite(location.x + right.x * offset), finite(-(location.y + right.y * offset)),
            finite(location.z + right.z * offset)]


def sample_lanes(native_map):
    waypoints = native_map.generate_waypoints(2.0)
    if len(waypoints) > MAX_POINTS: raise ValueError('Native waypoint count exceeds preview budget')
    groups = {}
    for waypoint in waypoints:
        key = (str(waypoint.road_id), waypoint.section_id, waypoint.lane_id)
        groups.setdefault(key, []).append(waypoint)
        if len(groups) > 10_000: raise ValueError('Native lane count exceeds preview budget')
    lanes = []
    for (road, section, lane_id), items in sorted(groups.items()):
        lane = {'roadId': road, 'sectionId': section, 'laneId': lane_id,
                'laneType': str(items[0].lane_type).rsplit('.', 1)[-1],
                'marking': {'left': [], 'right': []}, 'leftEdge': [], 'rightEdge': [], 'centerline': []}
        for waypoint in sorted(items, key=lambda row: finite(row.s)):
            if str(waypoint.lane_type).rsplit('.', 1)[-1] != lane['laneType']:
                raise ValueError('Native lane type changed within one section')
            transform = waypoint.transform
            location, right = transform.location, transform.get_right_vector()
            if not .9 <= math.sqrt(sum(finite(getattr(right, a))**2 for a in 'xyz')) <= 1.1:
                raise ValueError('Native lane right vector is invalid')
            width = finite(waypoint.lane_width)
            if not 0 < width <= 1000: raise ValueError('Native lane width is invalid')
            lane['centerline'].append(point(location, right, 0))
            lane['leftEdge'].append(point(location, right, -width / 2))
            lane['rightEdge'].append(point(location, right, width / 2))
            for side in ('left', 'right'):
                lane['marking'][side].append(str(getattr(waypoint, side + '_lane_marking').type).rsplit('.', 1)[-1])
        lanes.append(lane)
    return lanes


def capture_map_geometry(runtime):
    before = runtime.native_source()
    version = before.get('serverVersion')
    if type(version) is not str or not (version == '1.0' or version.startswith(('1.0.', '1.0-'))):
        raise ValueError('Native map preview requires the declared CARLA 1.0 source')
    world = runtime.world
    if str(world.id) != before['worldId']:
        raise ValueError('Native map world differs from the observed source')
    native_map = world.get_map()
    if native_map.name != before['mapName']:
        raise ValueError('Native map name differs from the observed source')
    if sha256(native_map.to_opendrive().encode('utf-8')).hexdigest() != before['opendriveSha256']:
        raise ValueError('Native map original hash differs from the observed source')
    result = {'contractVersion': CONTRACT, 'sourceSha256': source_hash(before),
              'worldId': before['worldId'], 'mapName': before['mapName'],
              'opendriveSha256': before['opendriveSha256'], 'coordinateSystem': 'ENU',
              'sampleDistanceM': 2, 'lanes': sample_lanes(native_map),
              'engineVerified': False, 'productionAccepted': False}
    validate_map_geometry(result)
    after = runtime.native_source()
    if before != after or str(world.id) != before['worldId']:
        raise ValueError('Native map source changed during readback')
    return result
