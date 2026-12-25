"""Lightweight algorithm execution: one slot, FIFO queue, subprocess plugins.

Flow: register package -> validate contract -> trial run -> bind version to
task -> acquire the single execution slot (queue when busy) -> load algorithm
process -> per-frame input (vehicle state + sensor summary) -> algorithm
output (throttle/brake/steer) -> caller writes control -> timeout/crash
degrades to safe stop with a recorded event -> release slot.

Plugin protocol ``aw-hil.algorithm-process/1``: JSON lines on stdin/stdout.
First line ``{"type":"init","params":{...}}`` must be answered with
``{"type":"ready"}``; each ``{"type":"step","frame":N,"simulationTime":s,
"vehicle":{...},"sensors":{...}}`` must be answered with
``{"type":"control","frame":N,"control":{"throttle":0..1,"brake":0..1,
"steer":-1..1}}`` within the package timeout.
"""
from __future__ import annotations

import json
import math
import queue
import subprocess
import sys
import threading
import time
from collections import deque
from pathlib import Path

RUNTIME = "aw-hil.algorithm-process/1"
SAFE_STOP = {"throttle": 0.0, "brake": 1.0, "steer": 0.0}
INPUT_FIELDS = {"frame", "simulationTime", "vehicle", "sensors"}
OUTPUT_FIELDS = {"throttle", "brake", "steer"}


class AlgorithmFault(Exception):
    """Bounded reason safe to record in run evidence."""


def _finite(value):
    return type(value) in (int, float) and math.isfinite(value)


def validate_control(control):
    if not isinstance(control, dict) or set(control) != OUTPUT_FIELDS:
        raise AlgorithmFault("algorithm-response-invalid: control must declare throttle/brake/steer")
    if not (_finite(control["throttle"]) and 0 <= control["throttle"] <= 1
            and _finite(control["brake"]) and 0 <= control["brake"] <= 1
            and _finite(control["steer"]) and -1 <= control["steer"] <= 1):
        raise AlgorithmFault("algorithm-response-invalid: control out of range")
    return {key: float(control[key]) for key in OUTPUT_FIELDS}


def validate_package(package_dir):
    """Validate an algorithm package directory; returns its manifest."""
    root = Path(package_dir)
    manifest_path = root / "manifest.json"
    if not manifest_path.is_file():
        raise AlgorithmFault("algorithm-package-invalid: manifest.json missing")
    try:
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise AlgorithmFault("algorithm-package-invalid: manifest.json unreadable") from exc
    if not isinstance(manifest, dict):
        raise AlgorithmFault("algorithm-package-invalid: manifest must be an object")
    if manifest.get("runtime") != RUNTIME:
        raise AlgorithmFault(f"algorithm-package-invalid: runtime must be {RUNTIME}")
    for key in ("name", "version", "entry"):
        if not isinstance(manifest.get(key), str) or not manifest[key].strip():
            raise AlgorithmFault(f"algorithm-package-invalid: {key} required")
    entry = (root / manifest["entry"]).resolve()
    if root.resolve() not in entry.parents or not entry.is_file() or entry.suffix != ".py":
        raise AlgorithmFault("algorithm-package-invalid: entry must be a .py file inside the package")
    contract = manifest.get("contract") or {}
    if set((contract.get("input") or {}).keys()) != INPUT_FIELDS:
        raise AlgorithmFault("algorithm-package-invalid: contract.input must declare frame/simulationTime/vehicle/sensors")
    if set((contract.get("output") or {}).keys()) != OUTPUT_FIELDS:
        raise AlgorithmFault("algorithm-package-invalid: contract.output must declare throttle/brake/steer")
    timeout = manifest.get("timeoutMs", 50)
    if not _finite(timeout) or not 5 <= timeout <= 1000:
        raise AlgorithmFault("algorithm-package-invalid: timeoutMs must be 5..1000")
    manifest = {**manifest, "timeoutMs": float(timeout), "_root": str(root.resolve()),
                "_entry": str(entry)}
    return manifest


class AlgorithmProcess:
    """One loaded external algorithm in its own subprocess."""

    def __init__(self, manifest, params=None):
        self.manifest = manifest
        self._timeout = manifest["timeoutMs"] / 1000.0
        self._proc = subprocess.Popen(
            [sys.executable, manifest["_entry"]], cwd=manifest["_root"],
            stdin=subprocess.PIPE, stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL, text=True, bufsize=1)
        self._lines: queue.Queue = queue.Queue()
        self._reader = threading.Thread(target=self._pump, daemon=True)
        self._reader.start()
        self._closed = False
        try:
            self._send({"type": "init", "params": params or {}})
            reply = self._recv(max(self._timeout, 2.0))
            if reply.get("type") != "ready":
                raise AlgorithmFault("algorithm-init-failed: expected ready handshake")
        except BaseException:
            self.close()
            raise

    def _pump(self):
        try:
            for line in self._proc.stdout:
                self._lines.put(line)
        except (OSError, ValueError):
            pass
        self._lines.put(None)

    def _send(self, payload):
        if self._proc.poll() is not None:
            raise AlgorithmFault("algorithm-crashed: process exited")
        try:
            self._proc.stdin.write(json.dumps(payload, allow_nan=False) + "\n")
            self._proc.stdin.flush()
        except (OSError, ValueError) as exc:
            raise AlgorithmFault("algorithm-crashed: stdin closed") from exc

    def _recv(self, timeout):
        try:
            line = self._lines.get(timeout=timeout)
        except queue.Empty as exc:
            raise AlgorithmFault("algorithm-timeout: no reply within budget") from exc
        if line is None:
            raise AlgorithmFault("algorithm-crashed: process exited")
        try:
            reply = json.loads(line)
        except ValueError as exc:
            raise AlgorithmFault("algorithm-response-invalid: reply is not JSON") from exc
        if not isinstance(reply, dict):
            raise AlgorithmFault("algorithm-response-invalid: reply must be an object")
        return reply

    def step(self, frame_input):
        if self._closed:
            raise AlgorithmFault("algorithm-closed")
        started = time.perf_counter()
        self._send({"type": "step", **frame_input})
        reply = self._recv(self._timeout)
        if reply.get("type") != "control" or reply.get("frame") != frame_input["frame"]:
            raise AlgorithmFault("algorithm-response-invalid: frame mismatch")
        return {"control": validate_control(reply.get("control")),
                "decisionMs": (time.perf_counter() - started) * 1000}

    def close(self):
        if self._closed:
            return
        self._closed = True
        try:
            if self._proc.poll() is None:
                self._proc.terminate()
                try:
                    self._proc.wait(timeout=2)
                except subprocess.TimeoutExpired:
                    self._proc.kill()
        except OSError:
            pass
        for stream in (self._proc.stdin, self._proc.stdout):
            try:
                stream.close()
            except (OSError, ValueError):
                pass


class BuiltinBaselineAlgorithm:
    """In-process baseline with the same step interface (target-speed P)."""

    manifest = {"name": "builtin-baseline", "version": "1", "runtime": RUNTIME}

    def __init__(self, params=None):
        params = params or {}
        self._target = float(params.get("targetSpeedMps", 8.0))

    def step(self, frame_input):
        speed = frame_input["vehicle"]["speedMps"]
        error = self._target - speed
        control = {"throttle": min(0.6, max(0.0, 0.15 * error)),
                   "brake": min(1.0, max(0.0, -0.3 * error)), "steer": 0.0}
        return {"control": validate_control(control), "decisionMs": 0.0}

    def close(self):
        pass


class ExecutionSlot:
    """Single execution slot; contenders wait FIFO and can see position."""

    def __init__(self):
        self._cond = threading.Condition()
        self._holder = None
        self._queue: deque = deque()

    def position(self, task_id):
        with self._cond:
            if self._holder == task_id:
                return 0
            return list(self._queue).index(task_id) + 1 if task_id in self._queue else None

    def acquire(self, task_id, timeout=None):
        deadline = None if timeout is None else time.monotonic() + timeout
        with self._cond:
            if task_id not in self._queue and self._holder != task_id:
                self._queue.append(task_id)
            while True:
                if self._holder is None and self._queue and self._queue[0] == task_id:
                    self._queue.popleft()
                    self._holder = task_id
                    return True
                wait = None if deadline is None else deadline - time.monotonic()
                if wait is not None and wait <= 0:
                    if task_id in self._queue:
                        self._queue.remove(task_id)
                    return False
                self._cond.wait(wait)

    def release(self, task_id):
        with self._cond:
            if self._holder == task_id:
                self._holder = None
                self._cond.notify_all()


def trial_run(package_dir, params=None, frames=3):
    """Load the package and run synthetic frames; never touches a vehicle."""
    manifest = validate_package(package_dir)
    algorithm = AlgorithmProcess(manifest, params)
    try:
        results = []
        for frame in range(frames):
            results.append(algorithm.step({
                "frame": frame, "simulationTime": frame * 0.05,
                "vehicle": {"speedMps": 5.0, "positionM": {"x": 0, "y": 0, "z": 0},
                            "headingDeg": 0.0},
                "sensors": {}}))
        return {"ok": True, "name": manifest["name"], "version": manifest["version"],
                "frames": frames,
                "lastControl": results[-1]["control"] if results else None}
    finally:
        algorithm.close()


def run_closed_loop(algorithm, vehicle, steps, slot=None, task_id="task"):
    """Per-frame loop against a vehicle adapter.

    ``vehicle.state()`` -> {speedMps, positionM, headingDeg};
    ``vehicle.sensors()`` -> dict summary; ``vehicle.apply(control)`` writes
    control; ``vehicle.tick()`` advances one frame. Timeout/crash/invalid
    output degrades to safe stop, records the event, and ends the loop.
    """
    if slot is not None and not slot.acquire(task_id):
        return {"state": "queue-timeout", "steps": 0, "events": []}
    events, completed = [], 0
    try:
        for frame in range(steps):
            frame_input = {"frame": frame, "simulationTime": frame * 0.05,
                           "vehicle": vehicle.state(), "sensors": vehicle.sensors()}
            try:
                result = algorithm.step(frame_input)
                control = result["control"]
            except AlgorithmFault as fault:
                vehicle.apply(dict(SAFE_STOP))
                vehicle.tick()
                events.append({"frame": frame, "state": "safe-stop",
                               "reason": str(fault)})
                return {"state": "safe-stop", "steps": completed, "events": events}
            vehicle.apply(control)
            vehicle.tick()
            completed += 1
        return {"state": "completed", "steps": completed, "events": events}
    finally:
        algorithm.close()
        if slot is not None:
            slot.release(task_id)
