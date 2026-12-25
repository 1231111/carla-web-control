"""Engine-free tests: blocked native calls must not block HTTP/WS readers."""
from __future__ import annotations

import asyncio
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import sys
import threading
import time
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from infrastructure.carla.realtime_snapshot_cache import LatestSnapshotCache
from interfaces.websocket import realtime_gateway as gateway
from fastapi import WebSocketDisconnect


def until(predicate, timeout=1.0):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if predicate():
            return
        time.sleep(.002)
    raise AssertionError("timed out waiting for test condition")


class SnapshotCacheTests(unittest.TestCase):
    def setUp(self):
        self.caches, self.gates = [], []

    def tearDown(self):
        for gate in self.gates:
            gate.set()
        for cache in self.caches:
            cache.stop(join_timeout=1)

    def cache(self, collect, **kwargs):
        cache = LatestSnapshotCache(collect, **kwargs)
        self.caches.append(cache)
        return cache

    def gate(self):
        gate = threading.Event()
        self.gates.append(gate)
        return gate

    def test_waiting_is_unknown_and_blocked_collector_does_not_block_readers(self):
        entered, release = self.gate(), self.gate()
        calls = []
        def collect():
            calls.append(1); entered.set(); release.wait()
            return {"connected": True, "frame_id": 8}
        cache = self.cache(collect)
        self.assertTrue(cache.start())
        self.assertTrue(entered.wait(1))
        started = time.monotonic()
        with ThreadPoolExecutor(max_workers=12) as readers:
            snapshots = list(readers.map(lambda _: cache.read(), range(100)))
        self.assertLess(time.monotonic() - started, .5)
        self.assertTrue(all(item["connected"] is None for item in snapshots))
        self.assertTrue(all(item["status_freshness"]["state"] == "waiting" for item in snapshots))
        for _ in range(20):
            self.assertFalse(cache.start())
        self.assertEqual(len(calls), 1)

    def test_one_collection_is_shared_and_readers_cannot_mutate_it(self):
        source = {"connected": True, "frame_id": 9, "platform": {"events": [{"message": "real fixture"}]}}
        cache = self.cache(lambda: source, interval=60)
        cache.start(); until(lambda: cache.read()["status_freshness"]["sequence"] == 1)
        item = cache.read(); item["platform"]["events"][0]["message"] = "changed"
        source["platform"]["events"][0]["message"] = "source changed"
        self.assertEqual(cache.read()["platform"]["events"][0]["message"], "real fixture")
        self.assertEqual(cache.read()["status_freshness"]["sequence"], 1)

    def test_vehicle_fast_read_does_not_copy_heavy_fields_or_read_telemetry(self):
        class HeavyField:
            def __deepcopy__(self, _memo):
                raise AssertionError("fast vehicle read copied a heavy world field")
        calls = []
        def collect():
            calls.append(1)
            return {"connected": True, "frame_id": 17, "simulation_time": 12.5,
                    "ego": {"id": 26, "speed_kmh": 31, "rotation": {"yaw": 18}}}
        def telemetry():
            self.fail("vehicle fast read must not run the sensor telemetry overlay")
        cache = self.cache(collect, interval=60, read_telemetry=telemetry)
        cache.start(); until(lambda: cache.read_vehicle()["status_freshness"]["sequence"] == 1)
        with cache._lock:
            for key in ("platform", "actors", "sensor_telemetry", "connection_health"):
                cache._snapshot[key] = HeavyField()
        for _ in range(100):
            item = cache.read_vehicle()
        self.assertEqual(set(item), {"ego", "connected", "frame_id", "simulation_time",
                                     "status_freshness", "connection_observation"})
        self.assertEqual(item["frame_id"], 17)
        self.assertEqual(item["simulation_time"], 12.5)
        self.assertEqual(item["ego"]["rotation"]["yaw"], 18)
        item["ego"]["rotation"]["yaw"] = 99
        self.assertEqual(cache.read_vehicle()["ego"]["rotation"]["yaw"], 18)
        self.assertEqual(calls, [1], "fast reads must reuse the existing world collection")

    def test_vehicle_fast_read_keeps_capture_time_and_original_three_second_expiry(self):
        clock, wall = [10.0], [100.0]
        def collect():
            clock[0] = 10.4
            return {"connected": True, "ego": {"id": 26}, "frame_id": 9, "simulation_time": 8}
        cache = self.cache(collect, interval=60, monotonic=lambda: clock[0], clock=lambda: wall[0])
        cache.start(); until(lambda: cache.read_vehicle()["status_freshness"]["sequence"] == 1)
        captured, completed = cache._captured, cache._completed
        first = cache.read_vehicle()["status_freshness"]
        self.assertEqual(first["age_ms"], 400)
        self.assertEqual(first["collection_ms"], 400)
        self.assertEqual(first["updated_at"], 100)
        clock[0], wall[0] = 12.999, 900.0
        for _ in range(20):
            self.assertEqual(cache.read_vehicle()["status_freshness"]["state"], "live")
        clock[0] = 13.0
        item = cache.read_vehicle()
        self.assertEqual(item["status_freshness"]["state"], "stale")
        self.assertEqual(item["status_freshness"]["age_ms"], 3000)
        self.assertEqual(item["status_freshness"]["updated_at"], 100)
        self.assertEqual(item["status_freshness"]["sequence"], 1)
        self.assertEqual((cache._captured, cache._completed), (captured, completed))
        self.assertEqual(item["status_freshness"], cache.read()["status_freshness"])

    def test_vehicle_fast_read_waiting_invalidation_fault_and_stop_match_cache(self):
        entered, release = self.gate(), self.gate()
        calls = []
        def collect():
            calls.append(1)
            if len(calls) == 1:
                entered.set(); release.wait()
                return {"connected": True, "frame_id": 8, "ego": {"id": 26}}
            raise RuntimeError("vehicle world collection unavailable")
        cache = self.cache(collect, interval=.02)
        self.assertEqual(cache.read_vehicle()["status_freshness"]["state"], "stopped")
        cache.start(); self.assertTrue(entered.wait(1))
        waiting = cache.read_vehicle()
        self.assertEqual(waiting["status_freshness"]["state"], "waiting")
        self.assertIsNone(waiting["connected"])
        self.assertIsNone(waiting["ego"])
        self.assertTrue(waiting["status_freshness"]["in_flight"])
        release.set()
        until(lambda: cache.read_vehicle()["status_freshness"]["state"] == "fault")
        fault = cache.read_vehicle()
        self.assertEqual(fault["frame_id"], 8)
        self.assertIn("collection unavailable", fault["status_freshness"]["last_error"])
        self.assertEqual(fault["status_freshness"], cache.read()["status_freshness"])
        cache.stop(join_timeout=1)
        self.assertEqual(cache.read_vehicle()["status_freshness"]["state"], "stopped")
        cache.invalidate("world changed")
        item = cache.read_vehicle()
        self.assertIsNone(item["ego"])
        self.assertIsNone(item["frame_id"])
        self.assertEqual(item["status_freshness"]["message"], "world changed")

    def test_repeated_reads_age_sensor_data_without_fabricating_arrival_time(self):
        clock = [10.0]
        source = {"connected": True, "sensor_telemetry": {"received_at": 123,
            "sensors": {"camera": {"status": "live", "age_ms": 100, "received_at": 122.9}}},
            "connection_health": {"status": "healthy", "rpc_age_ms": 0,
                                  "frame_age_ms": 5000, "frame_progressing": True}}
        cache = self.cache(lambda: source, interval=60, monotonic=lambda: clock[0])
        cache.start(); until(lambda: cache.read()["status_freshness"]["sequence"] == 1)
        clock[0] = 13.1
        read = cache.read()
        self.assertEqual(read["status_freshness"]["state"], "stale")
        self.assertEqual(read["sensor_telemetry"]["received_at"], 123)
        self.assertEqual(read["sensor_telemetry"]["sensors"]["camera"]["age_ms"], 3200)
        self.assertEqual(read["sensor_telemetry"]["sensors"]["camera"]["status"], "stale")
        self.assertEqual(read["connection_health"]["observation_state"], "stale")
        self.assertEqual(read["connection_health"]["rpc_age_ms"], 3100)
        self.assertEqual(read["connection_health"]["frame_age_ms"], 8100)
        self.assertEqual(read["connection_health"]["status"], "stalled")
        self.assertFalse(read["connection_health"]["frame_progressing"])
        self.assertTrue(read["connected"], "last observation is preserved without initiating reconnect")
        self.assertEqual(source["sensor_telemetry"]["sensors"]["camera"]["age_ms"], 100)
        self.assertEqual(cache.read()["sensor_telemetry"]["sensors"]["camera"]["age_ms"], 3200)

    def test_slow_collection_is_already_stale_when_it_completes(self):
        clock = [20.0]
        def collect():
            clock[0] = 25.0
            return {"connected": True, "frame_id": 3}
        cache = self.cache(collect, interval=60, monotonic=lambda: clock[0])
        cache.start(); until(lambda: cache.read()["status_freshness"]["sequence"] == 1)
        result = cache.read()
        self.assertEqual(result["status_freshness"]["state"], "stale")
        self.assertEqual(result["status_freshness"]["collection_ms"], 5000)

    def test_latest_callback_summary_is_independent_of_slow_world_cache(self):
        clock = [10.0]
        arrival = [10.0]
        sensor_frame = [11]
        def telemetry():
            age = (clock[0] - arrival[0]) * 1000
            return {"received_at": 100 + clock[0], "sensors": {
                "camera": {"status": "live" if age < 3000 else "stale", "age_ms": age,
                           "received_at": 100 + arrival[0], "frame": sensor_frame[0]},
                "radar": {"status": "disabled", "values": {}},
                "ultrasonic": {"status": "not_connected", "values": {}}}}
        cache = self.cache(lambda: {"connected": True, "frame_id": 7,
            "sensor_telemetry": telemetry(), "connection_health": {"sensors": {}}},
            interval=60, monotonic=lambda: clock[0], read_telemetry=telemetry)
        cache.start(); until(lambda: cache.read()["status_freshness"]["sequence"] == 1)
        clock[0], arrival[0], sensor_frame[0] = 15.0, 14.9, 99
        current = cache.read()
        self.assertEqual(current["status_freshness"]["state"], "stale")
        self.assertEqual(current["frame_id"], 7)
        self.assertEqual(current["sensor_telemetry"]["sensors"]["camera"]["frame"], 99)
        self.assertAlmostEqual(current["sensor_telemetry"]["sensors"]["camera"]["age_ms"], 100)
        self.assertEqual(current["connection_health"]["sensors"]["camera"], "live")
        current["sensor_telemetry"]["sensors"]["camera"]["frame"] = -1
        self.assertEqual(cache.read()["sensor_telemetry"]["sensors"]["camera"]["frame"], 99)
        clock[0] = 18.0  # A real callback stop still ages normally.
        frozen = cache.read()["sensor_telemetry"]["sensors"]
        self.assertEqual(frozen["camera"]["status"], "stale")
        self.assertAlmostEqual(frozen["camera"]["age_ms"], 3100)
        self.assertEqual(frozen["radar"]["status"], "disabled")
        self.assertEqual(frozen["ultrasonic"]["status"], "not_connected")

    def test_callback_summary_read_failure_cannot_keep_old_values_live(self):
        fail = [False]
        def telemetry():
            if fail[0]:
                raise RuntimeError("callback summary unavailable")
            return {"sensors": {"camera": {"status": "live", "age_ms": 0}}}
        cache = self.cache(lambda: {"connected": True, "sensor_telemetry": telemetry()},
                           interval=60, read_telemetry=telemetry)
        cache.start(); until(lambda: cache.read()["status_freshness"]["sequence"] == 1)
        fail[0] = True
        failed = cache.read()
        self.assertEqual(failed["telemetry_error"], "callback summary unavailable")
        self.assertEqual(failed["sensor_telemetry"]["sensors"]["camera"]["status"], "fault")

    def test_error_preserves_last_observation_and_recovers(self):
        error = threading.Event()
        cache = self.cache(lambda: (_ for _ in ()).throw(RuntimeError("engine unavailable"))
                           if error.is_set() else {"connected": True, "frame_id": 8}, interval=.02)
        cache.start(); until(lambda: cache.read().get("frame_id") == 8)
        error.set(); until(lambda: cache.read()["status_freshness"]["state"] == "fault")
        self.assertEqual(cache.read()["frame_id"], 8)
        self.assertIn("engine unavailable", cache.read()["status_freshness"]["last_error"])
        error.clear(); until(lambda: cache.read()["status_freshness"]["state"] == "live")

    def test_invalidation_discards_in_flight_old_world_result(self):
        entered, release = self.gate(), self.gate()
        calls = []
        def collect():
            calls.append(1)
            if len(calls) == 1:
                entered.set(); release.wait(); return {"connected": True, "frame_id": 100}
            return {"connected": True, "frame_id": 200}
        cache = self.cache(collect, interval=.02)
        cache.start(); self.assertTrue(entered.wait(1))
        cache.invalidate("world changed")
        self.assertEqual(cache.read()["status_freshness"]["message"], "world changed")
        release.set(); until(lambda: cache.read().get("frame_id") == 200)
        self.assertEqual(cache.read()["status_freshness"]["sequence"], 1)

    def test_stop_does_not_wait_for_native_call_or_allow_parallel_restart(self):
        entered, release = self.gate(), self.gate()
        def collect():
            entered.set(); release.wait(); return {"connected": True, "frame_id": 11}
        cache = self.cache(collect)
        cache.start(); self.assertTrue(entered.wait(1))
        started = time.monotonic()
        self.assertFalse(cache.stop(join_timeout=.01))
        self.assertLess(time.monotonic() - started, .1)
        self.assertEqual(cache.read()["status_freshness"]["state"], "stopped")
        self.assertFalse(cache.start())
        release.set(); until(lambda: not cache._thread.is_alive())
        self.assertNotIn("frame_id", cache.read(), "late completion after stop is discarded")
        self.assertTrue(cache.start())
        until(lambda: cache.read().get("frame_id") == 11)


class FakeSocket:
    def __init__(self):
        self.incoming = asyncio.Queue()
        self.sent = []
        self.sending = 0
        self.overlap = False

    async def accept(self):
        pass

    async def receive_json(self):
        value = await self.incoming.get()
        if value is None:
            raise WebSocketDisconnect()
        return value

    async def send_json(self, value):
        self.sending += 1
        self.overlap |= self.sending > 1
        await asyncio.sleep(.001)
        self.sent.append(value)
        self.sending -= 1


class GatewayIsolationTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.release = threading.Event()
        self.entered = threading.Event()
        self.cache = LatestSnapshotCache(lambda: {"connected": True, "frame_id": 7}, interval=60)
        self.errors, self.calls, self.tasks = [], [], []
        def control(payload):
            self.calls.append(payload); self.entered.set(); self.release.wait()
            return {"ok": True, "applied": payload}
        gateway.configure_dependencies(gateway.RealtimeGatewayDependencies(
            realtime_status_snapshot=lambda: (_ for _ in ()).throw(AssertionError("raw collector used by event loop")),
            apply_vehicle_control_payload=control, set_last_error=self.errors.append,
            status_cache=self.cache, control_timeout=.04))
        gateway.start_realtime_gateway()

    async def asyncTearDown(self):
        self.release.set()
        for task in self.tasks:
            task.cancel()
        await asyncio.gather(*self.tasks, return_exceptions=True)
        gateway.stop_realtime_gateway()
        await asyncio.sleep(.02)

    async def wait_for(self, predicate, timeout=.5):
        deadline = asyncio.get_running_loop().time() + timeout
        while asyncio.get_running_loop().time() < deadline:
            if predicate():
                return
            await asyncio.sleep(.002)
        self.fail("async condition timed out")

    async def test_blocked_control_keeps_same_socket_ping_responsive_and_global_slot_bounded(self):
        socket, stop = FakeSocket(), asyncio.Event()
        task = asyncio.create_task(gateway.receive_realtime_command_from_websocket(socket, stop))
        self.tasks.append(task)
        await socket.incoming.put({"type": "control", "payload": {"steer": .2}})
        await self.wait_for(self.entered.is_set)
        started = asyncio.get_running_loop().time()
        await socket.incoming.put({"type": "ping"})
        await socket.incoming.put({"type": "control", "payload": {"steer": .3}})
        await self.wait_for(lambda: any(item["type"] == "pong" for item in socket.sent))
        self.assertLess(asyncio.get_running_loop().time() - started, .1)
        await self.wait_for(lambda: any(item.get("result", {}).get("code") == "control_timeout" for item in socket.sent))
        timeout = next(item for item in socket.sent if item.get("result", {}).get("code") == "control_timeout")
        self.assertIn("未知", timeout["result"]["error"])
        other = FakeSocket()
        second = asyncio.create_task(gateway.receive_realtime_command_from_websocket(other, stop))
        self.tasks.append(second)
        await other.incoming.put({"type": "control", "payload": {"steer": .9}})
        await self.wait_for(lambda: bool(other.sent))
        self.assertEqual(other.sent[0]["result"]["code"], "control_busy")
        self.assertEqual(self.calls, [{"steer": .2}])
        self.assertFalse(socket.overlap)

    async def test_hello_and_many_senders_use_one_cache_and_serialize_messages(self):
        sockets = [FakeSocket() for _ in range(8)]
        for socket in sockets:
            task = asyncio.create_task(gateway.websocket_endpoint(socket))
            self.tasks.append(task)
            await socket.incoming.put({"type": "ping"})
        await self.wait_for(lambda: all(any(item["type"] == "pong" for item in socket.sent) for socket in sockets))
        self.assertTrue(all(socket.sent[0]["type"] == "hello" for socket in sockets))
        self.assertTrue(all(not socket.overlap for socket in sockets))
        self.assertEqual(self.cache.read()["status_freshness"]["sequence"], 1)
        for socket in sockets:
            await socket.incoming.put(None)
        await asyncio.wait_for(asyncio.gather(*self.tasks), .5)
        self.assertEqual(self.errors, [])

    async def test_fast_sensor_updates_do_not_recollect_world_or_block_ping(self):
        measurements = []
        def read_local():
            measurements.append(len(measurements) + 1)
            return {"sensor_session": {"ego_id": 26, "camera_id": 32, "active": True},
                    "sensor_telemetry": {"received_at": time.time(), "sensors": {
                        "camera": {"status": "live", "frame": measurements[-1]}}}}
        gateway.require_realtime_gateway_dependencies().sensor_telemetry_snapshot = read_local
        socket = FakeSocket()
        task = asyncio.create_task(gateway.websocket_endpoint(socket))
        self.tasks.append(task)
        await socket.incoming.put({"type": "ping"})
        await self.wait_for(lambda: len([item for item in socket.sent if item["type"] == "sensor_telemetry"]) >= 3, timeout=1.0)
        self.assertTrue(any(item["type"] == "pong" for item in socket.sent))
        self.assertEqual(self.cache.read()["status_freshness"]["sequence"], 1)
        self.assertFalse(socket.overlap)
        await socket.incoming.put(None)
        await asyncio.wait_for(task, .5)
        count = len(measurements)
        await asyncio.sleep(.3)
        self.assertEqual(len(measurements), count)

    async def test_malformed_messages_do_not_crash_receiver_or_call_control(self):
        socket = FakeSocket()
        task = asyncio.create_task(gateway.receive_realtime_command_from_websocket(socket, asyncio.Event()))
        self.tasks.append(task)
        for item in [[], {"type": "control", "payload": [1]}, {"type": "unknown"}, {"type": "ping"}]:
            await socket.incoming.put(item)
        await self.wait_for(lambda: len(socket.sent) == 4)
        self.assertEqual(socket.sent[-1]["type"], "pong")
        self.assertEqual(self.calls, [])


if __name__ == "__main__":
    unittest.main()
