"""Bounded CARLA geometric proximity measurements, not acoustic simulation.

Every reading comes from CARLA ray collision geometry. No Actor centre
distance, synthetic obstacle, native ultrasonic Actor or acoustic accuracy is
invented. A single worker scans the latest bound vehicle without queuing work.
"""
from __future__ import annotations

from collections import deque
from concurrent.futures import Future
from copy import deepcopy
import json
import math
import os
from pathlib import Path
import queue
import subprocess
import sys
import sysconfig
import threading
import time


MODEL = "geometric_proximity_approximation"
SOURCE = "carla_ray_cast"
MODEL_NOTE = "CARLA 几何射线近距离测距近似；非超声波声学物理仿真"
QUERY_REFERENCE = "https://github.com/carla-simulator/carla/blob/1.0/Unreal/CarlaUnreal/Plugins/Carla/Source/Carla/Util/RayTracer.cpp"
DIRECTIONS = ("FL", "FC", "FR", "RL", "RC", "RR")
DEFAULT_CONFIG = {"configured_hz": 5.0, "range_m": 5.0, "min_range_m": 0.2,
                  "horizontal_fov_deg": 20.0, "rays_per_direction": 3,
                  "mount_margin_m": 0.1, "parallel_workers": 1}


class SourceChanged(RuntimeError):
    pass


class BoundedRayPool:
    """Fixed daemon workers, at most six direction jobs and one batch.

    A batch waits for every running job even if another direction fails. This
    barrier prevents a failed scan from overlapping a subsequent one. Native
    calls cannot be forcibly cancelled; stop cancels unstarted jobs and callers
    can observe that workers have not yet exited rather than spawn replacements.
    """
    def __init__(self, workers=6):
        if isinstance(workers, bool) or not isinstance(workers, int) or not 1 <= workers <= 6:
            raise ValueError("Proximity worker pool must contain one to six workers")
        self.workers = workers
        self._queue = queue.Queue(maxsize=6)
        self._stop = threading.Event()
        self._batch_lock = threading.Lock()
        self._queue_lock = threading.Lock()
        self._threads = [threading.Thread(target=self._run, daemon=True,
                            name=f"carla-proximity-ray-{index}") for index in range(workers)]
        for thread in self._threads:
            thread.start()

    def _run(self):
        while not self._stop.is_set():
            try:
                future, callback, item = self._queue.get(timeout=.05)
            except queue.Empty:
                continue
            try:
                if not future.set_running_or_notify_cancel():
                    continue
                if self._stop.is_set():
                    raise SourceChanged("Proximity query pool stopped before the direction began")
                future.set_result(callback(item))
            except BaseException as exc:
                future.set_exception(exc)
            finally:
                self._queue.task_done()

    def map(self, callback, items):
        items = tuple(items)
        if len(items) > 6:
            raise ValueError("One proximity batch can contain at most six directions")
        # No caller queues a second batch behind a slow native query.
        if not self._batch_lock.acquire(blocking=False):
            raise RuntimeError("Another proximity scan is still in flight")
        futures = []
        try:
            with self._queue_lock:
                if self._stop.is_set():
                    raise SourceChanged("Proximity query pool is stopped")
                for item in items:
                    future = Future()
                    futures.append(future)
                    self._queue.put_nowait((future, callback, item))
            result, first_error = [], None
            for future in futures:
                try:
                    result.append(future.result())
                except BaseException as exc:
                    result.append(None)
                    if first_error is None:
                        first_error = exc
            if first_error is not None:
                raise first_error
            return result
        finally:
            self._batch_lock.release()

    def close(self, join_timeout=.2):
        with self._queue_lock:
            self._stop.set()
            while True:
                try:
                    future, _callback, _item = self._queue.get_nowait()
                except queue.Empty:
                    break
                if not future.done():
                    future.set_exception(SourceChanged("Proximity direction cancelled before execution"))
                self._queue.task_done()
        deadline = time.monotonic() + max(0, join_timeout)
        for thread in self._threads:
            if thread is not threading.current_thread():
                thread.join(max(0, deadline - time.monotonic()))
        return not self.alive()

    def alive(self):
        return any(thread.is_alive() for thread in self._threads)

    def __enter__(self):
        return self

    def __exit__(self, *_args):
        self.close()


def _finite(value):
    if isinstance(value, bool):
        raise ValueError("Proximity geometry cannot contain booleans")
    number = float(value)
    if not math.isfinite(number):
        raise ValueError("Proximity geometry contains a nonfinite coordinate")
    return number


def _xyz(value):
    return tuple(_finite(getattr(value, axis)) for axis in ("x", "y", "z"))


def _rotation(rotation):
    pitch, yaw, roll = (math.radians(_finite(getattr(rotation, axis))) for axis in ("pitch", "yaw", "roll"))
    cp, sp, cy, sy, cr, sr = math.cos(pitch), math.sin(pitch), math.cos(yaw), math.sin(yaw), math.cos(roll), math.sin(roll)
    return ((cp * cy, cy * sp * sr - sy * cr, -cy * sp * cr - sy * sr),
            (cp * sy, sy * sp * sr + cy * cr, -sy * sp * cr + cy * sr),
            (sp, -cp * sr, cp * cr))


def _rotate(matrix, point):
    return tuple(sum(matrix[row][column] * point[column] for column in range(3)) for row in range(3))


def _inverse_rotate(matrix, point):
    return tuple(sum(matrix[row][column] * point[row] for row in range(3)) for column in range(3))


def _add(a, b):
    return tuple(a[i] + b[i] for i in range(3))


def _subtract(a, b):
    return tuple(a[i] - b[i] for i in range(3))


def _distance(a, b):
    return math.sqrt(sum((a[i] - b[i]) ** 2 for i in range(3)))


def _dict(point):
    return dict(zip(("x", "y", "z"), point))


def validate_config(config=None):
    result = dict(DEFAULT_CONFIG)
    result.update(config or {})
    for key in ("configured_hz", "range_m", "min_range_m", "horizontal_fov_deg", "mount_margin_m"):
        result[key] = _finite(result[key])
    if not 0 < result["configured_hz"] <= 20:
        raise ValueError("Proximity configured_hz must be greater than zero and at most 20")
    if not 0.0 < result["min_range_m"] < result["range_m"] <= 5.0:
        raise ValueError("Proximity range must satisfy 0 < min_range_m < range_m <= 5")
    if not 0 < result["horizontal_fov_deg"] <= 60 or not .02 <= result["mount_margin_m"] <= .5:
        raise ValueError("Proximity FOV or mount margin is invalid")
    rays = result["rays_per_direction"]
    if isinstance(rays, bool) or not isinstance(rays, int) or rays < 3 or rays > 9 or rays % 2 != 1:
        raise ValueError("Proximity rays_per_direction must be an odd integer from 3 to 9")
    workers = result["parallel_workers"]
    if isinstance(workers, bool) or not isinstance(workers, int) or not 1 <= workers <= 6:
        raise ValueError("Proximity parallel_workers must be an integer from 1 to 6")
    return result


def _worker_launch(worker, arguments=()):
    """Launch the owning interpreter, not the Windows venv shim process."""
    interpreter = getattr(sys, "_base_executable", None) or sys.executable
    environment = os.environ.copy()
    library = sysconfig.get_paths()["purelib"]
    previous = environment.get("PYTHONPATH")
    environment["PYTHONPATH"] = library + (os.pathsep + previous if previous else "")
    environment["PYTHONUNBUFFERED"] = "1"
    return [interpreter, "-u", str(worker), *arguments], environment


def scan_proximity(world, ego, *, config=None, location_factory=None, is_current=lambda: True, executor=None):
    """One synchronous scan. The owning worker, never a request, calls this.

    Mounts are derived from the actual local bounding box and transformed by
    both box and ego full pose. The ray results are gathered over the scan;
    frame/time identify its start, not a claim of simultaneous native returns.
    """
    cfg = validate_config(config)
    if not is_current():
        raise SourceChanged("Proximity source was replaced before collection")
    if ego is None or world is None or not ego.is_alive:
        raise SourceChanged("Proximity has no live bound vehicle")
    project = getattr(world, "project_point", None)
    cast = getattr(world, "cast_ray", None)
    if not callable(project) and not callable(cast):
        raise RuntimeError("This CARLA build does not provide geometric ray queries")
    query = "project_point_camera_collision" if callable(project) else "cast_ray_overlap_fallback"
    snapshot = world.get_snapshot()
    vehicle_frame = snapshot.find(ego.id)
    if vehicle_frame is None:
        raise SourceChanged("Bound vehicle is absent from the world snapshot")
    transform = vehicle_frame.get_transform()
    origin, orientation = _xyz(transform.location), _rotation(transform.rotation)
    box = ego.bounding_box
    centre, extent, box_rotation = _xyz(box.location), _xyz(box.extent), _rotation(box.rotation)
    if min(extent) <= 0:
        raise ValueError("Vehicle bounding box must have positive extents")
    if location_factory is None:
        import carla
        location_factory = carla.Location

    def to_world(point):
        return _add(origin, _rotate(orientation, point))

    def inside_vehicle(point):
        ego_local = _inverse_rotate(orientation, _subtract(point, origin))
        box_local = _inverse_rotate(box_rotation, _subtract(ego_local, centre))
        return all(abs(box_local[i]) <= extent[i] + .005 for i in range(3))

    x, y = extent[0] + cfg["mount_margin_m"], extent[1] * .7
    placements = (("FL", (x, -y, 0), -30), ("FC", (x, 0, 0), 0), ("FR", (x, y, 0), 30),
                  ("RL", (-x, -y, 0), -150), ("RC", (-x, 0, 0), 180), ("RR", (-x, y, 0), 150))
    def scan_direction(placement):
        name, box_mount, yaw = placement
        ray_count, ignored_self_hits = 0, 0
        mount = _add(centre, _rotate(box_rotation, box_mount))
        world_mount = to_world(mount)
        mount_geometry = {"location": _dict(mount), "direction": _dict(_rotate(box_rotation,
                        (math.cos(math.radians(yaw)), math.sin(math.radians(yaw)), 0))),
                        "frame": "ego_local", "source": "actual_vehicle_bounding_box"}
        nearest, origin_overlap = None, False
        for index in range(cfg["rays_per_direction"]):
            if not is_current():
                raise SourceChanged("Proximity source changed during a scan")
            angle = yaw + cfg["horizontal_fov_deg"] * (index / (cfg["rays_per_direction"] - 1) - .5)
            direction = _rotate(orientation, _rotate(box_rotation,
                       (math.cos(math.radians(angle)), math.sin(math.radians(angle)), 0)))
            start = _add(world_mount, tuple(v * .01 for v in direction))
            end = _add(world_mount, tuple(v * cfg["range_m"] for v in direction))
            if callable(project):
                # CARLA's cast_ray uses an overlap channel, including trigger
                # volumes whose initial-overlap result is not a surface range.
                # project_point instead uses the blocking camera collision
                # channel and returns None for an actual no-hit query.
                hit = project(location_factory(**_dict(start)), location_factory(**_dict(direction)), cfg["range_m"] - .01)
                hits = [] if hit is None else [hit]
            else:
                hits = cast(location_factory(**_dict(start)), location_factory(**_dict(end)))
            ray_count += 1
            if hits is None:
                raise ValueError("CARLA ray query returned no result object")
            for hit in hits:
                point = _xyz(hit.location)
                if inside_vehicle(point):
                    ignored_self_hits += 1
                    continue
                if _distance(point, start) <= .002:
                    # A hit at the query origin is initial penetration. CARLA
                    # does not expose the blocking/overlap Actor identity here,
                    # so neither a distance nor a clear result is justified.
                    origin_overlap = True
                    continue
                distance = _distance(point, world_mount)
                projection = sum((point[i] - world_mount[i]) * direction[i] for i in range(3))
                perpendicular = math.sqrt(max(0, distance * distance - projection * projection))
                if projection < -.01 or distance > cfg["range_m"] + .01 or perpendicular > .03:
                    raise ValueError("CARLA ray returned a point outside the requested segment")
                item = (distance, str(getattr(hit, "label", "Unknown")).rsplit(".", 1)[-1])
                if nearest is None or distance < nearest[0]:
                    nearest = item
        reading = {"status": "clear", "distance_m": None, "max_range_m": cfg["range_m"],
                   "min_range_m": cfg["min_range_m"], "hit_label": None,
                   "ray_count": cfg["rays_per_direction"]}
        if origin_overlap:
            reading.update(status="origin_overlap", message="测距射线起点与碰撞几何重叠，距离不可用")
        elif nearest is not None:
            distance, label = nearest
            reading.update(status="below_min_range" if distance < cfg["min_range_m"] else "hit",
                           distance_m=round(distance, 4) if distance >= cfg["min_range_m"] else None,
                           hit_label=label)
        return name, reading, mount_geometry, ray_count, ignored_self_hits

    results = list(map(scan_direction, placements)) if executor is None else executor.map(scan_direction, placements)
    readings, mounts = {}, {}
    ray_count, ignored_self_hits = 0, 0
    for name, reading, mount_geometry, rays, self_hits in results:
        readings[name], mounts[name] = reading, mount_geometry
        ray_count += rays
        ignored_self_hits += self_hits
    if not is_current() or not ego.is_alive:
        raise SourceChanged("Proximity source changed before publication")
    timestamp = getattr(snapshot, "timestamp", None)
    simulation_time = getattr(timestamp, "elapsed_seconds", None)
    return {"frame": int(snapshot.frame),
            "measurement_time": _finite(simulation_time) if simulation_time is not None else None,
            "values": {"readings": readings, "mounts": mounts, "model_note": MODEL_NOTE,
                       "ray_count": ray_count, "ignored_self_hits": ignored_self_hits,
                       "query": query,
                       "query_reference": QUERY_REFERENCE,
                       "parallel_workers": executor.workers if executor is not None else 1,
                       "scan_synchronization": "asynchronous_ray_queries; frame marks scan start, not a synchronized tick"}}


class ProximitySensor:
    """Latest-only scans isolated from business-service native/GIL blocking.

    Default production queries run in a dedicated child process. Explicitly
    injected scan/location factories retain a thread-only deterministic test
    seam; production never imports or invokes CARLA queries in this process.
    """
    def __init__(self, *, config=None, clock=time.time, monotonic=time.monotonic,
                 location_factory=None, scan=None, host=None, port=None,
                 worker_command=None, worker_environment=None, process_timeout=8.0, rpc_timeout=2.0):
        self.config = validate_config(config)
        self._clock, self._monotonic = clock, monotonic
        self._location_factory, self._scan = location_factory, scan or scan_proximity
        self._process_mode = scan is None and location_factory is None
        self._host = host or os.environ.get("CARLA_HOST", "127.0.0.1")
        self._port = int(port or os.environ.get("CARLA_PORT", "2000"))
        self._process_timeout = max(.1, float(process_timeout))
        self._rpc_timeout = max(.1, float(rpc_timeout))
        default_command, default_environment = _worker_launch(
            Path(__file__).with_name("proximity_worker.py"))
        self._worker_command = list(worker_command) if worker_command is not None else default_command
        self._worker_environment = dict(worker_environment or default_environment)
        self._lock = threading.Lock()
        self._generation = 0
        self._binding = None
        self._sample = self._sample_at = None
        self._error = None
        self._arrivals = deque(maxlen=32)
        self._thread = None
        self._pool = None
        self._process = None
        self._reader = None
        self._process_token = None
        self._process_messages = queue.Queue(maxsize=1)
        self._stop = threading.Event()
        self._wake = threading.Event()
        self._enabled = self._in_flight = False

    def bind(self, world, ego):
        with self._lock:
            if self._binding is not None and self._binding[1] is world and self._binding[2] is ego:
                return self._binding[0]
            self._generation += 1
            token = (world.id, ego.id, self._generation) if world is not None and ego is not None else None
            self._binding = (token, world, ego) if token is not None else None
            self._sample = self._sample_at = self._error = None
            self._arrivals.clear()
            self._wake.set()
            return token

    def invalidate(self):
        return self.bind(None, None)

    def _current(self, token):
        with self._lock:
            return bool(self._enabled and self._binding is not None and self._binding[0] == token)

    def start(self):
        with self._lock:
            if ((self._thread is not None and self._thread.is_alive()) or
                    (self._pool is not None and self._pool.alive())):
                return False
            self._enabled = True
            self._stop = threading.Event()
            self._pool = None if self._process_mode else BoundedRayPool(self.config["parallel_workers"])
            target = self._run_process if self._process_mode else self._run
            self._thread = threading.Thread(target=target, args=(self._stop, self._pool),
                                            name="carla-proximity-scanner", daemon=True)
            self._thread.start()
            return True

    def stop(self, join_timeout=.2):
        with self._lock:
            self._enabled = False
            self._generation += 1
            self._binding = None
            self._sample = self._sample_at = self._error = None
            self._arrivals.clear()
            self._stop.set()
            self._wake.set()
            thread = self._thread
            pool = self._pool
            process = self._process
        if process is not None and process.poll() is None:
            try:
                process.terminate()
            except OSError:
                pass
        if pool is not None:
            pool.close(join_timeout=0)
        if thread is not None and thread is not threading.current_thread():
            thread.join(max(0, join_timeout))
        process_stopped = process is None or process.poll() is not None
        return ((thread is None or not thread.is_alive()) and
                (pool is None or not pool.alive()) and process_stopped)

    def _close_process(self):
        with self._lock:
            process, reader = self._process, self._reader
        if process is not None:
            if process.poll() is None:
                process.terminate()
                try:
                    process.wait(timeout=.5)
                except subprocess.TimeoutExpired:
                    process.kill()
                    process.wait(timeout=.5)
            for stream in (process.stdin, process.stdout):
                if stream is not None:
                    stream.close()
        if reader is not None and reader is not threading.current_thread():
            reader.join(timeout=.5)
        with self._lock:
            if self._process is process:
                self._process = self._reader = self._process_token = None
        while True:
            try:
                self._process_messages.get_nowait()
            except queue.Empty:
                break

    def _read_process(self, process, token):
        try:
            while True:
                line = process.stdout.readline(131073)
                if not line:
                    break
                if len(line) > 131072:
                    raise ValueError("Proximity worker response exceeds 128 KiB")
                if not line.startswith("AWPROX "):
                    continue  # Native library informational output is not IPC.
                message = json.loads(line[7:])
                if not isinstance(message, dict) or message.get("token") != list(token):
                    raise ValueError("Proximity worker response source does not match")
                try:
                    self._process_messages.put_nowait(message)
                except queue.Full:
                    self._process_messages.get_nowait()
                    self._process_messages.put_nowait(message)
        except Exception as exc:
            try:
                self._process_messages.put_nowait({"error": str(exc), "token": list(token)})
            except queue.Full:
                pass

    def _launch_process(self, binding):
        token, _world, ego = binding
        creationflags = subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0
        process = subprocess.Popen(self._worker_command, env=self._worker_environment,
            stdin=subprocess.PIPE, stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL, text=True, encoding="utf-8", errors="strict", bufsize=1,
            creationflags=creationflags)
        reader = threading.Thread(target=self._read_process, args=(process, token), daemon=True,
                                  name="carla-proximity-ipc")
        with self._lock:
            self._process, self._reader, self._process_token = process, reader, token
        reader.start()
        request = {"type": "bind", "token": list(token), "host": self._host, "port": self._port,
                   "parent_pid": os.getpid(),
                   "world_id": token[0], "ego_id": token[1], "ego_type": getattr(ego, "type_id", None),
                   "config": self.config, "rpc_timeout": self._rpc_timeout}
        process.stdin.write(json.dumps(request, allow_nan=False) + "\n")
        process.stdin.flush()
        return process

    def _await_process(self, process, token, stop):
        deadline = time.monotonic() + self._process_timeout
        while time.monotonic() < deadline:
            if stop.is_set() or not self._current(token):
                raise SourceChanged("Proximity source changed while child was collecting")
            try:
                message = self._process_messages.get(timeout=.02)
            except queue.Empty:
                if process.poll() is not None:
                    raise RuntimeError("Proximity worker exited before returning its scan")
                continue
            if message.get("token") != list(token):
                continue
            if message.get("error"):
                raise RuntimeError(message["error"])
            return message
        raise TimeoutError("Proximity worker scan exceeded its process deadline")

    def _run_process(self, stop, _pool):
        period = 1.0 / self.config["configured_hz"]
        try:
            while not stop.is_set():
                with self._lock:
                    binding = self._binding
                if binding is None:
                    self._close_process()
                    self._wake.wait(.1); self._wake.clear()
                    continue
                token = binding[0]
                started = self._monotonic()
                try:
                    if self._process is None or self._process_token != token:
                        self._close_process()
                        process = self._launch_process(binding)
                        ready = self._await_process(process, token, stop)
                        if ready.get("type") != "ready":
                            raise ValueError("Proximity worker did not acknowledge the bound session")
                        if ready.get("pid") != process.pid:
                            raise ValueError("Proximity worker PID differs from the owned process; a launcher shim is not supported")
                    process = self._process
                    if not self._current(token):
                        raise SourceChanged("Proximity binding changed before scan request")
                    with self._lock:
                        self._in_flight = True
                    process.stdin.write(json.dumps({"type": "scan", "token": list(token)}) + "\n")
                    process.stdin.flush()
                    message = self._await_process(process, token, stop)
                    if message.get("type") != "sample" or not isinstance(message.get("sample"), dict):
                        raise ValueError("Proximity worker returned an invalid scan")
                    sample = message["sample"]
                    if not isinstance(sample.get("values"), dict):
                        raise ValueError("Proximity worker sample values are missing")
                    sample["values"]["execution_isolation"] = "subprocess"
                    sample["values"]["worker_pid"] = process.pid
                    completed = self._monotonic()
                    duration_seconds = max(0., float(sample["values"].get("scan_duration_ms", 0))) / 1000
                    sample.setdefault("received_at", self._clock() - duration_seconds)
                    sample_started = completed - duration_seconds
                    with self._lock:
                        self._in_flight = False
                        if self._enabled and self._binding is not None and self._binding[0] == token:
                            self._error = None
                            self._arrivals.append(completed)
                            while len(self._arrivals) > 2 and self._arrivals[0] < completed - 5:
                                self._arrivals.popleft()
                            span = self._arrivals[-1] - self._arrivals[0]
                            sample["measured_hz"] = round((len(self._arrivals) - 1) / span, 2) if len(self._arrivals) > 1 and span > 0 else None
                            self._sample, self._sample_at = sample, sample_started
                except Exception as exc:
                    with self._lock:
                        self._in_flight = False
                        if self._binding is not None and self._binding[0] == token:
                            self._sample = self._sample_at = None
                            self._error = str(exc)
                            self._arrivals.clear()
                    self._close_process()
                    if stop.is_set():
                        break
                    if self._current(token):
                        stop.wait(.5)
                stop.wait(max(.01, period - (self._monotonic() - started)))
        finally:
            self._close_process()

    def _run(self, stop, pool):
        try:
            self._collect(stop, pool)
        finally:
            pool.close(join_timeout=.1)

    def _collect(self, stop, pool):
        period = 1.0 / self.config["configured_hz"]
        while not stop.is_set():
            with self._lock:
                binding = self._binding
                if binding is not None:
                    self._in_flight = True
            if binding is None:
                self._wake.wait(.25); self._wake.clear()
                continue
            token, world, ego = binding
            started = self._monotonic()
            try:
                sample = self._scan(world, ego, config=self.config,
                    location_factory=self._location_factory, is_current=lambda: self._current(token), executor=pool)
                elapsed = max(0, self._monotonic() - started)
                sample["values"]["scan_duration_ms"] = round(elapsed * 1000, 2)
                sample["received_at"] = self._clock()
                error = None
            except Exception as exc:
                sample, error = None, str(exc)
            completed = self._monotonic()
            with self._lock:
                self._in_flight = False
                if self._enabled and self._binding is not None and self._binding[0] == token:
                    self._error = error
                    if sample is None:
                        self._sample = self._sample_at = None
                        self._arrivals.clear()
                    else:
                        self._arrivals.append(completed)
                        while len(self._arrivals) > 2 and self._arrivals[0] < completed - 5:
                            self._arrivals.popleft()
                        span = self._arrivals[-1] - self._arrivals[0]
                        sample["measured_hz"] = round((len(self._arrivals) - 1) / span, 2) if len(self._arrivals) > 1 and span > 0 else None
                        self._sample, self._sample_at = sample, completed
            stop.wait(max(.01, period - (completed - started)))

    def read(self, *, session_only=False):
        now = self._monotonic()
        with self._lock:
            binding, sample = self._binding, self._sample
            age = round(max(0, now - self._sample_at) * 1000, 1) if self._sample_at is not None else None
            token = binding[0] if binding is not None else None
            period_ms = 1000 / self.config["configured_hz"]
            delay_after_ms = max(500, 3 * period_ms)
            stale_after_ms = max(1500, 10 * period_ms)
            state = ("disabled" if not self._enabled else "not_connected" if binding is None else
                     "fault" if self._error else "waiting" if sample is None else
                     "stale" if age >= stale_after_ms else "delayed" if age >= delay_after_ms else "live")
            result = {"status": state, "source": SOURCE if token else None,
                "sensor_id": None, "parent_id": token[1] if token else None,
                "source_identity": {"world_id": token[0], "parent_id": token[1], "generation": token[2]} if token else None,
                "received_at": None, "age_ms": round(age, 1) if age is not None else None,
                "frame": None, "measurement_time": None, "measured_hz": None,
                "config": {**self.config, "model": MODEL,
                    "query": ("isolated_child_readonly_query" if self._process_mode else
                        "project_point_camera_collision" if binding is not None and callable(getattr(binding[1], "project_point", None)) else "cast_ray_overlap_fallback")}, "values": {},
                "message": self._error if self._error else MODEL_NOTE,
                "expected_period_ms": period_ms, "delay_after_ms": delay_after_ms,
                "stale_after_ms": stale_after_ms,
                "in_flight": self._in_flight}
            if self._process_mode:
                result["execution_isolation"] = "subprocess"
                result["worker_pid"] = self._process.pid if self._process is not None and self._process.poll() is None else None
            if sample is not None and state in {"live", "delayed", "stale"}:
                if session_only:
                    result["frame"] = sample.get("frame")
                else:
                    result.update(deepcopy(sample))
                duration = sample["values"].get("scan_duration_ms", 0)
                if duration > delay_after_ms:
                    if result["status"] == "live":
                        result["status"] = "delayed"
                    result["message"] = MODEL_NOTE + f"；本轮扫描耗时 {duration:.0f} ms，超过配置更新预算"
            return result
