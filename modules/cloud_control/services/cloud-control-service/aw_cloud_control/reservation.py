"""Pure selected-BSM shared-zone reservation; no service or engine imports."""
from __future__ import annotations

SHARED_RESERVATION_POLICY = "aw-hil.shared-conflict-reservation/1"


def _zone_contains(position, polygon):
    x, y = position["x"], position["y"]
    inside = False
    for left, right in zip(polygon, polygon[1:] + polygon[:1]):
        x1, y1, x2, y2 = left["x"], left["y"], right["x"], right["y"]
        cross = (x-x1)*(y2-y1) - (y-y1)*(x2-x1)
        if abs(cross) <= 1e-9 and min(x1, x2) <= x <= max(x1, x2) and min(y1, y2) <= y <= max(y1, y2):
            return True
        if (y1 > y) != (y2 > y) and x1 + (y-y1)*(x2-x1)/(y2-y1) >= x:
            inside = not inside
    return inside


def shared_reservation_commands(frame, previous=None, alerts=()):
    """Reserve each frozen shared zone in priority order from selected BSM only.

    A reservation is released only by an observed entry followed by an exit;
    elapsed time, command ACKs and output labels cannot mark a VUT complete.
    Every non-admitted VUT gets target zero before moving. Geometry is centre
    sampling, so zones must be authored to include required vehicle clearance.
    """
    data = frame["inputs"]["cloud_bsm"]["data"]
    constraints = data["constraints"]
    priorities = constraints["priorityOrder"]
    zones = constraints["conflictZones"]
    if len(zones) != 1:
        raise ValueError("shared reservation v1 requires one explicit shared conflict polygon")
    zone = zones[0]
    positions = {row["vehicleId"]: row["position"] for row in data["vehicles"]}
    if len(priorities) != 4 or set(priorities) != set(positions):
        raise ValueError("shared reservation requires the four frozen BSM identities")
    current = {vehicle: _zone_contains(positions[vehicle], zone["polygon"]) for vehicle in priorities}
    state = {"contractVersion": SHARED_RESERVATION_POLICY, "zoneId": zone["id"],
             "completed": [], "active": priorities[0], "entered": False, "inside": current,
             "initialized": True, "unsafe": False}
    events = []
    if previous is not None:
        if previous.get("contractVersion") != SHARED_RESERVATION_POLICY or previous.get("zoneId") != zone["id"]:
            raise ValueError("shared reservation state does not match frozen policy/zone")
        state.update(completed=list(previous["completed"]), active=previous["active"],
                     entered=previous["entered"], unsafe=previous["unsafe"])
        active = state["active"]
        # Occupancy was produced under the preceding command, before this
        # observation may release a reservation. A yielding vehicle entering
        # while the previous holder exits has not yet been admitted.
        if any(current[vehicle] for vehicle in priorities
               if vehicle != active and vehicle not in state["completed"]):
            state["unsafe"] = True
        if active is not None and current[active]:
            if not state["entered"]:
                events.append({"kind": "zone-entry", "vehicleId": active, "frameId": frame["frameId"]})
            state["entered"] = True
        if active is not None and state["entered"] and not current[active] and previous["inside"][active]:
            state["completed"].append(active)
            events.append({"kind": "zone-exit", "vehicleId": active, "frameId": frame["frameId"]})
            remaining = [vehicle for vehicle in priorities if vehicle not in state["completed"]]
            state.update(active=remaining[0] if remaining else None, entered=False)
        if any(current[vehicle] for vehicle in priorities if vehicle != state["active"] and vehicle not in state["completed"]):
            state["unsafe"] = True
        if any(current[vehicle] for vehicle in state["completed"]):
            state["unsafe"] = True
    elif any(current.values()):
        # Starting in the polygon cannot prove an outside->inside->outside pass.
        state["unsafe"] = True
    stop_all = bool(alerts) or state["unsafe"]
    commands = []
    for priority, vehicle in enumerate(priorities):
        admitted = not stop_all and vehicle == state["active"]
        action = "proceed" if admitted else "stop" if stop_all or vehicle in state["completed"] else "yield"
        target = constraints["maxSpeedMps"] if admitted else 0.
        commands.append({"vehicleId": vehicle, "action": action, "targetSpeedMps": target,
                         "targetLane": None, "priority": priority, "validUntilFrame": frame["frameId"]})
        if vehicle in state["completed"] and not stop_all:
            events.append({"kind": "clearance-stop", "vehicleId": vehicle, "frameId": frame["frameId"]})
        if action == "yield":
            events.append({"kind": "yield-command", "vehicleId": vehicle, "frameId": frame["frameId"]})
    if stop_all:
        events.append({"kind": "group-stop", "vehicleId": None, "frameId": frame["frameId"],
                       "reason": "invalid-shared-occupancy" if state["unsafe"] else "unconfirmed-observation-or-ack"})
    return commands, state, events
