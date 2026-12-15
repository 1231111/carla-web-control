"""Offline cross-check of one attributed ReV-StED excerpt. No CARLA or HIL input."""
import argparse
import csv
from decimal import Decimal
import hashlib
import io
import itertools
import json
import math
from pathlib import Path
import statistics
import sys


DIRECTORY = Path(__file__).resolve().parents[2] / "docs/verification/public-signals-2026-12-15"
SAMPLE = DIRECTORY / "revsted-7-excerpt.csv"
RESULT = DIRECTORY / "result.json"
DOI = "10.5281/zenodo.15270060"
SOURCE_BYTES = 23_284_187
SOURCE_MD5 = "fdb54a7af1e360e4bede4e2d3a3a1532"  # Published by Zenodo
SOURCE_SHA256 = "36d8f5b751b09d7d9f93501604124112af1b6930cee36bbef126e9cc2ca74de4"
EXCERPT_SHA256 = "cf2a5734c53c966fc3044f29882686ef04c54e4f26bb265ef0116e76a90a5761"
START, STOP = 1200, 1801  # Zero-based, ignoring the header. STOP is exclusive.
WHEELS = ("VelFL_obd", "VelFR_obd", "VelRL_obd", "VelRR_obd")
FIELDS = (
    "INS_time_sec", "brake_pressure_obd", "SW_pos_obd", *WHEELS,
    "Yawrate_obd", "rate_hor_z", "INS_velCOG_hor_x", "INS_velCOG_hor_y",
    "INS_slip_angle_COG", "Correvit_Vel_COG_x", "Correvit_Vel_COG_y",
    "Correvit_vehiclesideslip_angle_COG",
)


def extract(source: Path) -> bytes:
    """Check the original and select unchanged decimal strings in source row order."""
    if source.stat().st_size != SOURCE_BYTES:
        raise ValueError("unexpected Recording_7_ReVSTED.csv length")
    with source.open("rb") as stream:
        if hashlib.file_digest(stream, "sha256").hexdigest() != SOURCE_SHA256:
            raise ValueError("Recording_7_ReVSTED.csv SHA-256 mismatch")
        stream.seek(0)
        rows = csv.DictReader(io.TextIOWrapper(stream, encoding="utf-8"), strict=True)
        out = io.StringIO()
        writer = csv.DictWriter(out, FIELDS, extrasaction="ignore", lineterminator="\n")
        writer.writeheader()
        writer.writerows(itertools.islice(rows, START, STOP))
    return out.getvalue().encode("ascii")


def _columns(data: bytes) -> dict[str, list[float]]:
    reader = csv.reader(io.StringIO(data.decode("ascii")), strict=True)
    if tuple(next(reader, ())) != FIELDS:
        raise ValueError("unexpected ReV-StED header")
    columns = {name: [] for name in FIELDS}
    for index, row in enumerate(reader):
        if len(row) != len(FIELDS):
            raise ValueError(f"malformed sample {index}")
        for name, raw in zip(FIELDS, row):
            value = float(raw)
            if not math.isfinite(value):
                raise ValueError(f"non-finite {name} at sample {index}")
            columns[name].append(value)
        if Decimal(row[0]) != Decimal("1723034076.8") + Decimal("0.02") * index:
            raise ValueError(f"missing, duplicate or unordered timestamp at sample {index}")
    if len(columns["INS_time_sec"]) != STOP - START:
        raise ValueError("incomplete excerpt")
    return columns


def _difference(a, b):
    delta = [x - y for x, y in zip(a, b, strict=True)]
    return {
        "bias": round(statistics.fmean(delta), 9) or 0.0,
        "rmse": round(math.sqrt(statistics.fmean(x*x for x in delta)), 9),
        "maxAbs": round(max(map(abs, delta)), 9),
    }


def analyze(data: bytes) -> dict:
    """Only the pinned public sample can produce a report. CRLF checkout is allowed."""
    data = data.replace(b"\r\n", b"\n")
    c = _columns(data)
    digest = hashlib.sha256(data).hexdigest()
    if digest != EXCERPT_SHA256:
        raise ValueError("excerpt SHA-256 mismatch")
    times = c["INS_time_sec"]
    duration = times[-1] - times[0]
    pressure = c["brake_pressure_obd"]
    optical = c["Correvit_vehiclesideslip_angle_COG"]
    ins = c["INS_slip_angle_COG"]

    def extrema(values):
        return [min(values), max(values)]

    def beta(vx, vy):
        # The selected interval contains only forward motion above 5 m/s.
        return [math.degrees(math.atan2(y, x)) for x, y in zip(c[vx], c[vy], strict=True)]

    return {
        "scope": "public-cross-sensor-diagnostic-only",
        "productionAccepted": False,
        "source": {"doi": DOI, "file": "Recording_7_ReVSTED.csv", "zenodoMd5": SOURCE_MD5,
                   "sha256": SOURCE_SHA256,
                   "dataRowsOneBasedInclusive": [START + 1, STOP], "excerptSha256Lf": digest},
        "time": {"samples": len(times), "startUnixS": times[0], "endUnixS": times[-1],
                 "durationS": duration, "sampleRateHz": (len(times) - 1) / duration},
        "obd": {
            "brakePressureAsPublishedKPaMinMax": extrema(pressure),
            "positivePressureSamples": sum(x > 0 for x in pressure),
            "steeringWheelDegMinMax": extrema(c["SW_pos_obd"]),
            "wheelSpeedsKphMinMax": {wheel: extrema(c[wheel]) for wheel in WHEELS},
        },
        "channelDifferences": {
            "insMinusCorrevitCogSideslipDeg": _difference(ins, optical),
            "insMinusCorrevitCogLongitudinalMps": _difference(c["INS_velCOG_hor_x"], c["Correvit_Vel_COG_x"]),
            "obdMinusHorizontalImuYawDegPerS": _difference(c["Yawrate_obd"], c["rate_hor_z"]),
        },
        "formulaChecks": {
            "insAtan2MinusPublishedCogSideslipDeg": _difference(
                beta("INS_velCOG_hor_x", "INS_velCOG_hor_y"), ins),
            "correvitAtan2MinusPublishedCogSideslipDeg": _difference(
                beta("Correvit_Vel_COG_x", "Correvit_Vel_COG_y"), optical),
        },
    }


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", type=Path, help="also verify against the complete Zenodo CSV")
    parser.add_argument("--check", action="store_true", help="check the stored result rather than printing it")
    args = parser.parse_args(argv)
    try:
        sample = SAMPLE.read_bytes().replace(b"\r\n", b"\n")
        report = analyze(sample)
        if args.source and extract(args.source) != sample:
            raise ValueError("excerpt differs from the verified source")
        rendered = json.dumps(report, indent=2, allow_nan=False)
        if args.check:
            if RESULT.read_text(encoding="utf-8") != rendered + "\n":
                raise ValueError("stored result differs from recomputation")
            print("Verified ReV-StED excerpt and diagnostic result. No production qualification.")
        else:
            print(rendered)
    except (OSError, ValueError, csv.Error, ArithmeticError) as exc:
        print(f"ReV-StED check failed: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
