"""Per-wheel, same-clock geometric road-grip equivalence; no contact claim.

Only the owning AuthoringTransaction may write dynamics or advance time.
This reader uses the native wheel world coordinates and an exact, frozen
OpenDRIVE-derived interval index. It never snaps off-road wheels to a lane.
"""
from __future__ import annotations

from copy import deepcopy
import math

from .execution_kernel import ExecutionError
from .native_dynamics import _read_wheels, _FieldUnavailable

METHOD = "wheel-center-lane-projected-equivalent-tire-friction"
SCHEMA = "aw-hil.road-grip-frame/2"
POSITIONS = ("FL", "FR", "RL", "RR")


def _fail(code, message):
    raise ExecutionError(code, message)


def _finite(value):
    return type(value) in (int, float) and math.isfinite(value)


def _xyz(value, scale=1.):
    result = {key: getattr(value, key, None) for key in "xyz"}
    if not all(_finite(number) for number in result.values()):
        _fail("authoring_wheel_location_unavailable", "逐轮原生世界坐标缺失或非有限，不能猜轴距")
    return {key: number / scale for key, number in result.items()}


def clock(snapshot):
    frame = getattr(snapshot, "frame", None)
    seconds = getattr(getattr(snapshot, "timestamp", None), "elapsed_seconds", None)
    if type(frame) is not int or frame < 0 or not _finite(seconds) or seconds < 0:
        _fail("authoring_grip_clock", "路面等效定位缺少确认原生时钟")
    return {"frame": frame, "simulationTime": float(seconds)}


def select(index, projection):
    road = next((road for road in index["roads"] if road["roadId"] == projection["roadId"]), None)
    if (road is None or projection["sectionId"] != road["sectionId"]
            or projection["laneId"] not in road["laneIds"] or not _finite(projection["sM"])
            or not 0 <= projection["sM"] < road["lengthM"]):
        _fail("authoring_grip_projection", "逐轮投影不属于权威道路的有效行驶车道区间")
    matches = [part for part in road["intervals"] if part["startM"] <= projection["sM"] < part["endM"]]
    if len(matches) != 1:
        _fail("authoring_grip_interval", "逐轮里程无法唯一匹配半开材料区间")
    return matches[0]


class SegmentedRoadGrip:
    def __init__(self, plan, world, carla, guard, family):
        self.plan, self.world, self.carla, self.guard, self.family = plan, world, carla, guard, family
        self.index = deepcopy(plan["roadMaterialIndex"])
        self.map = world.get_map()
        self.world_id = world.id

    def sample(self, actor, snapshot, *, physics=None):
        self.guard()
        source = clock(snapshot)
        if self.world.id != self.world_id or clock(self.world.get_snapshot()) != source or snapshot.find(actor.id) is None:
            _fail("authoring_grip_clock", "逐轮定位必须使用当前唯一确认帧")
        physics = actor.get_physics_control() if physics is None else physics
        try:
            wheels = _read_wheels(physics)
        except (ValueError, AttributeError, _FieldUnavailable) as exc:
            raise ExecutionError("authoring_wheel_location_unavailable", "缺少按顺序确认的四轮原生数据") from exc
        rows = []
        for position, wheel in zip(POSITIONS, wheels):
            if self.family == "1.0":
                if getattr(wheel, "wheel_index", None) != POSITIONS.index(position):
                    _fail("authoring_wheel_location_unavailable", "原生车轮索引无法核验")
                center = _xyz(getattr(wheel, "location", None))
            else:
                # Existing CARLA 0.9.16 PhysX readback: world centimetres.
                center = _xyz(getattr(wheel, "position", None), 100.)
            lane = getattr(getattr(self.carla, "LaneType", None), "Driving", None)
            if lane is None:
                _fail("authoring_grip_projection", "当前SDK缺少明确行驶车道定位能力")
            waypoint = self.map.get_waypoint(self.carla.Location(**center), project_to_road=False, lane_type=lane)
            if (waypoint is None or getattr(waypoint, "is_junction", None) is not False
                    or getattr(waypoint, "lane_type", None) != lane):
                _fail("authoring_grip_projection", "车轮离开可复读的非路口行驶车道，禁止最近车道吸附")
            road_id, section, lane_id, station = (getattr(waypoint, key, None) for key in ("road_id", "section_id", "lane_id", "s"))
            if (type(road_id) is not int or road_id < 0 or type(section) is not int or section < 0
                    or type(lane_id) is not int or lane_id == 0 or not _finite(station)):
                _fail("authoring_grip_projection", "原生车道编号或里程无效")
            projection = {"roadId": str(road_id), "sectionId": section, "laneId": lane_id, "sM": float(station)}
            part = select(self.index, projection)
            rows.append({"position": position, "centerWorldM": center, "projection": projection,
                         "segmentIndex": part["segmentIndex"], "requestedMu": part["roadMu"]})
        self.guard()
        if clock(self.world.get_snapshot()) != source:
            _fail("authoring_grip_clock", "逐轮定位期间世界被其他写者推进")
        return {"inputClock": source, "wheels": rows}

    def envelope(self, snapshot, actors, *, phase):
        observed = clock(snapshot)
        return {"schemaVersion": SCHEMA, "implementation": METHOD, "sourceSha256": self.plan["road"]["fileSha256"],
                "semanticSha256": self.plan["road"]["semanticSha256"], "worldId": str(self.world_id),
                **observed, "phase": phase, "physicalContactVerified": False, "actors": actors}
