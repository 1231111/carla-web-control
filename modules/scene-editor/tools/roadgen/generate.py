"""The only Python script executed inside the pinned roadgen WASM environment."""
import itertools
import json
import math
from pathlib import Path

import roadgen


def point(radius, angle):
    return radius * math.cos(angle), radius * math.sin(angle), 0.0


def build_network(p):
    """Build one roadgen graph. RHT arms all face inwards in the ENU frame."""
    key = p["template"]
    width, count = p["laneWidthM"], p["lanesPerDirection"]
    length, radius, approach = p.get("lengthM"), p.get("radiusM"), p.get("approachLengthM")
    sidewalk = p.get("sidewalkWidthM") or 0
    shoulder = p.get("shoulderWidthM") or 0
    marking = p.get("marking") or "solid"
    half = width * count + shoulder + sidewalk
    network = roadgen.Map(name=key)

    def lanes(two_way=True):
        # roadgen numbers each side from the centre out. A zero width means absent.
        section = [("driving", width, marking)] * count
        if shoulder:
            section.append(("shoulder", shoulder, "none"))
        if sidewalk:
            section.append(("sidewalk", sidewalk, "none"))
        directions = ("forward", "backward") if two_way else ("forward",)
        return [roadgen.Lane(width=w, direction=d, type_=kind, left_marking=mark, right_marking=mark)
                for d in directions for kind, w, mark in section]

    def road(name, start, end, two_way=True):
        return network.add_road(name=name, lanes=lanes(two_way), start=start, end=end)

    if key == "straight":
        road("main", (-length / 2, 0, 0), (length / 2, 0, 0))
    elif key == "curve":
        if radius <= half:
            raise ValueError("弯路内边缘达到或越过曲率中心，请增加半径或减小道路宽度")
        alignment = roadgen.Alignment((0, 0, 0))
        alignment.arc(length, 1 / radius)
        network.add_road(name="bend", lanes=lanes(), alignment=alignment)
    elif key in ("cross", "t-junction"):
        # Leave 8 m of turning room beyond the outside edge of the intersecting arm.
        gap = half + 8
        arms = [road(f"arm{i}", point(gap + approach, i * math.pi / 2), point(gap, i * math.pi / 2))
                for i in range(4 if key == "cross" else 3)]
        junction = network.add_junction(key)
        for first, second in itertools.combinations(arms, 2):
            # One call connects both directions, including both left and right turns.
            network.connect(first, second, junction=junction, ends=("end", "end"))
    elif key == "merge":
        # The length is measured on the through road. Both inlet branches have
        # the requested number of lanes and merge into the same outbound lanes.
        separation = half + 2
        first = road("main-in", (-length / 2, 0, 0), (-length / 4, 0, 0), False)
        slip = road("slip", (-length / 2, -1.2 * separation, 0), (-length / 4, -separation, 0), False)
        last = road("main-out", (length / 4, 0, 0), (length / 2, 0, 0), False)
        junction = network.add_junction(key)
        for inlet in (first, slip):
            network.connect(inlet, last, junction=junction)
    elif key == "roundabout":
        # roadgen derives connector tangents from each end chord. Add straight
        # tangents at the circular arc endpoints to avoid a jump in heading.
        lead = 4.0
        if radius <= half + 3:
            raise ValueError("环岛半径不足以容纳进口宽度")
        gap = math.asin((half + 3) / radius)
        delta = gap + math.atan2(lead, radius)
        if delta >= math.pi / 4:
            raise ValueError("环岛进口互相覆盖，请增大半径或减小道路宽度")
        ring = []
        for i in range(4):
            angle = i * math.pi / 2
            start = point(math.hypot(radius, lead), angle + gap)
            alignment = roadgen.Alignment(start, heading=angle + delta + math.pi / 2)
            alignment.line(lead)
            alignment.arc(radius * (math.pi / 2 - 2 * delta), 1 / radius)
            alignment.line(lead)
            ring.append(network.add_road(name=f"ring{i}", lanes=lanes(False), alignment=alignment))
        outside = radius + half + 7
        for i in range(4):
            angle = i * math.pi / 2
            arm = road(f"arm{i}", point(outside + approach, angle), point(outside, angle))
            junction = network.add_junction(f"yield{i}")
            network.connect(ring[i - 1], ring[i], junction=junction)
            network.connect(arm, ring[i], junction=junction)
            network.connect(ring[i - 1], arm, junction=junction, ends=("end", "end"))
    else:
        raise ValueError("未知道路模板")
    return network


try:
    build_network(json.loads(Path("parameters.json").read_bytes())).export_opendrive(
        "network.xodr", trace=False)
except ValueError as error:
    Path("rejected.txt").write_text(str(error)[:512], encoding="utf-8")
