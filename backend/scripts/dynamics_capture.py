"""Audit externally declared simulator traces against a frozen P1-1 plan.

Only validated outputs of load_references may be used as the independent
inputs. A file hash binds the bytes, not the author's identity or rig.
"""
from __future__ import annotations

from bisect import bisect_right
import hashlib
import json
from pathlib import Path
import re

if __package__:
    from . import dynamics_reference as original
    from .dynamics_native import completed, DT
else:
    import dynamics_reference as original
    from dynamics_native import completed, DT


CAPTURE = "aw-hil.dynamics-capture/1"
SOURCE = "external-simulation"
_MAX = 64 * 1024 * 1024
_HEADER = original._HEADER | {"source", "batchId", "worldId"}
_RECORD = {"caseId", "referenceSha256", "actorId", "triggerFrame", "samples"}
_SAMPLE = set(original._SIGNALS) | {"frame", "simulationS"}
_NULLABLE = {"brakePressureKPa", "roadWheelDeg", "sideslipDeg"}
_REQUEST = {"requestedThrottle": "throttle", "requestedBrake": "brake", "requestedSteer": "steer"}
_ACTIVE = _SAMPLE | _REQUEST.keys() | {"commandConfirmedFrame"}
_check, _number = original._check, original._number


def _uint(value, bits=64):
    return type(value) is int and 0 <= value < 2**bits


def _samples(record, case, ref):
    rows, first = record["samples"], record["triggerFrame"]
    _check(_uint(first) and isinstance(rows, list) and 2 <= len(rows) <= 1201,
           "invalid trigger or simulation sample count")
    times = [c["tS"] for c in ref["commands"]]
    _check(len(times) == len(ref["samples"]) >= 2, "measurement coverage missing or unpaired")
    initial = 0 if case["maneuver"] == "acceleration" else case["speedKph"]
    seen, trace = [], hashlib.sha256()
    copied = True
    for i, row in enumerate(rows):
        last, t = i == len(rows) - 1, i / 20
        _check(isinstance(row, dict) and row.keys() == (_SAMPLE if last else _ACTIVE),
               f"missing or unrecognized simulation fields at {i}")
        _check(_uint(row["frame"]) and row["frame"] == first + i, f"simulation frame discontinuity at {i}")
        _check(all(_number(row[k]) or k in _NULLABLE and row[k] is None for k in original._SIGNALS),
               f"invalid simulation signal at {i}")
        clock = row["simulationS"]
        _check(row["tS"] == t and _number(clock) and clock >= 0
               and abs((clock - rows[0]["simulationS"]) - t) <= 1e-6
               and (not i or abs((clock - rows[i-1]["simulationS"]) - DT) <= 1e-6),
               f"simulation clock mismatch at {i}")
        _check(row["speedMps"] >= 0 and (i or abs(row["speedMps"] * 3.6 - initial) <= .5),
               f"invalid simulation speed at {i}")
        _check(row["distanceM"] >= rows[i-1]["distanceM"] if i else row["distanceM"] == 0,
               f"invalid cumulative distance at {i}")
        _check((row["brakePressureKPa"] is None or row["brakePressureKPa"] >= 0)
               and all(row[k] is None or abs(row[k]) <= 180 for k in ("roadWheelDeg", "sideslipDeg")),
               f"invalid simulation pressure or angle at {i}")
        seen.append(row)
        _check(completed(case, seen) == last, "trace must end at first event completion")
        # Detect identical channel data repackaged with new case/frame identities.
        values = [None if row[k] is None else float(row[k] or 0) for k in original._SIGNALS]
        trace.update(json.dumps(values, allow_nan=False, separators=(",", ":")).encode("ascii"))
        _check(times and times[0] <= t <= times[-1] + 1e-9, f"measurement coverage missing at {i}")
        cursor = bisect_right(times, t) - 1
        measured = ref["samples"][cursor]
        copied = copied and all(row[k] == measured[k] for k in original._SIGNALS)
        if not last:
            cmd = ref["commands"][cursor]
            _check(all(_number(row[k]) and row[k] == cmd[name] for k, name in _REQUEST.items()),
                   f"not the latest measured request at or before tS={t:g}")
            _check(_uint(row["commandConfirmedFrame"]) and row["commandConfirmedFrame"] == first + i + 1,
                   f"command not confirmed on next frame at {i}")
            row["sourceCommandTimeS"] = cmd["tS"]
    _check(not copied, "simulation is a copy of the reference")
    return trace.hexdigest()


def load_capture(path: Path, sha256: str, plan: dict, frozen: str, refs: dict) -> list[dict]:
    """Return ordered paired entries for finish_case, with qualification blocked."""
    _check(isinstance(sha256, str) and original._SHA.fullmatch(sha256), "invalid capture SHA-256")
    content = json.dumps(plan, ensure_ascii=False, sort_keys=True, allow_nan=False,
                         separators=(",", ":")).encode("utf-8")
    _check(hashlib.sha256(content).hexdigest() == frozen and plan["dtS"] == DT, "frozen plan mismatch")
    doc, digest, _ = original._read(path, _MAX, sha256)
    binding = {k: plan[k] for k in original._BINDING}
    original._same_batch(doc, _HEADER, CAPTURE, binding)
    _check(doc["source"] == SOURCE and doc["frozenSha256"] == frozen, "source or plan mismatch")
    batch, world = doc["batchId"], doc["worldId"]
    _check(isinstance(batch, str) and re.fullmatch("[0-9a-f]{32}", batch), "invalid batch ID")
    _check(isinstance(world, str) and re.fullmatch("0|[1-9][0-9]{0,19}", world) and _uint(int(world)),
           "invalid world ID")
    planned = {c["id"]: (i, c) for i, c in enumerate(plan["cases"])}
    records = doc["records"]
    _check(isinstance(records, list) and 0 < len(records) <= len(planned), "invalid capture record count")
    entries, actors, traces, originals = [], set(), set(), set()
    previous, manifest = -1, None
    for record in records:
        _check(isinstance(record, dict) and record.keys() == _RECORD, "invalid capture record")
        identifier, actor = record["caseId"], record["actorId"]
        _check(isinstance(identifier, str) and identifier in planned and identifier in refs,
               "unknown or unpaired capture case")
        index, case = planned[identifier]
        _check(index > previous, "duplicate or out-of-order capture case")
        previous = index
        ref = refs[identifier]
        manifest = manifest or ref["manifestSha256"]
        _check(ref["schemaVersion"] == original.MEASUREMENT and ref["caseId"] == identifier
               and ref["sha256"] == record["referenceSha256"] and ref["frozenSha256"] == frozen
               and ref["manifestSha256"] == manifest and ref["traceSha256"] not in originals
               and all(ref[k] == v for k, v in binding.items())
               and all(ref[k] == case[k] for k in ("repeat", "split")), "reference binding mismatch")
        originals.add(ref["traceSha256"])
        _check(_uint(actor, 32) and actor and actor not in actors, "invalid or repeated actor ID")
        actors.add(actor)
        signature = _samples(record, case, ref)
        _check(signature not in traces, "duplicate simulation trajectory")
        traces.add(signature)
        if entries:
            end, start = entries[-1]["samples"][-1], record["samples"][0]
            gap = start["frame"] - end["frame"]
            elapsed = start["simulationS"] - end["simulationS"]
            _check(gap > 0 and abs(elapsed - gap * DT) <= gap * 1e-6, "overlap or world clock mismatch")
        entries.append(dict(**record, case=case, eventComplete=True, batchId=batch, worldId=world,
                            inputSource="measured-replay", captureSha256=digest, source=SOURCE,
                            productionAccepted=False, reasons=["外部台架证据来源待核验，仅供离线复算。"]))
    return entries
