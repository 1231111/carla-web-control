"""Offline cross-check for the five 2026-12-14 diagnostic batches, Python 3.12."""
from collections import defaultdict
from hashlib import sha256
import json
import math
from pathlib import Path
from statistics import fmean
import tarfile

HERE = Path(__file__).resolve().parent
MANIFESTS = {
    "original": "1c316b807f26d5d2d81482c0ab9c02cbd9f2edaf5874eb565688d68122f9434a",
    "parameters": "dc6dfdeb262d67862d6a80d9396a7b6482d9547e22dffa7d468e379c3bf0aa23",
    "suv-original": "497ebdc960f41421c69bdf30d3fcdd690fca05d593d3b74bd96d44867c078fa9",
    "sedan-fixed": "351bf34513a2102e0be60b236e77782f5605afc1bb13a56dfb6e1cf295369b0d",
    "suv-fixed": "69e700654b83ff6cb2c22df4f0abf0750ee7a2e0c4a1221bfc9b5ef7366793ec",
}
HTML = {"sedan-fixed": "model3.html", "suv-fixed": "patrol.html"}


def check(ok, subject):
    if not ok:
        raise ValueError(subject)


def read_batch(name):
    # Stream regular members into memory. Never extract paths from an archive.
    path = HERE / (name + ".tar.xz")
    files = {}
    total = 0
    with tarfile.open(path, "r|xz") as archive:
        for member in archive:
            total += member.size
            check(member.isfile() and member.name not in files and len(files) < 126
                  and total <= 64 * 1024**2, member.name)
            files[member.name] = archive.extractfile(member).read()
    raw = files.pop("manifest.json")
    check(sha256(raw).hexdigest() == MANIFESTS[name], name)
    manifest = json.loads(raw)
    check(manifest["sha256"] == {k: sha256(v).hexdigest() for k, v in files.items()}, name)
    if name in HTML:
        check(files["report.html"] == (HERE / HTML[name]).read_bytes(), HTML[name])
    report = json.loads(files["report.json"])
    plan = report["plan"]
    check(report["runId"] == manifest["runId"] and plan == json.loads(files["plan.json"])
          and report["frozenSha256"] == manifest["sha256"]["plan.json"]
          and plan["trackSha256"] == manifest["sha256"]["test-pad.xodr"], name)
    for entry in report["cases"]:
        key = entry["case"]["id"] + ".json"
        check(entry == json.loads(files[key]), key)
    return report, sha256(path.read_bytes()).hexdigest()


def stats(values):
    return dict(n=len(values), mean=fmean(values), minimum=min(values), maximum=max(values))


def check_physics(entry, writes):
    p = entry["physics"]
    check(p["actorId"] == entry["actorId"] and p["applyConfirmed"] and p["restoredBaseline"]
          and p["writeAttempted"] is writes and p["restoreAttempted"] is writes
          and len(p["changedFields"]) == (12 if writes else 0), "physics transaction")
    for key in (["applyReadback", "restoreReadback"] if writes else ["applyReadback"]):
        a, b = p[key][-2:]
        check(not a["mismatches"] and not b["mismatches"] and a["frame"] + 1 == b["frame"]
              and a["values"] == b["values"] == p["endReadback" if key == "applyReadback" else "baseline"], key)


def audit(name):
    report, archive_hash = read_batch(name)
    plan, entries = report["plan"], report["cases"]
    writes = name == "parameters"
    count = 2 if writes else 120
    calibration = plan.get("diagnosticSteering")
    if name in HTML:
        table = HERE.parents[2] / "backend/scripts/diagnostic_steering.json"
        check(calibration == json.loads(table.read_bytes())[plan["blueprintId"]], name)
    else:
        check(calibration is None, name)
    check(report["source"] == "carla-native" and report["engineVersion"] == "1.0"
          and report["status"] == "blocked" and report["productionAccepted"] is False
          and not report.get("error") and not report["unattempted"] and not report["referenceCount"]
          and report["completed"] == len(entries) == len({e["actorId"] for e in entries}) == count
          and plan["cases"] == [e["case"] for e in entries] and plan["dtS"] == .05
          and report["portsReleased"] and report["liveListenersUnchanged"]
          and report["weatherReadback"] == report["weatherRequested"], name)
    longitudinal, peaks, yaw_diff, yaw_at_end = (defaultdict(list) for _ in range(4))
    last_frame = samples = covered = 0
    time_error = control_error = speed_error = 0.
    for e in entries:
        case, rows = e["case"], e["samples"]
        key, kind = case["id"], case["maneuver"]
        check(e["eventComplete"] and e["parkConfirmed"] and e["destroyConfirmed"]
              and e["physics"]["worldId"] == report["worldId"] and e["inputSource"] == "diagnostic"
              and e["runId"] == report["runId"] and e["frozenSha256"] == report["frozenSha256"]
              and not e.get("executionError") and e["evaluation"]["status"] == "blocked"
              and e["triggerFrame"] > last_frame, key)
        check_physics(e, writes)
        last_frame = rows[-1]["frame"]
        samples += len(rows)
        expected = 0 if kind == "acceleration" else case["speedKph"]
        speed_error = max(speed_error, abs(rows[0]["speedMps"] * 3.6 - expected))
        for i, s in enumerate(rows):
            check(s["frame"] == e["triggerFrame"] + i and s["tS"] == i / 20
                  and s["sideslipDeg"] is None and s["brakePressureKPa"] is None, key)
            time_error = max(time_error, abs(s["simulationS"] - e["triggerSimulationS"] - s["tS"]))
            if i + 1 < len(rows):
                check(s["commandConfirmedFrame"] == s["frame"] + 1, key)
                for channel in ("Brake", "Steer", "Throttle"):
                    control_error = max(control_error, abs(s["confirmed" + channel] - s["applied" + channel]))
        if not case["targetG"]:
            check(not e["reasons"] and e.get("diagnosticSteeringGain", 1.) == 1., key)
            metric = {"acceleration": "accelerationTimeS", "coast": "coastTimeS"}.get(kind, "stoppingDistanceM")
            longitudinal[f"{kind}-{case['speedKph']}-{metric}"].append(e["evaluation"]["simulation"][metric])
            continue
        values = [s["lateralAccelMps2"] * case["direction"] / 9.80665 for s in rows]
        gain = calibration["gains"][kind] if calibration else 1.
        check(e.get("diagnosticSteeringGain", 1.) == gain and rows[-1]["tS"] == case["releaseS"] + 2, key)
        peak = max(values)
        peaks[str(case["targetG"])].append(peak)
        inside = abs(peak - case["targetG"]) <= .01 and (kind != "slalom" or min(values) < 0)
        check(inside == (not e["reasons"]), key)
        covered += int(inside)
        # Same-source unit sanity check only. Unwrap across the +/-180 degree boundary.
        for a, mid, b in zip(rows, rows[1:], rows[2:]):
            rate = ((b["yawDeg"] - a["yawDeg"] + 180) % 360 - 180) / .1
            yaw_diff[kind].append((rate - mid["yawRateDegS"]) ** 2)
        yaw_at_end[kind].append(abs(rows[-1]["yawRateDegS"]))
    check(time_error <= 1e-6 and control_error <= 1e-5 and speed_error <= .5, name)
    check(covered == (60 if name in HTML else 0), name)
    result = {k: report[k] for k in ("runId", "worldId", "enginePid", "frozenSha256", "completed",
                                     "referenceCount", "status", "productionAccepted", "preflight", "weatherReadback")}
    result.update(archiveSha256=archive_hash, manifestSha256=MANIFESTS[name], softwareSha256=plan["softwareSha256"],
                  blueprintId=plan["blueprintId"], samples=samples, commands=samples - count,
                  maxTimeResidualS=time_error, maxControlReadbackError=control_error, maxInitialErrorKph=speed_error,
                  writeRollbackPairs=count if writes else 0, lateralCovered=covered,
                  directionalPeakG={k: stats(v) for k, v in peaks.items()},
                  yawDifferenceRmseDegS={k: math.sqrt(fmean(v)) for k, v in yaw_diff.items()},
                  maxAbsFinalYawRateDegS={k: max(v) for k, v in yaw_at_end.items()},
                  longitudinal={k: stats(v) for k, v in longitudinal.items()})
    return result


def summary():
    batches = {name: audit(name) for name in MANIFESTS}
    for old, new in (("original", "sedan-fixed"), ("suv-original", "suv-fixed")):
        check(batches[old]["longitudinal"] == batches[new]["longitudinal"], new)
    return batches


if __name__ == "__main__":
    print(json.dumps(summary(), indent=2, sort_keys=True))
