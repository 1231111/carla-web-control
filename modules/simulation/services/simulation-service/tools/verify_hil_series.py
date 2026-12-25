"""Run one predeclared P0-1 software qualification series on isolated Windows CARLA.

Every slot gets a new process, engine and Run. A timing failure remains in the
series. No existing report can be submitted or replaced. This is not an ECU test.
"""
from __future__ import annotations

import argparse
from datetime import datetime, timezone
import hashlib
import json
import math
import os
from pathlib import Path
import platform
import subprocess
import sys
import time

from verify_world_dynamics import available_memory as _memory, isolated_port, listener_pids, require_available
from loop_evidence import smooth_batch
from loop_timing import WAL_MODE, verified_realtime_batch
from verify_sensor_algorithm import verify_wal_batches


ROOT = Path(__file__).resolve().parents[5]
LIVE = (2000, 8000, 8001, 5173)
STEPS = 240
BATCHES = 3
def _flags(mode):
    timing = ("--archive-mode", WAL_MODE, "--require-wal-timing") if mode == WAL_MODE else ("--require-realtime",)
    return ("--continuous", "--continuous-steps", str(STEPS), "--algorithm-http", "keep-alive",
            "--smooth-control", *timing, "--require-smoothness", "--guard-resources")


def _now():
    return datetime.now(timezone.utc).isoformat()


def _write(path, data):
    encoded = (json.dumps(data, ensure_ascii=True, allow_nan=False, indent=2) + "\n").encode("utf-8")
    with path.open("xb") as stream:
        stream.write(encoded)
        stream.flush()
        os.fsync(stream.fileno())
    return hashlib.sha256(encoded).hexdigest()


def _fingerprint():
    digest = hashlib.sha256()
    for folder in ("modules/simulation/services/simulation-service", "modules/simulation/services/simulation-service/tests", "modules/simulation/services/simulation-service/tools", "cluster_runtime", "modules/platform/services/platform-api/app"):
        for path in sorted((ROOT / folder).rglob("*.py")):
            if path.name.startswith("test_") or any(p in {".venv", "__pycache__"} for p in path.parts):
                continue
            digest.update(path.relative_to(ROOT).as_posix().encode() + b"\0")
            digest.update(hashlib.sha256(path.read_bytes()).digest())
    return digest.hexdigest()


def _check(condition, message):
    if not condition:
        raise ValueError(message)


def _preflight(plan, row):
    """Only host availability can be awaited. Never retry a started trial."""
    started = time.monotonic()
    while True:
        memory = row["preflight"] = _memory()
        waited = time.monotonic() - started
        row["preflightWaitSec"] = round(waited, 3)
        if (memory["physicalBytes"] >= plan["minPhysicalGiB"] * 2**30
                and memory["commitAvailableBytes"] >= plan["minCommitGiB"] * 2**30):
            return
        remaining = plan["preflightTimeoutSec"] - waited
        _check(remaining > 0, "Insufficient host memory, isolated engine not started")
        time.sleep(min(2., remaining))


def _verify_runs(report, workers, seen, archive_mode="strict"):
    """Check the child evidence before allowing another independent trial."""
    wal = archive_mode == WAL_MODE
    gate_key, other_gate = ("walTimingGate", "realtimeGate") if wal else ("realtimeGate", "walTimingGate")
    _check(report.get("archiveMode", "strict") == archive_mode and gate_key in report and other_gate not in report,
           "Series and child recording modes differ")
    _check(report["stage"] == "complete" and report["engineVersion"] == "1.0"
           and report["rendering"] == "NullRHI" and report["simulationStepSeconds"] == .05
           and report["algorithmHttp"] == "keep-alive" and report["egoControlFixture"] == "smooth low speed"
           and type(report["clientWorkersRequested"]) is int and report["clientWorkersRequested"] == workers
           and report["isolatedPriority"]["requested"] == "default"
           and report["isolatedPriority"]["atStart"] == report["isolatedPriority"]["atStop"]
           and report[gate_key]["functionalPassed"] is True
           and report["replaySurvivesManagementRestart"] is True, "Unexpected or incomplete workload")
    guard = report["resourceGuard"]
    _check(guard.get("samples") and not guard.get("aborted"), "Resource monitoring failed")
    for name, count in (("healthy", STEPS), ("staleFrame", 7)):
        run = report["runs"][name]
        fault = name == "staleFrame"
        for key in ("runId", "recordId"):
            value = run[key]
            _check(isinstance(value, str) and value and value not in seen, "Missing or repeated Run identity")
            seen.add(value)
        loop = run["loop"]
        _check(run.get("archiveMode", "strict") == loop.get("archiveMode", "strict") == archive_mode
               and (wal or not ({"wal", "walStepWallMs"} & loop.keys() or "walSeal" in run)),
               "Mixed recording modes within series")
        _check(run["passed"] is True and run["replaySurvivesManagementRestart"] is True
               and run["authenticatedArchiveReadback"] is True and run["archiveManifestStatus"] == "complete"
               and loop["state"] == "stopped" and type(loop["checkpointFailures"]) is int and loop["checkpointFailures"] == 0
               and loop["completedSteps"] == len(run["frames"]) == len(loop["stageTimingsMs"]) == count
               and len(run["algorithmRequests"]) == count - 1
               and run["sensorAlgorithmCoverage"] == {"primingFrames": 1, "appliedFrames": count - 1 - int(fault),
                                                       "safeStopFrames": int(fault), "missingFrames": 0}
               and "advanceTimings" not in run and "checkpointTimings" not in run
               and "confirmationComparison" not in report, "Incomplete or diagnostic batch")
        for kind in ("lidar", "radar"):
            clock = run["sensorClocks"][kind]
            error = clock["maxErrorSec"]
            _check(run["confirmedSensorSamples"][kind] == clock["matched"] == count
                   and clock["lastFrameMatched"] is True and type(error) in (int, float)
                   and 0 <= error <= 1e-6, "Incomplete native sensor coverage")
        if fault:
            brake = run["staleFaultBrake"]
            _check(loop["lastError"] == "algorithm-response-invalid" and type(brake) in (int, float)
                   and brake == 1 and run["algorithmRequests"][-1]["staleEcho"] is True,
                   "Stale-frame brake was not confirmed")
    healthy = report["runs"]["healthy"]
    smooth = smooth_batch(healthy, STEPS)
    def check_gate(gate, passed):
        _check(gate["checkedBatches"] == ["healthy"] and gate["failedBatches"] == ([] if passed else ["healthy"]),
               "Child gate disagrees with captured batch")
    check_gate(report["smoothnessGate"], smooth)
    if wal:
        budget, throughput = verify_wal_batches(report["runs"], STEPS)
        gate = report[gate_key]
        _check(gate["required"] is True and gate["healthyWithin50ms"] is budget
               and gate["healthyFullBatchAtLeast20Hz"] is throughput, "Invalid WAL timing gate")
        timely = budget and throughput
    else:
        timely = verified_realtime_batch(healthy, STEPS)
        check_gate(report[gate_key], timely)
    return timely, smooth


def _run_child(args, port):
    child = subprocess.run(
        [sys.executable, str(Path(__file__).with_name("verify_sensor_algorithm.py")),
         "--carla-root", str(args.carla_root), "--port", str(port), "--client-workers", str(args.client_workers),
         *_flags(args.archive_mode)],
        stdout=subprocess.PIPE, stderr=subprocess.PIPE, stdin=subprocess.DEVNULL,
        creationflags=subprocess.CREATE_NO_WINDOW, check=False,
    )
    report = json.loads(child.stdout)
    # Logs may contain deployment details. Keep only structured verification data.
    for key in ("engineLogTail", "platformLogTail"):
        report.pop(key, None)
    return child.returncode, report


def run_series(args):
    output = args.output
    output.mkdir(parents=True, exist_ok=False)
    owners = listener_pids(LIVE)
    ports = [args.port + i * 10 for i in range(BATCHES)]
    plan = {"scope": "P0-1 isolated software only", "startedUTC": _now(), "sourceSha256": _fingerprint(),
            "hostSha256": hashlib.sha256(platform.node().encode()).hexdigest(),
            "os": platform.platform(), "python": platform.python_version(), "logicalCPUs": os.cpu_count(),
            "clientWorkers": args.client_workers, "archiveMode": args.archive_mode,
            "flags": list(_flags(args.archive_mode)), "ports": ports,
            "minPhysicalGiB": args.min_free_memory_gib, "minCommitGiB": args.min_free_commit_gib,
            "preflightTimeoutSec": args.preflight_timeout}
    plan_hash = _write(output / "plan.json", plan)
    result = {"scope": plan["scope"], "archiveMode": plan["archiveMode"], "planSha256": plan_hash,
              "passed": False, "batches": []}
    seen = set()
    try:
        for index, port in enumerate(ports, 1):
            row = {"slot": index, "port": port, "startedUTC": _now(), "passed": False}
            result["batches"].append(row)
            _preflight(plan, row)
            _check(_fingerprint() == plan["sourceSha256"] and listener_pids(LIVE) == owners,
                   "Source files or live listeners changed before trial")
            block = tuple(range(port, port + 6))
            require_available(block)
            _check(hashlib.sha256((output / "plan.json").read_bytes()).hexdigest() == plan_hash,
                   "Series plan changed before trial")
            code, report = _run_child(args, port)
            row.update(exitCode=code, finishedUTC=_now(), liveOwnersUnchanged=listener_pids(LIVE) == owners,
                       portsReleased=not any(listener_pids(block).values()))
            row["reportSha256"] = _write(output / f"batch-{index}.json", report)
            _check(row["liveOwnersUnchanged"] and row["portsReleased"] and report["ports"] == list(block)
                   and _fingerprint() == plan["sourceSha256"], "Trial identity, source or ownership changed")
            timely, smooth = _verify_runs(report, args.client_workers, seen, plan["archiveMode"])
            ok = timely and smooth
            _check(report["passed"] is ok and code == int(not ok), "CLI outcome differs from recorded evidence")
            run = report["runs"]["healthy"]
            wal = plan["archiveMode"] == WAL_MODE
            steps = run["loop"]["walStepWallMs" if wal else "stepWallMs"]
            if wal:
                row.update(wal=run["loop"]["wal"], walSeal=run["walSeal"])
            row.update(runId=run["runId"], timingPassed=timely, smoothnessPassed=smooth,
                       stepMs={**run["walConfirmedStepWallMs" if wal else "confirmedStepWallMs"],
                               "mean": math.fsum(steps) / STEPS,
                               "p99": sorted(steps)[math.ceil(.99 * STEPS) - 1]},
                       lateFrames=[frame["frame"] for frame, ms in zip(run["frames"], steps, strict=True) if ms > 50],
                       fullHz=run["walFullBatchHz" if wal else "effectiveFullLoopHz"], passed=ok)
        for index, row in enumerate(result["batches"], 1):
            _check(hashlib.sha256((output / f"batch-{index}.json").read_bytes()).hexdigest() == row["reportSha256"],
                   "A recorded trial changed during the series")
        _check(hashlib.sha256((output / "plan.json").read_bytes()).hexdigest() == plan_hash,
               "Series plan changed during the series")
        result["passed"] = len(result["batches"]) == BATCHES and all(row["passed"] for row in result["batches"])
    except (OSError, RuntimeError, ValueError, KeyError, IndexError, TypeError, subprocess.SubprocessError) as exc:
        result["error"] = f"{type(exc).__name__}: {exc}"
    result["finishedUTC"] = _now()
    _write(output / "result.json", result)
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--carla-root", required=True, type=Path)
    parser.add_argument("--output", required=True, type=Path, help="new evidence directory, must not exist")
    parser.add_argument("--port", type=isolated_port, default=25800)
    parser.add_argument("--archive-mode", choices=("strict", WAL_MODE), default="strict")
    parser.add_argument("--client-workers", type=int, choices=range(33), default=0, metavar="[0-32]")
    parser.add_argument("--min-free-memory-gib", type=int, default=8)
    parser.add_argument("--min-free-commit-gib", type=int, default=10)
    parser.add_argument("--preflight-timeout", type=int, choices=range(601), metavar="[0-600]", default=0,
                        help="maximum seconds to wait for host memory before each launch")
    args = parser.parse_args()
    if args.port + 25 > 47999 or min(args.min_free_memory_gib, args.min_free_commit_gib) < 2:
        parser.error("reserve three disjoint port blocks below 48000 and at least 2 GiB of each resource")
    if sys.platform != "win32":
        parser.error("requires Windows with CARLA 1.0")
    try:
        result = run_series(args)
    except (OSError, RuntimeError, subprocess.SubprocessError) as exc:
        result = {"passed": False, "error": str(exc)}
    print(json.dumps(result, indent=2, allow_nan=False))
    return 0 if result["passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
