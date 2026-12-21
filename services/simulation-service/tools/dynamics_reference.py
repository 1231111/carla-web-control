"""Load externally measured, trigger-aligned P1-1 vehicle experiment pairs.

The manifest binds a frozen plan to the exact bytes of each original file.
Digests check consistency only, not authority or calibration traceability.
"""
from __future__ import annotations

from datetime import datetime
import hashlib
import json
import math
from pathlib import Path
import re
import unicodedata


MANIFEST = "aw-hil.dynamics-reference/1"
MEASUREMENT = "aw-hil.dynamics-measurement/1"
_BINDING = {"blueprintId", "loadCase", "surface"}
_HEADER = _BINDING | {"schemaVersion", "frozenSha256", "records"}
_DATA = _BINDING | {"schemaVersion", "caseId", "repeat", "split", "captureId", "date",
                    "roadSegmentId", "triggerUtc", "uncertainty", "samples", "commands"}
_SIGNALS = ("tS", "speedMps", "accelMps2", "distanceM", "yawRateDegS", "sideslipDeg",
            "roadWheelDeg", "brakePressureKPa", "lateralAccelMps2")
_REQUEST = ("tS", "throttle", "brake", "steer")
_UNCERTAINTIES = {"speedRmseMps", "accelRmseMps2", "coastTimeErrorPct", "stoppingDistanceErrorM",
                  "pressure10ErrorMs", "pressure90ErrorMs", "roadWheelRmseDeg", "yawRateRmseDegS",
                  "sideslipRmseDeg", "yawGainErrorPct"}
_SHA = re.compile("[a-f0-9]{64}")
_MAX_FILE = 32 * 1024 * 1024
_MAX_TOTAL = 256 * 1024 * 1024


def _check(ok, message):
    if not ok:
        raise ValueError(message)


def _identity(value):
    _check(isinstance(value, str) and value and value.strip() == value and value.isprintable(),
           "invalid or empty measurement identifier")
    return unicodedata.normalize("NFKC", value).casefold()


def _number(value):
    return type(value) in (float, int) and -1e308 <= value <= 1e308 and math.isfinite(value)


def _unique(pairs):
    row = {}
    for key, value in pairs:
        _check(key not in row, f"duplicate JSON key: {key}")
        row[key] = value
    return row


def _float(text):
    number = float(text)
    _check(math.isfinite(number), "non-finite measurement value")
    return number


def _read(path, limit, expected=None):
    _check(path.is_file(), "expected a regular measurement file")
    with path.open("rb") as stream:
        raw = stream.read(limit + 1)
    _check(0 < len(raw) <= limit, "empty or oversized dynamics reference")
    digest = hashlib.sha256(raw).hexdigest()
    _check(expected is None or expected == digest, f"{path.name}: SHA-256 mismatch")
    try:
        data = json.loads(raw.decode("utf-8-sig"), object_pairs_hook=_unique,
                          parse_float=_float, parse_constant=_float)
    except RecursionError as exc:
        raise ValueError("excessively nested measurement file") from exc
    return data, digest, len(raw)


def _same_batch(doc, keys, schema, binding):
    _check(isinstance(doc, dict) and doc.keys() == keys and doc["schemaVersion"] == schema,
           f"invalid document fields or schema, expected {schema}")
    _check(all(doc[key] == value for key, value in binding.items()), "vehicle, load or surface mismatch")


def _original_file(folder, name):
    _identity(name)
    _check(name.lower().endswith(".json") and not any(c in name for c in ("/", "\\", ":")),
           "measurement file must be a JSON basename")
    path = folder / name
    _check(not path.is_symlink() and path.resolve().parent == folder, "measurement path escapes directory")
    return path


def _trace(record, case):
    samples, commands = record["samples"], record["commands"]
    _check(isinstance(samples, list) and isinstance(commands, list) and len(samples) == len(commands) >= 2,
           "measurements and commands must be paired")
    previous = 0.
    digest = hashlib.sha256()
    for index, (row, command) in enumerate(zip(samples, commands)):
        _check(isinstance(row, dict) and row.keys() >= set(_SIGNALS), f"missing measurement fields at {index}")
        _check(isinstance(command, dict) and command.keys() == set(_REQUEST)
               and all(_number(v) for v in command.values()), f"invalid command at {index}")
        t = row["tS"]
        _check(_number(t) and t == command["tS"], f"unaligned measurement and command at {index}")
        _check((t == 0 if index == 0 else 0 < t - previous <= .01 + 1e-9),
               f"invalid trigger or reference below 100 Hz at {index}")
        previous = t
        _check(0 <= command["brake"] <= 1 and 0 <= command["throttle"] <= 1 and -1 <= command["steer"] <= 1,
               f"command outside normalized range at {index}")
        # Additional instrument channels remain in the hash-bound original.
        # Do not leak unrelated data into the evaluation or HTML report.
        values = {key: row[key] for key in _SIGNALS}
        _check(all(value is None or _number(value) for value in values.values()),
               f"non-numeric measurement at {index}")
        _check(all(values[k] is None or values[k] >= 0 for k in ("speedMps", "distanceM", "brakePressureKPa")),
               f"negative speed, distance or pressure at {index}")
        _check(all(values[k] is None or abs(values[k]) <= 180 for k in ("roadWheelDeg", "sideslipDeg")),
               f"angle outside ±180 degrees at {index}")
        samples[index] = values
        # Detect repackaged copies across cases even with changed metadata,
        # reordered keys, renamed instruments or alternate JSON number syntax.
        ordered = (*values.values(), *(command[k] for k in _REQUEST))
        digest.update(json.dumps([None if v is None else float(v or 0) for v in ordered],
                                 allow_nan=False, separators=(",", ":")).encode("ascii"))
    kind = case["maneuver"]
    if kind == "acceleration":
        _check(commands[0]["throttle"] > 0, "no acceleration request at trigger")
    elif kind == "coast":
        _check(all(not c["throttle"] and not c["brake"] for c in commands), "coasting requires released pedals")
    elif kind in ("brake", "emergency"):
        _check(commands[0]["brake"] > 0, "no brake request at trigger")
    elif kind in ("step", "slalom", "steady"):
        turns = [c["steer"] for c in commands if c["steer"]]
        _check(turns and turns[0] * case["direction"] > 0, "wrong initial steering direction")
        if kind == "slalom":
            _check(min(turns) < 0 < max(turns), "slalom must include both steering directions")
        if "releaseS" in case:
            release = case["releaseS"]
            _check(commands[-1]["tS"] >= release + 2 - 1e-9, "incomplete return window")
            _check(all(c["steer"] == 0 for c in commands if release <= c["tS"] <= release + 2),
                   "steering request not released in the planned return window")
            if kind != "slalom":
                _check(all(c["steer"] * case["direction"] >= 0 for c in commands if c["tS"] < release),
                       "steering request reversed before release")
    else:
        raise ValueError("unknown maneuver")
    return digest.hexdigest()


def load_references(path: Path, cases: list[dict], blueprint: str, load_case: str,
                    surface: str, frozen_sha256: str) -> dict[str, dict]:
    """Return only submitted case IDs. Coverage is decided by the batch runner.

    Independent measurement dates/segments must not occur on both sides of
    the split, even across maneuvers. The caller supplies the frozen digest.
    """
    _identity(blueprint)
    _identity(load_case)
    _check(surface in ("dry", "wet"), "expected dry or wet")
    _check(isinstance(frozen_sha256, str) and _SHA.fullmatch(frozen_sha256), "invalid frozen SHA-256")
    binding = {"blueprintId": blueprint, "loadCase": load_case, "surface": surface}
    planned = {}
    for case in cases:
        _check(isinstance(case, dict), "invalid planned case")
        _identity(case.get("id"))
        _check(case["id"] not in planned and type(case.get("repeat")) is int and 1 <= case["repeat"] <= 5,
               "invalid repeat or duplicate plan ID")
        planned[case["id"]] = case
    manifest, manifest_digest, _ = _read(path, 1024 * 1024)
    _same_batch(manifest, _HEADER, MANIFEST, binding)
    _check(manifest["frozenSha256"] == frozen_sha256, "frozen SHA-256 mismatch")
    entries = manifest["records"]
    _check(isinstance(entries, list) and 0 < len(entries) <= len(planned), "invalid manifest record count")
    result, date_splits, segment_splits = {}, {}, {}
    ids, traces = set(), set()
    remaining = _MAX_TOTAL
    for entry in entries:
        _check(isinstance(entry, dict) and entry.keys() == {"caseId", "file", "sha256"},
               "invalid reference entry")
        identifier = entry["caseId"]
        _check(isinstance(identifier, str) and identifier in planned and identifier not in result,
               "duplicate or unknown case ID")
        case = planned[identifier]
        _check(isinstance(entry["sha256"], str) and _SHA.fullmatch(entry["sha256"]), "invalid file SHA-256")
        file = _original_file(path.parent.resolve(), entry["file"])
        item, digest, length = _read(file, min(_MAX_FILE, remaining), entry["sha256"])
        remaining -= length
        _same_batch(item, _DATA, MEASUREMENT, binding)
        split = "calibration" if case["repeat"] <= 2 else "holdout"
        _check(item["caseId"] == identifier and type(item["repeat"]) is int and item["repeat"] == case["repeat"]
               and item["split"] == split, "case, repeat or split mismatch")
        capture = _identity(item["captureId"])
        _check(capture not in ids, "duplicate capture ID")
        ids.add(capture)
        stamp = item["triggerUtc"]
        _check(isinstance(stamp, str)
               and re.fullmatch(r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d(?:\.\d{1,6})?(?:Z|\+00:00)", stamp),
               "expected UTC trigger timestamp")
        day = datetime.fromisoformat(stamp).date().isoformat()
        _check(day == item["date"], "capture date disagrees with original UTC trigger")
        segment = _identity(item["roadSegmentId"])
        _check(date_splits.setdefault(day, split) == split, "date shared across calibration and holdout")
        _check(segment_splits.setdefault(segment, split) == split, "segment shared across calibration and holdout")
        uncertainty = item["uncertainty"]
        _check(isinstance(uncertainty, dict) and uncertainty.keys() <= _UNCERTAINTIES
               and all(_number(u) and u >= 0 for u in uncertainty.values()), "invalid measurement uncertainty")
        trace = _trace(item, case)
        _check(trace not in traces, "duplicate trajectory and commands")
        traces.add(trace)
        result[identifier] = {**item, "file": file.name, "sha256": digest, "manifestSha256": manifest_digest,
                              "frozenSha256": frozen_sha256, "traceSha256": trace}
    return result
