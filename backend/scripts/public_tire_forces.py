"""Offline audit of one published Virginia Tech tire-on-ice MAT v5 record.

Only the pinned scalar struct layout is supported. No fitted tire model or
production reference is created. Exit 2 means audit complete, evidence blocked.
"""
from __future__ import annotations

import argparse
from hashlib import sha256
from io import BytesIO
import json
import math
from pathlib import Path
import struct
import sys
from xml.etree import ElementTree
from zipfile import ZipFile
import zlib


ROOT = Path(__file__).resolve().parents[2] / "docs/verification/public-tire-2026-12-15"
HASHES = {
    "1.mat": "a883713ea04bb2580f9bfab859a5a8b9080a647a83163986e1c940a10f03c6be",
    "Test_matrix.xlsx": "cba47d0afd6f5b867e09d3927b976ed9d47e7dade2fe92576be6b32e8fe39530",
    "readme.pdf": "e3b7b91b5904290b16fce6bd98f1890313dd282dad5054c43314647ef65b7786",
    "EVE_trk_1p5_5000.png": "30ce5c8d4e2c2cf716d671db037d4e8f699d7e1c27bcd1c974b2c2e98bfbb15c",
}
FIELDS = ("Name", "Time", "WhlLongFrc", "WhlLongFrcFilt", "WhlVertFrc",
          "WhlVertFrcFilt", "WhlPos", "WhlPosFilt")


def require(ok, message):
    if not ok:
        raise ValueError(message)


def original(folder, name):
    p = folder / name
    require(not p.is_symlink() and p.is_file() and p.stat().st_size <= 700000, f"invalid file: {name}")
    data = p.read_bytes()
    require(sha256(data).hexdigest() == HASHES[name], f"digest mismatch: {name}")
    return data


def parse_mat(data):
    """Read only res.Name and the seven real double vectors in the verified original."""
    require(len(data) > 136 and data.startswith(b"MATLAB 5.0 MAT-file")
            and data[124:128] == b"\x00\x01IM", "unsupported MAT header")
    require(struct.unpack_from("<II", data, 128) == (15, len(data) - 136), "expected one compressed element")
    decoder = zlib.decompressobj()
    try:
        raw = decoder.decompress(data[136:], 2_000_000)
    except zlib.error as exc:
        raise ValueError("damaged MAT payload") from exc
    require(decoder.eof and not decoder.unused_data and len(raw) >= 184, "incomplete or oversized MAT")
    require(struct.unpack_from("<10I", raw) == (14, len(raw) - 8, 6, 8, 2, 0, 5, 8, 1, 1)
            and raw[40:48] == b"\x01\0\x03\0res\0"
            and struct.unpack_from("<4I", raw, 48) == (0x40005, 15, 1, 120), "invalid scalar res")
    fields = tuple(raw[i:i + 15].rstrip(b"\0").decode("ascii") for i in range(64, 184, 15))
    require(fields == FIELDS, "unexpected channel labels")
    pos = 184
    values = {}
    for field in fields:
        require(pos + 56 <= len(raw), "missing vector")
        tag, size, flags, nflags, kind, extra, dims, ndims, r, c, label, length, dtype, nbytes = (
            struct.unpack_from("<14I", raw, pos))
        require((tag, flags, nflags, extra, dims, ndims, label, length) == (14, 6, 8, 0, 5, 8, 1, 0)
                and size == 48 + (nbytes + 7) // 8 * 8 and pos + 8 + size <= len(raw), "invalid MAT field")
        is_label = field == "Name"
        width = 1 if is_label else 8
        require((kind, dtype) == ((4, 16) if is_label else (6, 9))
                and min(r, c) == 1 and r * c * width == nbytes, "invalid field shape or type")
        if is_label:
            values[field] = raw[pos + 56:pos + 56 + nbytes].decode("ascii")
        else:
            require(r * c == 20604, "unexpected sample count")
            vec = struct.unpack_from(f"<{r*c}d", raw, pos + 56)
            require(all(map(math.isfinite, vec)), f"nonfinite signal: {field}")
            values[field] = vec
        pos += size + 8
    require(pos == len(raw), "trailing fields")
    return values


def matrix_settings(data):
    """Extract the first nominal test row without treating it as telemetry."""
    with ZipFile(BytesIO(data)) as book:
        strings = ["".join(s.itertext()) for s in ElementTree.fromstring(book.read("xl/sharedStrings.xml"))]
        rows = ElementTree.fromstring(book.read("xl/worksheets/sheet1.xml")).findall(".//{*}row")
    def unpack(row):
        return [strings[int(c.findtext("{*}v"))] if c.get("t") == "s" else c.findtext("{*}v")
                for c in row.findall("{*}c")]
    require(unpack(rows[0]) == ["Number", "Filename", "Type", "Tire pressure [bar]", "Camber angle [deg]",
                               "Normal load [kN]", "Slip ratio [%]", "Remarks"], "unexpected test matrix")
    number, name, mode, pressure, camber, load, slip, _ = unpack(rows[1])
    require(number == "1", "unexpected test number")
    return dict(number=int(number), filename=name, mode=mode, pressureBar=float(pressure),
                camberDeg=float(camber), nominalLoadKN=float(load),
                requestedSlipPercent=[float(x) for x in slip.split(";")])


def audit(folder=ROOT):
    verified = {k: original(folder, k) for k in HASHES}
    row = matrix_settings(verified["Test_matrix.xlsx"])
    data = parse_mat(verified["1.mat"])
    time = data["Time"]
    steps = [b - a for a, b in zip(time, time[1:])]
    require(min(steps) > 0, "nonmonotonic time")
    channels = {}
    for field in FIELDS[2:6]:
        signal = data[field]
        channels[field] = dict(minRaw=min(signal), maxRaw=max(signal),
                               meanRaw=math.fsum(signal) / len(signal), confirmedUnit=None)
    return {
        "doi": "10.5281/zenodo.1009017", "license": "CC-BY-4.0", "sha256": HASHES,
        "matrixSettingsOnly": row, "matName": data["Name"],
        "nameMatch": data["Name"] == row["filename"], "samples": len(time),
        "timeRaw": dict(first=time[0], last=time[-1], minStep=min(steps), maxStep=max(steps),
                        confirmedUnit=None),
        "forceChannels": channels, "measuredSlip": None, "peakMu": None,
        "vehicleIdentityVerified": False, "productionAccepted": False, "status": "blocked",
        "reasons": [
            "Trial identifiers differ between the matrix and MAT. The matrix gives settings only.",
            "The illustration labels longitudinal force in N. No per-channel MAT units or sign convention.",
            "No measured slip channel, calibrated contact forces or target vehicle and tire identification.",
        ],
    }


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dir", type=Path, default=ROOT)
    args = parser.parse_args(argv)
    try:
        print(json.dumps(audit(args.dir), sort_keys=True, indent=2, allow_nan=False))
    except (OSError, ValueError) as exc:
        print(f"invalid public tire evidence: {exc}", file=sys.stderr)
        return 1
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
