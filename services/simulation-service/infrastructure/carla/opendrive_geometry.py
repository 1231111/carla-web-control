"""OpenDRIVE 真值几何：解析 CARLA 地图的路面、标线、斑马线及已知导向箭头。

为什么不用 waypoint API
-----------------------
`carla.Map.get_waypoint()` 给的是"离散采样的车道中心点"，它有两个硬伤：

1. 路口内（`waypoint.is_junction is True`）没有相邻车道链，`get_left_lane()` /
   `get_right_lane()` 一律返回 `None`。自车一旦落在路口连接的 road 上，
   就只能拿到 1 条 3.5m 宽的带，整条多车道路 + 路口全部丢失。
2. 车道标线类型只能从 ego 所在车道的 `left_lane_marking` / `right_lane_marking`
   反推，同一条路上的其它分隔线（双黄线、白实线）拿不到。

OpenDRIVE（xodr）才是 CARLA 场景真正的数据源：路面由 `<road>` 的参考线 +
左右 `<lane>` 宽度还原，标线由 `<lane><roadMark>` 给出 type/color/width，
斑马线是 `<object type="crosswalk">` 的 `<outline>` 多边形，都是世界真值。

坐标约定
--------
OpenDRIVE：x 东、y 北、hdg 从 +x 逆时针，`t > 0` 在参考线左侧。
CARLA / 前端：x 前、y 右、z 上（ego 局部）。
本模块对外只输出 **ego 局部坐标 [前向, 右向]**，与点云、检测框同一坐标系。
"""

from __future__ import annotations

import math
import threading
import xml.etree.ElementTree as ET
from dataclasses import dataclass, field
from typing import Any


# 路面（沥青）与硬质铺装分开：driving/shoulder 涂沥青，sidewalk 涂浅灰。
ASPHALT_LANE_TYPES = frozenset({
    "driving", "shoulder", "parking", "biking", "bidirectional",
    "entry", "exit", "onramp", "offramp", "connectingRamp", "slipLane",
})
WALK_LANE_TYPES = frozenset({"sidewalk", "walking", "crosswalk"})
NATIVE_TURN_STENCILS = {"Stencil_ArrowType4L": "left", "Stencil_ArrowType4R": "right"}

# 采样步长（米）。1.0m 在半径 15m 的弯道上弦高约 2cm，屏幕上看不出来。
SAMPLE_STEP = 1.0
# 标线折线单独加密：虚线要看清 2m 段长，0.5m 采样才不抖。
MARK_SAMPLE_STEP = 0.5


def _num(el: ET.Element, name: str, default: float = 0.0) -> float:
    raw = el.get(name)
    if raw is None:
        return default
    try:
        return float(raw)
    except (TypeError, ValueError):
        return default


@dataclass
class _Geometry:
    """一条 road 的 planView 单段（line / arc / spiral / poly3）。"""

    s: float
    x: float
    y: float
    hdg: float
    length: float
    kind: str
    curvature: float = 0.0
    curv_start: float = 0.0
    curv_end: float = 0.0
    poly: tuple[float, float, float, float] = (0.0, 0.0, 0.0, 0.0)
    _table: list[tuple[float, float, float]] | None = None  # spiral 预积分表 (s, x, y, hdg)

    def point(self, ds: float) -> tuple[float, float, float]:
        """返回该段内 ds（0..length）处的世界坐标与航向角。"""
        if ds <= 0.0:
            return self.x, self.y, self.hdg
        if self.kind == "line":
            return (self.x + ds * math.cos(self.hdg),
                    self.y + ds * math.sin(self.hdg),
                    self.hdg)
        if self.kind == "arc":
            k = self.curvature
            if abs(k) < 1e-9:
                return (self.x + ds * math.cos(self.hdg),
                        self.y + ds * math.sin(self.hdg),
                        self.hdg)
            h = self.hdg + k * ds
            return (self.x + (math.sin(h) - math.sin(self.hdg)) / k,
                    self.y - (math.cos(h) - math.cos(self.hdg)) / k,
                    h)
        if self.kind == "poly3":
            a, b, c, d = self.poly
            v = a + b * ds + c * ds * ds + d * ds ** 3
            return (self.x + ds * math.cos(self.hdg) - v * math.sin(self.hdg),
                    self.y + ds * math.sin(self.hdg) + v * math.cos(self.hdg),
                    self.hdg)
        # spiral：曲率线性变化，按 0.25m 数值积分后查表。
        if self._table is None:
            self._build_spiral()
        table = self._table or []
        if not table:
            return self.x, self.y, self.hdg
        idx = min(len(table) - 1, max(0, int(ds / 0.25)))
        return table[idx]

    def _build_spiral(self) -> None:
        step = 0.25
        n = max(1, int(math.ceil(self.length / step)))
        x, y, h = self.x, self.y, self.hdg
        table = [(0.0, x, y, h)]
        for i in range(n):
            ds = min(step, self.length - i * step)
            if ds <= 0:
                break
            k = self.curv_start + (self.curv_end - self.curv_start) * ((i * step + ds / 2) / max(self.length, 1e-6))
            h_mid = h + k * ds / 2
            x += ds * math.cos(h_mid)
            y += ds * math.sin(h_mid)
            h += k * ds
            table.append((i * step + ds, x, y, h))
        self._table = table


@dataclass
class _LaneDef:
    """某 laneSection 内的一条车道。"""

    lane_id: int
    lane_type: str
    widths: list[tuple[float, float, float, float, float]]  # (sOffset, a, b, c, d) 相对 section 起点
    marks: list[dict[str, Any]]  # 该车道外侧边界的标线定义（按 sOffset 分段）

    def width_at(self, ds: float) -> float:
        """ds = 距 laneSection 起点的距离。"""
        total = 0.0
        for s_off, a, b, c, d in self.widths:
            if ds + 1e-9 >= s_off:
                u = ds - s_off
                total = a + b * u + c * u * u + d * u * u * u
        if not self.widths:
            return 0.0
        return total


@dataclass
class _LaneSection:
    s: float
    left: list[_LaneDef]
    right: list[_LaneDef]
    center_marks: list[dict[str, Any]]  # 参考线上的标线（双黄线等）
    lane_offsets: list[tuple[float, float, float, float, float]]  # 相对 road 起点的 laneOffset
    # Only fixed OpenDRIVE mark boundaries are sampled here. Keep full precision
    # until the requesting vehicle's pose has been applied.
    marking_points: dict[tuple[float, float, float], list[tuple[float, float]]] = field(
        default_factory=dict, init=False, repr=False, compare=False)

    def lane_offset_at(self, s_abs: float) -> float:
        total = 0.0
        for s_off, a, b, c, d in self.lane_offsets:
            if s_abs + 1e-9 >= s_off:
                u = s_abs - s_off
                total = a + b * u + c * u * u + d * u * u * u
        return total


@dataclass
class _Crosswalk:
    road_id: int
    s: float
    t: float
    hdg: float
    width: float
    length: float
    corners: list[tuple[float, float]]  # cornerLocal (u, v)


@dataclass
class _DirectionArrow:
    object_id: str
    direction: str
    s: float
    t: float
    hdg: float
    length: float
    width: float


@dataclass
class _Road:
    road_id: int
    junction_id: int
    length: float
    geoms: list[_Geometry]
    sections: list[_LaneSection]
    crosswalks: list[_Crosswalk]
    direction_arrows: list[_DirectionArrow]
    bbox: tuple[float, float, float, float]

    def frame_at(self, s_abs: float) -> tuple[float, float, float]:
        """参考线在 s 处的位置与航向。"""
        s = min(max(s_abs, 0.0), self.length)
        geom = self.geoms[0] if self.geoms else None
        for g in self.geoms:
            if s + 1e-9 >= g.s:
                geom = g
            else:
                break
        if geom is None:
            return 0.0, 0.0, 0.0
        return geom.point(s - geom.s)

    def section_at(self, s_abs: float) -> _LaneSection | None:
        chosen = None
        for sec in self.sections:
            if s_abs + 1e-9 >= sec.s:
                chosen = sec
            else:
                break
        return chosen


def _parse_mark(el: ET.Element) -> dict[str, Any]:
    return {
        "type": (el.get("type") or "none").strip().lower(),
        "color": (el.get("color") or "white").strip().lower(),
        "width": _num(el, "width", 0.125),
        "s_offset": _num(el, "sOffset", 0.0),
    }


def _parse_road(el: ET.Element) -> _Road | None:
    road_id = int(el.get("id", "-1"))
    junction_id = int(el.get("junction", "-1") or "-1")
    length = _num(el, "length", 0.0)
    geoms: list[_Geometry] = []
    for g in el.findall("planView/geometry"):
        kind = "line"
        curvature = 0.0
        curv_start = curv_end = 0.0
        poly = (0.0, 0.0, 0.0, 0.0)
        child = None
        for c in g:
            child = c
            break
        if child is not None:
            tag = child.tag
            if tag == "arc":
                kind = "arc"
                curvature = _num(child, "curvature", 0.0)
            elif tag == "spiral":
                kind = "spiral"
                curv_start = _num(child, "curvStart", 0.0)
                curv_end = _num(child, "curvEnd", 0.0)
            elif tag == "poly3":
                kind = "poly3"
                poly = (_num(child, "a"), _num(child, "b"), _num(child, "c"), _num(child, "d"))
        geoms.append(_Geometry(
            s=_num(g, "s"), x=_num(g, "x"), y=_num(g, "y"), hdg=_num(g, "hdg"),
            length=_num(g, "length"), kind=kind, curvature=curvature,
            curv_start=curv_start, curv_end=curv_end, poly=poly,
        ))
    if not geoms:
        return None
    geoms.sort(key=lambda item: item.s)

    lane_offsets: list[tuple[float, float, float, float, float]] = []
    for lo in el.findall("lanes/laneOffset"):
        lane_offsets.append((_num(lo, "s"), _num(lo, "a"), _num(lo, "b"), _num(lo, "c"), _num(lo, "d")))

    sections: list[_LaneSection] = []
    for sec in el.findall("lanes/laneSection"):
        left: list[_LaneDef] = []
        right: list[_LaneDef] = []
        center_marks: list[dict[str, Any]] = []
        for side_tag, bucket in (("left", left), ("right", right)):
            side = sec.find(side_tag)
            if side is None:
                continue
            for ln in side.findall("lane"):
                widths = []
                for w in ln.findall("width"):
                    widths.append((_num(w, "sOffset", 0.0), _num(w, "a", 0.0),
                                   _num(w, "b", 0.0), _num(w, "c", 0.0), _num(w, "d", 0.0)))
                marks = [_parse_mark(m) for m in ln.findall("roadMark")]
                bucket.append(_LaneDef(
                    lane_id=int(ln.get("id", "0")),
                    lane_type=(ln.get("type") or "driving").strip().lower(),
                    widths=widths or [(0.0, 0.0, 0.0, 0.0, 0.0)],
                    marks=marks,
                ))
        center = sec.find("center")
        if center is not None:
            for ln in center.findall("lane"):
                for m in ln.findall("roadMark"):
                    center_marks.append(_parse_mark(m))
        # 左侧 lane id 递增（1,2,3... 越靠外越大），右侧递减（-1,-2,-3...）
        left.sort(key=lambda item: item.lane_id)
        right.sort(key=lambda item: item.lane_id, reverse=True)
        sections.append(_LaneSection(
            s=_num(sec, "s", 0.0), left=left, right=right,
            center_marks=center_marks, lane_offsets=lane_offsets,
        ))
    if not sections:
        return None
    sections.sort(key=lambda item: item.s)

    crosswalks: list[_Crosswalk] = []
    direction_arrows: list[_DirectionArrow] = []
    for obj in el.findall("objects/object"):
        direction = NATIVE_TURN_STENCILS.get(obj.get("name"))
        if direction is not None:
            object_id = obj.get("id")
            s, t, hdg, arrow_length, width = (_num(obj, key, math.nan) for key in ("s", "t", "hdg", "length", "width"))
            if (object_id and len(object_id) <= 64 and all(math.isfinite(value) for value in (s, t, hdg, arrow_length, width))
                    and 0 <= s <= length and abs(t) <= 40 and 0 < arrow_length <= 12 and 0 < width <= 12):
                direction_arrows.append(_DirectionArrow(object_id, direction, s, t, hdg, arrow_length, width))
            continue
        if (obj.get("type") or "").strip().lower() != "crosswalk":
            continue
        corners = []
        for c in obj.findall("outline/cornerLocal"):
            corners.append((_num(c, "u"), _num(c, "v")))
        if len(corners) < 3:
            continue
        crosswalks.append(_Crosswalk(
            road_id=road_id, s=_num(obj, "s"), t=_num(obj, "t"), hdg=_num(obj, "hdg"),
            width=_num(obj, "width", 3.0), length=_num(obj, "length", 6.0), corners=corners,
        ))

    # 包围盒（用参考线端点粗估，够做查询预筛）
    xs, ys = [], []
    for g in geoms:
        for ds in (0.0, g.length):
            px, py, _ = g.point(ds)
            xs.append(px)
            ys.append(py)
    pad = 40.0  # 路宽 + 人行道 + 余量
    bbox = (min(xs) - pad, min(ys) - pad, max(xs) + pad, max(ys) + pad)

    return _Road(road_id=road_id, junction_id=junction_id, length=length,
                 geoms=geoms, sections=sections, crosswalks=crosswalks, direction_arrows=direction_arrows, bbox=bbox)


def _sample_marks(marks: list[dict[str, Any]], sec_span: float) -> list[dict[str, Any]]:
    """把一条边界上的 roadMark 按 sOffset 分段，返回 [(s_from, s_to, mark)]。"""
    if not marks:
        return []
    ordered = sorted(marks, key=lambda m: m["s_offset"])
    out = []
    for idx, m in enumerate(ordered):
        start = m["s_offset"]
        end = ordered[idx + 1]["s_offset"] if idx + 1 < len(ordered) else sec_span
        if end <= start + 1e-6:
            continue
        out.append({"from": start, "to": end, "mark": m})
    return out


class RoadMapCache:
    """Share static map data across observers of the current CARLA episode."""

    def __init__(self):
        self._lock = threading.Lock()
        self.clear()

    def _reset(self, world, episode):
        self._world, self._episode = world, episode
        self._map = self._geometry = self._crosswalks = None
        self._pose = self._snapshot = None

    def clear(self):
        with self._lock:
            self._reset(None, None)

    def snapshot(self, world, x, y, yaw):
        with self._lock:
            episode = world.id
            if self._world is not world or self._episode != episode:
                self._reset(world, episode)
            if self._map is None:
                self._map = world.get_map()
            if self._geometry is None:
                self._geometry = OpenDriveGeometry.for_map(self._map)
                if self._geometry is None:
                    raise ValueError("当前地图没有可用的 OpenDRIVE 描述")
            if self._crosswalks is None:
                try:
                    self._crosswalks = self._map.get_crosswalks()
                except Exception:
                    # Retain the existing OpenDRIVE fallback for this read.
                    # A later read retries a failed native query, even if parked.
                    pass
            pose = (x, y, yaw)
            if self._pose != pose:
                data = self._geometry.snapshot(x, y, yaw, max_ahead=90.0, max_behind=45.0,
                                               max_lateral=60.0, crosswalk_world_points=self._crosswalks)
                # Only cache a successful native crosswalk observation.
                self._pose = pose if self._crosswalks is not None else None
                self._snapshot = data
            # The caller adds current frame/ego/light fields to its own mapping.
            return dict(self._snapshot)


class OpenDriveGeometry:
    """解析一份 OpenDRIVE 地图；`snapshot()` 输出 ego 局部坐标的绘制数据。"""

    def __init__(self, xodr_text: str, map_name: str):
        self.map_name = map_name
        root = ET.fromstring(xodr_text)
        self.roads: list[_Road] = []
        for el in root.findall("road"):
            road = _parse_road(el)
            if road is not None:
                self.roads.append(road)
        self.junctions = sorted({r.junction_id for r in self.roads if r.junction_id >= 0})

    @classmethod
    def for_map(cls, carla_map: Any) -> "OpenDriveGeometry | None":
        try:
            name = str(carla_map.name)
        except Exception:
            return None
        try:
            xodr = carla_map.to_opendrive()
        except Exception:
            return None
        if not xodr:
            return None
        return cls(xodr, name)

    # ------------------------------------------------------------------
    # 主查询
    # ------------------------------------------------------------------
    def snapshot(self, ego_x: float, ego_y: float, yaw_deg: float, *,
                 max_ahead: float = 90.0, max_behind: float = 40.0,
                 max_lateral: float = 55.0,
                 crosswalk_world_points: list[Any] | None = None) -> dict[str, Any]:
        yaw = math.radians(yaw_deg)
        cos_y, sin_y = math.cos(yaw), math.sin(yaw)

        def to_ego(wx: float, wy: float) -> tuple[float, float]:
            dx, dy = wx - ego_x, wy - ego_y
            return (dx * cos_y + dy * sin_y, -dx * sin_y + dy * cos_y)

        def opendrive_to_ego(wx: float, wy: float) -> tuple[float, float]:
            # OpenDRIVE is right handed (Y north); CARLA flips world Y.
            # Do this once, before subtracting the CARLA ego position. Native
            # get_crosswalks() locations below are already CARLA and use to_ego.
            return to_ego(wx, -wy)

        def in_range(fwd: float, right: float) -> bool:
            return (-max_behind - 6.0) <= fwd <= (max_ahead + 6.0) and abs(right) <= (max_lateral + 8.0)

        surfaces: list[dict[str, Any]] = []
        markings: list[dict[str, Any]] = []
        crosswalks: list[dict[str, Any]] = []
        direction_arrows: list[dict[str, Any]] = []

        reach = max(max_ahead, max_behind) + max_lateral
        x_min, x_max = ego_x - reach, ego_x + reach
        y_min, y_max = -ego_y - reach, -ego_y + reach

        for road in self.roads:
            bx0, by0, bx1, by1 = road.bbox
            if bx1 < x_min or bx0 > x_max or by1 < y_min or by0 > y_max:
                continue
            self._emit_road(road, opendrive_to_ego, in_range, surfaces, markings)
            for arrow in road.direction_arrows:
                x, y, heading = road.frame_at(arrow.s)
                center = opendrive_to_ego(x - math.sin(heading) * arrow.t, y + math.cos(heading) * arrow.t)
                if in_range(*center):
                    # Native stencil hdg is already relative to the road reference line.
                    local_yaw = -(heading + arrow.hdg) - yaw
                    direction_arrows.append({"id": arrow.object_id, "road_id": road.road_id,
                        "direction": arrow.direction, "center": list(center),
                        "forward": [math.cos(local_yaw), math.sin(local_yaw)],
                        "length": arrow.length, "width": arrow.width})

        for road in self.roads:
            if not road.crosswalks:
                continue
            bx0, by0, bx1, by1 = road.bbox
            if bx1 < x_min or bx0 > x_max or by1 < y_min or by0 > y_max:
                continue
            for cw in road.crosswalks:
                poly = self._crosswalk_polygon(road, cw, opendrive_to_ego)
                if len(poly) >= 3 and any(in_range(*p) for p in poly):
                    crosswalks.append({"polygon": poly})

        # 斑马线以 `carla.Map.get_crosswalks()` 为准（实测它返回的是每条斑马线的
        # 四个角点：两端各两点，端边长约 2.5~3.2m），xodr 的 <object type="crosswalk">
        # 的 s/t 与场景里实际摆放的斑马线 mesh 相差 4~7m，不可用，只作兜底。
        if crosswalk_world_points is not None:
            # A successful empty query is authoritative too. Do not fall back
            # to xodr objects at different locations when no native ring is near.
            crosswalks = self._crosswalk_quads(crosswalk_world_points, to_ego, in_range)

        return {
            "map": self.map_name,
            "surfaces": surfaces,
            "markings": markings,
            "crosswalks": crosswalks,
            "direction_arrows": direction_arrows,
            "junctions": self.junctions,
        }

    # ------------------------------------------------------------------
    def _emit_road(self, road: _Road, to_ego, in_range, surfaces, markings) -> None:
        """逐 laneSection 生成路面多边形与标线折线（ego 局部坐标）。"""
        for sec_idx, sec in enumerate(road.sections):
            s_start = sec.s
            s_end = road.sections[sec_idx + 1].s if sec_idx + 1 < len(road.sections) else road.length
            span = s_end - s_start
            if span <= 0.1:
                continue

            steps = max(2, int(math.ceil(span / SAMPLE_STEP)) + 1)
            samples = []  # (s_abs, x, y, hdg)
            for i in range(steps):
                s_abs = s_start + span * i / (steps - 1)
                x, y, h = road.frame_at(s_abs)
                samples.append((s_abs, x, y, h))

            ego_pts = [to_ego(x, y) for _, x, y, _ in samples]
            if not any(in_range(f, r) for f, r in ego_pts):
                continue

            # 每条车道的横向区间（相对参考线的 t），从内到外累加宽度
            def lane_spans(defs: list[_LaneDef], sign: int) -> list[tuple[_LaneDef, float, float]]:
                out = []
                acc = 0.0
                for lane in defs:
                    inner = acc
                    acc += lane.width_at(s_start - s_start)  # 宽度在 section 内基本恒定，用起点值
                    out.append((lane, inner * sign, acc * sign))
                return out

            left_spans = lane_spans(sec.left, +1)
            right_spans = lane_spans(sec.right, -1)

            # 逐采样点算各路面的左右 t，形成多边形条带
            def strip(defs: list[tuple[_LaneDef, float, float]], kinds: frozenset[str],
                      kind_name: str) -> None:
                picked = [(lane, t0, t1) for lane, t0, t1 in defs if lane.lane_type in kinds]
                if not picked:
                    return

                # Right lanes run toward negative t; include both endpoints.
                boundaries = [edge for _lane, inner, outer in picked for edge in (inner, outer)]
                lo, hi = min(boundaries), max(boundaries)
                left_edge, right_edge = [], []
                for s_abs, x, y, h in samples:
                    nx, ny = -math.sin(h), math.cos(h)
                    offset = sec.lane_offset_at(s_abs)
                    t_lo, t_hi = lo + offset, hi + offset
                    # t 正 = 参考线左侧
                    p_hi = to_ego(x + nx * t_hi, y + ny * t_hi)
                    p_lo = to_ego(x + nx * t_lo, y + ny * t_lo)
                    left_edge.append([round(p_hi[0], 2), round(p_hi[1], 2)])
                    right_edge.append([round(p_lo[0], 2), round(p_lo[1], 2)])
                polygon = left_edge + list(reversed(right_edge))
                if len(polygon) >= 3:
                    # 同时给出左右两条边界点列：前端按「条带」三角化，
                    # 比把左右边界拼成一个闭合多边形再剖分更稳（弯道/宽窄跳变时
                    # 闭合多边形容易自交，剖分出一块横跨半屏的错误大三角）。
                    surfaces.append({
                        "kind": kind_name,
                        "junction": road.junction_id >= 0,
                        "road": road.road_id,
                        "left": left_edge,
                        "right": right_edge,
                        "polygon": polygon,
                    })

            strip(left_spans, ASPHALT_LANE_TYPES, "asphalt")
            strip(right_spans, ASPHALT_LANE_TYPES, "asphalt")
            strip(left_spans, WALK_LANE_TYPES, "walk")
            strip(right_spans, WALK_LANE_TYPES, "walk")

            # ---- 标线：参考线上的 center roadMark ----
            for seg in _sample_marks(sec.center_marks, span):
                self._emit_mark_line(road, to_ego, sec,
                                     t_const=0.0, seg=seg, markings=markings, sec_start=s_start)

            # ---- 标线：每条车道的外侧边界（roadMark 挂在该车道上）----
            for defs, sign in ((sec.left, +1), (sec.right, -1)):
                acc = 0.0
                for lane in defs:
                    acc += lane.width_at(0.0)
                    if not lane.marks:
                        continue
                    for seg in _sample_marks(lane.marks, span):
                        self._emit_mark_line(road, to_ego, sec,
                                             t_const=acc * sign, seg=seg,
                                             markings=markings, sec_start=s_start)

    def _emit_mark_line(self, road, to_ego, sec, t_const: float, seg: dict,
                        markings: list, sec_start: float) -> None:
        mark = seg["mark"]
        mtype = mark["type"]
        if mtype in ("none", "curb", "edge"):
            if mtype != "curb":
                return
        s_from = sec_start + seg["from"]
        s_to = sec_start + seg["to"]
        key = (s_from, s_to, t_const)
        points = sec.marking_points.get(key)
        if points is None:
            points = []
            n = max(2, int(math.ceil((s_to - s_from) / MARK_SAMPLE_STEP)) + 1)
            for i in range(n):
                s_abs = s_from + (s_to - s_from) * i / (n - 1)
                x, y, h = road.frame_at(s_abs)
                t = t_const + sec.lane_offset_at(s_abs)
                points.append((x - math.sin(h) * t, y + math.cos(h) * t))
            sec.marking_points[key] = points
        markings.append({
            "type": mtype,
            "color": mark["color"],
            "width": mark["width"],
            "points": [[round(fwd, 2), round(right, 2)] for fwd, right in
                       (to_ego(x, y) for x, y in points)],
        })

    def _crosswalk_polygon(self, road: _Road, cw: _Crosswalk, to_ego) -> list[list[float]]:
        x0, y0, h0 = road.frame_at(cw.s)
        nx, ny = -math.sin(h0), math.cos(h0)
        ox, oy = x0 + nx * cw.t, y0 + ny * cw.t
        oh = h0 + cw.hdg
        cos_h, sin_h = math.cos(oh), math.sin(oh)
        out = []
        for u, v in cw.corners:
            wx = ox + u * cos_h - v * sin_h
            wy = oy + u * sin_h + v * cos_h
            f, r = to_ego(wx, wy)
            out.append([round(f, 2), round(r, 2)])
        return out

    # ------------------------------------------------------------------
    # 斑马线：从 get_crosswalks() 的角点还原四边形
    # ------------------------------------------------------------------
    def _crosswalk_quads(self, world_points, to_ego, in_range) -> list[dict[str, Any]]:
        """Preserve CARLA's ordered, closed crosswalk rings.

        get_crosswalks() emits each polygon's corners followed by its first
        corner again (Town10HD: 16 independent five-location rings). Global
        deduplication and nearest-edge pairing destroys those boundaries and
        can join the ends of adjacent crossings. Split rings before range
        filtering; only an ordered four-corner legacy block is a fallback.
        These locations are native CARLA coordinates, never OpenDRIVE Y.
        """
        def distance(a, b):
            return math.hypot(a[0] - b[0], a[1] - b[1])

        closed_rings = []
        open_segments = []
        pending = []
        for item in world_points:
            try:
                wx, wy = float(item.x), float(item.y)
            except AttributeError:
                try:
                    wx, wy = float(item[0]), float(item[1])
                except Exception:
                    wx = wy = math.nan
            except Exception:
                wx = wy = math.nan
            if not math.isfinite(wx) or not math.isfinite(wy):
                if pending:
                    open_segments.append(pending)
                    pending = []
                continue
            point = (wx, wy)
            if len(pending) >= 3 and distance(point, pending[0]) <= 0.01:
                closed_rings.append(pending)
                pending = []
            elif not pending or distance(point, pending[-1]) > 1e-6:
                pending.append(point)
        if pending:
            open_segments.append(pending)

        def valid_quad(points, *, legacy=False):
            if len(points) != 4:
                return False
            edges = [(points[(i + 1) % 4][0] - points[i][0],
                      points[(i + 1) % 4][1] - points[i][1]) for i in range(4)]
            lengths = [math.hypot(*edge) for edge in edges]
            if min(lengths) < 0.1 or max(lengths) > 100:
                return False
            turns = [edges[i][0] * edges[(i + 1) % 4][1] -
                     edges[i][1] * edges[(i + 1) % 4][0] for i in range(4)]
            # Keep the native order. Reject bow-ties, zero-area and non-convex
            # blocks rather than sorting unrelated corners into a new polygon.
            if not (all(t > 0.01 for t in turns) or all(t < -0.01 for t in turns)):
                return False
            if legacy:
                narrow, wide = sorted(((lengths[0] + lengths[2]) / 2,
                                       (lengths[1] + lengths[3]) / 2))
                if not (0.5 <= narrow <= 5 and 6 <= wide <= 40 and wide >= narrow * 2):
                    return False
                for i in (0, 1):
                    other = i + 2
                    dot = abs(sum(a * b for a, b in zip(edges[i], edges[other])))
                    if dot / (lengths[i] * lengths[other]) < 0.9:
                        return False
                    if not 0.5 <= lengths[i] / lengths[other] <= 2:
                        return False
            return True

        candidates = [ring for ring in closed_rings if valid_quad(ring)]
        for segment in open_segments:
            # Unclosed exports must have complete consecutive blocks. Never
            # search across the whole map for a matching edge or reuse a point.
            if len(segment) % 4:
                continue
            for i in range(0, len(segment), 4):
                block = segment[i:i + 4]
                if valid_quad(block, legacy=True):
                    candidates.append(block)

        quads = []
        for polygon in candidates:
            points = [to_ego(*point) for point in polygon]
            if any(in_range(*point) for point in points):
                quads.append({"polygon": [[round(f, 2), round(r, 2)] for f, r in points]})
        return quads
