"""Fit forward command gains from diagnostic calibration records only.

Never fit a vehicle model or a reference trace. The original plans and source
manifests are pinned independently of later results.
"""
from __future__ import annotations

import hashlib
import json
import math
from pathlib import Path

if __package__:
    from .dynamics_protocol import Actuators, GRAVITY, LATERAL, cases_for
else:
    from dynamics_protocol import Actuators, GRAVITY, LATERAL, cases_for

TABLE = Path(__file__).with_name("diagnostic_steering.json")
TABLE_SHA256 = "c155da75e5a4a1594e5972222a8f8d52403532c4d578f21ca079fb291e2df8a4"
BASELINES = {
    "vehicle.tesla.model3": "959f87a9ee7ae755ed9f68476467007075098149778ea985634789599c235315",
    "vehicle.nissan.patrol": "eab5c6d511cf9c20b7b23bd3acd9104a9740344802b592e6f697609c29f690ef",
}


def _require(ok, message):
    if not ok:
        raise ValueError(message)


def physics_hash(values):
    data = json.dumps(values, allow_nan=False, sort_keys=True, ensure_ascii=False, separators=(",", ":"))
    return hashlib.sha256(data.encode()).hexdigest()


def _load(path, checksum):
    raw = path.read_bytes()
    _require(hashlib.sha256(raw).hexdigest() == checksum, f"source digest mismatch: {path.name}")
    return json.loads(raw)


def fit(folder: Path, manifest_sha256: str):
    manifest = _load(folder / "manifest.json", manifest_sha256)
    files = manifest["sha256"]
    plan = _load(folder / "plan.json", files["plan.json"])
    blueprint = plan["blueprintId"]
    _require(blueprint in BASELINES and files["plan.json"] == BASELINES[blueprint],
             "only the original uncorrected baseline plan can be fitted")
    pickups = {kind: [] for kind in LATERAL}
    physics = set()
    actors = set()
    # Do not open the aggregate report, CSV, or any holdout file.
    for case in cases_for(2, LATERAL, (40,)):
        key = case["id"] + ".json"
        entry = _load(folder / key, files[key])
        cfg = entry["physics"]
        _require(entry["case"] == case and entry["runId"] == manifest["runId"]
                 and entry["frozenSha256"] == files["plan.json"] and entry["inputSource"] == "diagnostic"
                 and entry["actorId"] not in actors and cfg["blueprintId"] == blueprint
                 and all(entry.get(k) is True for k in ("eventComplete", "parkConfirmed", "destroyConfirmed"))
                 and cfg["applyConfirmed"] and cfg["restoredBaseline"] and not cfg["changedFields"]
                 and cfg["endReadback"] == cfg["baseline"] == cfg["target"]
                 and not entry.get("executionError"), "invalid calibration record: " + key)
        actors.add(entry["actorId"])
        physics.add(physics_hash(cfg["endReadback"]))
        samples = entry["samples"]
        _require(len(samples) == round((case["releaseS"] + 2) * 20) + 1
                 and all(s["frame"] == entry["triggerFrame"] + i and s["tS"] == i / 20
                         and math.isfinite(s["lateralAccelMps2"]) for i, s in enumerate(samples)),
                 "invalid calibration sequence: " + key)
        peak = max(s["lateralAccelMps2"] * case["direction"] for s in samples) / GRAVITY
        _require(peak > 0, "missing directional response")
        pickups[case["maneuver"]].append((peak, case["targetG"]))
    _require(len(physics) == 1, "mixed native settings")
    gains = {}
    for kind, pairs in pickups.items():
        gain = math.fsum(a * b for a, b in pairs) / math.fsum(a * a for a, b in pairs)
        _require(0 < gain <= 4, "gain outside the supported range")
        gains[kind] = round(gain, 8)
    return dict(sourceManifestSha256=manifest_sha256, sourcePlanSha256=files["plan.json"],
                sourceRunId=manifest["runId"], physicsSha256=physics.pop(),
                profileSha256=(plan["profile"] or {}).get("sha256"), trackSha256=plan["trackSha256"],
                gains=gains, calibrationTrials=len(actors))


def select(plan):
    if (plan["surface"] != "dry" or plan["loadCase"] != "native-baseline" or plan["overrides"]
            or plan["actuators"] != Actuators().spec or plan["dtS"] != .05):
        return None
    blueprint = plan["blueprintId"]
    raw = TABLE.read_bytes().replace(b"\r\n", b"\n")
    _require(hashlib.sha256(raw).hexdigest() == TABLE_SHA256, "diagnostic steering table mismatch")
    record = json.loads(raw)[blueprint]
    _require(record["sourcePlanSha256"] == BASELINES[blueprint], "unknown steering calibration plan")
    if (record["trackSha256"] != plan["trackSha256"] or
            plan["profile"] is not None and plan["profile"]["sha256"] != record["profileSha256"]):
        return None
    return record


def diagnostic_gain(plan, case, active, reference):
    record = plan.get("diagnosticSteering")
    if not record or reference is not None or case["maneuver"] not in LATERAL:
        return 1.
    _require(physics_hash(active) == record["physicsSha256"], "native steering calibration settings changed")
    return record["gains"][case["maneuver"]]
