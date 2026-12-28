"""Read-only native stream initialization without reconnecting or ticking."""
import math
import time


def ready_native_snapshot(world, *, guard=lambda: None, timeout=10.):
    """A new SDK episode can report frame 0 and an empty actor cache until data arrives."""
    expected_id = world.id
    deadline = time.monotonic() + timeout
    while True:
        guard()
        if world.id != expected_id:
            raise ValueError("native source changed during stream initialization")
        snapshot = world.get_snapshot()
        frame = getattr(snapshot, "frame", None)
        elapsed = getattr(getattr(snapshot, "timestamp", None), "elapsed_seconds", None)
        source_id = getattr(snapshot, "id", expected_id)
        if source_id != expected_id:
            raise ValueError("native stream snapshot belongs to a different world source")
        if (type(frame) is int and frame > 0 and type(elapsed) in (float, int)
                and math.isfinite(elapsed) and elapsed >= 0):
            return snapshot
        remaining = deadline - time.monotonic()
        if remaining <= 0 or not callable(getattr(world, "wait_for_tick", None)):
            raise ValueError("native SDK stream has no initialized snapshot before preflight deadline")
        world.wait_for_tick(remaining)
