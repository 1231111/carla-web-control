"""Offline ASAM 1.6.1 validation plus independent semantic checks for S1 handoff."""
from __future__ import annotations

from collections import Counter, defaultdict
import hashlib
import json
import math
import os
from pathlib import Path
import re

from lxml import etree as ET

from .roadgen_geometry import (
    MAX_PREVIEW_POINTS, POSITION_EPS, Road, angle_delta, number, require, same_pose,
)
from .schemas import RoadReference

TOOLS = Path(__file__).resolve().parents[2] / "tools" / "roadgen"
MAX_BYTES = 2 * 1024 * 1024
MAX_ELEMENTS = 32768
ROAD_ORDER = ("link", "type", "planView", "elevationProfile", "lanes", "signals")
ALLOWED = set(ROAD_ORDER) | set("""
OpenDRIVE header geoReference road predecessor successor geometry line arc paramPoly3
elevation laneOffset laneSection left center right lane width roadMark material
junction connection laneLink signal positionInertial validity
""".split())


class RoadgenUnavailable(RuntimeError):
    """External tool or trusted schema bundle absent or inconsistent."""


def configuration():
    path = Path(os.environ.get("SCENE_EDITOR_ROADGEN_HOME", ""))
    if not path.is_absolute() or not path.is_dir():
        raise RoadgenUnavailable("道路生成工具未接入，请配置 SCENE_EDITOR_ROADGEN_HOME")
    try:
        lock = json.loads((TOOLS / "upstream-lock.json").read_bytes())
    except (ValueError, OSError) as exc:
        raise RoadgenUnavailable("缺少可信的道路生成工具版本锁") from exc
    return path.resolve(), lock


def _schema():
    home, lock = configuration()
    folder = home / "xsd"
    try:
        for item in lock["xsd"]:
            path = folder / item["file"]
            if (path.resolve() != path or path.stat().st_size != item["size"]
                    or hashlib.sha256(path.read_bytes()).hexdigest() != item["sha256"]):
                raise RoadgenUnavailable(f"OpenDRIVE 校验文件摘要错误：{path.name}")
        parser = ET.XMLParser(no_network=True, resolve_entities=False, load_dtd=False)
        return ET.XMLSchema(ET.parse(str(folder / "opendrive_16_core.xsd"), parser))
    except (OSError, ET.LxmlError) as exc:
        raise RoadgenUnavailable("未安装完整的 ASAM OpenDRIVE 1.6.1 校验文件") from exc


def parse(raw: bytes, minor="6"):
    require(isinstance(raw, bytes) and 0 < len(raw) <= MAX_BYTES, "道路 XML 必须为 1 字节至 2 MiB")
    try:
        text = raw.decode("utf-8-sig")
        require(not re.search(r"<!\s*(?:DOCTYPE|ENTITY)\b", text, re.I), "禁止 DTD 和实体声明")
        encoding = re.match(r"""<\?xml\s+[^?]*\bencoding\s*=\s*["']([^"']+)""", text, re.I)
        require(not encoding or encoding[1].lower() in {"utf-8", "utf8"}, "道路 XML 仅支持 UTF-8")
        parser = ET.XMLParser(resolve_entities=False, load_dtd=False, no_network=True, encoding="utf-8",
                              remove_comments=True, remove_pis=True, huge_tree=False)
        root = ET.fromstring(raw, parser)
    except (ET.XMLSyntaxError, UnicodeError) as exc:
        raise ValueError(f"道路 XML 编码或语法错误：{exc}") from exc
    require(root.tag == "OpenDRIVE" and len(root.findall("header")) == 1, "OpenDRIVE 根节点或文件头错误")
    header = root.find("header")
    require(header.get("revMajor") == "1" and header.get("revMinor") == minor,
            f"期望 OpenDRIVE 1.{minor}")
    stack = [(root, 1)]
    total = 0
    while stack:
        node, depth = stack.pop()
        total += 1
        require(total <= MAX_ELEMENTS and depth <= 48 and len(node.attrib) <= 64, "道路 XML 结构超限")
        require(node.tag in ALLOWED, f"第 {node.sourceline} 行含不支持的道路元素 {node.tag}")
        for value in node.attrib.values():
            require(value.strip().lower() not in {"inf", "+inf", "-inf", "nan"}, "不允许非有限道路字段")
        stack.extend((child, depth + 1) for child in node)
    require(0 < len(root.findall("road")) <= 512, "道路数量须在 1 至 512 条之间")
    return root


def read_roads(root):
    roads = {}
    for node in root.findall("road"):
        key = node.get("id", "")
        require(re.fullmatch(r"0|[1-9][0-9]{0,9}", key) and int(key) < 2**31 and key not in roads,
                f"第 {node.sourceline} 行道路编号重复或超限：{key}")
        roads[key] = Road(node)
    total = sum(r.length for r in roads.values())
    require(total <= 100_000, "道路总长超过 100 千米")
    return roads


def friction_profiles(roads, road_mu, segments):
    """Every segment is half open. A shared boundary belongs to the next segment."""
    intervals = defaultdict(list)
    for segment in segments:
        road = roads.get(segment.roadId)
        require(road is not None and any(l.kind == "driving" for l in road.lanes.values()),
                f"摩擦分段引用不存在或不可行驶的道路 {segment.roadId}")
        require(segment.endM <= road.length, f"道路 {road.id} 摩擦分段终点超出里程")
        by_road = intervals[road.id]
        require(not by_road or segment.startM >= by_road[-1].endM,
                f"道路 {road.id} 摩擦分段重叠或次序错误")
        by_road.append(segment)
    profiles = {}
    material_count = 0
    for key, road in roads.items():
        profile = {0.: road_mu}
        for segment in intervals[key]:
            profile[segment.startM] = segment.roadMu
            if segment.endM < road.length:
                profile[segment.endM] = road_mu
        profiles[key] = list(profile.items())
        material_count += sum(l.kind == "driving" for l in road.lanes.values()) * len(profile)
    require(material_count <= MAX_ELEMENTS, "摩擦分段数量超过道路可加载上限")
    return profiles


def _check_friction(roads, reference):
    profiles = friction_profiles(roads, reference.roadMu, reference.segments) if reference else {}
    for key, road in roads.items():
        for lane in road.lanes.values():
            if lane.kind != "driving":
                continue
            profile = []
            for material in lane.node.findall("material"):
                s, mu = number(material, "sOffset"), number(material, "friction")
                require((s == 0 if not profile else profile[-1][0] < s) and s < road.length and .1 <= mu <= .9,
                        f"道路 {key} 车道 {lane.id} 摩擦值或起点不正确")
                profile.append((s, mu))
            require(profile and profile == profiles.setdefault(key, profile),
                    f"道路 {key} 车道 {lane.id} 缺少摩擦或与分段不一致")


def _contact(road, direction):
    ref = road.node.find("link/" + direction)
    require(ref is not None and ref.get("elementType") == "road"
            and ref.get("contactPoint") in ("start", "end"), f"道路 {road.id} 缺少 {direction} 的道路端点")
    return ref.get("elementId"), ref.get("contactPoint")


def _check_join(conn, lane, end, arm, arm_lane, arm_end):
    require(arm_lane and arm_lane.kind == lane.kind and math.isclose(arm_lane.width, lane.width),
            f"道路 {conn.id} 与道路 {arm.id} 相接车道类型或宽度不一致")
    require(same_pose(conn.lane_pose(lane, end), arm.lane_pose(arm_lane, arm_end),
                      reverse=end == arm_end, sidewalk=lane.kind == "sidewalk"),
            f"道路 {conn.id} 与道路 {arm.id} 的车道端点或航向不连续")
    if lane.kind == "driving":
        require((lane.id * arm_lane.id < 0) == (end == arm_end),
                f"道路 {conn.id} 至道路 {arm.id} 的行驶方向冲突")


def _topology(root, roads):
    junctions, connected, paths, used = set(), set(), Counter(), set()
    for junction in root.findall("junction"):
        jid = junction.get("id")
        require(jid and jid != "-1" and jid not in junctions, "路口编号重复或无效")
        junctions.add(jid)
        require(junction.findall("connection"), f"路口 {jid} 无连接")
        for link in junction.findall("connection"):
            cid = link.get("connectingRoad")
            conn = roads.get(cid)
            require(conn and conn.junction == jid and cid not in connected and link.get("contactPoint") == "start",
                    f"路口 {jid} 连接路 {cid} 不存在、重复或方向不受支持")
            connected.add(cid)
            first, begin = _contact(conn, "predecessor")
            last, end = _contact(conn, "successor")
            require(first == link.get("incomingRoad") and first in roads and last in roads and first != last,
                    f"路口 {jid} 连接路 {cid} 的入口或出口引用不正确")
            for key, side in ((first, begin), (last, end)):
                direction = "predecessor" if side == "start" else "successor"
                ref = roads[key].node.find("link/" + direction)
                require(roads[key].junction == "-1" and ref is not None and
                        ref.get("elementType") == "junction" and ref.get("elementId") == jid,
                        f"道路 {key} 与路口 {jid} 缺少反向引用")
            lane_links = link.findall("laneLink")
            require(len(lane_links) == len(conn.lanes) == 1, f"路口 {jid} 连接路须对应唯一的车道连接")
            movement = lane_links[0]
            lane = conn.lanes.get(int(movement.get("to")))
            require(lane and lane.id == -1, f"路口 {jid} 连接路目标车道不存在")
            before = lane.node.findall("link/predecessor")
            after = lane.node.findall("link/successor")
            require(len(before) == len(after) == 1 and before[0].get("id") == movement.get("from"),
                    f"路口 {jid} 连接路 {cid} 的前后车道引用不符")
            source, target = int(before[0].get("id")), int(after[0].get("id"))
            _check_join(conn, lane, "start", roads[first], roads[first].lanes.get(source), begin)
            _check_join(conn, lane, "end", roads[last], roads[last].lanes.get(target), end)
            used.update(((first, begin, source), (last, end, target)))
            if lane.kind == "driving":
                paths[roads[first].name, roads[last].name, abs(source), abs(target)] += 1
    for road in roads.values():
        if road.junction != "-1":
            require(road.id in connected, f"道路 {road.id} 未被所属路口引用")
            continue
        for direction, end in (("predecessor", "start"), ("successor", "end")):
            ref = road.node.find("link/" + direction)
            for lane in road.lanes.values():
                lane_refs = lane.node.findall("link/" + direction)
                if ref is None or ref.get("elementType") == "junction":
                    require(not lane_refs, f"道路 {road.id} 车道 {lane.id} 引用无效道路")
                    if ref is not None:
                        require(ref.get("elementId") in junctions and
                                (lane.kind != "driving" or (road.id, end, lane.id) in used),
                                f"道路 {road.id} 车道 {lane.id} 未接入对应路口")
                    continue
                target, contact = _contact(road, direction)
                reverse = "predecessor" if contact == "start" else "successor"
                other = roads.get(target)
                require(other and other.junction == "-1" and _contact(other, reverse) == (road.id, end),
                        f"道路 {road.id} 与 {target} 引用不对称")
                require(len(lane_refs) == 1, f"道路 {road.id} 车道 {lane.id} 引用数量不正确")
                pair = other.lanes.get(int(lane_refs[0].get("id")))
                _check_join(road, lane, end, other, pair, contact)
                backward = pair.node.find("link/" + reverse)
                require(backward is not None and backward.get("id") == str(lane.id), "相邻车道未双向引用")
    return paths


def _template(roads, parameters, paths):
    p = parameters
    key, count = p.template, p.lanesPerDirection
    through = [road for road in roads.values() if road.junction == "-1"]
    links = []
    if key in ("cross", "t-junction"):
        arms = {f"arm{i}" for i in range(4 if key == "cross" else 3)}
        names = arms
        links = [(a, b) for a in arms for b in arms if a != b]
    elif key == "roundabout":
        names = {f"{kind}{i}" for kind in ("arm", "ring") for i in range(4)}
        for i in range(4):
            left, right, arm = f"ring{(i-1)%4}", f"ring{i}", f"arm{i}"
            links.extend(((left, right), (arm, right), (left, arm)))
    elif key == "merge":
        names = {"main-in", "slip", "main-out"}
        links = [("main-in", "main-out"), ("slip", "main-out")]
    else:
        names = {"main" if key == "straight" else "bend"}
    require({r.name for r in through} == names and len(through) == len(names), "路网与参考模板道路集合不一致")
    require(paths == Counter((a, b, i, i) for a, b in links for i in range(1, count+1)),
            "车道连接与模板不一致，检查直行、左转、右转和进出方向")
    for road in through:
        one_way = key == "merge" or road.name.startswith("ring")
        for sign in (1, -1):
            lanes = [lane for lane in road.lanes.values() if lane.id*sign > 0]
            expected = [("driving", p.laneWidthM)] * count
            if p.shoulderWidthM:
                expected.append(("shoulder", p.shoulderWidthM))
            if p.sidewalkWidthM:
                expected.append(("sidewalk", p.sidewalkWidthM))
            if one_way and sign == 1:
                expected = []
            require([(l.kind, l.width) for l in lanes] == expected and
                    all(l.marking == (p.marking or "solid") for l in lanes if l.kind == "driving"),
                    f"道路 {road.id} 车道数、宽度、标线或附属车道与参数不一致")
        length = None
        if key in ("curve", "straight"):
            length = p.lengthM
        elif road.name.startswith("arm"):
            length = p.approachLengthM
        elif key == "merge" and road.name != "slip":
            length = p.lengthM / 4
        if length is not None:
            require(math.isclose(road.length, length, abs_tol=POSITION_EPS), f"道路 {road.id} 长度与参数不符")
        arcs = [g for g in road.geometry if g.kind == "arc"]
        if key == "curve" or road.name.startswith("ring"):
            require(len(arcs) == 1 and math.isclose(arcs[0].k, 1 / p.radiusM), "圆弧半径与参数不符")
        else:
            require(all(g.kind == "line" for g in road.geometry), "直线路段几何类型错误")


def signal_projection(roads, x, y):
    candidates = []
    for road in roads.values():
        if road.junction != "-1":
            continue
        for g in road.geometry:
            projection = g.project(x, y)
            if projection:
                s, t, heading = projection
                # Keep physical signals close to the road instead of attaching
                # arbitrary global coordinates to a distant reference line.
                if min(road.bounds) - 5 <= t <= max(road.bounds) + 5:
                    candidates.append((abs(t), int(road.id), s, t, heading))
    require(candidates, "信号灯位置超出道路投影范围")
    _, key, s, t, heading = min(candidates)
    return roads[str(key)], s, t, heading


def _signals(roads, parameters):
    records = {}
    for road in roads.values():
        for signal in road.node.findall("signals/signal"):
            key = signal.get("id")
            require(key and key not in records and len(records) < 256, "信号灯编号重复或数量超限")
            s, t, z = (number(signal, k) for k in ("s", "t", "zOffset"))
            require(0 <= s <= road.length and signal.get("dynamic") == "yes", f"信号灯 {key} 类型或里程无效")
            g = next((g for g in road.geometry if g.start <= s <= g.start + g.length + POSITION_EPS), None)
            require(g is not None and g.kind != "paramPoly3", f"信号灯 {key} 缺少可投影的基础道路")
            from .roadgen_geometry import lateral
            x, y, heading = lateral(g.pose((s-g.start)/g.length), t)
            require(min(road.bounds)-5 <= t <= max(road.bounds)+5, f"信号灯 {key} 横向距离超限")
            yaw = heading + (number(signal, "hOffset") if "hOffset" in signal.attrib else 0)
            pos = signal.find("positionInertial")
            if pos is not None:
                px, py, pz, hdg = (number(pos, k) for k in ("x", "y", "z", "hdg"))
                require(math.dist((x, y, z), (px, py, pz)) <= POSITION_EPS and abs(angle_delta(yaw, hdg)) < 1e-5,
                        f"信号灯 {key} 惯性坐标与道路投影不符")
                x, y, yaw = px, py, hdg
            for valid in signal.findall("validity"):
                require(all(int(valid.get(k)) in road.lanes for k in ("fromLane", "toLane")), "信号灯引用无效车道")
            records[key] = dict(x=x, y=y, z=z, yawDeg=math.degrees(angle_delta(yaw, 0)))
    if parameters is not None:
        require(len(parameters.signals) == len(records), "信号灯数量与参数不符")
        for i, pose in enumerate(parameters.signals):
            actual = records.get(str(i))
            require(actual and all(math.isclose(actual[k], v, abs_tol=1e-6) for k, v in pose.model_dump().items()),
                    f"第 {i + 1} 个信号灯位姿与参数不符")
        return [pose.model_dump() for pose in parameters.signals]
    return list(records.values())


def inspect_xodr(raw: bytes, reference: RoadReference | None = None):
    root = parse(raw)
    digest = hashlib.sha256(raw).hexdigest()
    if reference:
        require(reference.source == "opendrive" and reference.fileSha256 == digest == reference.sourceFileId,
                "OpenDRIVE 原件摘要与道路引用不一致")
    try:
        _schema().assertValid(root)
    except ET.DocumentInvalid as exc:
        problem = exc.error_log.last_error
        raise ValueError(f"OpenDRIVE 1.6.1 格式错误，第 {problem.line} 行 {problem.path}：{problem.message}") from exc
    roads = read_roads(root)
    paths = _topology(root, roads)
    _check_friction(roads, reference)
    parameters = reference.parameters if reference else None
    if parameters:
        _template(roads, parameters, paths)
    signals = _signals(roads, parameters)
    rows, remaining = [], MAX_PREVIEW_POINTS
    for road in roads.values():
        row, used = road.preview(remaining)
        remaining -= used
        rows.append(row)
    checks = [{"name": name, "passed": True} for name in
              ("xsd-1.6.1", "structure-limits", "geometry-continuity", "lane-links",
               "junction-references", "lane-friction-material", "signal-poses")]
    validation = dict(passed=True, checks=checks, sha256=digest, roads=len(roads),
                      lengthM=sum(r.length for r in roads.values()), junctions=len(root.findall("junction")),
                      connections=len(root.findall("junction/connection")), vehicleConnections=sum(paths.values()),
                      engineVerified=False)
    return validation, {"roads": rows, "signals": signals}


def validate_xodr(raw: bytes, reference: RoadReference | None = None):
    return inspect_xodr(raw, reference)[0]
