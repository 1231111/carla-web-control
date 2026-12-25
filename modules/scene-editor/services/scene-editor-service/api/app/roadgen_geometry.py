"""Metric checks and preview for the planar, constant-width OpenDRIVE subset.

Road headings use radians internally. ENU points and distances are in metres.
Lane boundaries are relative to the reference direction, even on reverse lanes.
"""
from __future__ import annotations

from dataclasses import dataclass
import math
from typing import Any

from numpy.polynomial import Polynomial
from numpy.linalg import LinAlgError

POSITION_EPS = 1e-4
ANGLE_EPS = 1e-5
PREVIEW_ERROR_M = 0.02
MAX_PREVIEW_POINTS = 300_000


def require(test, message):
    if not test:
        raise ValueError(message)


def number(node, key):
    try:
        value = float(node.attrib[key])
    except (AttributeError, KeyError, ValueError, TypeError) as exc:
        raise ValueError(f"道路字段 {key} 缺失或不是数字") from exc
    require(math.isfinite(value) and abs(value) <= 1_000_000, f"道路字段 {key} 非有限值或超出范围")
    return value


def angle_delta(a, b):
    return math.remainder(a - b, math.tau)


def same_pose(a, b, *, reverse=False, sidewalk=False):
    gap = math.dist(a[:2], b[:2])
    angle = abs(angle_delta(a[2], b[2] + (math.pi if reverse else 0)))
    if sidewalk:
        angle = min(angle, math.pi - angle)
    return gap <= POSITION_EPS and angle <= ANGLE_EPS


def lateral(pose, offset):
    x, y, heading = pose
    return (x - math.sin(heading) * offset, y + math.cos(heading) * offset, heading)


def _interior(poly):
    try:
        roots = poly.roots()
    except (LinAlgError, FloatingPointError) as exc:
        raise ValueError("三次曲线求根失败") from exc
    return [float(z.real) for z in roots if abs(z.imag) <= 1e-7 and 0 < z.real < 1]


class Geometry:
    def __init__(self, node):
        self.start, self.length = number(node, "s"), number(node, "length")
        self.x, self.y, self.h = (number(node, k) for k in ("x", "y", "hdg"))
        require(self.length > 0 and len(node) == 1, "几何段须具有正长度和唯一类型")
        definition = node[0]
        self.kind = definition.tag
        self.k = 0.0
        self.curvatures = [0.0]
        if self.kind == "arc":
            self.k = number(definition, "curvature")
            require(self.k and abs(self.k * self.length) < math.tau, "圆弧曲率无效或发生绕回")
            self.curvatures = [self.k]
        elif self.kind == "paramPoly3":
            require(definition.get("pRange") == "normalized", "仅支持归一化的 paramPoly3")
            self.u, self.v = [[number(definition, c + axis) for c in "abcd"] for axis in "UV"]
            self._check_cubic()
        elif self.kind != "line":
            raise ValueError(f"暂不支持的几何类型 {self.kind}")

    def _check_cubic(self):
        # At curvature extrema, 2*C'Q - 3*CQ' = 0, C = det(v,a), Q = v.v.
        # Test actual extrema instead of relying on the polyline used by the UI.
        u, v = Polynomial(self.u).deriv(), Polynomial(self.v).deriv()
        q = u*u + v*v
        c = u*v.deriv() - v*u.deriv()
        require(min(math.hypot(u(t), v(t)) for t in (0, 1, *_interior(q.deriv()))) > 1e-7,
                "三次曲线出现零切向或尖点")
        extrema = _interior(2*c.deriv()*q - 3*c*q.deriv())
        self.curvatures = [float(c(t) / math.hypot(u(t), v(t))**3) for t in (0, 1, *extrema)]
        # Composite Simpson integration of the true speed, independently of XML length.
        def speed(t):
            return math.hypot(u(t), v(t))
        length = (speed(0) + speed(1) + sum((4 if i % 2 else 2) * speed(i / 128)
                                            for i in range(1, 128))) / 384
        require(abs(length - self.length) <= .01, "三次曲线真实弧长与声明长度不一致")

    def pose(self, t):
        """Geometry parameter t in [0, 1]. Only lines and arcs are linear in station."""
        h, distance = self.h, t * self.length
        if self.kind == "line":
            return self.x + math.cos(h) * distance, self.y + math.sin(h) * distance, h
        if self.kind == "arc":
            end = h + self.k * distance
            return (self.x + (math.sin(end) - math.sin(h)) / self.k,
                    self.y - (math.cos(end) - math.cos(h)) / self.k, end)

        def evaluate(coeff):
            a, b, c, d = coeff
            return a + t * (b + t * (c + t*d)), b + t * (2*c + t*3*d)
        u, du = evaluate(self.u)
        v, dv = evaluate(self.v)
        return (self.x + math.cos(h) * u - math.sin(h) * v,
                self.y + math.sin(h) * u + math.cos(h) * v, h + math.atan2(dv, du))

    def project(self, x, y):
        """Return the exact longitudinal projection onto a line or circular arc."""
        if self.kind == "paramPoly3":
            return None
        dx, dy = x - self.x, y - self.y
        u = math.cos(self.h) * dx + math.sin(self.h) * dy
        v = -math.sin(self.h) * dx + math.cos(self.h) * dy
        station = u
        if self.kind == "arc":
            sweep = math.atan2(self.k*u, 1 - self.k*v)
            station = sweep / self.k
            if station < -POSITION_EPS:
                station += math.tau / abs(self.k)
        if not -POSITION_EPS <= station <= self.length + POSITION_EPS:
            return None
        station = max(0., min(self.length, station))
        px, py, heading = self.pose(station / self.length)
        offset = (y - py) * math.cos(heading) - (x - px) * math.sin(heading)
        return self.start + station, offset, heading

    def sample(self, boundaries, budget):
        # Bound the screen-independent metric chord error for both outer edges
        # and the reference. Preserve all primitive boundaries in the preview.
        result = [self.pose(0)]

        def split(a, b, pa, pb, depth):
            mid = (a + b) / 2
            pm = self.pose(mid)
            def error(offset):
                u, v, m = lateral(pa, offset), lateral(pb, offset), lateral(pm, offset)
                return math.hypot(m[0] - (u[0]+v[0])/2, m[1] - (u[1]+v[1])/2)
            if self.kind != "line" and ((b-a) * self.length > 2 or
                                        max(map(error, boundaries)) > PREVIEW_ERROR_M):
                require(depth < 18, "预览曲线无法达到离散精度")
                split(a, mid, pa, pm, depth + 1)
                split(mid, b, pm, pb, depth + 1)
            else:
                require(len(result) < budget, "道路预览超出点数上限")
                result.append(pb)
        split(0., 1., result[0], self.pose(1), 0)
        return result


@dataclass
class Lane:
    node: Any
    id: int
    kind: str
    width: float
    offset: float
    marking: str


def _constant(node, key):
    require(number(node, key) == 0 and all(number(node, k) == 0 for k in "bcd"),
            "仅支持从零里程开始的恒定宽度与平面偏移")
    return number(node, "a")


class Road:
    def __init__(self, node):
        self.node = node
        self.id = node.get("id")
        self.name = node.get("name", "")
        self.junction = node.get("junction")
        self.length = number(node, "length")
        require(0 < self.length <= 100_000, f"道路 {self.id} 长度超限")
        require(node.get("rule", "RHT") == "RHT", "仅支持右侧通行")
        require(node.find("lateralProfile") is None, "暂不支持横坡")
        for elevation in node.findall("elevationProfile/elevation"):
            require(_constant(elevation, "s") == 0, "仅支持零高程路网")
        self.geometry = []
        station = 0.
        for segment in node.findall("planView/geometry"):
            g = Geometry(segment)
            require(abs(g.start - station) < POSITION_EPS, f"道路 {self.id} 里程断裂")
            if self.geometry:
                require(g.start > self.geometry[-1].start and
                        same_pose(self.geometry[-1].pose(1), g.pose(0)), f"道路 {self.id} 位置或方向不连续")
            self.geometry.append(g)
            station = g.start + g.length
        require(self.geometry and abs(station - self.length) < POSITION_EPS, f"道路 {self.id} 几何长度不一致")
        sections = node.findall("lanes/laneSection")
        offsets = node.findall("lanes/laneOffset")
        require(len(sections) == 1 and number(sections[0], "s") == 0 and len(offsets) <= 1,
                "仅支持一个从零开始的车道段和恒定偏移")
        offset = _constant(offsets[0], "s") if offsets else 0.
        self.lanes = {}
        centre = sections[0].findall("center/lane")
        require(len(centre) == 1 and centre[0].get("id") == "0" and centre[0].get("type") == "none",
                "缺失或错误的零号中心车道")
        self.bounds = [offset]
        for side, sign in (("left", 1), ("right", -1)):
            edge = offset
            nodes = sections[0].findall(side + "/lane")
            require(len(nodes) <= 5, "每侧最多支持三条行车道及路肩和人行道")
            for rank, item in enumerate(sorted(nodes, key=lambda n: abs(int(n.get("id")))), 1):
                lane_id = sign * rank
                kind = item.get("type")
                require(item.get("id") == str(lane_id) and kind in {"driving", "shoulder", "sidewalk"},
                        f"道路 {self.id} 车道编号或类型不正确")
                widths, marks = item.findall("width"), item.findall("roadMark")
                require(len(widths) == 1 and len(marks) <= 1 and item.find("border") is None,
                        "车道须有唯一恒宽定义和至多一个标线定义")
                width = _constant(widths[0], "sOffset")
                require(0 < width <= 10 and (kind != "driving" or 2.5 <= width <= 5),
                        f"道路 {self.id} 车道宽度不正确")
                mark = "none"
                if marks:
                    mark = marks[0].get("type")
                    require(number(marks[0], "sOffset") == 0 and mark in {"none", "broken", "solid"},
                            "不支持的标线或标线起点")
                self.lanes[lane_id] = Lane(item, lane_id, kind, width, edge + sign*width/2, mark)
                edge += sign*width
            self.bounds.append(edge)
        require(self.lanes and (any(l.kind == "driving" for l in self.lanes.values()) or
                (self.junction != "-1" and all(l.kind == "sidewalk" for l in self.lanes.values()))),
                f"道路 {self.id} 无有效行车道或人行道连接")
        for g in self.geometry:
            require(all(1 - curvature*edge > 0 for curvature in g.curvatures for edge in self.bounds),
                    f"道路 {self.id} 车道内缘折返，请增大半径或延长过渡段")

    def lane_pose(self, lane, end):
        pose = self.geometry[0].pose(0) if end == "start" else self.geometry[-1].pose(1)
        return lateral(pose, lane.offset)

    def preview(self, remaining):
        cost = 1 + len(self.lanes)*3
        poses = []
        for g in self.geometry:
            samples = g.sample([0., *self.bounds], remaining // cost - len(poses) + bool(poses))
            poses.extend(samples[1:] if poses else samples)
        def points(offset):
            return [[round(x, 6), round(y, 6)] for x, y, _ in (lateral(p, offset) for p in poses)]
        lanes = [{"id": lane.id, "type": lane.kind, "marking": lane.marking, "widthM": lane.width,
                  "centerline": points(lane.offset), "leftEdge": points(lane.offset + lane.width / 2),
                  "rightEdge": points(lane.offset - lane.width / 2)} for lane in self.lanes.values()]
        return {"id": self.id, "name": self.name, "junctionId": self.junction,
                "lengthM": self.length, "centerline": points(0), "lanes": lanes}, len(poses)*cost
