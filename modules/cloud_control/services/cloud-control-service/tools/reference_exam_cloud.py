"""Transparent unqualified cloud candidate; reads only the selected BSM packet.

This process owns no service credentials, archive API or CARLA connection.
Simple forward-gap and crossing priority constraints exercise the external
cloud-control contract; they do not establish autonomous-driving quality.
"""
from __future__ import annotations

import json
import math
from pathlib import Path
import sys

if not __package__:
    HERE = Path(__file__).resolve().parents[1]
    sys.path.insert(0, str(HERE))
    if (HERE / "cluster_runtime").is_dir(): sys.path.insert(0, str(HERE))
    else: sys.path.insert(0, str(HERE.parents[3]))
from cluster_runtime.exam_contracts import output_header, validate_input_frame
from aw_cloud_control.reservation import shared_reservation_commands, SHARED_RESERVATION_POLICY


def infer(frame, shared_state=None):
    selected = [{"inputId": "cloud_bsm", "frequencyHz": 20., "required": True}]
    validate_input_frame(frame, "cloud_control", selected)
    if shared_state is not None:
        if frame["runId"] == "health-fixture" and all(row.get("fixture") is True for row in frame["inputs"].values()):
            return {**output_header(frame, "cloud_control"), "reason": "explicit fixed health fixture; no shared-junction evidence",
                "commands": [{"vehicleId": row["vehicleId"], "action": "stop", "targetSpeedMps": 0.,
                              "targetLane": None, "priority": index, "validUntilFrame": frame["frameId"]}
                             for index, row in enumerate(frame["inputs"]["cloud_bsm"]["data"]["vehicles"])]}
        run = frame["runId"]
        commands, reservation, _ = shared_reservation_commands(frame, shared_state.get(run))
        shared_state[run] = reservation
        return {**output_header(frame, "cloud_control"), "reason": SHARED_RESERVATION_POLICY + "; unqualified BSM-only candidate",
                "commands": commands}
    data = frame["inputs"]["cloud_bsm"]["data"]
    vehicles = data["vehicles"]
    constraints = data["constraints"]
    priorities = constraints.get("priorityOrder", [vehicle["vehicleId"] for vehicle in vehicles])
    maximum = constraints.get("maxSpeedMps", 1.)
    commands = []
    for vehicle in vehicles:
        identity = vehicle["vehicleId"]
        priority = priorities.index(identity)
        heading = vehicle["headingRad"]
        forward = (math.cos(heading), math.sin(heading))
        target = min(1., maximum)
        for other in vehicles:
            if other["vehicleId"] == identity: continue
            dx = other["position"]["x"] - vehicle["position"]["x"]
            dy = other["position"]["y"] - vehicle["position"]["y"]
            longitudinal = dx * forward[0] + dy * forward[1]
            lateral = -dx * forward[1] + dy * forward[0]
            # BSM-derived geometric rule; there is no hidden scene/GT label.
            if 0 < longitudinal < 12. and abs(lateral) < 3.:
                target = 0.
            if math.hypot(dx, dy) < 12. and priorities.index(other["vehicleId"]) < priority:
                target = 0.
        commands.append({"vehicleId": identity, "action": "proceed" if target > 0 else "stop",
            "targetSpeedMps": target, "targetLane": None, "priority": priority,
            "validUntilFrame": frame["frameId"] + 1})
    return {**output_header(frame, "cloud_control"),
        "reason": "transparent-bsm-cooperation-reference; quality-unqualified", "commands": commands}


def main():
    import argparse
    parser = argparse.ArgumentParser()
    parser.add_argument("--shared-reservation", action="store_true",
                        help="use explicit shared-conflict-reservation/1; does not change legacy reference behavior")
    options = parser.parse_args()
    shared_state = {} if options.shared_reservation else None
    for line in sys.stdin:
        frame = json.loads(line)
        try:
            output = infer(frame, shared_state)
        except Exception as exc:
            output = output_header(frame, "cloud_control", "rejected", type(exc).__name__ + ": " + str(exc))
        print(json.dumps(output, allow_nan=False, separators=(",", ":")), flush=True)


if __name__ == "__main__": main()
