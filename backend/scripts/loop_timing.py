"""Wall-clock evidence for one bounded sensor-algorithm Run."""

from math import fsum


STEP_BUDGET_MS = 50


def meets_realtime_20hz(loop, *, expected_steps, functional_completion):
    """Require a normal, fully verified batch and a timely measurement for every step."""
    if functional_completion is not True or not isinstance(loop, dict):
        return False
    if type(expected_steps) is not int or expected_steps <= 0:
        return False
    if (loop.get("state") != "stopped" or "lastError" not in loop or loop["lastError"] is not None
            or type(loop.get("checkpointFailures")) is not int or loop["checkpointFailures"] != 0):
        return False
    for key in ("completedSteps", "maxSteps"):
        if type(loop.get(key)) is not int or loop[key] != expected_steps:
            return False

    steps = loop.get("stepWallMs")
    if not isinstance(steps, list) or len(steps) != expected_steps:
        return False
    if not all(type(ms) in (int, float) and 0 < ms <= STEP_BUDGET_MS for ms in steps):
        return False

    # The batch timer includes stopping and final persistence. Both timers
    # are rounded independently to 0.001 ms by the management service.
    wall = loop.get("totalWallMs")
    if type(wall) not in (int, float) or not 0 < wall <= expected_steps * STEP_BUDGET_MS:
        return False
    return fsum(steps) <= wall + (expected_steps + 1) * .0005
