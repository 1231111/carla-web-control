"""Private line-protocol worker for read-only CARLA geometry queries.

No bootstrap import, no scene mutation and no sensor Actor subscriptions.
One caller owns this process and sends at most one scan request at a time.
"""
from __future__ import annotations

import json
import glob
import os
from pathlib import Path
import sys
import threading
import time
import importlib

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from infrastructure.carla.proximity_sensor import BoundedRayPool, scan_proximity, validate_config
from shared.config import DEFAULT_CARLA_ROOT


def carla_api_candidates(root=None):
    """Match the backend bootstrap's CARLA_ROOT egg/wheel search locations."""
    carla_root = Path(root or os.environ.get("CARLA_ROOT", DEFAULT_CARLA_ROOT)).resolve()
    candidates = []
    candidates.extend(glob.glob(str(carla_root / "PythonAPI" / "carla" / "dist" / "carla-*.egg")))
    candidates.extend(glob.glob(str(carla_root / "PythonAPI" / "carla" / "dist" / "carla-*.whl")))
    return tuple(candidates)


def load_carla_module():
    """Load CARLA with the same fallback paths as backend/bootstrap.py."""
    try:
        return importlib.import_module("carla")
    except Exception as first_error:
        for package in carla_api_candidates():
            if package not in sys.path:
                sys.path.append(package)
        try:
            return importlib.import_module("carla")
        except Exception as exc:
            raise RuntimeError("CARLA Python API is unavailable in the isolated worker") from exc


def emit(token, **message):
    sys.stdout.write("AWPROX " + json.dumps({"token": token, **message}, ensure_ascii=False, allow_nan=False) + "\n")
    sys.stdout.flush()


def monitor_parent(parent_pid, stop):
    """Avoid leaving an isolated native-query process behind on hard stop."""
    if not isinstance(parent_pid, int) or parent_pid <= 0:
        return
    if os.name == "nt":
        try:
            import ctypes
            kernel = ctypes.WinDLL("kernel32", use_last_error=True)
            kernel.OpenProcess.argtypes = [ctypes.c_uint32, ctypes.c_int, ctypes.c_uint32]
            kernel.OpenProcess.restype = ctypes.c_void_p
            kernel.WaitForSingleObject.argtypes = [ctypes.c_void_p, ctypes.c_uint32]
            kernel.WaitForSingleObject.restype = ctypes.c_uint32
            kernel.CloseHandle.argtypes = [ctypes.c_void_p]
            kernel.CloseHandle.restype = ctypes.c_int
            handle = kernel.OpenProcess(0x00100000, False, parent_pid)  # SYNCHRONIZE
            if not handle:
                return
            try:
                while not stop.wait(.25):
                    if kernel.WaitForSingleObject(handle, 0) == 0:  # WAIT_OBJECT_0
                        os._exit(0)
            finally:
                kernel.CloseHandle(handle)
        except Exception:
            return
    else:
        while not stop.wait(.25):
            if os.getppid() != parent_pid:
                os._exit(0)


def run():
    sys.stdin.reconfigure(encoding="utf-8")
    sys.stdout.reconfigure(encoding="utf-8")
    first = sys.stdin.readline(65537)
    if len(first) > 65536:
        raise ValueError("Proximity worker binding exceeds 64 KiB")
    binding = json.loads(first)
    token = binding["token"]
    if binding.get("type") != "bind" or len(token) != 3:
        raise ValueError("Proximity worker requires an explicit source binding")
    pool = None
    try:
        config = validate_config(binding["config"])
        # These fixture modes never connect to CARLA and are only enabled by
        # the parent test process through a dedicated executable command argument.
        fixture = sys.argv[1:] == ["--fixture"]
        if not fixture:
            carla = load_carla_module()
            client = carla.Client(binding["host"], int(binding["port"]))
            client.set_timeout(float(binding.get("rpc_timeout", 2)))
            world = client.get_world()
            if world.id != binding["world_id"]:
                raise ValueError("Proximity child world does not match the explicit source")
            ego = world.get_actor(int(binding["ego_id"]))
            if ego is None or not ego.is_alive or not ego.type_id.startswith("vehicle."):
                raise ValueError("Proximity child bound vehicle is missing or invalid")
            if binding.get("ego_type") and ego.type_id != binding["ego_type"]:
                raise ValueError("Proximity child vehicle type changed")
            pool = BoundedRayPool(config["parallel_workers"])
    except Exception as exc:
        emit(token, type="error", error=f"Proximity child bind failed: {exc}")
        return
    parent_stop = threading.Event()
    parent_monitor = threading.Thread(target=monitor_parent,
        args=(binding.get("parent_pid"), parent_stop), daemon=True, name="proximity-parent-watch")
    parent_monitor.start()
    emit(token, type="ready", pid=os.getpid())
    try:
        for line in sys.stdin:
            if len(line) > 65536:
                raise ValueError("Proximity worker command exceeds 64 KiB")
            request = json.loads(line)
            if request.get("token") != token or request.get("type") != "scan":
                raise ValueError("Proximity worker command source mismatch")
            started = time.monotonic()
            wall_started = time.time()
            try:
                if fixture:
                    duration = float(os.environ.get("PROXIMITY_FIXTURE_BLOCK_SECONDS", ".05"))
                    deadline = time.perf_counter() + duration
                    while time.perf_counter() < deadline:
                        pass  # CPU-bound child work demonstrates a distinct GIL.
                    sample = {"frame": token[1], "measurement_time": 1.0,
                              "values": {"readings": {"FC": {"status": "clear", "distance_m": None,
                                          "max_range_m": 5}}, "fixture": True}}
                else:
                    if client.get_world().id != binding["world_id"]:
                        raise ValueError("Proximity child world changed before a scan")
                    current_ego = world.get_actor(int(binding["ego_id"]))
                    if (current_ego is None or not current_ego.is_alive or
                            current_ego.id != ego.id or current_ego.type_id != ego.type_id):
                        raise ValueError("Proximity child vehicle changed after binding")
                    ego = current_ego
                    sample = scan_proximity(world, ego, config=config, executor=pool)
                    if client.get_world().id != binding["world_id"]:
                        raise ValueError("Proximity child world changed during a scan")
                sample["values"]["scan_duration_ms"] = round((time.monotonic() - started) * 1000, 2)
                sample["received_at"] = wall_started
                emit(token, type="sample", sample=sample)
            except Exception as exc:
                emit(token, type="error", error=str(exc))
    finally:
        parent_stop.set()
        if pool is not None:
            pool.close()


if __name__ == "__main__":
    try:
        run()
    except Exception as exc:
        # Bind errors are returned using the token if it can be recovered;
        # otherwise EOF/exit is detected by the parent's bounded supervisor.
        sys.stderr.write(str(exc) + "\n")
        sys.exit(1)
