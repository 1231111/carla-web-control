"""Existing module contract declarations, preserved during ownership migration."""
import re

_READ = {
    "status", "runtime/status", "engine/session", "manual-driving/traffic-review",
    "scenario/participants", "scenario/participants/blueprints", "lidar/road",
}

_QUERY = {
    "lidar": {"after_scan"},
    "spawn/if-empty/check": {"expected_world_id", "expected_connected_at", "blueprint_filter"},
    "camera/frame.jpg": {"world_id", "camera_id", "parent_id", "generation", "after_frame", "wait_ms"},
    "camera/detection/frame.jpg": {"world_id", "camera_id", "parent_id", "generation", "frame", "latest"},
}

_READ.update(_QUERY)

_OPERATION = re.compile(r"spawn/if-empty/operations/[a-fA-F0-9]{8}(?:-[a-fA-F0-9]{4}){3}-[a-fA-F0-9]{12}")

_WRITE = {
    "runtime/start", "connect", "keyboard-control", "control", "autopilot/true",
    "autopilot/false", "stream", "safety/reset", "spawn/if-empty/verified",
    "scenario/participants/apply", "scenario/participants/stop",
}

_TIMEOUTS = {"keyboard-control": .8, "lidar/road": 15, "spawn/if-empty/verified": 30}

_MAX_REQUEST = 64 * 1024

_MAX_RESPONSE = 32 * 1024 * 1024

