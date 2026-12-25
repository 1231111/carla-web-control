"""HTTP/WS delivery regression; never imports the bootstrap application.

Default: explicit slow-client/cache fixtures, with no CARLA import or contact.
Optional --readonly-manifest: actual existing CARLA getters and production fast
collector over two real sockets on a separate temporary API. This is read-only
component integration, not the running project's deployed load acceptance.
"""
from __future__ import annotations

import asyncio
import argparse
import ast
from contextlib import asynccontextmanager
import json
import math
from pathlib import Path
import statistics
import sys
import threading
import time
import urllib.request
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from fastapi import FastAPI
import uvicorn
from websockets.asyncio.client import connect
from interfaces.websocket import realtime_gateway as gateway
from infrastructure.carla.realtime_snapshot_cache import LatestSnapshotCache
from infrastructure.carla.connection_health import ConnectionHealth

OUTPUT = Path(__file__).resolve().parents[5] / "docs/verification/realtime-delivery-2026-12-03"
ORIGIN = "http://127.0.0.1:8158"


async def wait_for(predicate, timeout=4):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if predicate():
            return
        await asyncio.sleep(.005)
    raise AssertionError("Isolated fixture condition timed out")


async def message(socket, kind, timeout=3):
    async with asyncio.timeout(timeout):
        while True:
            value = json.loads(await socket.recv())
            if value.get("type") == kind:
                return value


async def ping(socket):
    started = time.perf_counter()
    await socket.send(json.dumps({"type": "ping"}))
    await message(socket, "pong")
    return round((time.perf_counter() - started) * 1000, 2)


def http(path):
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    started = time.perf_counter()
    with opener.open(ORIGIN + path, timeout=3) as response:
        result = json.load(response)
    return result, round((time.perf_counter() - started) * 1000, 2)


class CacheFixture:
    def __init__(self):
        self.block = threading.Event()
        self.entered = threading.Event()
        self.release = threading.Event()
        self.revision_number = 1
        self.calls = 0
        self.thread_ids = set()

    def start(self): return True
    def stop(self): self.release.set(); return True
    def revision(self): return self.revision_number

    def read(self):
        self.thread_ids.add(threading.get_ident())
        self.calls += 1
        if self.block.is_set():
            self.entered.set()
            if not self.release.wait(8):
                raise TimeoutError("Fixture blocked read cleanup deadline")
        return {"connected": True, "frame_id": self.revision_number,
            "current_map": "ISOLATED_DELIVERY_FIXTURE", "actors": [{"id": value, "x": value / 10} for value in range(3000)],
            "status_freshness": {"state": "live", "sequence": self.revision_number, "age_ms": 0}}


class SlowSendFixture:
    def __init__(self, app): self.app = app

    async def __call__(self, scope, receive, send):
        slow = scope["type"] == "websocket" and b"slow=1" in scope.get("query_string", b"")
        async def gated(message):
            if slow and message["type"] == "websocket.send":
                await asyncio.Event().wait()
            await send(message)
        await self.app(scope, receive, gated)


async def main():
    cache = CacheFixture()
    counts = {"fast": 0}
    errors = []
    def fast():
        counts["fast"] += 1
        return {"sensor_session": {"world_id": "fixture", "ego_id": 26, "camera_id": 32, "active": True},
            "sensor_telemetry": {"received_at": time.time(), "sensors": {
                "imu": {"source": "carla", "frame": counts["fast"], "status": "live", "age_ms": 0,
                    "values": {"fixture": True}}}}}
    gateway.configure_dependencies(gateway.RealtimeGatewayDependencies(
        realtime_status_snapshot=cache.read, status_cache=cache,
        apply_vehicle_control_payload=lambda value: {"ok": True, "fixture": True, "request": value},
        set_last_error=errors.append, sensor_telemetry_snapshot=fast, send_timeout=.2))

    @asynccontextmanager
    async def lifespan(_app):
        gateway.start_realtime_gateway()
        try: yield
        finally: cache.release.set(); gateway.stop_realtime_gateway()

    app = FastAPI(lifespan=lifespan)
    app.include_router(gateway.router)
    @app.get("/health")
    async def health(): return {"ok": True, "fixture": True}
    @app.get("/metrics")
    async def metrics(): return gateway.realtime_delivery_metrics()
    server = uvicorn.Server(uvicorn.Config(SlowSendFixture(app), host="127.0.0.1", port=8158,
        log_level="error", loop="asyncio", lifespan="on"))
    thread = threading.Thread(target=server.run, daemon=True, name="delivery-fixture-asgi")
    thread.start()
    sockets, results, timings = [], [], []
    try:
        await wait_for(lambda: server.started)
        for _ in range(8):
            socket = await connect("ws://127.0.0.1:8158/ws")
            sockets.append(socket)
            hello = await message(socket, "hello")
            assert hello["status"]["current_map"] == "ISOLATED_DELIVERY_FIXTURE"
        before_fast = counts["fast"]
        await asyncio.sleep(.55)
        assert counts["fast"] - before_fast <= 4, "clients must not multiply source reads"
        timings.extend(await asyncio.gather(*(ping(socket) for socket in sockets)))
        assert max(timings) < 500, timings
        results.append({"check": "eight real WS clients share source preparation and preserve hello/pong JSON contract", "passed": True})

        cache.block.set(); cache.revision_number += 1
        gateway.delivery_hub().world.wake(force=True)
        await wait_for(cache.entered.is_set)
        fast_before = counts["fast"]
        health_times, blocked_pings = [], []
        for _ in range(4):
            _health, milliseconds = await asyncio.to_thread(http, "/health")
            health_times.append(milliseconds)
            blocked_pings.append(await ping(sockets[0]))
            await asyncio.sleep(.12)
        assert counts["fast"] > fast_before
        assert max(health_times + blocked_pings) < 500, (health_times, blocked_pings)
        cache.block.clear(); cache.release.set()
        results.append({"check": "blocked heavy cache read leaves fast measurements, HTTP liveness and same-socket ping responsive", "passed": True,
            "health_ms": health_times, "ping_ms": blocked_pings})

        slow = await connect("ws://127.0.0.1:8158/ws?slow=1")
        try:
            await asyncio.wait_for(slow.wait_closed(), 2)
            assert slow.close_code == 1013
        finally: await slow.close()
        await sockets[0].send(json.dumps({"type": "control", "payload": {"fixture_id": 7}}))
        ack = await message(sockets[0], "control_ack")
        assert ack["result"]["ok"] is True and ack["result"]["request"]["fixture_id"] == 7
        assert await ping(sockets[0]) < 500
        results.append({"check": "slow-send client alone closes at deadline; another client receives reliable control acknowledgement and pong", "passed": True})
        detailed, _elapsed = await asyncio.to_thread(http, "/metrics")
        assert detailed["counters"]["send_timeouts"] == 1
        assert detailed["connections"]["active"] == 8
        assert "event_loop_lag" in detailed["timings"]
        assert not errors, errors
        results.append({"check": "bounded metrics record send deadline, shared encoding, queue/send timing and event loop lag", "passed": True})
        for socket in sockets: await socket.close()
        sockets.clear()
        await wait_for(lambda: gateway.realtime_delivery_metrics()["connections"]["active"] == 0)
        final_fast = counts["fast"]
        await asyncio.sleep(.35)
        assert counts["fast"] == final_fast
        results.append({"check": "last disconnect clears writer queues and pauses shared source reads", "passed": True})
        report = {"source": "Isolated ASGI fixtures only; never imported bootstrap/CARLA or contacted live project services",
            "results": results, "normal_ping_ms": timings,
            "normal_ping_median_ms": round(statistics.median(timings), 2),
            "shared_source_calls": {"world": cache.calls, "telemetry": counts["fast"]}, "metrics": detailed,
            "errors": errors}
        OUTPUT.mkdir(parents=True, exist_ok=True)
        (OUTPUT / "network-results.json").write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        print(json.dumps({"passed": len(results), "ping_median_ms": report["normal_ping_median_ms"],
            "ping_max_ms": max(timings), "errors": errors}, ensure_ascii=False))
    finally:
        cache.release.set()
        for socket in sockets: await socket.close()
        server.should_exit = True
        await asyncio.to_thread(thread.join, 3)
        if thread.is_alive(): raise RuntimeError("Isolated fixture ASGI thread failed to stop")


def distribution(values):
    values = sorted(values)
    return {"count": len(values), "median_ms": statistics.median(values) if values else None,
        "p95_ms": values[max(0, math.ceil(len(values) * .95) - 1)] if values else None,
        "max_ms": values[-1] if values else None}


def readonly_source(manifest):
    # Import the installed engine API only in the explicitly requested mode.
    # No bootstrap import, listeners, Actor lifecycle, settings or tick calls.
    import carla
    client = carla.Client("127.0.0.1", 2000)
    client.set_timeout(3)
    world = client.get_world()
    if world.id != manifest["world_id"]:
        raise ValueError("Existing world differs from explicit manifest")
    ego = world.get_actor(manifest["ego"]["id"])
    if ego is None or ego.type_id != manifest["ego"]["type_id"]:
        raise ValueError("Existing ego differs from explicit manifest")
    monitor = ConnectionHealth()
    monitor.observe_rpc(True, world_id=world.id)
    state = SimpleNamespace(world=world, ego=ego, runtime_cache={"rpc_port_open": True}, last_error=None)
    def health(runtime, frame=None, *, include_sensors=False, expected_world=None):
        if frame is not None:
            monitor.observe_frame(frame.frame, world_id=world.id)
        return monitor.snapshot(transport_open=True, world_id=world.id, session_present=True)
    ns = {"state": state, "Any": object, "math": math,
        "connection_health_snapshot": health, "log_backend_exception": lambda tag, error: None}
    source = Path(__file__).resolve().parents[5] / "modules/simulation/services/simulation-service/bootstrap.py"
    wanted = {"actor_snapshot", "truth_actor_snapshot", "truth_frame_metadata", "fast_vehicle_snapshot"}
    tree = ast.parse(source.read_text(encoding="utf-8-sig"))
    nodes = [node for node in tree.body if isinstance(node, ast.FunctionDef) and node.name in wanted]
    if {node.name for node in nodes} != wanted:
        raise ValueError("Production fast collector functions were not found")
    exec(compile(ast.Module(body=nodes, type_ignores=[]), str(source), "exec"), ns)
    return client, world, ego, monitor, ns["fast_vehicle_snapshot"]


def existing_identity(client, manifest):
    world = client.get_world()
    if world.id != manifest["world_id"]:
        raise ValueError("Existing world changed during read-only verification")
    expected = {"ego": manifest["ego"], "camera": manifest["camera"], **manifest.get("sensors", {})}
    actors = {}
    for name, entry in expected.items():
        actor = world.get_actor(entry["id"])
        if actor is None:
            raise ValueError("Existing Actor disappeared: " + name)
        actual = {"id": actor.id, "type_id": actor.type_id,
            "parent_id": actor.parent.id if actor.parent is not None else None,
            "attributes": dict(actor.attributes)}
        if any(actual[key] != entry[key] for key in actual if key in entry):
            raise ValueError("Existing Actor identity/configuration changed: " + name)
        actors[name] = actual
    return {"world_id": str(world.id), "actors": actors}


async def readonly_main(args):
    manifest = json.loads(args.readonly_manifest.read_text(encoding="utf-8-sig"))
    client, world, ego, monitor, collect = await asyncio.to_thread(readonly_source, manifest)
    initial_identity = await asyncio.to_thread(existing_identity, client, manifest)
    fast_cache = LatestSnapshotCache(collect, interval=.05, deduplicate_frame=True)
    source_reads = {"calls": 0, "errors": []}
    def original_status():
        # A separate bounded world collector may wait on the original service;
        # that must not delay the temporary API or the fast vehicle collector.
        source_reads["calls"] += 1
        opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
        try:
            with opener.open(args.status_origin.rstrip("/") + "/api/status", timeout=3) as response:
                return json.load(response)
        except Exception as exc:
            source_reads["errors"].append(str(exc))
            raise
    world_cache = LatestSnapshotCache(original_status, interval=2)
    def fast():
        return {"sensor_session": {"world_id": str(world.id), "ego_id": ego.id,
            "camera_id": manifest["camera"]["id"], "active": True},
            "vehicle_status": fast_cache.read_vehicle()}
    errors = []
    def deny_control(_payload):
        raise RuntimeError("Vehicle control is prohibited in read-only verification")
    gateway.configure_dependencies(gateway.RealtimeGatewayDependencies(
        realtime_status_snapshot=original_status, status_cache=world_cache,
        apply_vehicle_control_payload=deny_control, set_last_error=errors.append,
        sensor_telemetry_snapshot=fast))
    @asynccontextmanager
    async def lifespan(_app):
        fast_cache.start(); gateway.start_realtime_gateway()
        try: yield
        finally: gateway.stop_realtime_gateway(); fast_cache.stop()
    app = FastAPI(lifespan=lifespan)
    app.include_router(gateway.router)
    @app.get("/health")
    async def health():
        return {"ok": True, "vehicle_freshness": fast_cache.read_freshness()}
    origin = "http://127.0.0.1:" + str(args.port)
    server = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=args.port,
        log_level="error", loop="asyncio", lifespan="on"))
    thread = threading.Thread(target=server.run, daemon=True, name="delivery-readonly-asgi")
    thread.start()
    sockets, receivers, samples, health_times, ping_times = [], [], [], [], []
    pending_ping = {}
    started = time.monotonic()
    async def receive(index, socket):
        try:
            async for raw in socket:
                value = json.loads(raw)
                kind = value.get("type")
                if kind == "pong":
                    sent = pending_ping.pop(index, None)
                    if sent is not None:
                        ping_times.append((time.perf_counter() - sent) * 1000)
                elif kind == "sensor_telemetry":
                    vehicle = value.get("vehicle_status") or {}
                    freshness = vehicle.get("status_freshness") or {}
                    original_age = freshness.get("age_ms")
                    delivery_age = value.get("delivery_age_ms", 0)
                    samples.append({"client": index, "elapsed_s": time.monotonic() - started,
                        "world_id": vehicle.get("world_id"), "ego_id": (vehicle.get("ego") or {}).get("id"),
                        "frame_id": vehicle.get("frame_id"), "age_ms": original_age,
                        "delivery_age_ms": delivery_age,
                        "received_age_ms": original_age + delivery_age if original_age is not None else None,
                        "control_source": (vehicle.get("ego") or {}).get("control_source")})
        except Exception as exc:
            errors.append("Client " + str(index) + ": " + str(exc))
    def probe_health():
        opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
        before = time.perf_counter()
        with opener.open(origin + "/health", timeout=2) as response:
            value = json.load(response)
        if value.get("ok") is not True:
            raise ValueError("Read-only service liveness failed")
        return (time.perf_counter() - before) * 1000
    try:
        await wait_for(lambda: server.started)
        for index in range(2):
            socket = await connect(origin.replace("http://", "ws://") + "/ws")
            sockets.append(socket)
            await message(socket, "hello")
            receivers.append(asyncio.create_task(receive(index, socket)))
        started = time.monotonic()
        last_identity_probe = -math.inf
        while time.monotonic() - started < args.duration:
            if time.monotonic() - last_identity_probe >= 5:
                last_identity_probe = time.monotonic()
                if await asyncio.to_thread(existing_identity, client, manifest) != initial_identity:
                    raise ValueError("Existing session identity changed")
                monitor.observe_rpc(True, world_id=world.id)
            for index, socket in enumerate(sockets):
                if index in pending_ping:
                    raise TimeoutError("Previous same-socket ping remained unanswered")
                pending_ping[index] = time.perf_counter()
                await socket.send(json.dumps({"type": "ping"}))
            health_times.append(await asyncio.to_thread(probe_health))
            await asyncio.sleep(.5)
        await asyncio.sleep(.1)
        final_identity = await asyncio.to_thread(existing_identity, client, manifest)
        detailed = gateway.realtime_delivery_metrics()
    finally:
        for socket in sockets: await socket.close()
        for task in receivers:
            if not task.done(): task.cancel()
        await asyncio.gather(*receivers, return_exceptions=True)
        server.should_exit = True
        await asyncio.to_thread(thread.join, 4)
        if thread.is_alive():
            raise RuntimeError("Read-only temporary service did not stop")
    measured = [item for item in samples if item["received_age_ms"] is not None]
    mismatched = any(item["world_id"] != str(world.id) or item["ego_id"] != ego.id for item in measured)
    summary = {"mode": "Existing CARLA getters + production fast collector and WS hub, read-only integration; not deployed API acceptance",
        "duration_s": time.monotonic() - started, "world_id": str(world.id), "ego_id": ego.id,
        "clients": 2, "client_samples": {str(index): sum(item["client"] == index for item in measured) for index in range(2)},
        "actual_observed_frames": len({item["frame_id"] for item in measured}),
        "received_age": distribution([item["received_age_ms"] for item in measured]),
        "ping": distribution(ping_times), "health": distribution(health_times),
        "control_observed": any(item["control_source"] == "carla_vehicle_control" for item in measured),
        "source_mismatch": mismatched, "existing_session_unchanged": final_identity == initial_identity,
        "world_status_source": source_reads, "errors": errors}
    report = {"summary": summary, "metrics": detailed, "initial_identity": initial_identity,
        "final_identity": final_identity, "samples": samples}
    output = args.output or OUTPUT / "readonly-network-results.json"
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(summary, ensure_ascii=False))
    if (not measured or mismatched or errors or not summary["existing_session_unchanged"]
            or any(not count for count in summary["client_samples"].values())
            or summary["received_age"]["p95_ms"] >= 500
            or not ping_times or summary["ping"]["p95_ms"] >= 500
            or not health_times or summary["health"]["p95_ms"] >= 500):
        raise SystemExit(1)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--readonly-manifest", type=Path)
    parser.add_argument("--duration", type=float, default=60)
    parser.add_argument("--port", type=int, default=8158)
    parser.add_argument("--status-origin", default="http://127.0.0.1:8001")
    parser.add_argument("--output", type=Path)
    options = parser.parse_args()
    if not 0 < options.duration <= 600:
        parser.error("duration must be between 0 and 600 seconds")
    asyncio.run(readonly_main(options) if options.readonly_manifest else main())
