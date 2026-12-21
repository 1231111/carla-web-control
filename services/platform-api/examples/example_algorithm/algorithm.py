"""Example external algorithm package: cruise to target speed.

Protocol aw-hil.algorithm-process/1, JSON lines on stdin/stdout.
Copy this directory, rename in manifest.json, replace the control law.
"""
import json
import sys

target_speed = 8.0

for line in sys.stdin:
    message = json.loads(line)
    if message.get("type") == "init":
        target_speed = float((message.get("params") or {}).get("targetSpeedMps", 8.0))
        print(json.dumps({"type": "ready"}), flush=True)
    elif message.get("type") == "step":
        speed = message["vehicle"]["speedMps"]
        # Obstacle summary from sensors: brake when too close.
        obstacle = (message.get("sensors") or {}).get("nearestObstacleM")
        if obstacle is not None and obstacle < 8.0:
            control = {"throttle": 0.0, "brake": 1.0, "steer": 0.0}
        else:
            error = target_speed - speed
            control = {
                "throttle": min(0.6, max(0.0, 0.15 * error)),
                "brake": min(1.0, max(0.0, -0.3 * error)),
                "steer": 0.0,
            }
        print(json.dumps({"type": "control", "frame": message["frame"],
                          "control": control}), flush=True)
