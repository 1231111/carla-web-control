"""Offline, descriptive audit of published Traction Watcher One road observations.

Exit 2 means the public data was checked, but the production gate is blocked.
No vehicle control, calibration, reference generation or network access.
"""
from __future__ import annotations

import argparse
from decimal import Decimal
from hashlib import sha256
import json
from pathlib import Path
import re
import sys


ROOT = Path(__file__).resolve().parents[3] / "docs/verification/public-friction-2026-12-15"
DOI = "10.5281/zenodo.20606458"
HASHES = {
    "two.csv": "c7eab18bc3b66f7d6802aa638ddffc21dca6812a9083aefe63a78dfdbff3dcca",
    "pendulum_tempcorr.csv": "cec08b4a39536a9b771ffaf83fbe1590b63c992a9546f1ea54e2c00704eef408",
    "pendulum_notempcorr.csv": "824f0edd4c8647b43cd61129941c56c15f5bbdaa1c9e2f24229e2908e735ac65",
}
SECTIONS = tuple(f"{i:02}" for i in range(1, 46))
POINTS = {f"{s}P{side:02}{i:02}" for s in SECTIONS for side in (1, 2) for i in range(1, 11)}


def parse_points(raw: bytes) -> dict[str, Decimal]:
    points = {}
    for n, line in enumerate(raw.decode("ascii").splitlines(), 1):
        name, sep, value = line.partition(";")
        if (not sep or name not in POINTS or name in points
                or not re.fullmatch(r"[0-9]+(?:\.[0-9]+)?", value)):
            raise ValueError(f"invalid or duplicate measurement on row {n}")
        points[name] = Decimal(value)
    if not points:
        raise ValueError("no measurements")
    return points


def read_original(folder: Path, name: str):
    file = folder / name
    if file.is_symlink() or not file.is_file() or file.stat().st_size > 65536:
        raise ValueError(f"missing or invalid source: {name}")
    raw = file.read_bytes()
    if sha256(raw).hexdigest() != HASHES[name]:
        raise ValueError(f"source digest mismatch: {name}")
    return parse_points(raw)


def summarize(points):
    if not points:
        return {"count": 0}
    low, high = min(points.values()), max(points.values())
    return {
        "count": len(points), "minMu": float(low), "maxMu": float(high),
        "meanMu": float(sum(points.values()) / len(points)),
        "minIds": sorted(k for k, v in points.items() if v == low),
        "maxIds": sorted(k for k, v in points.items() if v == high),
    }


def audit(folder=ROOT):
    points = read_original(folder, "two.csv")
    # PTV is a separate physical quantity. Use only its site identifiers.
    for name in ("pendulum_notempcorr.csv", "pendulum_tempcorr.csv"):
        if read_original(folder, name).keys() != POINTS:
            raise ValueError(f"incomplete site index: {name}")
    sections = {s: summarize({k: v for k, v in points.items() if k[:2] == s}) for s in SECTIONS}
    bands = {}
    for label in ("0.1", "0.3", "0.5", "0.7", "0.8", "0.9"):
        target = Decimal(label)
        bands[label] = {
            "equal": sum(v == target for v in points.values()),
            "withinInclusive005": sum(abs(v - target) <= Decimal("0.05") for v in points.values()),
        }
    return {
        "sourceDoi": DOI, "sha256": HASHES, "license": "CC-BY-4.0",
        "measurement": "Traction Watcher One longitudinal friction coefficient (dimensionless)",
        "expectedSites": len(POINTS), "missingIds": sorted(POINTS - points.keys()),
        "observedSections": sum(r["count"] > 0 for r in sections.values()),
        "observations": summarize(points), "bySection": sections, "descriptiveBands": bands,
        "productionAccepted": False, "status": "blocked", "verifiedPeakPoints": 0,
        "reasons": [
            "Site coefficients do not provide wheel Fx, Fz, slip sweeps or contact material readback.",
            "No matching vehicle, tire, load, speed, synchronized simulation or unchanged control section.",
            "No independent uncertainty budget or calibration and holdout trials for either vehicle.",
        ],
    }


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dir", type=Path, default=ROOT)
    args = parser.parse_args(argv)
    try:
        print(json.dumps(audit(args.dir), indent=2, allow_nan=False, sort_keys=True))
    except (ValueError, OSError) as exc:
        print(f"invalid public road evidence: {exc}", file=sys.stderr)
        return 1
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
