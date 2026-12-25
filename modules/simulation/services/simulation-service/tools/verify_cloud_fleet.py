"""B1140: isolated real CARLA 1.0, deployed cloud, unified simulation runtime and ordinary task API."""
import argparse
from contextlib import ExitStack
import hashlib
import json
import os
from pathlib import Path
import secrets
import subprocess
import sys
from threading import Event, Thread
import time
from tempfile import TemporaryDirectory
from uuid import uuid4

from verify_sensor_algorithm import http, wait_http, stop_child, require, wal_preflight, ROOT
from verify_world_dynamics import isolated_port, require_available, listener_pids, observe_resources, wait_for_child


CASES = {"normal": 0, "position": 98765.5, "positionY": -45678.25, "speed": 450.,
         "timestamp": 123456789, "duplicate": 0, "delay": 250, "drop": 0,
         "reorder": 0, "disconnect": 0, "conflict": 0}


def write(path, data):
    with path.open("x", encoding="utf-8") as out:
        json.dump(data, out, ensure_ascii=False, allow_nan=False, indent=2)
        out.write("\n")


def exercise(args, result):
    import carla
    from importlib.metadata import version
    require(version("carla") == "1.0", "CARLA 1.0 wheel required")
    game = args.carla_root / "CarlaUnreal/Binaries/Win64/CarlaUnreal-Win64-Shipping.exe"
    require(game.is_file(), "CARLA 1.0 shipping executable required")
    ports = tuple(range(args.port, args.port + 6))
    rpc, stream, secondary, cloud, gateway, api = ports
    require_available(ports)
    wal_preflight(result)
    require(not listener_pids((2000,))[2000], "Dedicated test requires the workstation engine offline")
    with TemporaryDirectory(prefix="aw-fleet-", ignore_cleanup_errors=True) as temp, ExitStack() as stack:
        work = Path(temp)
        def spawn(name, argv, directory, extra):
            # Do not pass cloud credentials to the platform or the engine.
            env = {k: v for k, v in os.environ.items() if not k.startswith(("AW_HIL_", "AW_CLOUD_", "AISTAR_"))}
            with (work / (name + ".log")).open("ab") as log:
                proc = subprocess.Popen(argv, cwd=directory, env={**env, **extra},
                    stdin=subprocess.DEVNULL, stdout=log, stderr=subprocess.STDOUT, creationflags=subprocess.CREATE_NO_WINDOW)
            stack.callback(stop_child, proc)
            return proc

        result.update(stage="engine", ports=ports)
        engine = spawn("engine", [str(game), "CarlaUnreal", "-nullrhi", "-nosound", "-unattended",
            "-SaveToUserDir", "-UserDir=" + temp, f"-carla-rpc-port={rpc}", f"-carla-streaming-port={stream}",
            f"-carla-secondary-port={secondary}"], args.carla_root, {})
        stop = Event()
        guard = Thread(target=observe_resources, args=(engine, stop, set(), result), daemon=True)
        guard.start()
        stack.callback(guard.join, 8.)
        stack.callback(stop.set)
        client, world, engine_version = wait_for_child(carla, engine, ports[:3], 120, client_workers=2)
        result.update(engineVersion=engine_version, worldId=str(world.id), stage="cloud")
        require(not world.get_settings().synchronous_mode, "isolated world must be asynchronous")
        cloud_keys = {f"AW_CLOUD_{role}_KEY": secrets.token_hex(32) for role in ("ADMIN", "TEST", "V1", "V2", "V3", "V4")}
        cloud_env = {**cloud_keys, "AW_CLOUD_MODE": "isolated", "AW_CLOUD_PORT": str(cloud),
                     "AW_CLOUD_DATA_DIR": str(work / "cloud")}
        def start_cloud():
            proc = spawn("cloud", [sys.executable, "-m", "aw_cloud_control"], ROOT / "modules/cloud_control/services/cloud-control-service", cloud_env)
            health = wait_http(cloud, "/health", lambda: proc.poll() is None)
            require(health["mode"] == "isolated" and health["productionAccepted"] is False, "wrong cloud mode")
            return proc
        service = start_cloud()
        result["stage"] = "gateway"
        key = secrets.token_hex(32)
        runtime = spawn("gateway", [sys.executable, "-m", "uvicorn", "main:app", "--host", "127.0.0.1",
            "--port", str(gateway), "--no-access-log", "--no-proxy-headers"], ROOT / "modules/simulation/services/simulation-service",
            {**cloud_keys, "AW_CLOUD_MODE": "isolated", "AW_CLOUD_URL": f"http://127.0.0.1:{cloud}",
             "AW_HIL_ENABLE_FLEET": "1", "AW_HIL_FLEET_KEY": key, "CARLA_PORT": str(rpc),
             "CARLA_HOST": "127.0.0.1", "AISTAR_DATA_DIR": str(work / "runtime"),
             "CARLA_ROOT": str(args.carla_root), "AISTAR_AUTO_CONNECT_CARLA": "0", "AISTAR_AUTO_START_CARLA": "0",
             "AW_HIL_FLEET_ARCHIVE_DIR": str(work / "gateway")})
        private = {f"AW_HIL_{k}_DIR": str(work / k) for k in (
            "SCENARIO", "REPLAY", "MANAGEMENT", "EVALUATION", "DATA_CENTER", "CARLA_VERSION_STATE")}
        def start_platform():
            proc = spawn("platform", [sys.executable, "-m", "uvicorn", "app.main:app", "--host", "127.0.0.1",
                "--port", str(api), "--no-access-log", "--no-proxy-headers"], ROOT / "modules/platform/services/platform-api",
                {**private, "AW_HIL_ENABLE_FLEET": "1", "AW_HIL_FLEET_KEY": key,
                 "AW_HIL_CARLA_GATEWAY_URL": f"http://127.0.0.1:{gateway}"})
            wait_http(api, "/health", lambda: proc.poll() is None)
            return proc
        management = start_platform()
        base = "/api/v1/"
        def call(route, data=None, status=200):
            return http(api, base + route, data, expected_status=status)
        admin = {"Authorization": "Bearer " + cloud_keys["AW_CLOUD_ADMIN_KEY"]}
        def cloud_run(rid):
            return http(cloud, "/v1/runs/" + rid, headers=admin)
        def wait_ready():
            deadline = time.monotonic() + 25
            while time.monotonic() < deadline and runtime.poll() is None:
                source = call("cloud-control/readiness")
                if source["ready"]:
                    require(source["worldId"] == str(world.id), "gateway world mismatch")
                    return source
                time.sleep(.2)
            raise RuntimeError("fleet preflight did not confirm empty isolated world")
        try:
            source = result["source"] = wait_ready()
            project = call("projects", {"name": "B1140 isolated " + str(uuid4())})
            interruptions = ["operatorStop", "cloudExit"] if args.interruptions else []
            for kind in [*interruptions, *args.cases]:
                result["stage"] = kind
                case = result["cases"][kind] = {"passed": False}
                plan = None if kind == "normal" or kind in interruptions else {
                    "kind": kind, "step": 6, "vutId": "V2", "value": CASES[kind]}
                config = {"executionTarget": "carla-gateway", "mode": "multi-vut", "bsm": plan, "cloudControl": {
                    "steps": 240 if kind in interruptions else args.steps,
                    "blueprints": ["vehicle.tesla.model3", "vehicle.nissan.patrol"] * 2,
                    "cloudVersion": source["cloudVersion"], "policyVersion": source["policyVersion"]}}
                task = call("test-tasks", {"name": kind, "projectId": project["id"],
                            "scenarioVersionId": source["scenarioVersionId"], "executionConfig": config})
                tid = task["id"]
                require(call("test-tasks/" + tid)["executionConfig"] == config, "task configuration changed")
                check = call("test-tasks/" + tid + "/preflight")
                require(check["ready"] is True, "task not admitted")
                snap = check["binding"]["simulationSnapshot"]
                payload = {"taskId": tid, "expectedSimulationSnapshotHash": snap["sha256"]}
                run = call("engine/run", payload)
                rid = run["id"]
                case.update(taskId=tid, runId=rid)
                require(run["simulationSnapshot"] == snap and call("engine/run", payload)["id"] == rid,
                        "Run creation failed idempotence check")
                route = "cloud-control/runs/" + rid
                state = call(route + "/start", {})
                require(state["state"] == "RUNNING", "start not confirmed")
                call(route + "/start", {}, 409)
                deadline = time.monotonic() + 120
                while time.monotonic() < deadline:
                    state = call(route)
                    if state["state"] in ("STOPPED", "FAILED", "UNKNOWN"):
                        break
                    if kind in interruptions and state["completedSteps"] >= 5 and "observedBeforeStop" not in case:
                        case["observedBeforeStop"] = state["completedSteps"]
                        if kind == "cloudExit":
                            stop_child(service)
                        else:
                            call(route + "/stop", {})
                            call(route + "/stop", {}, 409)
                    time.sleep(.03 if kind in interruptions else .15)
                case.update(state=state["state"], reason=state["reason"], report=state["report"])
                if kind in interruptions:
                    archive = call(route + "/replay?limit=240")
                    report = state["report"]
                    require(case["observedBeforeStop"] <= report["steps"] < 240 and report["restored"]
                            and not report["complete"] and report["acknowledged"] == 4 * report["steps"]
                            and archive["cleanup"]["brakeConfirmed"] and archive["report"] == report
                            and not client.get_world().get_settings().synchronous_mode
                            and not any(a.type_id.startswith("vehicle.") for a in world.get_actors()),
                            "interrupted run did not stop and restore")
                    if kind == "cloudExit":
                        require(state["state"] == "FAILED" and state["reason"].startswith("execution-")
                                and archive["cleanup"]["failedStep"]["stage"] in ("schedule", "ack"),
                                "cloud loss not attributed to transport")
                        service = start_cloud()
                    else:
                        require(state["state"] == "STOPPED" and state["reason"] == "operator-stop",
                                "operator stop not confirmed")
                    call(route + "/start", {}, 409)
                    cloud_state = cloud_run(rid)
                    require(report["steps"] <= cloud_state["step"] <= report["steps"] + 1,
                            "cloud and archived frame counts diverged")
                    write(args.output / (kind + ".json"), {**archive, "runId": rid, "cloud": cloud_state})
                    case.update(passed=True, fileSha256=hashlib.sha256(
                        (args.output / (kind + ".json")).read_bytes()).hexdigest())
                    wait_ready()
                    print(kind, rid, state["reason"], report["steps"], flush=True)
                    continue
                if state["state"] == "FAILED":
                    write(args.output / (kind + "-failed.json"), call(route + "/replay?limit=240"))
                require(state["state"] == "STOPPED" and state["report"]["complete"], "incomplete four-vehicle Run")
                archive = call(route + "/replay?limit=240")
                frames = archive["frames"]
                report = archive["report"]
                cloud_state = cloud_run(rid)
                require(cloud_state["step"] == args.steps and not cloud_state["pendingAck"]
                        and len(cloud_state["commands"]) == len(cloud_state["acks"]) == 4
                        and len(frames) == args.steps and report["acknowledged"] == args.steps * 4
                        and report["productionAccepted"] is False and report["restored"], "incomplete cloud evidence")
                require({c["commandId"] for c in cloud_state["commands"]} ==
                        {v["command"]["id"] for v in frames[-1]["vehicles"]}, "wrong final commands")
                require(all(v["distanceM"] > .01 for v in report["vehicles"]), "no native displacement")
                if plan:
                    require(report["injectionChanged"] and report["anomalyDetected"] and report["recovered"]
                            and frames[5]["status"] == "degraded",
                            "missing injection effect or recovery")
                else:
                    require(not report["alerts"], "unexpected healthy alert")
                require(not client.get_world().get_settings().synchronous_mode and not any(
                    a.type_id.startswith("vehicle.") for a in world.get_actors()), "world did not restore")
                require(call("test-tasks/" + tid)["status"] == "completed", "task did not reconcile")
                evidence = {**archive, "runId": rid, "cloud": cloud_state}
                write(args.output / (kind + ".json"), evidence)
                case.update(passed=True, auditHash=cloud_state["auditHash"],
                            fileSha256=hashlib.sha256((args.output / (kind + ".json")).read_bytes()).hexdigest())
                wait_ready()
                print(kind, rid, report["acknowledged"], flush=True)
            result["stage"] = "restart"
            stop_child(management)
            stop_child(runtime)
            stop_child(service)
            # Offline platform replay must survive loss of the gateway as well as service restarts.
            start_cloud()
            start_platform()
            for kind, case in result["cases"].items():
                rid = case["runId"]
                archive = call("cloud-control/runs/" + rid + "/replay?limit=240")
                if kind in interruptions:
                    require(archive["report"] == case["report"] and not archive["report"]["complete"]
                            and call("test-tasks/" + case["taskId"])["status"] != "completed"
                            and cloud_run(rid)["runId"] == rid, "interrupted Run was promoted or lost")
                    case["restartVerified"] = True
                    continue
                require(archive["report"] == case["report"] and len(archive["frames"]) == args.steps
                        and call("test-tasks/" + case["taskId"])["status"] == "completed"
                        and cloud_run(rid)["auditHash"] == case["auditHash"], "restart evidence mismatch")
                case["restartVerified"] = True
            require(result["resourceGuard"]["samples"] and not result["resourceGuard"].get("aborted"), "resource guard")
            result.update(passed=True, stage="complete")
        except Exception:
            for name in ("gateway", "platform", "cloud"):
                log = work / (name + ".log")
                if log.exists():
                    text = log.read_text(encoding="utf8", errors="replace")[-2200:]
                    for secret in (key, *cloud_keys.values()):
                        text = text.replace(secret, "[redacted]")
                    print(name, text, file=sys.stderr)
            raise


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--carla-root", required=True, type=Path)
    parser.add_argument("--output", required=True, type=Path)
    parser.add_argument("--port", type=isolated_port, default=24940)
    parser.add_argument("--steps", type=int, choices=range(12, 241), default=18)
    parser.add_argument("--cases", nargs="+", choices=CASES, default=list(CASES))
    parser.add_argument("--interruptions", action="store_true",
                        help="Also verify operator stop and unexpected loss of the isolated cloud child")
    args = parser.parse_args()
    args.output.mkdir(parents=True, exist_ok=False)
    result = {"passed": False, "productionAccepted": False, "rendering": "NullRHI", "cases": {}}
    try:
        exercise(args, result)
    except Exception as error:
        result["error"] = str(error)[:512]
        raise
    finally:
        write(args.output / "summary.json", result)
