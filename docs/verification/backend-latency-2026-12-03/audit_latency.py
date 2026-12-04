"""Bounded read-only GET/WS latency acceptance probe; no app/CARLA imports.

Example: python audit_latency.py --origin http://127.0.0.1:8001 --duration 60
All requested paths are hard-coded reads. A nonzero exit is a failed gate,
including empty/no-measurement output; raw compact evidence is always saved.
"""
from __future__ import annotations

import argparse
import asyncio
from datetime import datetime, timezone
import json
import math
from pathlib import Path
import statistics
import time
import urllib.parse
import urllib.request

from websockets.asyncio.client import connect


def finite(value):
    return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value)


def spread(values):
    values = sorted(float(value) for value in values if finite(value))
    if not values:
        return {"count": 0, "min": None, "median": None, "p95": None, "max": None}
    return {"count": len(values), "min": round(values[0], 3),
            "median": round(statistics.median(values), 3),
            "p95": round(values[max(0, math.ceil(.95 * len(values)) - 1)], 3), "max": round(values[-1], 3)}


def selected(value, keys):
    return {key: value.get(key) for key in keys} if isinstance(value, dict) else {}


def compact_status(data):
    data = data if isinstance(data, dict) else {}
    result = selected(data, ("connected", "current_map", "world_id", "frame_id", "simulation_time"))
    result["ego_id"] = (data.get("ego") or {}).get("id")
    result["status_freshness"] = selected(data.get("status_freshness"),
        ("state", "sequence", "updated_at", "age_ms", "collection_ms", "in_flight", "last_error"))
    result["connection_health"] = selected(data.get("connection_health") or data.get("engine_health"),
        ("source", "world_id", "observed_at", "status", "connected", "rpc_age_ms", "frame", "frame_age_ms", "frame_progressing"))
    result["sensors"] = {key: {**selected(sensor, ("status", "source", "sensor_id", "parent_id", "generation", "frame",
        "measurement_time", "age_ms", "measured_hz", "measurement_hz", "received_at")),
        "config": selected(sensor.get("config"), ("configured_hz", "rotation_hz", "channels", "range_m", "rays_per_direction", "parallel_workers", "model")),
        "scan": selected(sensor.get("values"), ("scan_duration_ms", "query", "parallel_workers", "ray_count", "scan_synchronization")),
        "has_values": bool(sensor.get("values"))}
        for key, sensor in (data.get("sensor_telemetry") or {}).get("sensors", {}).items() if isinstance(sensor, dict)}
    result["diagnostics"] = selected(data.get("diagnostics") or data.get("performance") or data.get("latency_diagnostics"),
        ("event_loop_lag_ms", "event_loop", "fast_cache", "ws", "video", "processing"))
    result["stream"] = selected(data.get("stream"), ("width", "height", "fps", "quality", "preset", "encoded_fps", "h264_encoder"))
    return result


def compact_message(data):
    result = {"type": data.get("type"), "server_time": data.get("time")}
    if result["type"] in ("hello", "state"):
        result["status"] = compact_status(data.get("status"))
    elif result["type"] == "sensor_telemetry":
        result["session"] = selected(data.get("sensor_session"), ("active", "world_id", "ego_id", "camera_id"))
        result["vehicle"] = compact_status(data.get("vehicle_status"))
        result["callback"] = compact_status(data)
        result["engine_health"] = selected(data.get("engine_health"),
            ("source", "world_id", "observed_at", "status", "connected", "rpc_age_ms", "frame_age_ms"))
    return result


def phase_at(elapsed, duration, schedule="staged"):
    return "all_clients" if schedule == "simultaneous" else ("single_fast", "two_fast", "two_fast_one_slow")[min(2, int(elapsed / (duration / 3)))]


def read_get(origin, path, timeout, maximum):
    started = time.monotonic()
    try:
        opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
        with opener.open(origin + path, timeout=timeout) as response:
            raw = response.read(maximum + 1)
            code = response.status
        if len(raw) > maximum:
            raise ValueError("Response exceeded bounded read limit")
        parsed_at = time.monotonic()
        data = json.loads(raw)
        if not isinstance(data, dict) or not data:
            raise ValueError("Empty or non-object JSON is not usable observation data")
        return {"ok": code == 200, "code": code, "bytes": len(raw),
            "duration_ms": round((time.monotonic() - started) * 1000, 3),
            "parse_ms": round((time.monotonic() - parsed_at) * 1000, 3),
            "data": compact_status(data), "health": selected(data,
                ("ok", "status", "status_freshness", "event_loop_lag_ms", "diagnostics", "fast_freshness", "fast_cache"))}
    except Exception as exc:
        return {"ok": False, "duration_ms": round((time.monotonic() - started) * 1000, 3), "error": str(exc)}


async def collect(args):
    start = time.monotonic()
    started = datetime.now(timezone.utc).isoformat()
    rows, clients, http = [], {}, []
    elapsed = lambda: time.monotonic() - start

    async def http_loop(path, interval):
        due = 0.0
        while due < args.duration:
            await asyncio.sleep(max(0, due - elapsed()))
            if elapsed() >= args.duration:
                break
            at = elapsed()
            result = await asyncio.to_thread(read_get, args.origin, path, args.timeout, args.max_message_bytes)
            http.append({"path": path, "elapsed_s": round(at, 4), "phase": phase_at(at, args.duration, args.schedule), **result})
            due = max(due + interval, elapsed() + .05)

    async def client(name, delay, read_delay=0):
        await asyncio.sleep(delay)
        meta = {"name": name, "read_delay_s": read_delay, "start_s": round(elapsed(), 4), "errors": []}
        clients[name] = meta
        try:
            async with connect(args.ws_url, max_size=args.max_message_bytes, max_queue=1,
                compression=None, ping_interval=None, open_timeout=args.timeout, close_timeout=2,
                proxy=None) as socket:
                meta["connected_s"] = round(elapsed(), 4)
                while elapsed() < args.duration:
                    try:
                        raw = await asyncio.wait_for(socket.recv(), max(.001, args.duration - elapsed()))
                    except asyncio.TimeoutError:
                        break
                    at, wall = elapsed(), time.time()
                    decode_at = time.monotonic()
                    message = json.loads(raw)
                    row = {"client": name, "elapsed_s": round(at, 4), "phase": phase_at(at, args.duration, args.schedule),
                        "bytes": len(raw.encode("utf-8")) if isinstance(raw, str) else len(raw),
                        "parse_ms": round((time.monotonic() - decode_at) * 1000, 3), **compact_message(message)}
                    if finite(row.get("server_time")):
                        row["envelope_age_ms"] = round((wall - row["server_time"]) * 1000, 3)
                    rows.append(row)
                    if read_delay:
                        await asyncio.sleep(min(read_delay, max(0, args.duration - elapsed())))
        except Exception as exc:
            meta["errors"].append({"elapsed_s": round(elapsed(), 4), "error": str(exc)})
        finally:
            meta["closed_s"] = round(elapsed(), 4)

    second_start = args.duration / 3 if args.schedule == "staged" else 0
    slow_start = args.duration * 2 / 3 if args.schedule == "staged" else 0
    tasks = [http_loop("/health", args.health_interval), http_loop("/api/status", args.status_interval),
             client("fast_a", 0), client("fast_b", second_start), client("slow", slow_start, args.slow_read_delay)]
    await asyncio.gather(*tasks)
    return {"mode": "genuine read-only GET/WS; no app/CARLA imports, media, pointcloud, control or native sensor subscription",
        "started_at": started, "finished_at": datetime.now(timezone.utc).isoformat(),
        "actual_duration_s": round(elapsed(), 3), "config": vars(args), "http": http,
        "clients": clients, "messages": sorted(rows, key=lambda row: row["elapsed_s"])}


def summarize(result):
    args, rows, http = result["config"], result["messages"], result["http"]
    def channel(selected_rows, kind):
        records = [row for row in selected_rows if row["type"] in kind]
        times = [row["elapsed_s"] for row in records]
        return {"count": len(records), "interval_ms": spread([(b-a)*1000 for a, b in zip(times, times[1:])]),
            "bytes": spread([row["bytes"] for row in records]),
            "envelope_age_ms": spread([row.get("envelope_age_ms") for row in records]),
            "vehicle_age_ms": spread([(row.get("vehicle", {}).get("status_freshness") or {}).get("age_ms") for row in records]),
            "world_age_ms": spread([(row.get("status", {}).get("status_freshness") or {}).get("age_ms") for row in records])}
    def client_summary(selected_rows):
        return {"fast": channel(selected_rows, ("sensor_telemetry",)), "world": channel(selected_rows, ("state", "hello"))}
    clients = {name: {**meta, **client_summary([row for row in rows if row["client"] == name])}
               for name, meta in result["clients"].items()}
    phases = {phase: client_summary([row for row in rows if row["client"] == "fast_a" and row["phase"] == phase])
        for phase in (("all_clients",) if args.get("schedule") == "simultaneous" else ("single_fast", "two_fast", "two_fast_one_slow"))}
    sessions, maps, sensors, configs = set(), set(), {}, {}
    frames, sensor_frames, scans = [], {}, []
    for row in rows:
        if row["client"] != "fast_a":
            continue
        status = row.get("status") or {}
        if status.get("current_map"):
            maps.add(status["current_map"])
        if finite(status.get("frame_id")):
            frames.append(status["frame_id"])
        session = row.get("session") or {}
        if session.get("world_id") is not None and session.get("ego_id") is not None:
            sessions.add((str(session["world_id"]), session["ego_id"], session.get("camera_id")))
        for key, value in (row.get("callback", {}).get("sensors") or {}).items():
            if value.get("has_values") and finite(value.get("frame")):
                sensor_frames.setdefault(key, set()).add(value["frame"])
            if value.get("source") is not None:
                sensors.setdefault(key, set()).add(tuple(value.get(field) for field in ("source", "sensor_id", "parent_id", "generation")))
                configs.setdefault(key, set()).add(json.dumps(value.get("config"), sort_keys=True))
            scan = value.get("scan") or {}
            if key == "ultrasonic" and finite(scan.get("scan_duration_ms")):
                token = (value.get("frame"), value.get("received_at"))
                if not any(item["token"] == token for item in scans):
                    scans.append({"token": token, "duration_ms": scan["scan_duration_ms"],
                        "measured_hz": value.get("measured_hz") or value.get("measurement_hz"), **scan})
    fast = [row for row in rows if row["client"] == "fast_a" and row["type"] == "sensor_telemetry"]
    sensor_age = {key: spread([(row.get("callback", {}).get("sensors", {}).get(key) or {}).get("age_ms") for row in fast])
                  for key in args["required_sensors"]}
    summary = {"http": {path: {"duration_ms": spread([row["duration_ms"] for row in http if row["path"] == path and row["ok"]]),
        "errors": [row for row in http if row["path"] == path and not row["ok"]]} for path in ("/health", "/api/status")},
        "clients": clients, "primary_by_phase": phases, "identity": {"sessions": sorted(sessions), "maps": sorted(maps),
        "sensors": {key: sorted(values, key=str) for key, values in sensors.items()},
        "sensor_configs": {key: [json.loads(value) for value in sorted(values)] for key, values in configs.items()}},
        "world_frames": {"count": len(set(frames)), "first": frames[0] if frames else None, "last": frames[-1] if frames else None},
        "sensor_distinct_frames": {key: len(values) for key, values in sensor_frames.items()}, "sensor_age_ms": sensor_age,
        "proximity": {"distinct_scans": len(scans), "scan_duration_ms": spread([row["duration_ms"] for row in scans]), "scans": scans}}
    gates = []
    def gate(name, passed, actual, requirement):
        gates.append({"name": name, "passed": bool(passed), "actual": actual, "requirement": requirement})
    for path in ("/health", "/api/status"):
        metric = summary["http"][path]
        gate(path + ":data", metric["duration_ms"]["count"] >= 2 and not metric["errors"], metric, ">=2 successful samples and zero errors")
    for name in ("fast_a", "fast_b"):
        value = clients.get(name) or {}
        gate(name + ":data", value.get("fast", {}).get("count", 0) >= args["min_fast_messages"] and
             value.get("world", {}).get("count", 0) >= 2 and not value.get("errors"),
             {"fast": value.get("fast", {}).get("count", 0), "world": value.get("world", {}).get("count", 0), "errors": value.get("errors")},
             f'>={args["min_fast_messages"]} fast messages, >=2 world messages, no errors')
        measured_vehicles = [row["vehicle"] for row in rows if row["client"] == name and row["type"] == "sensor_telemetry"
            and row.get("vehicle", {}).get("ego_id") is not None and finite(row.get("vehicle", {}).get("frame_id"))]
        vehicle_frames = {item["frame_id"] for item in measured_vehicles}
        gate(name + ":vehicle_data", len(vehicle_frames) >= 2, {"measured_count": len(measured_vehicles), "distinct_frames": len(vehicle_frames)},
             "vehicle observations include ego and >=2 distinct genuine world frames; no-data fails")
    slow = clients.get("slow") or {}
    gate("slow:data", slow.get("fast", {}).get("count", 0) >= 1 and not slow.get("errors"), slow.get("fast", {}).get("count", 0), "slow reader receives >=1 fast message; other clients compared separately")
    gate("identity:session", len(sessions) == 1, sorted(sessions), "one nonempty world/ego/camera identity")
    gate("identity:map", len(maps) == 1, sorted(maps), "one nonempty map")
    for key in args["required_sensors"]:
        identities = sensors.get(key, set())
        valid_source = len(identities) == 1 and all(
            item[0] == ("carla_ray_cast" if key == "ultrasonic" else "carla") and
            (key == "ultrasonic" or isinstance(item[1], int) and not isinstance(item[1], bool) and item[1] >= 0) and
            bool(sessions) and all(item[2] == session[1] for session in sessions) for item in identities)
        gate("sensor:" + key, valid_source and len(sensor_frames.get(key, set())) >= 2,
             {"identities": sorted(identities, key=str), "frames": len(sensor_frames.get(key, set()))}, "one valid sensor identity and >=2 distinct measured frames; empty/no-data fails")
        gate("sensor_config:" + key, len(configs.get(key, set())) == 1,
             len(configs.get(key, set())), "one stable nonempty source configuration")
    gate("world:progress", len(set(frames)) >= 2 and frames[-1] > frames[0] if frames else False,
         summary["world_frames"], "world frames genuinely advance")
    expected_world, expected_ego = args.get("expected_world"), args.get("expected_ego")
    if expected_world is not None:
        gate("identity:expected_world", bool(sessions) and all(item[0] == expected_world for item in sessions), sorted(sessions), expected_world)
    if expected_ego is not None:
        gate("identity:expected_ego", bool(sessions) and all(item[1] == expected_ego for item in sessions), sorted(sessions), expected_ego)
    checks = {"health_p95_ms": summary["http"]["/health"]["duration_ms"]["p95"],
        "vehicle_age_p95_ms": clients.get("fast_a", {}).get("fast", {}).get("vehicle_age_ms", {}).get("p95"),
        "fast_interval_p95_ms": clients.get("fast_a", {}).get("fast", {}).get("interval_ms", {}).get("p95")}
    for key, maximum in args["gates"].items():
        actual = checks.get(key)
        gate(key, actual is not None and actual < maximum, actual, f"< {maximum}; missing data fails")
    for key, metric in (("fast_interval_p95_ms", "interval_ms"), ("vehicle_age_p95_ms", "vehicle_age_ms")):
        actual = clients.get("fast_b", {}).get("fast", {}).get(metric, {}).get("p95")
        maximum = args["gates"][key]
        gate("fast_b:" + key, actual is not None and actual < maximum, actual, f"< {maximum}; second fast client also must pass")
    summary["gates"], summary["passed"] = gates, all(item["passed"] for item in gates)
    return summary


def arguments():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--origin", default="http://127.0.0.1:8001")
    parser.add_argument("--duration", type=float, default=60)
    parser.add_argument("--output", default=str(Path(__file__).resolve().parent / "baseline"))
    parser.add_argument("--schedule", choices=("staged", "simultaneous"), default="staged")
    parser.add_argument("--health-interval", type=float, default=5)
    parser.add_argument("--status-interval", type=float, default=10)
    parser.add_argument("--slow-read-delay", type=float, default=1.5)
    parser.add_argument("--timeout", type=float, default=5)
    parser.add_argument("--max-message-bytes", type=int, default=4*1024*1024)
    parser.add_argument("--min-fast-messages", type=int, default=10)
    parser.add_argument("--required-sensors", default="lidar,camera,radar,gnss,imu,ultrasonic")
    parser.add_argument("--expected-world")
    parser.add_argument("--expected-ego", type=int)
    parser.add_argument("--gate", action="append", default=[], metavar="KEY=MAX",
        help="Override health_p95_ms=100, vehicle_age_p95_ms=500 or fast_interval_p95_ms=350")
    args = parser.parse_args()
    split = urllib.parse.urlsplit(args.origin)
    if split.scheme not in ("http", "https") or not split.netloc or split.path not in ("", "/") or split.query or split.fragment or split.username:
        parser.error("origin must be an http(s) scheme+host, without credentials/path/query")
    if not 3 <= args.duration <= 3600 or min(args.health_interval, args.status_interval, args.slow_read_delay, args.timeout) <= 0:
        parser.error("duration must be 3..3600 and intervals/timeouts must be positive")
    args.origin = args.origin.rstrip("/")
    args.ws_url = urllib.parse.urlunsplit(("wss" if split.scheme == "https" else "ws", split.netloc, "/ws", "", ""))
    args.required_sensors = [key.strip() for key in args.required_sensors.split(",") if key.strip()]
    if not args.required_sensors or args.min_fast_messages < 1 or not 1024 <= args.max_message_bytes <= 16*1024*1024:
        parser.error("nonempty required sensors, positive min messages and 1KiB..16MiB bounded messages required")
    args.gates = {"health_p95_ms": 100, "vehicle_age_p95_ms": 500, "fast_interval_p95_ms": 350}
    for value in args.gate:
        try:
            key, maximum = value.split("=", 1)
            maximum = float(maximum)
            if key not in args.gates or not finite(maximum) or maximum <= 0:
                raise ValueError()
            args.gates[key] = maximum
        except ValueError:
            parser.error("invalid --gate " + value)
    return args


async def main():
    args = arguments()
    result = await collect(args)
    result["summary"] = summarize(result)
    output = Path(args.output)
    output.mkdir(parents=True, exist_ok=True)
    (output / "observations.json").write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    (output / "summary.json").write_text(json.dumps(result["summary"], ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    summary = result["summary"]
    print(json.dumps({"output": str(output), "elapsed_s": result["actual_duration_s"], "passed": summary["passed"],
        "http": summary["http"], "primary": summary["clients"].get("fast_a"),
        "failed_gates": [item for item in summary["gates"] if not item["passed"]]}, ensure_ascii=False))
    return 0 if result["summary"]["passed"] else 2


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
