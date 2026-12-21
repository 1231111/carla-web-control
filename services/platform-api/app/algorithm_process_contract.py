"""Registration + trial run for lightweight algorithm process packages.

An algorithm registered with ``params.runtime == RUNTIME`` and protocol
``process`` points at a package directory under the allowlisted root
``AW_HIL_ALGORITHM_PACKAGES`` (the development checkout alone defaults to
``services/platform-api/examples``). Health check spawns the package and runs three
synthetic frames; it never touches a vehicle.
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

from . import SOURCE_ROOT

RUNTIME = "aw-hil.algorithm-process/1"
INPUT_FIELDS = {"frame", "simulationTime", "vehicle", "sensors"}
OUTPUT_FIELDS = {"throttle", "brake", "steer"}


def is_algorithm_process(record):
    params = (record or {}).get("params")
    return isinstance(params, dict) and params.get("runtime") == RUNTIME


def _package_root():
    configured = os.environ.get("AW_HIL_ALGORITHM_PACKAGES")
    if configured:
        return Path(configured).resolve()
    if SOURCE_ROOT is None:
        raise ValueError("algorithm process: configure an allowlisted AW_HIL_ALGORITHM_PACKAGES directory")
    return (SOURCE_ROOT / "services" / "platform-api" / "examples").resolve()


def resolve_package(name):
    if not isinstance(name, str) or not name.strip() or "/" in name or "\\" in name:
        raise ValueError("algorithm process: params.package must be a package directory name")
    root = _package_root()
    package = (root / name).resolve()
    if package.parent != root or not package.is_dir():
        raise ValueError("algorithm process: package not found under the allowlisted root")
    return package


def load_manifest(package):
    manifest_path = package / "manifest.json"
    if not manifest_path.is_file():
        raise ValueError("algorithm process: manifest.json missing in package")
    try:
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise ValueError("algorithm process: manifest.json unreadable") from exc
    if not isinstance(manifest, dict) or manifest.get("runtime") != RUNTIME:
        raise ValueError(f"algorithm process: manifest runtime must be {RUNTIME}")
    entry = (package / str(manifest.get("entry", ""))).resolve()
    if package not in entry.parents or not entry.is_file() or entry.suffix != ".py":
        raise ValueError("algorithm process: manifest entry must be a .py file inside the package")
    contract = manifest.get("contract") or {}
    if set((contract.get("input") or {}).keys()) != INPUT_FIELDS:
        raise ValueError("algorithm process: contract.input must declare frame/simulationTime/vehicle/sensors")
    if set((contract.get("output") or {}).keys()) != OUTPUT_FIELDS:
        raise ValueError("algorithm process: contract.output must declare throttle/brake/steer")
    return manifest, entry


def validate_algorithm_process_registration(record):
    if not is_algorithm_process(record):
        return
    if record.get("type") not in ("control", "end_to_end") or record.get("protocol") != "process":
        raise ValueError("algorithm process: requires a control/end_to_end algorithm with protocol process")
    params = record["params"]
    if not {"runtime", "package"} <= set(params) <= {"runtime", "package", "algorithmParams"}:
        raise ValueError("algorithm process: params must declare runtime, package and optional algorithmParams")
    load_manifest(resolve_package(params["package"]))


def trial_run(record, frames=3):
    """Spawn the registered package, run synthetic frames, return evidence."""
    validate_algorithm_process_registration(record)
    package = resolve_package(record["params"]["package"])
    manifest, entry = load_manifest(package)
    timeout = max(0.05, min(1.0, float(manifest.get("timeoutMs", 50)) / 1000.0))
    proc = subprocess.Popen([sys.executable, str(entry)], cwd=str(package),
                            stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                            stderr=subprocess.DEVNULL, text=True, bufsize=1)
    try:
        def exchange(payload, wait):
            proc.stdin.write(json.dumps(payload) + "\n")
            proc.stdin.flush()
            import select
            ready, _, _ = select.select([proc.stdout], [], [], wait)
            if not ready:
                raise ValueError("algorithm process trial: timeout waiting for reply")
            line = proc.stdout.readline()
            if not line:
                raise ValueError("algorithm process trial: process exited")
            return json.loads(line)

        reply = exchange({"type": "init",
                          "params": record["params"].get("algorithmParams") or {}}, 2.0)
        if reply.get("type") != "ready":
            raise ValueError("algorithm process trial: expected ready handshake")
        last = None
        for frame in range(frames):
            reply = exchange({"type": "step", "frame": frame,
                              "simulationTime": frame * 0.05,
                              "vehicle": {"speedMps": 5.0,
                                          "positionM": {"x": 0, "y": 0, "z": 0},
                                          "headingDeg": 0.0},
                              "sensors": {}}, max(timeout, 0.5))
            control = reply.get("control") or {}
            if reply.get("type") != "control" or reply.get("frame") != frame \
                    or set(control) != OUTPUT_FIELDS:
                raise ValueError("algorithm process trial: invalid control reply")
            last = control
        return {"ok": True, "frames": frames, "lastControl": last,
                "package": manifest.get("name"), "packageVersion": manifest.get("version")}
    finally:
        if proc.poll() is None:
            proc.terminate()
            try:
                proc.wait(timeout=2)
            except subprocess.TimeoutExpired:
                proc.kill()
