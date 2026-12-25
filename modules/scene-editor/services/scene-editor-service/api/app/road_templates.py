"""Road phase-1 templates: straight / curve / cross junction -> OpenDRIVE.

Self-developed parametric generation (no RoadRunner, no GPL editor in the
delivery chain). Output is OpenDRIVE 1.6 with numeric road ids, planView
geometry and lane sections, matching the simulation service's bounded
OpenDRIVE admission (inspect_opendrive) so CARLA can load it as a
generated world. Lane <material friction> carries the road mu; CARLA's
generated-world loader may ignore it, so runtime grip is applied by the
simulation service's mu->tyre-multiplier equivalence (road_grip) and the
material value is the recorded design intent, never claimed as engine
readback.
"""
from __future__ import annotations
import hashlib, math
from xml.etree import ElementTree as ET

ROAD_CONTRACT = "aw-hil.road-template/1"
TEMPLATES = [
    {"id": "straight", "nameZh": "直路", "params": ["lengthM", "laneWidthM", "lanesPerDirection", "roadMu"]},
    {"id": "curve", "nameZh": "弯路", "params": ["lengthM", "radiusM", "laneWidthM", "lanesPerDirection", "roadMu"]},
    {"id": "cross", "nameZh": "十字路口", "params": ["approachLengthM", "laneWidthM", "roadMu"]},
]

def _num(params, key, default, lo, hi):
    v = params.get(key, default)
    if not isinstance(v, (int, float)) or isinstance(v, bool) or not math.isfinite(v):
        raise ValueError(f"{key} 须为数字")
    if not lo <= float(v) <= hi:
        raise ValueError(f"{key} 须在 {lo}–{hi} 之间")
    return float(v)

def _lanes(road, lanes_per_dir, lane_width, mu):
    lanes = ET.SubElement(road, "lanes")
    section = ET.SubElement(lanes, "laneSection", {"s": "0"})
    for side, sign in (("left", 1), ("center", 0), ("right", -1)):
        group = ET.SubElement(section, side)
        ids = [0] if sign == 0 else [sign * i for i in range(1, lanes_per_dir + 1)]
        for lane_id in ids:
            lane = ET.SubElement(group, "lane", {
                "id": str(lane_id),
                "type": "none" if lane_id == 0 else "driving",
                "level": "false"})
            if lane_id != 0:
                ET.SubElement(lane, "width", {"sOffset": "0", "a": str(lane_width),
                                              "b": "0", "c": "0", "d": "0"})
                ET.SubElement(lane, "material", {"sOffset": "0",
                    "friction": str(mu), "roughness": "0"})
                ET.SubElement(lane, "roadMark", {"sOffset": "0", "type": "solid",
                    "weight": "standard", "color": "standard", "width": "0.12"})

def _road(root, road_id, name, length, junction, geometries,
          lanes_per_dir, lane_width, mu, predecessor=None, successor=None):
    road = ET.SubElement(root, "road", {"name": name, "length": f"{length:.3f}",
                                        "id": str(road_id), "junction": str(junction)})
    link = ET.SubElement(road, "link")
    for tag, ref in (("predecessor", predecessor), ("successor", successor)):
        if ref:
            ET.SubElement(link, tag, ref)
    ET.SubElement(road, "type", {"s": "0", "type": "town"})
    plan = ET.SubElement(road, "planView")
    for s, x, y, hdg, glen, curvature in geometries:
        geo = ET.SubElement(plan, "geometry", {
            "s": f"{s:.3f}", "x": f"{x:.3f}", "y": f"{y:.3f}",
            "hdg": f"{hdg:.6f}", "length": f"{glen:.3f}"})
        if curvature:
            ET.SubElement(geo, "arc", {"curvature": f"{curvature:.8f}"})
        else:
            ET.SubElement(geo, "line")
    elev = ET.SubElement(road, "elevationProfile")
    ET.SubElement(elev, "elevation", {"s": "0", "a": "0", "b": "0", "c": "0", "d": "0"})
    _lanes(road, lanes_per_dir, lane_width, mu)
    return road

def _header(root, name):
    ET.SubElement(root, "header", {"revMajor": "1", "revMinor": "6",
        "name": name, "version": "1.0", "date": "2026-12-21",
        "north": "0", "south": "0", "east": "0", "west": "0",
        "vendor": "aw-hil"})

def generate_road(template_id: str, params: dict | None = None) -> dict:
    """Generate OpenDRIVE bytes + summary. Raises ValueError on bad params."""
    params = params or {}
    if not isinstance(params, dict):
        raise ValueError("参数须为对象")
    lane_width = _num(params, "laneWidthM", 3.5, 2.5, 5.0)
    mu = _num(params, "roadMu", 0.8, 0.1, 0.9)
    root = ET.Element("OpenDRIVE")
    if template_id == "straight":
        length = _num(params, "lengthM", 200, 20, 2000)
        lanes = int(_num(params, "lanesPerDirection", 1, 1, 3))
        _header(root, "aw-hil-straight")
        _road(root, 1, "直路", length, -1,
              [(0, -length / 2, 0, 0, length, 0)], lanes, lane_width, mu)
        summary = {"template": "straight", "roads": 1, "totalLengthM": length}
    elif template_id == "curve":
        length = _num(params, "lengthM", 200, 20, 2000)
        radius = _num(params, "radiusM", 120, 30, 1000)
        lanes = int(_num(params, "lanesPerDirection", 1, 1, 3))
        if length / radius > math.pi:
            raise ValueError("弯路转角超过 180 度，请加长半径或缩短长度")
        _header(root, "aw-hil-curve")
        _road(root, 1, "弯路", length, -1,
              [(0, -length / 2, 0, 0, length, 1.0 / radius)],
              lanes, lane_width, mu)
        summary = {"template": "curve", "roads": 1, "totalLengthM": length,
                   "radiusM": radius, "turnDeg": round(math.degrees(length / radius), 1)}
    elif template_id == "cross":
        approach = _num(params, "approachLengthM", 80, 20, 500)
        _header(root, "aw-hil-cross")
        w = lane_width  # junction half-width: one lane each direction
        # Approach roads 1..4 (west/east/south/north), ending at junction box.
        approaches = [
            (1, "西进口", -approach - w, 0, 0.0),
            (2, "东进口", approach + w, 0, math.pi),
            (3, "南进口", 0, -approach - w, math.pi / 2),
            (4, "北进口", 0, approach + w, -math.pi / 2),
        ]
        for rid, name, x, y, hdg in approaches:
            _road(root, rid, name, approach, -1,
                  [(0, x, y, hdg, approach, 0)], 1, lane_width, mu,
                  successor={"elementType": "junction", "elementId": "100",
                             "contactPoint": "start"})
        # Connecting roads inside junction 100: through + right + left per
        # approach would be 12; phase-1 emits through and right turns (8),
        # left turns share the through corridor geometry note in summary.
        half = lane_width / 2
        entries = {  # approach -> (entry point of right lane, heading)
            1: ((-w, -half), 0.0), 2: ((w, half), math.pi),
            3: ((half, -w), math.pi / 2), 4: ((-half, w), -math.pi / 2)}
        exits = {  # approach road reached by leaving junction
            1: ((-w, half), math.pi), 2: ((w, -half), 0.0),
            3: ((-half, -w), -math.pi / 2), 4: ((half, w), math.pi / 2)}
        moves = [(1, 2), (2, 1), (3, 4), (4, 3),      # through
                 (1, 3), (3, 2), (2, 4), (4, 1)]      # right turns
        junction = ET.Element("junction", {"name": "十字路口", "id": "100"})
        conn_id = 10
        for src, dst in moves:
            (sx, sy), shdg = entries[src]
            (ex, ey), ehdg = exits[dst]
            dx, dy = ex - sx, ey - sy
            chord = math.hypot(dx, dy)
            turn = (ehdg - shdg + math.pi) % (2 * math.pi) - math.pi
            if abs(turn) < 1e-6:
                length, curvature = chord, 0.0
            else:
                radius = chord / (2 * math.sin(abs(turn) / 2))
                length = radius * abs(turn)
                curvature = math.copysign(1.0 / radius, turn)
            _road(root, conn_id, f"连接{src}至{dst}", length, 100,
                  [(0, sx, sy, shdg, length, curvature)], 1, lane_width, mu,
                  predecessor={"elementType": "road", "elementId": str(src),
                               "contactPoint": "end"},
                  successor={"elementType": "road", "elementId": str(dst),
                             "contactPoint": "start"})
            conn = ET.SubElement(junction, "connection", {
                "id": str(conn_id), "incomingRoad": str(src),
                "connectingRoad": str(conn_id), "contactPoint": "start"})
            ET.SubElement(conn, "laneLink", {"from": "-1", "to": "-1"})
            conn_id += 1
        root.append(junction)
        summary = {"template": "cross", "roads": 4 + len(moves),
                   "junctions": 1, "connections": len(moves),
                   "totalLengthM": round(4 * approach, 1),
                   "note": "一期含直行与右转连接路，左转连接路二期补"}
    else:
        raise ValueError(f"未知道路模板：{template_id}")
    ET.indent(root, space="  ")
    raw = ET.tostring(root, encoding="utf-8", xml_declaration=True)
    check = _legacy_structure(raw)
    if not check["passed"]:
        raise ValueError(f"生成道路未通过离线校验：{check['detail']}")
    return {"contract": ROAD_CONTRACT, "xodr": raw,
            "sha256": hashlib.sha256(raw).hexdigest(),
            "roadMu": mu, "laneWidthM": lane_width,
            "validation": check, "validationLevel": "legacy-structural",
            "standardValidation": _standard_road_xodr(raw), **summary}

def validate_road_xodr(raw: bytes) -> dict:
    legacy = _legacy_structure(raw)
    standard = _standard_road_xodr(raw)
    return {**legacy, **standard, "legacyStructuralValidation": legacy, "standardValidation": standard,
            "engineVerified": False}


def _standard_road_xodr(raw: bytes) -> dict:
    """Compatibility envelope backed by the same full modern validator."""
    from .roadgen_validate import inspect_xodr, RoadgenUnavailable
    digest = hashlib.sha256(raw).hexdigest()
    try:
        result, _ = inspect_xodr(raw)
        return {**result,
                "contract": ROAD_CONTRACT, "validationLevel": "xsd-and-semantic",
                "structuralPassed": True, "xsdPassed": True,
                "detail": "完整OpenDRIVE 1.6.1及受支持语义校验通过；CARLA真机未验"}
    except RoadgenUnavailable as exc:
        return {"contract": ROAD_CONTRACT, "passed": False, "structuralPassed": False,
                "xsdPassed": None, "validationLevel": "unavailable", "sha256": digest,
                "checks": [{"name": "xsd-1.6.1", "passed": False, "detail": str(exc)}],
                "engineVerified": False, "detail": str(exc)}
    except (ValueError, TypeError, KeyError) as exc:
        return {"contract": ROAD_CONTRACT, "passed": False, "structuralPassed": False,
                "xsdPassed": False, "validationLevel": "xsd-and-semantic", "sha256": digest,
                "checks": [{"name": "xsd-and-semantic", "passed": False, "detail": str(exc)}],
                "engineVerified": False, "detail": str(exc)}


def _legacy_structure(raw: bytes) -> dict:
    """Offline structural validation: header, geometry continuity, lanes,
    junction references, lane friction material. No engine involved."""
    checks = []
    def add(name, passed, detail=""):
        checks.append({"name": name, "passed": bool(passed), "detail": detail})
    try:
        root = ET.fromstring(raw)
    except ET.ParseError as exc:
        return {"contract": ROAD_CONTRACT, "passed": False,
                "checks": [{"name": "xml-parse", "passed": False, "detail": str(exc)}],
                "detail": str(exc)}
    add("root-opendrive", root.tag == "OpenDRIVE")
    header = root.find("header")
    add("header-1x", header is not None and header.get("revMajor") == "1",
        f"rev={header.get('revMajor')}.{header.get('revMinor')}" if header is not None else "无 header")
    roads = root.findall("road")
    add("roads-present", len(roads) > 0, f"道路 {len(roads)} 条")
    ids = [r.get("id") for r in roads]
    add("road-ids-unique-numeric",
        len(set(ids)) == len(ids) and all(i and i.isdigit() for i in ids))
    geo_ok, lane_ok, friction_ok = True, True, True
    for road in roads:
        try:
            length = float(road.get("length"))
        except (TypeError, ValueError):
            geo_ok = False; continue
        geos = road.findall("planView/geometry")
        total = sum(float(g.get("length", 0)) for g in geos)
        s_values = [float(g.get("s", -1)) for g in geos]
        if not geos or abs(total - length) > 0.01 or s_values != sorted(s_values):
            geo_ok = False
        sections = road.findall("lanes/laneSection")
        driving = [ln for ln in road.findall("lanes/laneSection/*/lane")
                   if ln.get("type") == "driving"]
        if not sections or not driving:
            lane_ok = False
        for ln in driving:
            width = ln.find("width")
            if width is None or float(width.get("a", 0)) <= 0:
                lane_ok = False
            material = ln.find("material")
            if material is None or not 0 < float(material.get("friction", 0)) <= 1:
                friction_ok = False
    add("geometry-length-continuity", geo_ok)
    add("lanes-and-widths", lane_ok)
    add("lane-friction-material", friction_ok, "车道 material friction 记录路面 μ 设计值")
    junction_ok = True
    for junction in root.findall("junction"):
        for conn in junction.findall("connection"):
            if conn.get("connectingRoad") not in ids or conn.get("incomingRoad") not in ids:
                junction_ok = False
    add("junction-references", junction_ok)
    passed = all(c["passed"] for c in checks)
    return {"contract": ROAD_CONTRACT, "passed": passed, "checks": checks,
            "roads": len(roads), "sha256": hashlib.sha256(raw).hexdigest(),
            "detail": "离线结构校验" + ("通过" if passed else "未通过") +
                      "；CARLA 真机加载未验"}
