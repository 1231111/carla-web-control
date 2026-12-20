from __future__ import annotations

import asyncio
from concurrent.futures import Future
from dataclasses import dataclass
import threading
import time
from typing import Callable

from fastapi import APIRouter, WebSocket, WebSocketDisconnect
from infrastructure.carla.realtime_snapshot_cache import LatestSnapshotCache
from interfaces.websocket.realtime_delivery import (
    DeliveryClosed, LatestMessageWriter, RealtimeDeliveryHub, prepare_message, send_prepared,
)


router = APIRouter(tags=["实时通道"])


class SingleFlightControl:
    """At most one native control call and no pending command queue."""
    def __init__(self):
        self._lock = threading.Lock()
        self._pending = None

    def submit(self, callback, payload):
        with self._lock:
            if self._pending is not None and not self._pending.done():
                return None
            future = Future()
            self._pending = future
        def run():
            try:
                future.set_result(callback(payload))
            except Exception as exc:
                future.set_exception(exc)
        threading.Thread(target=run, name="carla-ws-control", daemon=True).start()
        return future


@dataclass
class RealtimeGatewayDependencies:
    realtime_status_snapshot: Callable[[], dict]
    apply_vehicle_control_payload: Callable[[dict], dict]
    set_last_error: Callable[[str | None], None]
    status_cache: LatestSnapshotCache | None = None
    control_timeout: float = 2.0
    sensor_telemetry_snapshot: Callable[[], dict] | None = None
    actors_snapshot: Callable[[], dict] | None = None
    send_timeout: float = 2.0
    reliable_queue_capacity: int = 16


realtime_gateway_dependencies: RealtimeGatewayDependencies | None = None
_control = SingleFlightControl()
_delivery: RealtimeDeliveryHub | None = None


def configure_dependencies(value: RealtimeGatewayDependencies):
    global realtime_gateway_dependencies, _delivery
    previous = realtime_gateway_dependencies
    if _delivery is not None and not _delivery.close():
        # A native/cache callback which has not returned retains its bounded
        # lane. Reconfiguration cannot create unlimited replacement workers.
        raise RuntimeError("Previous realtime delivery workers have not stopped")
    if previous is not None and previous.status_cache is not None:
        previous.status_cache.stop()
    if value.status_cache is None:
        value.status_cache = LatestSnapshotCache(value.realtime_status_snapshot)
    realtime_gateway_dependencies = value
    _delivery = None


def require_realtime_gateway_dependencies() -> RealtimeGatewayDependencies:
    if realtime_gateway_dependencies is None:
        raise RuntimeError("实时通道依赖未初始化")
    return realtime_gateway_dependencies


def start_realtime_gateway():
    return require_realtime_gateway_dependencies().status_cache.start()


def stop_realtime_gateway():
    delivery = _delivery
    stopped = delivery.close() if delivery is not None else True
    return require_realtime_gateway_dependencies().status_cache.stop() and stopped


def cached_realtime_status_snapshot():
    return require_realtime_gateway_dependencies().status_cache.read()


def delivery_hub():
    global _delivery
    if _delivery is not None and _delivery.closed:
        if not _delivery.close():
            raise DeliveryClosed("Realtime delivery workers are still stopping")
        _delivery = None
    if _delivery is None:
        dependencies = require_realtime_gateway_dependencies()
        _delivery = RealtimeDeliveryHub(dependencies.status_cache.read,
            # Read through dependencies so a fixture/service can enable the
            # optional channel before its first subscription without rebuilding.
            dependencies.sensor_telemetry_snapshot,
            actors_reader=dependencies.actors_snapshot,
            revision=getattr(dependencies.status_cache, "revision", None),
            send_timeout=dependencies.send_timeout,
            reliable_capacity=dependencies.reliable_queue_capacity)
    return _delivery


def realtime_delivery_metrics():
    """Small bounded in-memory diagnostic; no engine/cache read or encoding."""
    return _delivery.metrics.snapshot() if _delivery is not None else {
        "counters": {}, "timings": {},
        "connections": {"active": 0, "reliable_pending": 0, "latest_pending": 0, "sending": 0},
        "sample_window": 256}


async def _send(websocket, payload, send_lock):
    message = await delivery_hub().prepare(payload)
    if isinstance(send_lock, LatestMessageWriter):
        try:
            await send_lock.send_reliable(message)
        except DeliveryClosed:
            send_lock.close("Reliable realtime delivery unavailable")
            raise
        return
    # Compatibility for direct receiver users. The actual /ws endpoint routes
    # every message through its one bounded writer, never this legacy lock.
    async with send_lock:
        await asyncio.wait_for(send_prepared(websocket, message),
            require_realtime_gateway_dependencies().send_timeout)


async def send_realtime_status_to_websocket(websocket: WebSocket, stop_event: asyncio.Event, send_lock=None):
    send_lock = send_lock or asyncio.Lock()
    while not stop_event.is_set():
        # Kept for callers outside /ws. Reading/encoding stays in the same
        # bounded shared worker as other reliable preparation.
        hub = delivery_hub()
        message = await asyncio.wrap_future(hub.encoder.submit(lambda: prepare_message(
            {"type": "state", "time": time.time(), "status": cached_realtime_status_snapshot()}, hub.metrics)))
        if isinstance(send_lock, LatestMessageWriter):
            send_lock.offer_latest(message)
        else:
            async with send_lock:
                await asyncio.wait_for(send_prepared(websocket, message),
                    require_realtime_gateway_dependencies().send_timeout)
        try:
            await asyncio.wait_for(stop_event.wait(), timeout=2.0)
        except asyncio.TimeoutError:
            pass


async def send_sensor_telemetry_to_websocket(websocket: WebSocket, stop_event: asyncio.Event, send_lock):
    """Small callback-only updates; never recollect world/Actor RPC state."""
    reader = require_realtime_gateway_dependencies().sensor_telemetry_snapshot
    while reader is not None and not stop_event.is_set():
        hub = delivery_hub()
        message = await asyncio.wrap_future(hub.encoder.submit(lambda: prepare_message(
            {"type": "sensor_telemetry", "time": time.time(), **reader()}, hub.metrics)))
        if isinstance(send_lock, LatestMessageWriter):
            send_lock.offer_latest(message)
        else:
            async with send_lock:
                await asyncio.wait_for(send_prepared(websocket, message),
                    require_realtime_gateway_dependencies().send_timeout)
        try:
            await asyncio.wait_for(stop_event.wait(), timeout=0.25)
        except asyncio.TimeoutError:
            pass


async def _finish_control(websocket, future, send_lock, dependencies):
    wrapped = asyncio.wrap_future(future)
    # A timed-out/disconnected waiter does not own the native operation.
    # Consume its eventual exception without cancelling or freeing the slot.
    wrapped.add_done_callback(lambda item: None if item.cancelled() else item.exception())
    try:
        result = await asyncio.wait_for(asyncio.shield(wrapped),
                                        timeout=dependencies.control_timeout)
        if not isinstance(result, dict):
            raise TypeError("车辆控制返回格式无效")
        payload = {"type": "control_ack", "ok": result.get("ok", False), "result": result}
    except asyncio.TimeoutError:
        payload = {"type": "control_ack", "ok": False,
                   "result": {"ok": False, "code": "control_timeout",
                              "error": "控制响应超时，执行结果未知"}}
    except asyncio.CancelledError:
        raise
    except Exception as exc:
        payload = {"type": "control_ack", "ok": False,
                   "result": {"ok": False, "code": "control_failed", "error": str(exc)}}
    await _send(websocket, payload, send_lock)


async def receive_realtime_command_from_websocket(websocket: WebSocket, stop_event: asyncio.Event, send_lock=None):
    dependencies = require_realtime_gateway_dependencies()
    send_lock = send_lock or asyncio.Lock()
    pending = set()
    try:
        while not stop_event.is_set():
            try:
                message = await asyncio.wait_for(websocket.receive_json(), timeout=10.0)
            except asyncio.TimeoutError:
                continue
            except (WebSocketDisconnect, RuntimeError):
                break
            if not isinstance(message, dict):
                await _send(websocket, {"type": "error", "error": "WebSocket 消息必须为对象"}, send_lock)
                continue
            for item in list(pending):
                if item.done():
                    pending.remove(item)
                    item.result()
            message_type = message.get("type")
            if message_type == "control":
                payload = message.get("payload") or {}
                if not isinstance(payload, dict):
                    await _send(websocket, {"type": "control_ack", "ok": False,
                        "result": {"ok": False, "code": "invalid_control", "error": "控制载荷必须为对象"}}, send_lock)
                    continue
                # Bound acknowledgements as well as native calls. Slow socket
                # consumers must not turn commands into an unbounded task list.
                future = None if pending else _control.submit(dependencies.apply_vehicle_control_payload, payload)
                if future is None:
                    await _send(websocket, {"type": "control_ack", "ok": False,
                        "result": {"ok": False, "code": "control_busy", "error": "上一控制仍在执行，请等待结果"}}, send_lock)
                    continue
                task = asyncio.create_task(_finish_control(websocket, future, send_lock, dependencies))
                pending.add(task)
            elif message_type == "ping":
                await _send(websocket, {"type": "pong", "time": time.time()}, send_lock)
            else:
                await _send(websocket, {"type": "error", "error": f"未知 WebSocket 消息类型：{message_type}"}, send_lock)
    finally:
        for task in pending:
            task.cancel()
        if pending:
            await asyncio.gather(*pending, return_exceptions=True)


@router.websocket("/ws")
async def websocket_endpoint(websocket: WebSocket):
    dependencies = require_realtime_gateway_dependencies()
    start_realtime_gateway()
    await websocket.accept()
    stop_event = asyncio.Event()
    hub = delivery_hub()
    writer = LatestMessageWriter(websocket, hub.metrics,
        send_timeout=dependencies.send_timeout, reliable_capacity=dependencies.reliable_queue_capacity)
    tasks = set()
    try:
        hub.subscribe(writer)
        hello = await hub.hello()
        # Enqueue hello before starting the writer; its reliable priority
        # guarantees it precedes any prepared latest-state slots.
        hello_task = asyncio.create_task(writer.send_reliable(hello))
        await asyncio.sleep(0)
        tasks = {asyncio.create_task(writer.run()), hello_task}
        await hello_task
        tasks.remove(hello_task)
        tasks.add(asyncio.create_task(receive_realtime_command_from_websocket(websocket, stop_event, writer)))
        done, _ = await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)
        for task in done:
            task.result()
    except (WebSocketDisconnect, RuntimeError, DeliveryClosed):
        pass
    except Exception as exc:
        dependencies.set_last_error(f"WebSocket error: {exc}")
    finally:
        stop_event.set()
        hub.unsubscribe(writer)
        writer.close()
        for task in tasks:
            task.cancel()
        if tasks:
            await asyncio.gather(*tasks, return_exceptions=True)
