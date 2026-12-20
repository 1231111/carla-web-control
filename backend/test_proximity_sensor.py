"""Deterministic geometry and lifecycle tests; no live CARLA operations."""
from __future__ import annotations

import math
import os
from pathlib import Path
import sys
import threading
import time
from types import SimpleNamespace as NS
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent))
from infrastructure.carla.proximity_sensor import (
    BoundedRayPool, DEFAULT_CONFIG, DIRECTIONS, MODEL, SOURCE, ProximitySensor, SourceChanged, _worker_launch,
    scan_proximity, validate_config,
)
from infrastructure.carla import proximity_worker


def xyz(x=0, y=0, z=0):
    return NS(x=x, y=y, z=z)


def rotation(pitch=0, yaw=0, roll=0):
    return NS(pitch=pitch, yaw=yaw, roll=roll)


class World:
    id = 123
    def __init__(self, ray=lambda start, end: [], *, transform=None, ego_id=26):
        self.calls = []
        self.ray = ray
        self.transform = transform or NS(location=xyz(), rotation=rotation())
        self.ego_id = ego_id
    def get_snapshot(self):
        return NS(frame=77, timestamp=NS(elapsed_seconds=3.85),
                  find=lambda actor_id: NS(get_transform=lambda: self.transform) if actor_id == self.ego_id else None)
    def cast_ray(self, start, end):
        self.calls.append((start, end))
        return self.ray(start, end)


def ego():
    return NS(id=26, is_alive=True, bounding_box=NS(location=xyz(.1, -.05, .75),
              extent=xyz(2, 1, .75), rotation=rotation()))


def hit_along(start, end, distance_from_mount, label="CityObjectLabel.Walls"):
    length = math.dist((start.x, start.y, start.z), (end.x, end.y, end.z))
    # The producer offsets the query start by 1 cm beyond its true mount.
    scale = (distance_from_mount - .01) / length
    return NS(location=xyz(start.x + (end.x - start.x) * scale,
                           start.y + (end.y - start.y) * scale,
                           start.z + (end.z - start.z) * scale), label=label)


def wait_for(predicate, timeout=1):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if predicate():
            return
        time.sleep(.002)
    raise AssertionError("Timed out waiting for bounded proximity worker")


class ProximityGeometryTests(unittest.TestCase):
    def test_six_mounts_are_actual_box_relative_and_clear_is_not_zero(self):
        world, vehicle = World(), ego()
        result = scan_proximity(world, vehicle, location_factory=xyz)
        self.assertEqual(tuple(result["values"]["readings"]), DIRECTIONS)
        self.assertEqual(result["frame"], 77)
        self.assertEqual(result["measurement_time"], 3.85)
        self.assertEqual(len(world.calls), 18)
        self.assertEqual(result["values"]["ray_count"], 18)
        for reading in result["values"]["readings"].values():
            self.assertEqual(reading["status"], "clear")
            self.assertIsNone(reading["distance_m"])
            self.assertEqual(reading["max_range_m"], 5)
        mount = result["values"]["mounts"]["FC"]
        self.assertEqual(mount["source"], "actual_vehicle_bounding_box")
        self.assertAlmostEqual(mount["location"]["x"], 2.2)
        self.assertAlmostEqual(mount["location"]["y"], -.05)
        self.assertAlmostEqual(mount["location"]["z"], .75)
        self.assertIn("非超声波声学物理仿真", result["values"]["model_note"])

    def test_nearest_surface_hit_across_three_rays_retains_real_distance(self):
        distances = iter([2.5, 1.25, 3.0] * 6)
        world = World(lambda start, end: [hit_along(start, end, next(distances))])
        result = scan_proximity(world, ego(), location_factory=xyz)
        for value in result["values"]["readings"].values():
            self.assertEqual(value["status"], "hit")
            self.assertEqual(value["distance_m"], 1.25)
            self.assertEqual(value["hit_label"], "Walls")

    def test_below_min_range_is_explicit_instead_of_clear_or_zero(self):
        world = World(lambda start, end: [hit_along(start, end, .1)])
        result = scan_proximity(world, ego(), location_factory=xyz)
        for value in result["values"]["readings"].values():
            self.assertEqual(value["status"], "below_min_range")
            self.assertIsNone(value["distance_m"])
            self.assertEqual(value["min_range_m"], .2)

    def test_origin_overlap_never_becomes_a_fake_obstacle_or_clear(self):
        world = World(lambda start, end: [NS(location=start, label="NONE")])
        result = scan_proximity(world, ego(), location_factory=xyz)
        for reading in result["values"]["readings"].values():
            self.assertEqual(reading["status"], "origin_overlap")
            self.assertIsNone(reading["distance_m"])
            self.assertIn("距离不可用", reading["message"])

    def test_blocking_projection_is_preferred_over_trigger_overlap_channel(self):
        world = World(lambda start, end: self.fail("Overlap cast must not run when blocking projection is available"))
        queries = []
        def project(start, direction, distance):
            queries.append((start, direction, distance))
            return None
        world.project_point = project
        result = scan_proximity(world, ego(), location_factory=xyz)
        self.assertEqual(len(queries), 18)
        self.assertEqual(result["values"]["query"], "project_point_camera_collision")
        self.assertTrue(all(item["status"] == "clear" for item in result["values"]["readings"].values()))

    def test_projection_surface_hit_uses_distance_from_mount_not_shifted_start(self):
        world = World()
        def project(start, direction, distance):
            return NS(location=xyz(start.x + direction.x * 1.49, start.y + direction.y * 1.49,
                                   start.z + direction.z * 1.49), label="Walls")
        world.project_point = project
        result = scan_proximity(world, ego(), location_factory=xyz)
        self.assertTrue(all(item["distance_m"] == 1.5 for item in result["values"]["readings"].values()))

    def test_ego_transform_matches_independent_carla_rotation_basis(self):
        # Forward of yaw90/pitch30 is (0,cos30,sin30); a roll rotates local Y/Z.
        world = World(transform=NS(location=xyz(10, -20, 2), rotation=rotation(30, 90, 20)))
        vehicle = ego()
        result = scan_proximity(world, vehicle, location_factory=xyz)
        # FC centre ray is index4; its endpoints differ along full ego forward.
        start, end = world.calls[4]
        delta = (end.x - start.x, end.y - start.y, end.z - start.z)
        self.assertAlmostEqual(delta[0], 0, places=6)
        self.assertAlmostEqual(delta[1] / 4.99, math.cos(math.radians(30)), places=6)
        self.assertAlmostEqual(delta[2] / 4.99, .5, places=6)
        # No world-origin or fixed-heading approximation was substituted.
        self.assertGreater(start.x, 9)
        self.assertLess(start.y, -17)
        self.assertGreater(start.z, 3)
        self.assertEqual(result["values"]["mounts"]["FC"]["frame"], "ego_local")

    def test_actual_box_rotation_also_rotates_mount_and_rays(self):
        vehicle = ego(); vehicle.bounding_box.rotation = rotation(yaw=90)
        world = World()
        result = scan_proximity(world, vehicle, location_factory=xyz)
        mount = result["values"]["mounts"]["FC"]["location"]
        self.assertAlmostEqual(mount["x"], .1)
        self.assertAlmostEqual(mount["y"], 2.05)
        start, end = world.calls[4]
        self.assertAlmostEqual(end.x - start.x, 0, places=6)
        self.assertAlmostEqual(end.y - start.y, 4.99, places=6)

    def test_self_intersections_are_excluded_before_nearest_surface_selection(self):
        world = World(lambda start, end: [NS(location=xyz(.1, -.05, .75), label="Vehicles"),
                                          hit_along(start, end, 2)])
        result = scan_proximity(world, ego(), location_factory=xyz)
        self.assertEqual(result["values"]["ignored_self_hits"], 18)
        self.assertTrue(all(row["distance_m"] == 2 for row in result["values"]["readings"].values()))

    def test_invalid_hits_never_silently_become_clear(self):
        for point in (xyz(float('nan'), 0, 0), xyz(999, 999, 999)):
            with self.subTest(point=point), self.assertRaises(ValueError):
                scan_proximity(World(lambda _s, _e: [NS(location=point)]), ego(), location_factory=xyz)
        with self.assertRaises(ValueError):
            scan_proximity(World(lambda _s, _e: None), ego(), location_factory=xyz)

    def test_missing_or_changed_vehicle_aborts_without_publishing(self):
        with self.assertRaises(SourceChanged):
            scan_proximity(World(ego_id=999), ego(), location_factory=xyz)
        world = World()
        def current():
            return len(world.calls) < 2
        with self.assertRaises(SourceChanged):
            scan_proximity(world, ego(), location_factory=xyz, is_current=current)
        self.assertEqual(len(world.calls), 2)

    def test_configuration_is_bounded_and_requires_real_geometry_range(self):
        for config in ({"range_m": 0}, {"range_m": 100}, {"configured_hz": 0},
                       {"rays_per_direction": 2}, {"rays_per_direction": 4},
                       {"horizontal_fov_deg": float('inf')}, {"mount_margin_m": -1}):
            with self.subTest(config=config), self.assertRaises(ValueError):
                validate_config(config)


class ProximityWorkerTests(unittest.TestCase):
    def setUp(self):
        self.workers, self.gates = [], []
    def tearDown(self):
        for gate in self.gates: gate.set()
        for worker in self.workers: worker.stop(join_timeout=1)
    def worker(self, **kwargs):
        worker = ProximitySensor(**kwargs); self.workers.append(worker); return worker
    def gate(self):
        gate = threading.Event(); self.gates.append(gate); return gate

    def test_latest_measurement_has_source_identity_and_read_does_not_query_engine(self):
        world, vehicle = World(), ego()
        worker = self.worker(location_factory=xyz)
        token = worker.bind(world, vehicle)
        worker.start(); wait_for(lambda: worker.read()["status"] == "live")
        item = worker.read()
        count = len(world.calls)
        for _ in range(30): worker.read()
        self.assertEqual(len(world.calls), count)
        self.assertIsNone(item["sensor_id"], "geometric model must not invent a sensor Actor")
        self.assertEqual(item["parent_id"], 26)
        self.assertEqual(item["source"], SOURCE)
        self.assertEqual(item["config"]["model"], MODEL)
        self.assertEqual(item["source_identity"], {"world_id": token[0], "parent_id": token[1], "generation": token[2]})
        self.assertIn("scan_duration_ms", item["values"])
        item["values"]["readings"]["FC"]["status"] = "changed"
        self.assertEqual(worker.read()["values"]["readings"]["FC"]["status"], "clear")

    def test_rebind_during_scan_rejects_old_result_and_never_overlaps(self):
        entered, release = self.gate(), self.gate()
        active, peak, calls = [0], [0], []
        def scan(world, vehicle, **kwargs):
            active[0] += 1; peak[0] = max(peak[0], active[0]); calls.append(vehicle.id)
            if len(calls) == 1:
                entered.set(); release.wait()
            active[0] -= 1
            return {"frame": vehicle.id, "values": {"readings": {}}}
        worker = self.worker(scan=scan)
        first, second = ego(), ego(); second.id = 27
        worker.bind(World(), first); worker.start(); self.assertTrue(entered.wait(1))
        token = worker.bind(World(), second)
        self.assertEqual(worker.read()["status"], "waiting")
        for _ in range(30): self.assertFalse(worker.start())
        release.set(); wait_for(lambda: worker.read()["frame"] == 27)
        self.assertEqual(worker.read()["source_identity"]["generation"], token[2])
        self.assertEqual(peak[0], 1)
        self.assertEqual(calls[:2], [26, 27])

    def test_slow_scan_can_stop_without_spawning_replacement_threads(self):
        entered, release = self.gate(), self.gate()
        def scan(*args, **kwargs):
            entered.set(); release.wait()
            return {"frame": 1, "values": {}}
        worker = self.worker(scan=scan)
        worker.bind(World(), ego()); worker.start(); self.assertTrue(entered.wait(1))
        started = time.monotonic()
        self.assertFalse(worker.stop(join_timeout=.01))
        self.assertLess(time.monotonic() - started, .1)
        self.assertFalse(worker.start())
        self.assertEqual(worker.read()["values"], {})
        release.set(); wait_for(lambda: not worker._thread.is_alive())
        self.assertTrue(worker.start())
        self.assertEqual(worker.read()["status"], "not_connected")

    def test_collection_failure_clears_previous_values_and_can_recover(self):
        fail = [False]
        def scan(*args, **kwargs):
            if fail[0]: raise RuntimeError("engine ray query failed")
            return {"frame": 1, "values": {"readings": {"FC": {"status": "clear"}}}}
        worker = self.worker(scan=scan, config={"configured_hz": 20})
        worker.bind(World(), ego()); worker.start(); wait_for(lambda: worker.read()["status"] == "live")
        fail[0] = True; wait_for(lambda: worker.read()["status"] == "fault")
        self.assertEqual(worker.read()["values"], {})
        self.assertIn("engine ray query failed", worker.read()["message"])
        fail[0] = False; wait_for(lambda: worker.read()["status"] == "live")
        worker.invalidate()
        self.assertEqual(worker.read()["status"], "not_connected")
        self.assertEqual(worker.read()["values"], {})

    def test_age_and_actual_rate_never_claim_configured_frequency(self):
        clock = [10.0]
        calls = []
        def scan(*args, **kwargs):
            clock[0] += 1.0; calls.append(1)
            return {"frame": len(calls), "values": {"readings": {}}}
        worker = self.worker(scan=scan, monotonic=lambda: clock[0])
        worker.bind(World(), ego()); worker.start()
        wait_for(lambda: len(calls) >= 2)
        # A fake one-second scan cannot report the configured 5 Hz.
        self.assertLessEqual(worker.read()["measured_hz"], 1)
        self.assertEqual(worker.read()["config"]["configured_hz"], 5)
        worker._stop.set(); worker._thread.join(1)
        clock[0] += 2.1
        self.assertEqual(worker.read()["status"], "stale")

    def test_per_frequency_delayed_and_stopped_states_preserve_readings(self):
        clock = [10.0]
        worker = self.worker(monotonic=lambda: clock[0], scan=lambda *a, **kw: {"frame": 1, "values": {"readings": {"FC": {"status": "clear"}}}})
        worker.bind(World(), ego()); worker.start()
        wait_for(lambda: worker.read()["status"] == "live")
        worker._stop.set(); worker._thread.join(1)
        clock[0] = 10.6
        delayed = worker.read()
        self.assertEqual(delayed["status"], "delayed")
        self.assertEqual(delayed["delay_after_ms"], 600)
        self.assertEqual(delayed["stale_after_ms"], 2000)
        self.assertEqual(delayed["values"]["readings"]["FC"]["status"], "clear")
        clock[0] = 12
        self.assertEqual(worker.read()["status"], "stale")

    def test_slow_scan_is_delayed_even_when_just_received(self):
        clock = [10.0]
        def scan(*args, **kwargs):
            clock[0] += .8
            return {"frame": 19, "measurement_time": 2.5, "values": {"readings": {"FC": {"status": "clear"}}}}
        worker = self.worker(scan=scan, monotonic=lambda: clock[0])
        worker.bind(World(), ego()); worker.start()
        wait_for(lambda: worker.read()["status"] == "delayed")
        item = worker.read()
        self.assertEqual(item["age_ms"], 0)
        self.assertEqual(item["status"], "delayed")
        self.assertEqual(item["frame"], 19)
        self.assertEqual(item["measurement_time"], 2.5)
        self.assertGreaterEqual(item["values"]["scan_duration_ms"], 799)
        self.assertIn("超过配置更新预算", item["message"])
        self.assertEqual(item["config"]["configured_hz"], 5)

    def test_parallel_source_replacement_waits_for_old_native_calls_without_publishing_them(self):
        entered, release = self.gate(), self.gate()
        count, lock = [0], threading.Lock()
        world = World()
        def project(start, direction, distance):
            with lock:
                count[0] += 1
                if count[0] >= 6: entered.set()
            release.wait()
            return None
        world.project_point = project
        worker = self.worker(location_factory=xyz, config={"parallel_workers": 6})
        worker.bind(world, ego()); worker.start(); self.assertTrue(entered.wait(1))
        replacement = ego(); replacement.id = 27
        replacement_world = World(ego_id=27)
        worker.bind(replacement_world, replacement)
        self.assertEqual(worker.read()["status"], "waiting")
        self.assertEqual(worker.read()["values"], {})
        self.assertFalse(worker.start())
        release.set()
        wait_for(lambda: worker.read()["parent_id"] == 27 and worker.read()["status"] in {"live", "delayed"})
        self.assertEqual(worker.read()["parent_id"], 27)
        self.assertEqual(worker.read()["source_identity"]["parent_id"], 27)
        self.assertEqual(count[0], 6, "replaced scan must abort before its later beams")


class BoundedPoolTests(unittest.TestCase):
    def test_direction_parallelism_is_bounded_and_measurement_matches_serial(self):
        lock = threading.Lock()
        active, peak = [0], [0]
        def project(start, direction, distance):
            with lock:
                active[0] += 1; peak[0] = max(peak[0], active[0])
            time.sleep(.01)
            with lock: active[0] -= 1
            return None
        world = World(); world.project_point = project
        serial = scan_proximity(world, ego(), location_factory=xyz)
        with BoundedRayPool(6) as pool:
            parallel = scan_proximity(world, ego(), location_factory=xyz, executor=pool)
        self.assertEqual(parallel["values"]["readings"], serial["values"]["readings"])
        self.assertEqual(parallel["values"]["mounts"], serial["values"]["mounts"])
        self.assertEqual(parallel["values"]["parallel_workers"], 6)
        self.assertGreater(peak[0], 1)
        self.assertLessEqual(peak[0], 6)
        self.assertFalse(pool.alive())

    def test_error_waits_for_all_native_queries_and_rejects_overlapping_batch(self):
        gate, entered = threading.Event(), threading.Event()
        pool = BoundedRayPool(6)
        errors = []
        def callback(index):
            if index == 0: raise ValueError("one direction failed")
            entered.set(); gate.wait(); return index
        def run():
            try: pool.map(callback, range(6))
            except Exception as exc: errors.append(str(exc))
        thread = threading.Thread(target=run, daemon=True); thread.start()
        try:
            self.assertTrue(entered.wait(1))
            with self.assertRaises(RuntimeError): pool.map(lambda value: value, range(6))
            self.assertTrue(thread.is_alive(), "first error cannot release a scan while native work continues")
            gate.set(); thread.join(1)
            self.assertEqual(errors, ["one direction failed"])
            self.assertEqual(pool.map(lambda value: value, range(6)), list(range(6)))
        finally:
            gate.set(); thread.join(1); pool.close(1)


class ProximityProcessIsolationTests(unittest.TestCase):
    def setUp(self):
        self.workers = []
        self.worker_script = Path(__file__).resolve().parents[1] / "services/simulation-service/infrastructure/carla/proximity_worker.py"

    def tearDown(self):
        for worker in self.workers:
            worker.stop(join_timeout=1)

    def make_worker(self, **kwargs):
        command, environment = _worker_launch(self.worker_script, ["--fixture"])
        worker = ProximitySensor(worker_command=command, worker_environment=environment, **kwargs)
        self.workers.append(worker)
        return worker

    def bind(self, worker, world_id=123, ego_id=26):
        world = NS(id=world_id)
        vehicle = NS(id=ego_id, type_id="vehicle.test")
        return worker.bind(world, vehicle)

    def test_carla_search_paths_match_backend_root_without_connecting(self):
        observed = []
        def resolve(pattern):
            observed.append(pattern)
            return [pattern.replace("*", "1.0-cp312")]
        with patch.dict(os.environ, {"CARLA_ROOT": r"D:\Test CARLA"}), \
                patch.object(proximity_worker.glob, "glob", side_effect=resolve):
            paths = proximity_worker.carla_api_candidates()
        self.assertEqual(len(paths), 2)
        self.assertTrue(paths[0].endswith(r"PythonAPI\carla\dist\carla-1.0-cp312.egg"))
        self.assertTrue(paths[1].endswith(r"PythonAPI\carla\dist\carla-1.0-cp312.whl"))
        self.assertEqual(len(observed), 2)

    def test_worker_launcher_uses_base_runtime_and_exposes_venv_site_packages(self):
        command, environment = _worker_launch(self.worker_script, ["--fixture"])
        self.assertEqual(command[0], getattr(sys, "_base_executable", None) or sys.executable)
        self.assertIn("site-packages", environment["PYTHONPATH"])
        self.assertEqual(command[-1], "--fixture")

    def test_cpu_bound_child_does_not_block_parent_latest_only_reads(self):
        with patch.dict(os.environ, {"PROXIMITY_FIXTURE_BLOCK_SECONDS": ".65"}):
            worker = self.make_worker()
            token = self.bind(worker)
            self.assertTrue(worker.start())
            self.assertFalse(worker.start(), "one source must have only one subprocess supervisor")
            wait_for(lambda: worker._process is not None and worker._in_flight)
            child = worker._process
            pings = 0
            deadline = time.monotonic() + .4
            while time.monotonic() < deadline:
                worker.read()
                pings += 1
                time.sleep(.002)
            self.assertGreater(pings, 50)
            deadline = time.monotonic() + 2
            while time.monotonic() < deadline and worker.read()["status"] not in {"live", "delayed", "fault"}:
                time.sleep(.01)
            self.assertIn(worker.read()["status"], {"live", "delayed"},
                f"Isolated worker failed: {worker.read()}, child poll={child.poll()}, "
                f"thread={worker._thread.is_alive()}, inflight={worker._in_flight}, "
                f"queued={worker._process_messages.qsize()}")
            item = worker.read()
            self.assertTrue(item["values"].get("fixture"))
            self.assertEqual(item["source_identity"]["generation"], token[2])
            self.assertEqual(item["execution_isolation"], "subprocess")
            self.assertNotEqual(item["worker_pid"], os.getpid())
            self.assertEqual(item["values"]["worker_pid"], child.pid)
            self.assertEqual(item["values"]["readings"]["FC"]["status"], "clear")
            self.assertGreaterEqual(item["age_ms"], item["values"]["scan_duration_ms"] - 1)
            self.assertLessEqual(child.pid, 0xFFFFFFFF)
            self.assertEqual(Path(child.args[0]), Path(getattr(sys, "_base_executable", None) or sys.executable))

    def test_source_switch_terminates_old_child_before_publishing_new_generation(self):
        with patch.dict(os.environ, {"PROXIMITY_FIXTURE_BLOCK_SECONDS": ".55"}):
            worker = self.make_worker()
            self.bind(worker)
            worker.start()
            wait_for(lambda: worker._process is not None and worker._in_flight and
                     worker.read()["worker_pid"] is not None)
            old_process = worker._process
            self.assertEqual(worker.read()["status"], "waiting")
            new_token = self.bind(worker, world_id=456, ego_id=27)
            wait_for(lambda: worker.read()["status"] == "live" and
                     worker.read()["source_identity"]["generation"] == new_token[2], timeout=3)
            wait_for(lambda: old_process.poll() is not None)
            self.assertNotEqual(worker._process.pid, old_process.pid)
            self.assertEqual(worker.read()["parent_id"], 27)

    def test_process_deadline_kills_blocked_child_and_clears_measurement(self):
        with patch.dict(os.environ, {"PROXIMITY_FIXTURE_BLOCK_SECONDS": "1.2"}):
            worker = self.make_worker(process_timeout=.5)
            self.bind(worker)
            worker.start()
            wait_for(lambda: worker._in_flight, timeout=2)
            wait_for(lambda: worker.read()["status"] == "fault", timeout=2)
            self.assertIn("deadline", worker.read()["message"])
            wait_for(lambda: worker._process is None, timeout=1)
            self.assertEqual(worker.read()["values"], {})
            self.assertTrue(worker.stop(join_timeout=1))

    def test_stop_terminates_active_worker_and_joins_ipc_reader(self):
        with patch.dict(os.environ, {"PROXIMITY_FIXTURE_BLOCK_SECONDS": "2"}):
            worker = self.make_worker()
            self.bind(worker)
            worker.start()
            wait_for(lambda: worker._process is not None and worker._in_flight and
                     worker.read()["worker_pid"] is not None)
            child, reader = worker._process, worker._reader
            self.assertEqual(Path(child.args[0]), Path(getattr(sys, "_base_executable", None) or sys.executable))
            self.assertEqual(worker.read()["worker_pid"], child.pid)
            self.assertTrue(worker.stop(join_timeout=1))
            child.wait(timeout=1)
            self.assertIsNotNone(child.poll())
            self.assertFalse(reader.is_alive())
            self.assertIsNone(worker._process)

    def test_two_second_scan_is_stale_from_scan_start_not_falsely_live(self):
        with patch.dict(os.environ, {"PROXIMITY_FIXTURE_BLOCK_SECONDS": "2.1"}):
            worker = self.make_worker()
            self.bind(worker)
            worker.start()
            wait_for(lambda: worker.read()["status"] in {"stale", "fault"}, timeout=4)
            item = worker.read()
            self.assertEqual(item["status"], "stale", item)
            self.assertGreaterEqual(item["age_ms"], item["stale_after_ms"])
            self.assertGreater(item["values"]["scan_duration_ms"], 2000)
            self.assertIn("扫描耗时", item["message"])
            self.assertTrue(worker.stop(join_timeout=1))

    def test_close_cancels_unstarted_jobs_and_does_not_spawn_extra_workers(self):
        gate, entered = threading.Event(), threading.Event()
        pool = BoundedRayPool(1)
        calls, errors = [], []
        def callback(value):
            calls.append(value); entered.set(); gate.wait(); return value
        def run():
            try: pool.map(callback, range(6))
            except Exception as exc: errors.append(str(exc))
        thread = threading.Thread(target=run, daemon=True); thread.start()
        try:
            self.assertTrue(entered.wait(1))
            self.assertFalse(pool.close(join_timeout=.01))
            self.assertEqual(len(pool._threads), 1)
            self.assertEqual(calls, [0])
            self.assertTrue(thread.is_alive())
            gate.set(); thread.join(1)
            self.assertFalse(thread.is_alive())
            self.assertTrue(errors)
            wait_for(lambda: not pool.alive())
            with self.assertRaises(SourceChanged): pool.map(lambda value: value, range(1))
        finally:
            gate.set(); thread.join(1); pool.close(1)


if __name__ == '__main__':
    unittest.main()
