"""Real HTTP/WebSocket fault validation against an isolated fixture service.

This never imports bootstrap or CARLA and never contacts the real engine.
Optional --live-baseline performs only a small number of GETs on the already
running business API; it does not inject faults or change its configuration.
"""
from __future__ import annotations

import argparse
import asyncio
from contextlib import asynccontextmanager
import json
from pathlib import Path
import statistics
import sys
import threading
import time
import urllib.request


ROOT = Path(__file__).resolve().parents[5]
BACKEND = ROOT / "modules/simulation/services/simulation-service"
sys.path.insert(0, str(BACKEND))
OUTPUT = ROOT / "docs" / "verification" / "carla-stability-2026-12-03"
ORIGIN = "http://127.0.0.1:8159"
WS_ORIGIN = "ws://127.0.0.1:8159/ws"
LATENCY_LIMIT_MS = 500


def request_json(url, timeout=5):
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    start = time.perf_counter()
    with opener.open(url, timeout=timeout) as response:
        data = json.load(response)
    return data, round((time.perf_counter() - start) * 1000, 2)


async def http_json(path):
    return await asyncio.to_thread(request_json, ORIGIN + path)


async def until(predicate, message, timeout=5):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if predicate():
            return
        await asyncio.sleep(.02)
    raise AssertionError(message)


async def message_of_type(socket, kind, timeout=3):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        value = json.loads(await asyncio.wait_for(socket.recv(), max(.01, deadline - time.monotonic())))
        if value.get("type") == kind:
            return value
    raise AssertionError(f"WebSocket did not deliver {kind}")


async def ping_latency(socket):
    start = time.perf_counter()
    await socket.send(json.dumps({"type": "ping"}))
    await message_of_type(socket, "pong")
    return round((time.perf_counter() - start) * 1000, 2)


class FaultSource:
    def __init__(self):
        self.lock = threading.Lock()
        self.mode = "live"
        self.calls = 0
        self.active = 0
        self.max_active = 0
        self.entered = threading.Event()
        self.release = threading.Event()

    def set_mode(self, mode):
        with self.lock:
            self.mode = mode
        if mode == "blocked":
            self.entered.clear()
            self.release.clear()

    def __call__(self):
        with self.lock:
            self.calls += 1
            self.active += 1
            self.max_active = max(self.max_active, self.active)
            mode, frame = self.mode, self.calls
        try:
            if mode == "blocked":
                self.entered.set()
                if not self.release.wait(15):
                    raise TimeoutError("isolated fixture gate exceeded cleanup deadline")
            if mode == "fault":
                raise RuntimeError("isolated fixture CARLA RPC failure")
            return {"connected": True, "current_map": "ISOLATED_FIXTURE_WORLD",
                    "frame_id": frame, "simulation_time": frame * .1,
                    "ego": {"id": 99}, "actors": [], "fixture": True,
                    "sensor_telemetry": {"received_at": time.time(), "sensors": {"camera": {
                        "status": "live", "source": "carla", "received_at": time.time(),
                        "age_ms": 0, "frame": frame, "values": {"width": 1280, "height": 720}}}}}
        finally:
            with self.lock:
                self.active -= 1


class FaultControl:
    def __init__(self):
        self.lock = threading.Lock()
        self.entered = threading.Event()
        self.release = threading.Event()
        self.calls = 0
        self.active = 0
        self.max_active = 0

    def __call__(self, payload):
        with self.lock:
            self.calls += 1
            self.active += 1
            self.max_active = max(self.max_active, self.active)
        try:
            self.entered.set()
            if not self.release.wait(15):
                raise TimeoutError("isolated control gate exceeded cleanup deadline")
            return {"ok": True, "fixture": True, "request": payload.get("fixture_id")}
        finally:
            with self.lock:
                self.active -= 1


def latency_summary(samples):
    values = sorted(samples)
    return {"count": len(values), "min_ms": min(values),
            "median_ms": round(statistics.median(values), 2), "max_ms": max(values),
            "limit_ms": LATENCY_LIMIT_MS, "samples_ms": samples}


async def isolated_validation():
    from fastapi import FastAPI
    import uvicorn
    from websockets.asyncio.client import connect
    from infrastructure.carla.realtime_snapshot_cache import LatestSnapshotCache
    from interfaces.websocket import realtime_gateway as gateway

    source, control = FaultSource(), FaultControl()
    cache = LatestSnapshotCache(source, interval=.1, stale_after=3.0)
    errors = []
    gateway.configure_dependencies(gateway.RealtimeGatewayDependencies(
        realtime_status_snapshot=source, apply_vehicle_control_payload=control,
        set_last_error=errors.append, status_cache=cache, control_timeout=.25))

    @asynccontextmanager
    async def lifespan(_app):
        gateway.start_realtime_gateway()
        try:
            yield
        finally:
            source.release.set()
            control.release.set()
            gateway.stop_realtime_gateway()

    app = FastAPI(lifespan=lifespan)
    app.include_router(gateway.router)

    @app.get("/health")
    async def health():
        return {"ok": True, "fixture": True}

    @app.get("/api/status")
    async def status():
        return cache.read()

    @app.get("/fixture/gateway-tasks")
    async def gateway_tasks():
        # This inspection route exists only in the isolated fixture service.
        tasks = []
        for task in asyncio.all_tasks():
            code = getattr(task.get_coro(), "cr_code", None)
            if code is not None and Path(code.co_filename).name == "realtime_gateway.py" and not task.done():
                tasks.append(code.co_name)
        return {"count": len(tasks), "tasks": sorted(tasks)}

    server = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=8159,
                                          log_level="warning", access_log=False))
    thread = threading.Thread(target=server.run, daemon=True, name="isolated-fault-api")
    clients = []
    checks, metrics = [], {}

    def passed(check, **details):
        checks.append({"check": check, "passed": True, **details})

    try:
        thread.start()
        await until(lambda: server.started, "isolated service did not start")
        await until(lambda: cache.read().get("frame_id", 0) > 0, "collector did not publish first fixture")
        for _ in range(6):
            socket = await connect(WS_ORIGIN, proxy=None)
            clients.append(socket)
            hello = await message_of_type(socket, "hello")
            assert hello["status"]["fixture"] is True
        assert source.max_active == 1
        passed("six real WebSocket clients share one collector and receive cached fixture status")

        source.set_mode("blocked")
        await until(source.entered.is_set, "collector did not enter fault gate")
        block_start = time.monotonic()
        calls_at_block = source.calls
        frozen_frame = cache.read()["frame_id"]
        health_samples, status_samples, ping_samples = [], [], []
        while time.monotonic() - block_start < 3.4:
            health, health_ms = await http_json("/health")
            status, status_ms = await http_json("/api/status")
            assert health == {"ok": True, "fixture": True}
            assert status["frame_id"] == frozen_frame
            health_samples.append(health_ms)
            status_samples.append(status_ms)
            ping_samples.append(await ping_latency(clients[len(ping_samples) % len(clients)]))
            await asyncio.sleep(.12)
        assert source.calls == calls_at_block, "blocked collector must not queue or launch another collection"
        assert source.max_active == 1
        stale = cache.read()
        assert stale["status_freshness"]["state"] == "stale", stale
        assert stale["sensor_telemetry"]["sensors"]["camera"]["status"] == "stale", stale
        assert stale["sensor_telemetry"]["sensors"]["camera"]["age_ms"] >= 3000
        for label, samples in (("health", health_samples), ("status", status_samples), ("ping", ping_samples)):
            metrics[f"blocked_collector_{label}"] = latency_summary(samples)
            assert max(samples) < LATENCY_LIMIT_MS, (label, samples)
        passed("collector blocked for more than three seconds leaves HTTP health/status and six-client ping responsive",
               blocked_seconds=round(time.monotonic() - block_start, 3), collector_calls_while_blocked=1)
        passed("cached frame remains unchanged and becomes explicitly stale; sensor ages continue increasing")

        started = time.perf_counter()
        extra = await connect(WS_ORIGIN, proxy=None)
        clients.append(extra)
        extra_hello = await message_of_type(extra, "hello")
        extra_ms = round((time.perf_counter() - started) * 1000, 2)
        assert extra_hello["status"]["status_freshness"]["state"] == "stale"
        assert extra_ms < LATENCY_LIMIT_MS
        passed("new WebSocket handshake and hello remain responsive during blocked collection", hello_ms=extra_ms)

        source.set_mode("live")
        source.release.set()
        await until(lambda: cache.read().get("frame_id", 0) > frozen_frame,
                    "collector did not recover after fault release")
        await until(lambda: cache.read()["status_freshness"]["state"] == "live", "collector did not become fresh")
        passed("releasing blocked collection resumes latest measurements without rebuilding fixture world")

        source.set_mode("fault")
        await until(lambda: cache.read()["status_freshness"]["state"] == "fault", "collector exception was not explicit")
        fault, fault_http_ms = await http_json("/api/status")
        assert "isolated fixture CARLA RPC failure" in json.dumps(fault)
        assert fault_http_ms < LATENCY_LIMIT_MS
        source.set_mode("live")
        await until(lambda: cache.read()["status_freshness"]["state"] == "live", "collector did not recover from exception")
        passed("collector exceptions are explicit cached faults and recover on the next successful collection")

        await clients[0].send(json.dumps({"type": "control", "payload": {"fixture_id": "blocked"}}))
        await until(control.entered.is_set, "control did not enter isolated fault gate")
        control_ping = await ping_latency(clients[0])
        control_health = (await http_json("/health"))[1]
        assert max(control_ping, control_health) < LATENCY_LIMIT_MS
        metrics["blocked_control"] = {"same_socket_ping_ms": control_ping, "health_ms": control_health}
        for index, socket in enumerate(clients[1:]):
            await socket.send(json.dumps({"type": "control", "payload": {"fixture_id": f"busy-{index}"}}))
            ack = await message_of_type(socket, "control_ack")
            assert ack["ok"] is False, ack
        assert control.calls == 1 and control.max_active == 1
        passed("blocked control does not block same-socket ping or HTTP and rejects other clients without a queue")
        timed_out = await message_of_type(clients[0], "control_ack")
        assert timed_out["ok"] is False and timed_out["result"]["code"] == "control_timeout", timed_out
        assert "未知" in timed_out["result"]["error"], timed_out
        await clients[-1].send(json.dumps({"type": "control", "payload": {"fixture_id": "after-timeout"}}))
        still_busy = await message_of_type(clients[-1], "control_ack")
        assert still_busy["result"]["code"] == "control_busy", still_busy
        assert control.calls == 1 and control.active == 1
        passed("control timeout reports an unknown execution result and cannot release the slot while native work is still running")
        control.release.set()
        await until(lambda: control.active == 0, "released control did not finish")

        for socket in clients:
            await socket.close()
        clients.clear()
        task_deadline = time.monotonic() + 3
        while True:
            task_state = (await http_json("/fixture/gateway-tasks"))[0]
            if task_state["count"] == 0 or time.monotonic() >= task_deadline:
                break
            await asyncio.sleep(.02)
        assert task_state["count"] == 0, task_state
        passed("all fixture WebSocket clients close cleanly and sender/receiver/control acknowledgement tasks are released")

        source.set_mode("blocked")
        await until(source.entered.is_set, "collector did not reenter fault gate for lifecycle test")
        stopped = cache.stop(join_timeout=.05)
        assert stopped is False, "stop should report an uninterruptible collector"
        assert cache.start() is False, "start must not spawn a replacement while old collector is blocked"
        assert source.max_active == 1
        source.set_mode("live")
        source.release.set()
        await until(lambda: source.active == 0, "stopped collector did not leave callback")
        await until(lambda: cache.stop(join_timeout=.01), "collector thread did not terminate after release")
        assert cache.start() is True
        await until(lambda: cache.read()["status_freshness"]["state"] == "live", "collector could not restart cleanly")
        passed("stop during blocked callback prevents duplicate workers; restart succeeds only after old worker exits")
        assert source.max_active == 1 and control.max_active == 1
        assert errors == [], errors

        return {"date": "2026-12-03", "mode": "isolated fixture, real HTTP and WebSocket on loopback temporary port",
                "engine_access": "none; bootstrap and CARLA never imported; live engine/API never receives injected faults",
                "checks": checks, "metrics": metrics,
                "bounds": {"clients": 7, "collector_max_active": source.max_active,
                           "control_max_active": control.max_active}, "gateway_errors": errors,
                "limitations": ["The source is a fixture, so this is not a real CARLA or graphics-driver stability result.",
                                "This checks the production gateway/cache against an isolated API; bootstrap wiring is verified separately.",
                                "The blocking fixture waits on a thread Event; it does not reproduce native code holding the Python GIL or a process crash."]}
    finally:
        source.release.set()
        control.release.set()
        for socket in clients:
            await socket.close()
        server.should_exit = True
        await asyncio.to_thread(thread.join, 5)
        if thread.is_alive():
            raise AssertionError("isolated API did not shut down")


def live_baseline():
    rows = []
    for index in range(4):
        row = {"sample": index + 1}
        try:
            value, elapsed = request_json("http://127.0.0.1:8001/api/status", timeout=5)
            row.update(http_ms=elapsed, connected=value.get("connected"), current_map=value.get("current_map"),
                       ego_id=(value.get("ego") or {}).get("id"), frame_id=value.get("frame_id"),
                       simulation_time=value.get("simulation_time"), phase=value.get("phase"),
                       sensors={kind: {key: sensor.get(key) for key in ("status", "frame", "age_ms", "measured_hz")}
                                for kind, sensor in (value.get("sensor_telemetry") or {}).get("sensors", {}).items()
                                if kind in {"camera", "lidar", "gnss"}})
        except Exception as exc:
            row["error"] = str(exc)
        rows.append(row)
        if index < 3:
            time.sleep(1)
    return {"date": "2026-12-03", "mode": "read-only observation of existing business API; no mutations or injected faults",
            "samples": rows, "limitations": ["Four GET samples are not a long-duration stability test or a before/after benchmark."]}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--live-baseline", action="store_true", help="Only perform four read-only GETs on the existing API")
    args = parser.parse_args()
    OUTPUT.mkdir(parents=True, exist_ok=True)
    report = live_baseline() if args.live_baseline else asyncio.run(isolated_validation())
    destination = OUTPUT / ("live-readonly-baseline.json" if args.live_baseline else "fault-isolation.json")
    destination.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(report, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
