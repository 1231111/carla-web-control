"""Recheck the exported reports, without network, CARLA or service credentials."""
import hashlib
import json
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[2] / "services" / "platform-api"))
from app.fleet_evidence import content_hash, evaluate, require, validate_config


def check(folder, expected):
    root = HERE / folder
    summary = json.loads((root / "summary.json").read_bytes())
    require(summary["passed"] and summary["stage"] == "complete" and not summary["productionAccepted"]
            and summary["engineVersion"] == "1.0" and set(summary["cases"]) == set(expected), folder)
    for name, case in summary["cases"].items():
        reason, state, run = case["reason"], case["state"], case["runId"]
        raw = (root / (name + ".json")).read_bytes()
        require(case["passed"] and case["restartVerified"] and
                hashlib.sha256(raw).hexdigest() == case["fileSha256"], name)
        data = json.loads(raw)
        snap, cloud, frames = data["simulationSnapshot"], data["cloud"], data["frames"]
        validate_config(snap["executionConfig"])
        require(snap["sha256"] == content_hash({k: v for k, v in snap.items() if k != "sha256"})
                and snap["taskId"] == case["taskId"] and snap["worldId"] == summary["worldId"]
                and snap["map"] == summary["source"]["map"] and run == cloud["runId"] == data["runId"]
                and not snap["productionAccepted"], name)
        # Reconstruct the public subset of the gateway receipt. This cannot authenticate
        # a deployment's private journal or its original receiptMac from an exported replay.
        report = case["report"]
        receipt = dict(data, state=state, reason=reason, snapshotHash=snap["sha256"], restored=report["restored"],
                       completedSteps=data["total"], framesSha256=report["framesSha256"],
                       bindingSha256=content_hash({"runId": run, "simulationSnapshot": snap}))
        require(report == data["report"] == evaluate(run, snap, receipt) and report["restored"]
                and report["acknowledged"] == 4 * len(frames) and not report["productionAccepted"], name)
        if name == "cloudExit":
            require(state == "FAILED" and not report["complete"] and
                    data["cleanup"]["failedStep"]["stage"] in ("schedule", "ack"), name)
        elif name == "operatorStop":
            require(state == "STOPPED" and reason == "operator-stop" and not report["complete"], name)
        else:
            require(report["complete"] and not cloud["pendingAck"] and cloud["auditHash"] == case["auditHash"]
                    and cloud["step"] == len(frames) == (240 if folder == "extended" else 18)
                    and all(v["distanceM"] > .01 for v in report["vehicles"]), name)
            require(sorted(a["commandId"] for a in cloud["acks"]) ==
                    sorted(v["ack"]["commandId"] for v in frames[-1]["vehicles"]), name)
            plan = snap["executionConfig"]["bsm"]
            if name == "normal":
                require(plan is None and report["alerts"] == 0, name)
            else:
                require(plan["kind"] == name and plan["vutId"] == "V2" and plan["step"] == 6
                        and report["injectionChanged"] and report["anomalyDetected"] and report["recovered"], name)
            if folder == "extended":
                require(any(v["command"]["action"] == "follow" for f in frames for v in f["vehicles"]), name)
        print(folder, name, state, len(frames), report["acknowledged"])


if __name__ == "__main__":
    check("matrix", ("operatorStop", "cloudExit", "normal", "position", "positionY", "speed", "timestamp",
                     "duplicate", "delay", "drop", "reorder", "disconnect", "conflict"))
    check("extended", ("normal", "conflict"))
