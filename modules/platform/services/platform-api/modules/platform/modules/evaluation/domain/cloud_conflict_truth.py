"""Pure, read-only cloud conflict measurements from same-frame native ego truth.

This module deliberately ignores cloudCoverage labels and software ACK counts.  It
only measures sampled vehicle-centre occupancy in the frozen ENU polygons.  The
result is a bounded observation of the archived samples, not a collision or
continuous swept-volume proof.
"""
from __future__ import annotations

from math import isclose, isfinite


def _point(value, field):
    if type(value) is not dict or set(value) != {"x", "y", "z"}:
        raise ValueError(f"{field} must be a finite ENU point")
    if any(type(value[key]) not in (int, float) or not isfinite(value[key]) or abs(value[key]) > 1e7 for key in value):
        raise ValueError(f"{field} must be a finite ENU point")
    return float(value["x"]), float(value["y"])


def _polygon(zone):
    if type(zone) is not dict or set(zone) != {'id','polygon'} or type(zone.get("id")) is not str or not zone["id"]:
        raise ValueError("conflict zone identity required")
    points = zone.get("polygon")
    if type(points) is not list or not 3 <= len(points) <= 64:
        raise ValueError("conflict zone polygon must have 3..64 points")
    result = [_point(point, "conflict zone polygon") for point in points]
    if len(set(result)) != len(result):
        raise ValueError("conflict zone polygon has duplicate points")
    area = sum(x1 * y2 - x2 * y1 for (x1, y1), (x2, y2) in zip(result, result[1:] + result[:1]))
    if abs(area) <= 1e-9:
        raise ValueError("conflict zone polygon has zero area")

    def orientation(a, b, c):
        return (b[0] - a[0]) * (c[1] - b[1]) - (b[1] - a[1]) * (c[0] - b[0])

    def on_segment(a, b, p):
        return (min(a[0], b[0]) <= p[0] <= max(a[0], b[0])
                and min(a[1], b[1]) <= p[1] <= max(a[1], b[1]))

    def intersects(a, b, c, d):
        ab_c, ab_d = orientation(a, b, c), orientation(a, b, d)
        cd_a, cd_b = orientation(c, d, a), orientation(c, d, b)
        eps = 1e-9
        if abs(ab_c) <= eps and on_segment(a, b, c): return True
        if abs(ab_d) <= eps and on_segment(a, b, d): return True
        if abs(cd_a) <= eps and on_segment(c, d, a): return True
        if abs(cd_b) <= eps and on_segment(c, d, b): return True
        return ab_c * ab_d < 0 and cd_a * cd_b < 0

    edges = list(zip(result, result[1:] + result[:1]))
    for index, (left, right) in enumerate(edges):
        for other, (start, end) in enumerate(edges):
            # Adjacent edges share a polygon vertex by construction.  A repeated
            # non-adjacent touch/cross is a self-intersection and is invalid.
            if other <= index or other in {index - 1, index + 1} or {index, other} == {0, len(edges) - 1}:
                continue
            if intersects(left, right, start, end):
                raise ValueError("conflict zone polygon self-intersects")
    return zone["id"], result


def _inside(point, polygon):
    """Boundary-inclusive even/odd point-in-polygon in the ENU x/y plane."""
    x, y = point
    inside = False
    for (x1, y1), (x2, y2) in zip(polygon, polygon[1:] + polygon[:1]):
        cross = (x - x1) * (y2 - y1) - (y - y1) * (x2 - x1)
        if abs(cross) <= 1e-9 and min(x1, x2) <= x <= max(x1, x2) and min(y1, y2) <= y <= max(y1, y2):
            return True
        if (y1 > y) != (y2 > y):
            at_x = x1 + (y - y1) * (x2 - x1) / (y2 - y1)
            if at_x >= x:
                inside = not inside
    return inside


def unavailable(reason):
    return {"conflictCount": None, "orderViolationCount": None,
            "conflictComplete": False, "orderComplete": False,
            "reason": reason, "zones": [], "sharedPassageCompletionRate": None, "sharedPassageComplete": False}


def measure_conflict_truth(frames, vehicle_ids, constraints):
    """Measure sampled pair episodes and entry-order inversions.

    A zone contributes an order observation only when every vehicle starts
    outside, every entering vehicle enters once, at least two vehicles enter on
    distinct frames, and the entries have no same-frame tie.  A zone with no
    valid order episode remains unavailable; it never turns into a zero count.
    """
    if type(frames) is not list or not frames or type(vehicle_ids) is not set or len(vehicle_ids) != 4:
        return unavailable("four same-Run native vehicles are required")
    if type(constraints) is not dict:
        return unavailable("frozen cloud constraints are unavailable")
    try:
        zones = constraints.get("conflictZones")
        priority = constraints.get("priorityOrder")
        if type(zones) is not list or not zones or len(zones) > 64:
            return unavailable("frozen conflict zones are empty")
        if (type(priority) is not list or len(priority) != len(vehicle_ids)
                or any(type(vehicle) is not str for vehicle in priority) or set(priority) != vehicle_ids):
            return unavailable("frozen priority order does not bind the four vehicles")
        polygons = []
        seen = set()
        for zone in zones:
            zone_id, polygon = _polygon(zone)
            if zone_id in seen:
                return unavailable("duplicate frozen conflict zone")
            seen.add(zone_id); polygons.append((zone_id, polygon))
    except ValueError as error:
        return unavailable(str(error))

    ordered = frames
    occupancy = {zone_id: {vehicle: [] for vehicle in vehicle_ids} for zone_id, _ in polygons}
    previous = None
    for frame in ordered:
        if (type(frame) is not dict or type(frame.get('frameId')) is not int or frame['frameId'] < 0
                or type(frame.get('simTimeSec')) not in (int, float) or not isfinite(frame['simTimeSec'])
                or frame['simTimeSec'] < 0 or type(frame.get('runId')) is not str
                or not frame['runId'] or frame.get("runId") != ordered[0].get("runId")
                or type(frame.get('worldId')) is not str or not frame['worldId'].isdigit()
                or frame['worldId'] != ordered[0].get('worldId')):
            return unavailable("native frame Run identity differs")
        if previous is not None and (frame.get("frameId") != previous.get("frameId") + 1
                                     or not isclose(frame['simTimeSec'] - previous['simTimeSec'], .05, rel_tol=0, abs_tol=1e-6)):
            return unavailable("native conflict observation has a dropped or repeated frame")
        previous = frame
        rows = frame.get("vehicles")
        if type(rows) is not list or len(rows) != 4 or {row.get("vehicleId") for row in rows if type(row) is dict} != vehicle_ids:
            return unavailable("native conflict observation does not contain exactly four vehicles")
        positions = {}
        for row in rows:
            truth = row.get("groundTruth") if type(row) is dict else None
            coverage = truth.get('coverage',{}) if type(truth) is dict else {}
            coverage = coverage.get('ego',{}) if type(coverage) is dict else {}
            if (type(truth) is not dict or truth.get('contractVersion') != 'aw-hil.ground-truth/1'
                    or truth.get("runId") != frame["runId"]
                    or truth.get("vehicleId") != row["vehicleId"] or truth.get("frameId") != frame.get("frameId")
                    or truth.get("simTimeSec") != frame.get("simTimeSec")
                    or type(coverage) is not dict or coverage.get("complete") is not True
                    or coverage.get("source") != "carla-actor-snapshot"):
                return unavailable("same-frame native ego truth coverage is incomplete")
            try:
                positions[row["vehicleId"]] = _point(truth["ego"]["position"], "native ego position")
            except (KeyError, TypeError, ValueError):
                return unavailable("native ego position is invalid")
        for zone_id, polygon in polygons:
            for vehicle in vehicle_ids:
                occupancy[zone_id][vehicle].append(_inside(positions[vehicle], polygon))

    conflict_count = 0
    order_violations = 0
    valid_order_zones = 0
    zone_details = []
    rank = {vehicle: index for index, vehicle in enumerate(priority)}
    for zone_id, _ in polygons:
        rows = occupancy[zone_id]
        pair_episodes = []
        for left_index, left in enumerate(sorted(vehicle_ids)):
            for right in sorted(vehicle_ids)[left_index + 1:]:
                active = False
                episodes = []
                for index in range(len(ordered)):
                    both = rows[left][index] and rows[right][index]
                    if both and not active:
                        episodes.append({'firstFrameId':ordered[index]['frameId'],'lastFrameId':ordered[index]['frameId']})
                    elif both:
                        episodes[-1]['lastFrameId']=ordered[index]['frameId']
                    active = both
                if episodes:
                    pair_episodes.append({"vehicleIds": [left, right], "episodes": episodes})
                    conflict_count += len(episodes)

        entries,raw_entries,initial_inside = [],[],[]
        passages = []
        reasons=[]
        for vehicle in sorted(vehicle_ids):
            samples = rows[vehicle]
            if samples and samples[0]:
                initial_inside.append(vehicle)
            entry_frames = [index for index, state in enumerate(samples)
                            if index > 0 and state and not samples[index - 1]]
            raw_entries.extend((index,vehicle)for index in entry_frames)
            if len(entry_frames) > 1:
                reasons.append('re-entry')
            if entry_frames:
                entries.append((entry_frames[0], vehicle))
            exit_frames = [index for index, state in enumerate(samples)
                           if index > 0 and not state and samples[index - 1]]
            passages.append({"vehicleId": vehicle,
                "entryFrames": [ordered[index]["frameId"] for index in entry_frames],
                "exitFrames": [ordered[index]["frameId"] for index in exit_frames],
                "completed": bool(not samples[0] and len(entry_frames) == 1 and len(exit_frames) == 1
                                  and exit_frames[0] > entry_frames[0] and not samples[-1])})
        if initial_inside:reasons.append('initially-inside')
        entry_frames = [index for index, _ in entries]
        if len(entries) < 2:reasons.append('fewer-than-two-entering-vehicles')
        if len(entry_frames) != len(set(entry_frames)):reasons.append('same-frame-entry-tie')
        valid_order=not reasons
        zone_violations=None
        if valid_order:
            entries.sort()
            zone_violations = sum(rank[left] > rank[right] for index, (_, left) in enumerate(entries)
                for _, right in entries[index + 1:])
            order_violations += zone_violations
            valid_order_zones += 1
        zone_details.append({"zoneId": zone_id, "pairEpisodes": pair_episodes,
                             "entries": [{"vehicleId": vehicle, "frameId": ordered[index]["frameId"]}
                                         for index, vehicle in sorted(raw_entries)],
                             'initiallyInsideVehicleIds':initial_inside,'orderUnavailableReasons':sorted(set(reasons)),
                             'passages': passages,
                             'occupancyTimeline': [{"frameId": ordered[index]["frameId"],
                                 "simTimeSec": ordered[index]["simTimeSec"],
                                 "vehicleIds": sorted(vehicle for vehicle in vehicle_ids if rows[vehicle][index])}
                                 for index in range(len(ordered))],
                             'observedEntryCount':len(raw_entries),'orderPairCount':len(entries)*(len(entries)-1)//2 if valid_order else 0,
                             'orderViolationCount':zone_violations,"orderObserved": valid_order})
    order_complete = valid_order_zones == len(polygons)
    shared = zone_details[0] if len(zone_details) == 1 else None
    completed = sum(row["completed"] for row in shared["passages"]) if shared else 0
    shared_valid = bool(shared and not shared["initiallyInsideVehicleIds"]
                        and all(len(row["entryFrames"]) <= 1 and len(row["exitFrames"]) <= 1 for row in shared["passages"]))
    return {"conflictCount": conflict_count, "orderViolationCount": order_violations if order_complete else None,
            "conflictComplete": True, "orderComplete": order_complete,
            "sharedPassageCompletionRate": completed / 4 if shared_valid else None,
            "sharedPassageComplete": shared_valid and completed == 4,
            "reason": None if order_complete else "every zone needs at least two untied single entries from initially outside",
            "zones": zone_details}
