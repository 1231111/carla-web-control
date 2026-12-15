"""Offline scalar comparison for the 2026-12-14 CARLA diagnostic runs.

Python 3.12 standard library. No network, engine or measurement import.
"""
import argparse
from hashlib import sha256
import json
import math
from pathlib import Path
import re
from statistics import fmean
import tarfile


HERE = Path(__file__).resolve().parent
BATCHES = HERE.parent / "vehicle-dynamics-retest-2026-12-14"
SUMMARY = "c9fa6d0bcc55b53b09e55a5337659a5f9256ead1ed25655ec262ba40d853f9f0"
SOURCES = "d5a11f174e7cb594d021047890fe141f73f16edddde9a72cd8cf142a5940a245"
MODELS = {"sedan-fixed": "vehicle.tesla.model3", "suv-fixed": "vehicle.nissan.patrol"}
FIELDS = {"accelerationS": "acceleration-60-accelerationTimeS", "brakingM": "emergency-60-stoppingDistanceM"}


def check(value, subject):
    if not value:
        raise ValueError(subject)


def pinned_json(path, digest):
    raw = path.read_bytes().replace(b"\r\n", b"\n")
    check(sha256(raw).hexdigest() == digest, f"SHA-256 mismatch: {path.name}")
    return json.loads(raw)


def measure(rows, acceleration):
    """Recompute the crossing or the beginning of a sustained stop from original samples."""
    for i, row in enumerate(rows):
        check(row["tS"] == i / 20 and row["frame"] == rows[0]["frame"] + i, "clock")
        if i < len(rows) - 1:
            expected = (.7, 0.) if acceleration else (0., 1.)
            check((row["requestedThrottle"], row["requestedBrake"]) == expected, "request")
    if acceleration:
        target = 60 / 3.6
        for a, b in zip(rows, rows[1:]):
            if a["speedMps"] < target <= b["speedMps"]:
                frac = (target - a["speedMps"]) / (b["speedMps"] - a["speedMps"])
                return a["tS"] + (b["tS"] - a["tS"]) * frac
    else:
        # 11 consecutive 20 Hz observations span 0.5 s, including both endpoints.
        for i in range(len(rows) - 10):
            if all(row["speedMps"] < .1 for row in rows[i:i + 11]):
                return rows[i]["distanceM"]
    raise ValueError("incomplete event")


def simulate(name, batch):
    check(batch["blueprintId"] == MODELS[name] and batch["status"] == "blocked"
          and not batch["productionAccepted"] and batch["referenceCount"] == 0, name)
    path = BATCHES / (name + ".tar.xz")
    with path.open("rb") as file:
        check(sha256(file.read()).hexdigest() == batch["archiveSha256"], path.name)
        file.seek(0)
        # Read only pinned members, never extract files to the working tree.
        with tarfile.open(fileobj=file, mode="r:xz") as archive:
            plan = json.load(archive.extractfile("plan.json"))
            check(plan["dtS"] == .05 and plan["surface"] == "dry"
                  and plan["loadCase"] == "native-baseline" and not plan["overrides"], name)
            result = {key: batch[key] for key in ("blueprintId", "runId", "archiveSha256", "frozenSha256")}
            result.update(loadCase=plan["loadCase"], surface=plan["surface"], brakeModel=plan["actuators"]["brake"])
            spans, physics = [], None
            for key, metric in FIELDS.items():
                event = metric.rsplit("-", 1)[0]
                values, initial = [], []
                for repeat in range(1, 6):
                    case_id = f"{event}-r{repeat}"
                    entry = json.load(archive.extractfile(case_id + ".json"))
                    check(entry["case"]["id"] == case_id and entry["eventComplete"]
                          and entry["runId"] == batch["runId"] and entry["inputSource"] == "diagnostic"
                          and entry["frozenSha256"] == batch["frozenSha256"], case_id)
                    rows = entry["samples"]
                    values.append(measure(rows, key == "accelerationS"))
                    initial.append(rows[0]["speedMps"] * 3.6)
                    spans.append(entry["wheelbaseEstimateM"] * 1000)
                    state = entry["physics"]
                    physics = physics or state["baseline"]
                    check(state["applyConfirmed"] and physics == state["baseline"] == state["endReadback"], case_id)
                stats = batch["longitudinal"][metric]
                check(stats["n"] == 5 and all(math.isclose(actual, stats[k], rel_tol=0., abs_tol=1e-10)
                      for k, actual in (("mean", fmean(values)), ("minimum", min(values)), ("maximum", max(values)))),
                      metric)
                result[key] = dict(metric=metric, n=5, mean=stats["mean"], minInitialKph=min(initial),
                                   maxInitialKph=max(initial), recomputed=values)
    dimensions = {(w["widthM"], w["radiusM"]) for w in physics["wheels"]}
    check(len(dimensions) == 1 and len(physics["wheels"]) == 4, "wheel dimensions")
    width, radius = dimensions.pop()
    result.update(massKg=physics["massKg"], meanWheelbaseEstimateMm=fmean(spans),
                  widthMm=width * 1000, radiusMm=radius * 1000)
    return result


def compare(originals=None):
    summary = pinned_json(BATCHES / "summary.json", SUMMARY)
    sources = pinned_json(HERE / "sources.json", SOURCES)["records"]
    simulations = {name: simulate(name, summary[name]) for name in MODELS}
    items = []
    for source in sources:
        batch = source["batch"]
        sim = simulations[batch]
        width, aspect, rim = map(int, re.fullmatch(r"(\d+)/(\d+) R(\d+)", source["tyres"]).groups())
        radius = rim * 25.4 / 2 + width * aspect / 100
        kerb = source["kerbMassKg"]
        row = dict(id=source["id"], batch=batch, massMinusKerbKg=None if kerb is None else sim["massKg"] - kerb,
                   estimatedWheelbaseDeltaMm=sim["meanWheelbaseEstimateMm"] - source["wheelbaseMm"],
                   widthDeltaMm=sim["widthMm"] - width, nominalRadiusMm=radius,
                   radiusMinusNominalMm=sim["radiusMm"] - radius)
        for key in FIELDS:
            chart = source[key]
            if originals is not None:
                file = originals / chart["chartUrl"].rsplit("/", 1)[1]
                check(sha256(file.read_bytes()).hexdigest() == chart["sha256"], f"chart mismatch: {file.name}")
            published, mean = chart["kph60"], sim[key]["mean"]
            delta = mean - published
            row[key] = dict(published=published, simulated=mean, delta=delta, relativePct=100 * delta / published)
        items.append(row)
    return dict(use="public-scalars-only", status="blocked", productionAccepted=False,
                summarySha256=SUMMARY, sourcesSha256=SOURCES, simulations=simulations, comparisons=items)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--originals", type=Path, help="Optional directory with all six chart files by URL basename")
    parser.add_argument("--check", action="store_true", help="Compare against the committed comparison.json")
    args = parser.parse_args()
    try:
        result = compare(args.originals)
        if args.check:
            check(pinned_json(HERE / "comparison.json", sha256(encode(result)).hexdigest()) == result,
                  "comparison.json changed")
            print("Recalculation matched. Production acceptance remains blocked.")
        else:
            print(encode(result).decode("utf-8"), end="")
    except (ValueError, KeyError, OSError, tarfile.TarError) as exc:
        parser.error(str(exc))


def encode(result):
    return (json.dumps(result, indent=2, allow_nan=False) + "\n").encode("utf-8")


if __name__ == "__main__":
    main()
