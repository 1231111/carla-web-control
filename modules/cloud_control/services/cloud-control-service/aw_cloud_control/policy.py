"""Deterministic 20 Hz cooperative policy for one isolated four-car group."""
from __future__ import annotations

from itertools import combinations
import math

from .protocol import VUTS

from .reservation import SHARED_RESERVATION_POLICY, shared_reservation_commands


def validate_state(batch, trusted, step, frame, sim_ms):
    """Compare each BSM only with independently accepted observations, never poisoned ones."""
    alerts, invalid = [], set()
    for v, obs in batch.items():
        old = trusted.get(v)
        issues = []
        if obs is None:
            issues.append("packet_loss")
        else:
            if obs["seq"] < step:
                issues.append("duplicate" if obs["seq"] == step - 1 else "reorder")
            elif obs["seq"] > step:
                issues.append("sequence_gap")
            if obs["frame"] != frame:
                issues.append("frame_mismatch")
            if obs["timestampMs"] != sim_ms:
                issues.append("delay" if obs["timestampMs"] < sim_ms else "timestamp_jump")
            if not 0 <= obs["speedMps"] <= 80:
                issues.append("speed_range")
            if old:
                dt = (sim_ms - old["timestampMs"]) / 1000
                if abs(obs["speedMps"] - old["speedMps"]) > 0.8 + 16 * dt:
                    issues.append("speed_jump")
                distance = math.hypot(obs["x"] - old["x"], obs["y"] - old["y"])
                if distance > 0.6 + old["speedMps"] * dt + 8 * dt**2:
                    issues.append("position_jump")
        if issues:
            invalid.add(v)
            alerts.extend(f"{v}.{issue}" for issue in issues)
    for v, w in combinations(VUTS, 2):
        a, b = batch[v], batch[w]
        if a and b and math.hypot(a["x"] - b["x"], a["y"] - b["y"]) < 3:
            alerts.append(f"{v}.{w}.conflict")
            invalid.update((v, w))
    return alerts, invalid


def heading(bsm):
    yaw = math.radians(bsm["yawDeg"])
    return math.cos(yaw), math.sin(yaw)


def cooperative_commands(run, frame, batch, alerts):
    """Right of way by VUT order, gap control, crossing reservation and in-lane adjustment."""
    commands = []
    for priority, v in enumerate(VUTS, 1):
        row = batch[v]
        target, action, reason, offset = 6.0, "proceed", "clear", 0.0
        gap = min(30.0, 6.0 + 1.5 * max(0.0, row["speedMps"] if row else 0.0))
        if alerts:
            target, action, reason = 0.0, "stop", "group_degraded"
        else:
            hx, hy = heading(row)
            nearby = set()
            for w, other in batch.items():
                if w == v:
                    continue
                dx, dy = other["x"] - row["x"], other["y"] - row["y"]
                forward, right = dx * hx + dy * hy, dy * hx - dx * hy
                ox, oy = heading(other)
                alignment = hx * ox + hy * oy
                if alignment > 0.9:
                    if abs(right) < 2.6 and 0 < forward < gap + 8:
                        # Limit closing rate even while approaching a stopped leader.
                        cap = max(0.0, min(other["speedMps"] + 0.5 * (forward - gap),
                                           (forward - 6.0) / 1.5))
                        if cap < target:
                            target, action, reason = cap, "follow", "lead_" + w
                    elif abs(forward) < 8 and 2.6 <= abs(right) < 4.5:
                        nearby.add(1 if right > 0 else -1)
                    continue
                det = hx * oy - hy * ox
                if abs(det) < 0.1:
                    if alignment < 0 and abs(right) < 2.6 and 0 < forward < 30:
                        target, action, reason = 0.0, "stop", "oncoming_" + w
                    continue
                own_to_crossing = (dx * oy - dy * ox) / det
                peer_to_crossing = (dx * hy - dy * hx) / det
                if -3 <= own_to_crossing < 30 and -3 <= peer_to_crossing < 30:
                    # A vehicle already in the junction clears it before other traffic.
                    if (own_to_crossing > 3, v) > (peer_to_crossing > 3, w):
                        cap = max(0.0, (own_to_crossing - 6) / 4)
                        if cap < target:
                            target, action, reason = cap, "yield", "crossing_" + w
            if len(nearby) == 1:
                offset = -0.35 * next(iter(nearby))
            if target < 0.1:
                target, action, offset = 0.0, "stop", 0.0
        commands.append({"commandId": f"{run}.{frame}.{v}", "frame": frame, "vutId": v,
                         "priority": priority, "action": action, "targetSpeedMps": round(target, 4),
                         "followingDistanceM": round(gap, 4), "routeOffsetM": offset, "reason": reason})
    return commands
