"""Offline TUM Model 3 neutral road-load identification and trace comparison."""
from __future__ import annotations

import argparse
import csv
from datetime import datetime
import hashlib
import io
import json
import math
from pathlib import Path
from statistics import fmean, median

if __package__:
    from . import neutral_coast_bench as bench
else:
    import neutral_coast_bench as bench

HERE = bench.ARCHIVE.parent
INDEX = "e3847446692c7e056d1e458ddfeb2104d8113e5b1cb1a20b9c4ef9b5ff16d605"
STREET = "Tesla_Model3_Coastdown_Street.csv"
DYNO = "Tesla_Model3_Coastdown_Dynamometer.csv"
digest = bench.cli.digest
encoded = bench.cli.encoded
check = bench.check


def source(name, folder=HERE / "tum"):
    raw = (folder / "sources.json").read_bytes()
    check(digest(raw) == INDEX, "unrecognized source file index")
    record = json.loads(raw)["files"][name]
    path = folder / name
    check(not path.is_symlink() and path.stat().st_size < 300000, "unexpected file")
    data = path.read_bytes()
    check(hashlib.sha512(data).hexdigest() == record["sha512"], "original CSV digest mismatch")
    return data


def parse_coast(raw):
    reader = csv.reader(io.StringIO(raw.decode("ascii")), strict=True)
    check(next(reader) == ["Time_s", "Speed_vehicle_kph"], "unexpected TUM columns")
    result = []
    for time, speed in reader:
        dt = datetime.strptime(time, "%M:%S.%f")
        t = 60 * dt.minute + dt.second + dt.microsecond / 1e6
        v = float(speed)
        check(0 <= v <= 150 and (0 < t - result[-1][0] <= .101 if result else t == 0), "bad speed or time")
        result.append((t, v))
    check(len(result) >= 2, "empty coast file")
    return result


def polynomial(samples):
    """Quadratic least squares, velocities in m/s and deceleration in m/s²."""
    check(len(samples) >= 3, "insufficient fit observations")
    matrix = [[math.fsum(x**(i+j) for x, y in samples) for j in range(3)] +
              [math.fsum(x**i * y for x, y in samples)] for i in range(3)]
    for j in range(3):
        pivot = max(range(j, 3), key=lambda k: abs(matrix[k][j]))
        matrix[j], matrix[pivot] = matrix[pivot], matrix[j]
        check(abs(matrix[j][j]) > 1e-10, "singular polynomial")
        matrix[j] = [a / matrix[j][j] for a in matrix[j]]
        for i in range(3):
            if i != j:
                matrix[i] = [a - matrix[i][j] * b for a, b in zip(matrix[i], matrix[j])]
    return [row[-1] for row in matrix]


def value(coefficients, v):
    a, b, c = coefficients
    return a + b * v + c * v * v


def validate(run, phase, model=None, *, raw=None):
    plan = run["plan"]
    check(phase in ("probe", "road"), "unknown coastdown phase")
    if plan["software"] != bench.software():
        record = bench.frozen_index()[phase]
        # Original batches were written with the canonical encoder. Reject
        # trailing data or duplicate JSON keys even when decoded values match.
        canonical = encoded(run)
        check(record["diagnosticComplete"] is True and plan["software"] == record["software"]
              and digest(canonical) == record["sha256"] and (raw is None or raw == canonical),
              "historical batch digest or software mismatch")
    check(model is None if phase == "probe" else
          isinstance(model, dict) and model.get("software") == plan["software"], "model software mismatch")
    check(run["diagnosticComplete"] is True and run["productionAccepted"] is False
          and run["portsReleased"] and run["liveListenersUnchanged"] and not run.get("error")
          and run["weatherReadback"] == run["weatherRequested"] and run["weatherReadback"]["wetness"] == 0
          and run["engineVersion"] == "1.0" and plan["blueprintId"] == bench.BLUEPRINT
          and not run["resourceGuard"].get("aborted") and not run["roadPhysicsVerified"]
          and not plan["overrides"] and plan["profile"] is None
          and plan["model"] == model
          and plan["modelSha256"] == (digest(encoded(model)) if model else None)
          and plan["phase"] == phase and run["frozenSha256"] == digest(encoded(plan))
          and plan["cases"] == [r["case"] for r in run["trials"]] == bench.cases(phase), "invalid batch")
    actors = set()
    last = 0
    for trial in run["trials"]:
        cfg, case, s = trial["physics"], trial["case"], trial["samples"]
        check(trial["eventComplete"] and trial["parkConfirmed"] and trial["destroyConfirmed"]
              and trial["actorId"] not in actors and cfg["actorId"] == trial["actorId"]
              and cfg["blueprintId"] == bench.BLUEPRINT and cfg["worldId"] == run["worldId"]
              and cfg["applyConfirmed"] and cfg["restoredBaseline"] and not cfg["changedFields"]
              and bench.physics_hash(cfg["baseline"]) == bench.PHYSICS
              and cfg["endReadback"] == cfg["baseline"] and trial["triggerFrame"] > last, "vehicle identity")
        actors.add(trial["actorId"])
        last = s[-1]["frame"]
        check(2 <= len(trial["shift"]) <= 10 and all(x["gear"] == 0 for x in trial["shift"][-2:])
              and all(x["manual"] and x["steer"] == x["brake"] == x["throttle"] == x["forceRequestN"] == 0
                      and x["confirmedFrame"] == trial["triggerFrame"] - i
                      for i, x in enumerate(reversed(trial["shift"])))
              and trial["shift"][-1]["confirmedFrame"] == trial["triggerFrame"], "missing neutral shift")
        check(trial["brakeEffectBefore"] > 0 and trial["powertrain"]["drag_area"] == 25200
              and math.isclose(trial["powertrain"]["drag_coefficient"], .3, abs_tol=1e-6)
              and trial["powertrain"]["final_ratio"] == 9., "unmatched powertrain")
        if case["mode"] != "stock":
            check(trial["brakeEffectReadback"][-2:] == [0., 0.]
                  and trial["brakeEffectRestore"][-2:] == [trial["brakeEffectBefore"]] * 2
                  and trial["powertrain"]["brake_effect"] == 0., "engine brake transaction")
        else:
            check(trial["powertrain"]["brake_effect"] == trial["brakeEffectBefore"], "non-stock baseline")
        if case["mode"] in ("noEngineBrake", "probe400N"):
            check(len(s) == 81, "incomplete force sweep")
        else:
            speed = case["speedKph"]
            check(len(s) >= 3 and s[1]["speedMps"] * 3.6 >= speed
                  and s[-2]["speedMps"] * 3.6 > .8 * speed >= s[-1]["speedMps"] * 3.6, "bad endpoint")
        for i, a in enumerate(s):
            check(a["frame"] == trial["triggerFrame"] + i and a["tS"] == i / 20
                  and abs(a["simulationS"] - trial["triggerS"] - i / 20) <= 1e-6
                  and math.isfinite(a["speedMps"]) and a["speedMps"] > 0, "invalid frame")
            if i + 1 < len(s):
                check(a["gear"] == a["brake"] == a["throttle"] == a["steer"] == 0 and a["manual"]
                      and a["confirmedFrame"] == a["frame"] + 1 and s[i+1]["speedMps"] < a["speedMps"]
                      and a["forceRequestN"] == bench.force_request(case["mode"], a["speedMps"], model),
                      "bad gear, force command or speed")


def _validated_batch(data, phase, model=None):
    check(len(data) <= bench.MAX_BATCH_BYTES, "invalid native batch size")
    run = json.loads(data)
    validate(run, phase, model, raw=data)
    return run


def fit(data):
    probe = _validated_batch(data, "probe")
    street = source(STREET)
    points = [(t, v / 3.6) for t, v in parse_coast(street) if 15 <= v <= 60]
    measured = [((x + y) / 2, (x - y) / (b - a)) for (a, x), (b, y) in zip(points, points[1:])]
    check(all(0 < y < 1 for x, y in measured), "invalid road deceleration")
    target = polynomial(measured)

    def pairs(mode):
        return [(a["speedMps"], (a["speedMps"] - b["speedMps"]) * 20)
                for row in probe["trials"] if row["case"]["mode"] == mode
                for a, b in zip(row["samples"], row["samples"][1:])]

    native = polynomial(pairs("noEngineBrake"))
    gains = [(a - value(native, v)) / 400 for v, a in pairs("probe400N")]
    check(all(.00045 < k < .00060 for k in gains), "inconsistent force response")
    gain = fmean(gains)
    return dict(blueprint=bench.BLUEPRINT, physicsSha256=bench.PHYSICS, software=probe["plan"]["software"],
                indexSha256=INDEX, streetSha256=digest(street), probeSha256=digest(data),
                fitIntervals=len(measured), roadDeceleration=target, nativeDeceleration=native,
                gainMps2PerN=gain, extraForceN=[(a - b) / gain for a, b in zip(target, native)],
                productionAccepted=False)


def crossing(points, threshold):
    """First downward crossing, including an exact endpoint. Report later recrossings."""
    times = [t + (end - t) * (v - threshold) / (v - w)
             for (t, v), (end, w) in zip(points, points[1:]) if v > threshold >= w]
    check(times, "missing speed crossing")
    return dict(firstS=times[0], lastS=times[-1], downwardCrossings=len(times))


def window(points, speed):
    start = crossing(points, speed)
    end = crossing(points, speed * .8)
    check(start["lastS"] < end["firstS"], "ambiguous speed window")
    return dict(start=start, end=end, seconds=end["firstS"] - start["firstS"])


def error_pct(trial, reference):
    return (trial["seconds"] / reference["seconds"] - 1) * 100


def recup(raw):
    """Audit only. Do not turn low-rate booster rod values into hydraulic pressure."""
    rows = list(csv.DictReader(io.StringIO(raw.decode("ascii")), strict=True))
    clock = [datetime.strptime(r["Time_s"], "%H:%M:%S.%f") for r in rows]
    check(len(rows) >= 2 and all((b-a).total_seconds() == 1 for a, b in zip(clock, clock[1:])),
          "unexpected recuperation clock")
    channels = {}
    for channel in ("UIspeed_signed_kph", "DI_accelPedalPos", "IBST_sInputRodDrive", "DIR_torqueActual_Nm"):
        vals = [float(row[channel]) for row in rows]
        check(all(map(math.isfinite, vals)), "invalid recuperation signal")
        channels[channel] = dict(minimum=min(vals), maximum=max(vals))
    return dict(rows=len(rows), intervalS=1, ranges=channels, hydraulicPressureKPa=None,
                qualifiedAsBrakeInput=False)


def series(row):
    return [(s["tS"], s["speedMps"] * 3.6) for s in row["samples"]]


def compare(probe_bytes, model_bytes, road_bytes):
    model = fit(probe_bytes)
    check(encoded(model) == model_bytes, "fit does not reproduce frozen compensation")
    probe, road = json.loads(probe_bytes), _validated_batch(road_bytes, "road", model)
    check(road["worldId"] != probe["worldId"] and road["runId"] != probe["runId"]
          and probe["endedAt"] < road["startedAt"], "missing batch separation")
    curves = {label: parse_coast(source(name)) for label, name in [("street", STREET), ("dyno", DYNO)]}
    intervals = {}
    for name, points in curves.items():
        steps = [round((b[0] - a[0]) * 1000, 4) for a, b in zip(points, points[1:])]
        intervals[name] = dict(samples=len(points), intervalMs=[min(steps), median(steps), max(steps)])
    results = []
    for speed in bench.SPEEDS:
        public = {name: window(data, speed) for name, data in curves.items()}
        candidates = [trial for trial in probe["trials"] + road["trials"]
                      if trial["case"]["mode"] in ("stock", "road") and trial["case"]["speedKph"] == speed]
        observations = []
        for row in candidates:
            span = window(series(row), speed)
            observations.append(dict(**row["case"], actorId=row["actorId"], window=span,
                                     versusStreetPct=error_pct(span, public["street"]),
                                     versusDynoPct=error_pct(span, public["dyno"])))
        results.append(dict(speedKph=speed, public=public, observations=observations))
    files = json.loads((HERE / "tum/sources.json").read_bytes())["files"]
    extra = {n: recup(source(n)) for n in files if n.startswith("Recuperation_")}
    return dict(mode="neutral-speed-window-diagnostic", productionAccepted=False,
                independentVehicleComparison=False, confirmedWheelForces=False,
                curveClocks=intervals, modelSha256=digest(model_bytes), probeSha256=digest(probe_bytes),
                roadSha256=digest(road_bytes), windows=results, recuperation=extra)


def archived():
    batches = {key: bench.frozen_batch(key) for key in bench.frozen_index()}
    model = bench.read_input(bench.ARCHIVE / "model.json")
    check(digest(model) == json.loads(batches["road"])["plan"]["modelSha256"], "archived model digest mismatch")
    return batches["probe"], model, batches["road"]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="mode", required=True)
    fit_cmd = sub.add_parser("fit")
    fit_cmd.add_argument("--probe", type=Path, required=True)
    fit_cmd.add_argument("--out", type=Path, required=True)
    compare_cmd = sub.add_parser("compare")
    for option in ("probe", "model", "road"):
        compare_cmd.add_argument("--" + option, type=Path, required=True)
    sub.add_parser("check")
    args = parser.parse_args()
    if args.mode == "fit":
        model = fit(bench.read_input(args.probe))
        print(bench.cli.write(args.out, encoded(model)))
        return
    if args.mode == "compare":
        result = compare(bench.read_input(args.probe), bench.read_input(args.model), bench.read_input(args.road))
        print(json.dumps(result, indent=2, allow_nan=False))
        return
    result = compare(*archived())
    check(result == json.loads((HERE / "results.json").read_bytes()), "diagnostic summary mismatch")
    print("Five archives, ten TUM files, fit and speed windows verified. Diagnostic only.")


if __name__ == "__main__":
    main()
