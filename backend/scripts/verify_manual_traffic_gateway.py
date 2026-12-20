"""Verify keyboard HTTP, real CARLA traffic review, and the gateway event archive."""

from __future__ import annotations

import argparse
from contextlib import contextmanager
from http.client import HTTPConnection
import json
import math
import os
from pathlib import Path
import socket
from tempfile import TemporaryDirectory
from threading import Thread
import time
from unittest.mock import patch

from verify_manual_traffic_review import (
    Driver, TRIALS, isolated_port, require, route, tick, verify,
)
from verify_world_dynamics import DT

from infrastructure.carla.manual_traffic_review import read_sample, read_stop_lines
from infrastructure.carla.manual_turn_policy import load_turn_policy


@contextmanager
def gateway(directory, args):
    import uvicorn

    environment = {
        "CARLA_HOST": "127.0.0.1",
        "CARLA_PORT": str(args.port),
        "CARLA_ROOT": str(args.carla_root.resolve()),
        "AISTAR_AUTO_START_CARLA": "0",
        "AISTAR_AUTO_CONNECT_CARLA": "0",
        "AISTAR_DATA_DIR": str(directory),
        "AISTAR_RAW_SENSOR_ARCHIVE_DIR": str(directory / "raw"),
        "AISTAR_SESSION_CHECKPOINT_FILE": str(directory / "checkpoint.json"),
        "AISTAR_RESUME_SESSION_FILE": "",
        "AISTAR_ENABLE_RUN_EXECUTION": "0",
        "AW_HIL_CARLA_EXECUTION_KEY": "",
    }
    require(not any(directory.iterdir()), "Gateway data directory must be empty before import")
    with patch.dict(os.environ, environment):
        import main  # Resolve the original data owner through the local compatibility entry.
        import bootstrap

        require(bootstrap.DATA_DIR == directory.resolve() and bootstrap.CARLA_PORT == args.port
                and not bootstrap.AUTO_START_CARLA and not bootstrap.AUTO_CONNECT_CARLA
                and bootstrap.state.world is None and not bootstrap.state.event_log,
                "Gateway did not import in isolated, disconnected mode")
        with socket.socket() as listener:
            listener.bind(("127.0.0.1", 0))
            server = uvicorn.Server(uvicorn.Config(bootstrap.app, lifespan="off", log_level="warning",
                                                   access_log=False))
            thread = Thread(target=server.run, kwargs={"sockets": [listener]}, daemon=True)
            thread.start()
            transport = HTTPConnection("127.0.0.1", listener.getsockname()[1], timeout=3.)
            try:
                deadline = time.monotonic() + 5.
                while not server.started and thread.is_alive() and time.monotonic() < deadline:
                    time.sleep(.01)
                require(server.started, "Isolated gateway HTTP listener did not start")
                bootstrap.keyboard_control.start()
                bootstrap.manual_traffic_monitor.start()
                yield bootstrap, transport
            finally:
                bootstrap.manual_traffic_monitor.close()
                bootstrap.keyboard_control.close()
                transport.close()
                server.should_exit = True
                thread.join(timeout=5.)
                require(not thread.is_alive(), "Isolated gateway HTTP listener did not terminate")


def get(transport, path):
    transport.request("GET", path)
    reply = transport.getresponse()
    payload = json.loads(reply.read())
    require(reply.status == 200, f"Gateway {path} returned {reply.status}: {payload}")
    if path == "/api/manual-driving/traffic-review":
        require(reply.getheader("Cache-Control") == "no-store", "Traffic review response is cacheable")
    return payload


def send(transport, identity, seq, control, *, release=False):
    packet = {**identity, "seq": seq, "throttle": control.throttle, "brake": control.brake,
              "steer": control.steer, "hand_brake": control.hand_brake, "reverse": control.reverse, "release": release}
    transport.request("POST", "/api/keyboard-control", json.dumps(packet).encode(), {"Content-Type": "application/json"})
    reply = transport.getresponse()
    payload = json.loads(reply.read())
    require(reply.status == 200 and payload == {"ok": True, "seq": seq, "active": not release},
            f"Keyboard command {seq} was rejected: {reply.status}, {payload}")


def paced_tick(world, snapshot, started):
    delay = DT - (time.monotonic() - started)
    if delay > 0:
        time.sleep(delay)
    return tick(world, snapshot)


def drive(carla, client, world, native_map, policy, lines, bootstrap, transport, trial, result):
    start, path = route(native_map, trial)
    candidates = [line for line in lines if line.lane == trial.entry_lane]
    require(len(candidates) == 1, "Expected exactly one native stop line")
    line = candidates[0]
    line.actor.freeze(True)
    light_state = getattr(carla.TrafficLightState, trial.signal)
    line.actor.set_state(light_state)
    pose = start.transform
    pose.location.z += .4
    ego = world.spawn_actor(world.get_blueprint_library().find("vehicle.tesla.model3"), pose)
    try:
        bootstrap.carla = carla
        state = bootstrap.state
        state.client, state.world, state.ego, state.connected_at = client, world, ego, time.time()
        identity = {"world_id": str(world.id), "ego_id": ego.id, "connected_at": state.connected_at,
                    "session_id": f"proof-{trial.name}"}
        result.update(worldId=str(world.id), egoId=ego.id, sessionId=identity["session_id"],
                      signalId=line.actor.id, signal=trial.signal, commandCount=0)
        parked = carla.VehicleControl(brake=1.)
        seq = 1
        send(transport, identity, seq, parked)
        snapshot = world.get_snapshot()
        for step in range(20):
            if step and step % 5 == 0:
                seq += 1
                send(transport, identity, seq, parked)
            snapshot = paced_tick(world, snapshot, time.monotonic())
        query_path = "/api/manual-driving/traffic-review"
        armed = get(transport, query_path)
        require(armed["active"] and armed["coverage"] == "observing" and not armed["events"],
                f"Traffic monitor did not arm on the isolated car: {armed}")
        result["armed"] = {"coverage": armed["coverage"], "counts": armed["counts"]}
        driver = Driver(carla, path)
        before_line = previous = crossing = exited = None
        entered = False
        motions = []
        for _ in range(520):
            started = time.monotonic()
            actor = snapshot.find(ego.id)
            require(actor is not None, "Native keyboard vehicle absent from snapshot")
            pose = actor.get_transform()
            velocity = actor.get_velocity()
            speed = math.hypot(velocity.x, velocity.y, velocity.z)
            sample = read_sample(world, native_map, ego, carla, lines)
            if sample is not None:
                distance, lateral = line.project(sample)
                row = {"frame": sample.frame, "lane": sample.lane, "junction": sample.junction,
                       "speedMps": speed, "yawDeg": sample.yaw, "alongStopLineM": distance,
                       "lateralStopLineM": lateral, "nativeSignalRed": line.actor.id in sample.red}
                motions.append(row)
                if crossing is None and previous and previous["lane"] == trial.entry_lane and sample.lane is not None \
                        and previous["alongStopLineM"] < 0 <= distance:
                    before_line, crossing = previous, row
                if sample.junction == policy.junction_id:
                    entered = True
                elif entered and sample.lane is not None and exited is None:
                    exited = row
                previous = row
            seq += 1
            send(transport, identity, seq, driver.control(pose, speed, False))
            snapshot = paced_tick(world, snapshot, started)
            if exited and snapshot.frame >= exited["frame"] + 5:
                break
        result.update(commandCount=seq, frames=motions, stopLineBefore=before_line, stopLineCrossing=crossing, exit=exited)
        require(crossing and crossing["frame"] == before_line["frame"] + 1, "No native consecutive stop-line crossing")
        expected_exit = policy.left_exits if trial.movement == "left" else policy.right_exits
        require(exited and exited["lane"] in expected_exit, "Native vehicle never reached expected outlet")
        require(line.actor.get_state() == light_state, "Native signal did not retain its required color")
        seen = get(transport, query_path)
        result["activeReadback"] = seen
        require(seen["active"] and seen["sessionId"] == identity["session_id"]
                and seen["worldId"] == str(world.id) and seen["egoId"] == ego.id and seen["coveredTransitions"] == 1,
                f"Active traffic review lost its native source or movement: {seen}")
        require(tuple((event["kind"], event["status"]) for event in seen["events"]) == trial.events,
                f"Review HTTP output does not match the observed native maneuver: {seen}")
        event, = seen["events"]
        if event["kind"] == "red-stop-line":
            require(event["frame"] == crossing["frame"] and event["previousFrame"] == before_line["frame"]
                    and event["exitFrame"] == exited["frame"] and before_line["nativeSignalRed"]
                    and crossing["nativeSignalRed"], "Reported red-light frames disagree with the native witness")
        else:
            require(event["entryFrame"] == crossing["frame"] and event["frame"] == exited["frame"]
                    and tuple(event["exitLane"]) == exited["lane"], "Wrong-turn frames disagree with the native witness")
        send(transport, identity, seq + 1, parked, release=True)
        released = get(transport, query_path)
        result["releasedReadback"] = released
        require(not released["active"] and released["events"] == seen["events"],
                "Closing the keyboard lease lost completed review evidence")
        return event
    finally:
        require(ego.destroy(), f"CARLA refused cleanup for actor {ego.id}")


def archived(rows):
    return [row["payload"] for row in rows if row["kind"] == "manual-traffic-rule"]


def verify_gateway(args, carla, client, world, report):
    require(not list(world.get_actors().filter("vehicle.*")), "Isolated CARLA already has vehicles")
    native_map = world.get_map()
    policy = load_turn_policy(native_map)
    require(policy is not None, "Native map does not match the verified traffic-rule fixture")
    lines = read_stop_lines(world)
    report.update(stage="gateway-http-and-archive", map=native_map.name, mapSha256=policy.map_sha256,
                  junctionId=policy.junction_id, trials={})
    with TemporaryDirectory(prefix="aistar-manual-traffic-gateway-") as temp:
        with gateway(Path(temp), args) as (bootstrap, transport):
            all_events = []
            for trial in (TRIALS[0], TRIALS[2]):
                result = report["trials"][trial.name] = {"passed": False}
                timestamp = time.monotonic()
                all_events.append(drive(carla, client, world, native_map, policy, lines, bootstrap, transport, trial, result))
                result.update(passed=True, elapsedWallSec=round(time.monotonic() - timestamp, 3))
            bootstrap.manual_traffic_monitor.close()
            require(bootstrap.DATA_FILE.is_file(), "Isolated gateway archive was not created")
            on_disk = archived(json.loads(bootstrap.DATA_FILE.read_text(encoding="utf-8"))["event_log"])
            require(all(event in on_disk for event in all_events), "Persisted records lost a confirmed native event")
            bootstrap.state.event_log = []
            bootstrap.load_persistent_state()
            restored = archived(bootstrap.state.event_log)
            require(restored == on_disk, "Gateway state reload did not restore the persisted rule records")
            http_report = get(transport, "/api/report.json")
            require(archived(http_report["platform"]["events"]) == restored, "Gateway report omitted restored evidence")
            report["archive"] = {"confirmedEvents": all_events, "records": restored, "reloaded": True, "reportHttp": 200}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--carla-root", required=True, type=Path)
    parser.add_argument("--port", default=24910, type=isolated_port)
    parser.add_argument("--startup-timeout", type=int, default=75)
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    report = {"schemaVersion": "1.0", "scope": "Isolated native CARLA keyboard HTTP, traffic review and persisted report",
              "simulationStepSeconds": DT, "pacedWallStepSeconds": DT, "passed": False}
    try:
        verify(args, report, scenario_probe=lambda *params: verify_gateway(args, *params))
    except Exception as error:
        report.update(passed=False, error=f"{type(error).__name__}: {error}")
    output = json.dumps(report, ensure_ascii=True, allow_nan=False, indent=2) + "\n"
    if args.output:
        args.output.write_text(output, encoding="utf-8")
    else:
        print(output, end="")
    return 0 if report["passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
