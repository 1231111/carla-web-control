"""JSON/WS delivery fault tests without importing bootstrap or contacting CARLA."""
from __future__ import annotations

import asyncio
import json
from pathlib import Path
import sys
import threading
import time
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from interfaces.websocket.realtime_delivery import (
    BoundedEncoder, DeliveryClosed, DeliveryMetrics, LatestMessageWriter,
    PreparedMessage, RealtimeDeliveryHub, content_fingerprint, prepare_message, send_prepared,
)
from interfaces.websocket import realtime_gateway as gateway
from infrastructure.carla.realtime_snapshot_cache import LatestSnapshotCache
from fastapi import WebSocketDisconnect


async def until(predicate, timeout=1.):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if predicate():
            return
        await asyncio.sleep(.002)
    raise AssertionError("Bounded realtime delivery condition timed out")


class Socket:
    def __init__(self, *, gate=None):
        self.gate = gate
        self.entered = asyncio.Event()
        self.sent = []
        self.closed = []
        self.active = 0
        self.peak = 0
        self.incoming = asyncio.Queue()

    async def accept(self):
        pass

    async def receive_json(self):
        value = await self.incoming.get()
        if value is None:
            raise WebSocketDisconnect()
        return value

    async def send_text(self, value):
        self.active += 1
        self.peak = max(self.peak, self.active)
        self.entered.set()
        try:
            if self.gate is not None:
                await self.gate.wait()
            await asyncio.sleep(.001)
            self.sent.append(json.loads(value))
        finally:
            self.active -= 1

    async def close(self, code=1000, reason=""):
        self.closed.append((code, reason))


class WriterTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.metrics = DeliveryMetrics()
        self.writers, self.tasks = [], []

    async def asyncTearDown(self):
        for writer in self.writers:
            writer.close()
        for task in self.tasks:
            task.cancel()
        await asyncio.gather(*self.tasks, return_exceptions=True)

    def writer(self, socket, **kwargs):
        writer = LatestMessageWriter(socket, self.metrics, **kwargs)
        self.writers.append(writer)
        return writer

    def task(self, coroutine):
        task = asyncio.create_task(coroutine)
        self.tasks.append(task)
        return task

    def message(self, kind, sequence):
        return prepare_message({"type": kind, "sequence": sequence}, self.metrics)

    async def test_wire_delivery_age_accounts_for_server_queue_without_mutating_original_source_age(self):
        socket = Socket()
        payload = {"type": "sensor_telemetry", "sensor_telemetry": {"sensors": {
            "camera": {"frame": 7, "age_ms": 123., "received_at": 10.}}}}
        message = prepare_message(payload, self.metrics, prepared_at=time.perf_counter() - .125)
        await send_prepared(socket, message)
        wire = socket.sent[0]
        self.assertGreaterEqual(wire["delivery_age_ms"], 125.)
        self.assertEqual(wire["sensor_telemetry"]["sensors"]["camera"]["age_ms"], 123.)
        self.assertNotIn("delivery_age_ms", payload)
        self.assertNotIn("delivery_age_ms", json.loads(message.text))

    async def test_state_slots_coalesce_while_reliable_ack_pong_and_error_keep_priority_and_order(self):
        gate, socket = asyncio.Event(), Socket()
        socket.gate = gate
        writer = self.writer(socket, send_timeout=.5)
        writer.offer_latest(self.message("state", 1))
        self.task(writer.run())
        await socket.entered.wait()
        for sequence in range(2, 101):
            writer.offer_latest(self.message("state", sequence))
            writer.offer_latest(self.message("sensor_telemetry", sequence))
        acknowledgements = []
        for kind in ("control_ack", "pong", "error"):
            acknowledgements.append(self.task(writer.send_reliable(self.message(kind, 9))))
            await asyncio.sleep(0)
        self.assertEqual(len(writer._latest), 2)
        self.assertEqual(len(writer._reliable), 3)
        gate.set()
        await asyncio.gather(*acknowledgements)
        await until(lambda: len(socket.sent) == 6)
        self.assertEqual([item["type"] for item in socket.sent],
            ["state", "control_ack", "pong", "error", "state", "sensor_telemetry"])
        self.assertEqual(socket.sent[-2]["sequence"], 100)
        self.assertEqual(socket.sent[-1]["sequence"], 100)
        self.assertEqual(socket.peak, 1)
        counters = self.metrics.snapshot()["counters"]
        self.assertEqual(counters["coalesced_state"], 98)
        self.assertEqual(counters["coalesced_sensor_telemetry"], 98)

    async def test_slow_client_send_deadline_does_not_block_another_client(self):
        slow = Socket(gate=asyncio.Event())
        fast = Socket()
        slow_writer = self.writer(slow, send_timeout=.04)
        fast_writer = self.writer(fast, send_timeout=.2)
        slow_writer.offer_latest(self.message("state", 1))
        fast_writer.offer_latest(self.message("state", 1))
        slow_task, _ = self.task(slow_writer.run()), self.task(fast_writer.run())
        await fast_writer.send_reliable(self.message("control_ack", 1))
        await fast_writer.send_reliable(self.message("pong", 1))
        await asyncio.wait_for(slow_task, .2)
        self.assertTrue(slow_writer.closed)
        self.assertFalse(fast_writer.closed)
        self.assertEqual(slow.closed[0][0], 1013)
        self.assertEqual([item["type"] for item in fast.sent if item["type"] != "state"], ["control_ack", "pong"])
        self.assertEqual(self.metrics.snapshot()["counters"]["send_timeouts"], 1)

    async def test_reliable_overflow_fails_connection_instead_of_silently_dropping_acks(self):
        socket = Socket(gate=asyncio.Event())
        writer = self.writer(socket, reliable_capacity=2, send_timeout=.03)
        writer.offer_latest(self.message("state", 1))
        run = self.task(writer.run()); await socket.entered.wait()
        waiting = [self.task(writer.send_reliable(self.message("control_ack", index))) for index in (1, 2)]
        # Both coroutines enqueue before their first await. Yield to those ready
        # tasks directly so a Windows timer tick cannot hide the full queue
        # behind the independent 30 ms slow-client timeout.
        await asyncio.sleep(0)
        await until(lambda: len(writer._reliable) == 2)
        self.assertTrue(all(not task.done() for task in waiting))
        with self.assertRaisesRegex(DeliveryClosed, "queue capacity exceeded"):
            await writer.send_reliable(self.message("pong", 3))
        failures = await asyncio.gather(*waiting, return_exceptions=True)
        self.assertTrue(all(isinstance(error, DeliveryClosed) for error in failures))
        await asyncio.wait_for(run, .2)
        self.assertEqual(len(writer._latest), 0)
        self.assertEqual(len(writer._reliable), 0)
        self.assertEqual(self.metrics.snapshot()["counters"]["reliable_overflow"], 1)

    async def test_cancelled_waiter_and_writer_release_queues_and_metrics(self):
        socket = Socket(gate=asyncio.Event())
        writer = self.writer(socket)
        writer.offer_latest(self.message("state", 1))
        run = self.task(writer.run()); await socket.entered.wait()
        ack = self.task(writer.send_reliable(self.message("control_ack", 2)))
        await until(lambda: len(writer._reliable) == 1)
        ack.cancel(); await asyncio.gather(ack, return_exceptions=True)
        self.assertEqual(len(writer._reliable), 0)
        run.cancel(); await asyncio.gather(run, return_exceptions=True)
        self.assertEqual(self.metrics.snapshot()["connections"]["active"], 0)
        self.assertEqual(socket.active, 0)


class SharedPreparationTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.hubs, self.writers, self.tasks, self.gates = [], [], [], []

    async def asyncTearDown(self):
        for gate in self.gates:
            gate.set()
        for hub in self.hubs:
            hub.close()
        for writer in self.writers:
            writer.close()
        for task in self.tasks:
            task.cancel()
        await asyncio.gather(*self.tasks, return_exceptions=True)
        await asyncio.sleep(.02)

    def hub(self, status, telemetry=None, **kwargs):
        hub = RealtimeDeliveryHub(status, telemetry, **kwargs)
        self.hubs.append(hub)
        return hub

    def subscribe(self, hub):
        socket = Socket()
        writer = LatestMessageWriter(socket, hub.metrics)
        self.writers.append(writer)
        hub.subscribe(writer)
        task = asyncio.create_task(writer.run()); self.tasks.append(task)
        return socket, writer

    async def test_blocked_heavy_read_is_shared_and_does_not_delay_fast_lane_or_event_loop(self):
        entered, release = threading.Event(), threading.Event()
        self.gates.append(release)
        state_calls, fast_calls, thread_ids = [], [], []
        main_thread = threading.get_ident()
        def status():
            state_calls.append(1); thread_ids.append(threading.get_ident())
            entered.set(); release.wait()
            return {"connected": True, "actors": [{"id": index} for index in range(1000)]}
        def fast():
            fast_calls.append(1); thread_ids.append(threading.get_ident())
            return {"sensor_telemetry": {"received_at": time.time(), "sensors": {
                "imu": {"frame": len(fast_calls), "source": "carla", "status": "live"}}}}
        hub = self.hub(status, fast)
        sockets = [self.subscribe(hub)[0] for _ in range(12)]
        await until(entered.is_set)
        ticks = 0
        started = time.monotonic()
        while time.monotonic() - started < .55:
            ticks += 1; await asyncio.sleep(.005)
        # Windows timers may resolve a 5ms sleep at roughly 15.6ms. Count
        # enough independent loop turns to prove the blocked reader did not
        # occupy the loop, without asserting an impossible timer frequency.
        self.assertGreater(ticks, 25)
        self.assertTrue(all(len([item for item in socket.sent if item["type"] == "sensor_telemetry"]) >= 2 for socket in sockets))
        self.assertEqual(len(state_calls), 1)
        self.assertLessEqual(len(fast_calls), 5, "fast summary reads must be shared, not multiplied by clients")
        self.assertTrue(all(identity != main_thread for identity in thread_ids))
        release.set(); await until(lambda: all(any(item["type"] == "state" for item in socket.sent) for socket in sockets))

    async def test_unchanged_revision_avoids_recopying_world_and_clock_only_telemetry_avoids_encoding(self):
        status_calls, sensor_calls = [], []
        revision = [1]
        def status():
            status_calls.append(1)
            return {"connected": True, "frame_id": revision[0]}
        def fast():
            sensor_calls.append(1)
            return {"sensor_telemetry": {"received_at": time.time(), "sensors": {
                "imu": {"frame": 100, "received_at": 10., "status": "live", "age_ms": len(sensor_calls) * 5}}},
                "engine_health": {"observed_at": time.time(), "frame": 100, "frame_age_ms": len(sensor_calls) * 5}}
        hub = self.hub(status, fast, revision=lambda: revision[0])
        socket, _writer = self.subscribe(hub)
        await until(lambda: bool(socket.sent))
        await asyncio.sleep(.7)
        self.assertEqual(len(status_calls), 1)
        self.assertGreaterEqual(len(sensor_calls), 3)
        metrics = hub.metrics.snapshot()
        self.assertEqual(metrics["counters"]["serialized_state"], 1)
        self.assertEqual(metrics["counters"]["serialized_sensor_telemetry"], 1)
        # A new source/frame/status is content, unlike pure delivery age.
        revision[0] = 2; hub.world.wake(force=True)
        await until(lambda: len(status_calls) == 2)

    async def test_fanout_notifications_are_coalesced_even_before_event_loop_runs(self):
        class DeferredLoop:
            def __init__(self): self.callbacks = []
            def is_closed(self): return False
            def call_soon_threadsafe(self, *callback): self.callbacks.append(callback)
        hub = self.hub(lambda: {})
        loop = DeferredLoop()
        socket = Socket(); writer = LatestMessageWriter(socket, hub.metrics)
        self.writers.append(writer)
        hub._subscribers[writer] = loop
        for frame in range(2000):
            hub._publish(PreparedMessage("state", str(frame), time.monotonic(), 8))
        self.assertEqual(len(loop.callbacks), 1)
        self.assertEqual(len(hub._loop_pending[loop]), 1)
        hub._drain(loop)
        self.assertEqual(writer._latest["state"][0].text, "1999")
        hub._subscribers.clear()

    async def test_publisher_pauses_when_last_subscriber_leaves_and_workers_stop(self):
        calls = []
        def fast():
            calls.append(1)
            return {"sensor_telemetry": {"received_at": time.time(), "sensors": {}}}
        hub = self.hub(lambda: {"connected": True}, fast)
        _socket, writer = self.subscribe(hub)
        await until(lambda: bool(calls))
        hub.unsubscribe(writer)
        count = len(calls)
        await asyncio.sleep(.35)
        self.assertEqual(len(calls), count)
        self.assertTrue(hub.close())
        self.assertFalse(hub.world._thread.is_alive())
        self.assertFalse(hub.telemetry._thread.is_alive())

    async def test_actor_lane_updates_between_two_second_world_snapshots(self):
        actor_reads = []
        def status():
            return {"connected": True, "ego": {"id": 7}, "frame_id": 10,
                    "actors": [{"id": 8, "location": {"x": 0.0}}]}
        def actors():
            sample = len(actor_reads) + 1
            actor_reads.append(sample)
            # A moving lead vehicle: every read is a new world frame.
            return {"world_id": "world-a", "ego_id": 7, "frame_id": 100 + sample,
                    "simulation_time": sample * .1, "ego": {"id": 7, "location": {"x": sample}},
                    "actors": [{"id": 8, "location": {"x": float(sample)}}]}
        hub = self.hub(status, None, actors_reader=actors)
        socket, _writer = self.subscribe(hub)
        await until(lambda: sum(item["type"] == "actors" for item in socket.sent) >= 3, timeout=2.)
        frames = [item["frame_id"] for item in socket.sent if item["type"] == "actors"]
        self.assertEqual(frames, sorted(set(frames)), "Actor frames must never repeat or go backwards")
        snapshots = [item for item in socket.sent if item["type"] == "state"]
        self.assertLessEqual(len(snapshots), 1, "the two-second world lane must not be the Actor source")
        payload = next(item for item in socket.sent if item["type"] == "actors")
        self.assertEqual(payload["ego"]["id"], 7, "the same-frame vehicle pose must ride along")
        self.assertEqual(payload["actors"][0]["id"], 8)
        self.assertIsInstance(payload["delivery_age_ms"], (int, float))

    async def test_actor_lane_reuses_one_message_for_an_unchanged_frame(self):
        reads = []
        def actors():
            reads.append(1)
            return {"world_id": "world-a", "ego_id": 7, "frame_id": 42, "simulation_time": 1.,
                    "ego": {"id": 7}, "actors": [{"id": 8}]}
        hub = self.hub(lambda: {"connected": True, "ego": {"id": 7}}, None, actors_reader=actors)
        socket, _writer = self.subscribe(hub)
        await until(lambda: any(item["type"] == "actors" for item in socket.sent), timeout=1.)
        await asyncio.sleep(.45)
        sent = sum(item["type"] == "actors" for item in socket.sent)
        self.assertGreaterEqual(len(reads), 3, "the lane must keep polling a stationary world")
        self.assertEqual(sent, 1, "an unchanged frame is encoded and sent once, not ten times")

    async def test_actor_lane_pauses_without_subscribers(self):
        reads = []
        hub = self.hub(lambda: {"connected": True}, None,
                       actors_reader=lambda: (reads.append(1), {"world_id": "w", "actors": []})[-1])
        _socket, writer = self.subscribe(hub)
        await until(lambda: bool(reads))
        hub.unsubscribe(writer)
        await asyncio.sleep(.02)
        count = len(reads)
        await asyncio.sleep(.3)
        self.assertEqual(len(reads), count)
        self.assertTrue(hub.close())
        self.assertFalse(hub.actors._thread.is_alive())

    async def test_reliable_encoder_is_bounded_and_cancelled_queued_work_is_skipped(self):
        metrics = DeliveryMetrics(); encoder = BoundedEncoder(metrics, capacity=2)
        entered, release = threading.Event(), threading.Event(); self.gates.append(release)
        first = encoder.submit(lambda: (entered.set(), release.wait(), "done")[-1])
        await until(entered.is_set)
        called = []
        cancelled = encoder.submit(lambda: called.append("cancelled")); cancelled.cancel()
        second = encoder.submit(lambda: called.append("second"))
        with self.assertRaises(DeliveryClosed): encoder.submit(lambda: None)
        self.assertFalse(encoder.close(join_timeout=.01))
        self.assertTrue(second.cancelled())
        release.set(); await asyncio.wrap_future(first)
        await until(lambda: not encoder._thread.is_alive())
        self.assertEqual(called, [])
        self.assertEqual(encoder._queue.qsize(), 0)

    def test_fingerprint_retains_real_measurement_time_source_status_config_and_values(self):
        def value(**extra):
            return {"sensor_telemetry": {"received_at": extra.pop("delivered", 1), "sensors": {"imu": {
                "received_at": 10., "frame": 4, "status": "live", "age_ms": extra.pop("age", 10), **extra}}}}
        original = content_fingerprint(value())
        self.assertEqual(content_fingerprint(value(delivered=2, age=1000)), original)
        for extra in ({"frame": 5}, {"received_at": 11.}, {"generation": 2}, {"status": "stale"},
                      {"config": {"configured_hz": 20}}, {"values": {"x": 9}}):
            self.assertNotEqual(content_fingerprint(value(**extra)), original)


class EndpointTests(unittest.IsolatedAsyncioTestCase):
    async def test_many_clients_share_preparation_and_slow_socket_closes_without_losing_fast_ack(self):
        errors = []
        cache = LatestSnapshotCache(lambda: {"connected": True, "frame_id": 7}, interval=60)
        gateway.configure_dependencies(gateway.RealtimeGatewayDependencies(
            realtime_status_snapshot=lambda: {}, apply_vehicle_control_payload=lambda payload: {"ok": True, "payload": payload},
            set_last_error=errors.append, status_cache=cache, send_timeout=.08,
            sensor_telemetry_snapshot=lambda: {"sensor_telemetry": {"received_at": time.time(), "sensors": {}}}))
        slow, fast = Socket(gate=asyncio.Event()), Socket()
        tasks = [asyncio.create_task(gateway.websocket_endpoint(socket)) for socket in (slow, fast)]
        try:
            await fast.incoming.put({"type": "control", "payload": {"steer": .2}})
            await fast.incoming.put({"type": "ping"})
            await until(lambda: any(item["type"] == "control_ack" for item in fast.sent))
            await until(lambda: any(item["type"] == "pong" for item in fast.sent))
            await asyncio.wait_for(tasks[0], .5)
            self.assertEqual(slow.closed[0][0], 1013)
            self.assertEqual(fast.peak, 1)
            self.assertEqual(errors, [])
            self.assertEqual(fast.sent[0]["type"], "hello")
            metrics = gateway.realtime_delivery_metrics()
            self.assertEqual(metrics["counters"]["send_timeouts"], 1)
            self.assertIn("serialize_control_ack", metrics["timings"])
            await fast.incoming.put(None)
            await asyncio.wait_for(tasks[1], .5)
        finally:
            for task in tasks: task.cancel()
            await asyncio.gather(*tasks, return_exceptions=True)
            gateway.stop_realtime_gateway()
        self.assertEqual(gateway.realtime_delivery_metrics()["connections"]["active"], 0)


if __name__ == "__main__":
    unittest.main()
