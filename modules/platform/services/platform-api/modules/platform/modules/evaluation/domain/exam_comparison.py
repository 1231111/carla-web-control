"""Pure comparison of two independently verified, sealed exam archives.

The caller owns archive seal/digest verification and authorization. Only run,
task and candidate implementation identities are excluded from conditions;
unknown fields remain significant. No metric is filled, rescaled or accepted
by this module, and no aggregate performance winner is inferred.
"""
from __future__ import annotations

from copy import deepcopy
import hashlib
import json
import math

from .exam_evaluation import evaluate_exam


def _hash(value):
    # Archives/official inventories exceed the per-frame contract's 256 KiB
    # limit. Hash their canonical archive encoding without a frame-size check.
    return hashlib.sha256(json.dumps(value, ensure_ascii=False, sort_keys=True,
        separators=(",", ":"), allow_nan=False).encode("utf8")).hexdigest()


def _conditions(frozen):
    value = deepcopy(frozen)
    for key in ("runId", "taskId"):
        value.pop(key, None)
    objects = value["objects"]
    identities = [obj["id"] for obj in objects]
    if len(set(identities)) != len(identities):
        raise ValueError("comparison requires unique frozen candidate identities")
    tested = value.get("testedAlgorithmIds", identities)
    if not tested or len(set(tested)) != len(tested) or not set(tested) <= set(identities):
        raise ValueError("comparison requires exact tested candidate slots")
    value["testedAlgorithmIds"] = [identities.index(identity) for identity in tested]
    for obj in objects:
        for key in ("id", "version", "configurationHash"):
            obj.pop(key)
    if "cloudBinding" in value:
        for key in ("runId", "implementationVersion", "configurationHash"):
            value["cloudBinding"].pop(key, None)
    return value


def _differences(left, right, path="frozen"):
    """Return paths only: source values are retained in their sealed archives."""
    if type(left) is not type(right):
        return [path]
    if type(left) is dict:
        result = [path + "." + key for key in sorted(left.keys() ^ right.keys())]
        for key in sorted(left.keys() & right.keys()):
            result.extend(_differences(left[key], right[key], path + "." + key))
        return result
    if type(left) is list:
        if len(left) != len(right):
            return [path]
        return [found for index, (a, b) in enumerate(zip(left, right))
                for found in _differences(a, b, path + "[" + str(index) + "]")]
    return [] if left == right else [path]


def _side(archive):
    frozen = archive["frozen"]
    if (archive.get("contractVersion") != "aw-hil.exam-archive/1"
            or archive.get("productionAccepted") is not False
            or archive.get("runId") != frozen.get("runId")
            or archive.get("result", {}).get("runId") != archive["runId"]):
        raise ValueError("verified sealed exam archive identity required")
    evaluation = evaluate_exam(frozen, archive["timeline"], events=archive.get("events", []), incidents=archive.get("incidents", []))
    execution_complete = (archive["result"].get("status") == "completed"
                          and archive["result"].get("cleanup", {}).get("confirmed") is True)
    return {"runId": archive["runId"], "frozenSha256": archive["frozenSha256"],
            "archiveSha256": _hash(archive), "result": deepcopy(archive["result"]),
            "executionComplete": execution_complete,
            "qualityVerdict": evaluation["verdict"] if execution_complete else "inconclusive",
            "evaluation": evaluation}


def _metric_rows(archive, evaluation):
    slots = {obj["id"]: index for index, obj in enumerate(archive["frozen"]["objects"])}
    rows = {}
    for metric in evaluation["metrics"]:
        key = (slots[metric["algorithmId"]], metric["vehicleId"], metric["type"], metric["metricId"])
        if key in rows:
            raise ValueError("duplicate metric at frozen candidate slot")
        rows[key] = metric
    return rows


def compare_exam_archives(baseline, candidate):
    """Compare exact experiment conditions; preserve both original verdicts.

    Both arguments must already have passed the caller's ``verify_archive``.
    Completed, cleanup-confirmed Runs can compare available measurements even
    when their quality verdict is failed/inconclusive. An incomplete/failed
    execution, same Run, changed conditions or controller handoff is explicitly
    notComparable and never yields performance deltas.
    """
    left, right = _side(baseline), _side(candidate)
    result = {"contractVersion": "aw-hil.exam-comparison/1", "status": "notComparable",
              "comparable": False, "baseline": left, "candidate": right,
              "conditionMismatches": [], "reasons": [], "candidateChanges": [],
              "metricComparisons": [], "productionAccepted": False}
    if left["runId"] == right["runId"]:
        result["reasons"].append({"code": "same-run", "reason": "one Run is not an independent rerun"})
    conditions = [_conditions(archive["frozen"]) for archive in (baseline, candidate)]
    result["conditionMismatches"] = _differences(*conditions)
    result["conditionsSha256"] = {"baseline": _hash(conditions[0]), "candidate": _hash(conditions[1])}
    if result["conditionMismatches"]:
        result["reasons"].append({"code": "different-frozen-conditions"})
    for name, archive, side in (("baseline", baseline, left), ("candidate", candidate, right)):
        if archive.get("events"):
            result["reasons"].append({"code": "controller-handoff-not-supported", "side": name})
        execution = side["result"]
        if execution.get("status") != "completed" or execution.get("cleanup", {}).get("confirmed") is not True:
            result["reasons"].append({"code": "execution-incomplete-or-cleanup-unconfirmed", "side": name,
                                      "status": execution.get("status")})
        if any(gap.get("code") == "invalid-or-incomplete-evidence" for gap in side["evaluation"]["gaps"]):
            result["reasons"].append({"code": "invalid-or-incomplete-evidence", "side": name})
    if result["reasons"]:
        return result
    tested = set(baseline["frozen"].get("testedAlgorithmIds", [obj["id"] for obj in baseline["frozen"]["objects"]]))
    for index, (a, b) in enumerate(zip(baseline["frozen"]["objects"], candidate["frozen"]["objects"])):
        identity = lambda obj: {key: deepcopy(obj[key]) for key in ("id", "version", "configurationHash")}
        result["candidateChanges"].append({"slot": index, "type": a["type"], "tested": a["id"] in tested,
            "baseline": identity(a), "candidate": identity(b), "changed": identity(a) != identity(b)})
    rows = [_metric_rows(archive, side["evaluation"]) for archive, side in ((baseline, left), (candidate, right))]
    for key in sorted(rows[0].keys() | rows[1].keys()):
        a, b = rows[0].get(key), rows[1].get(key)
        comparable = (a is not None and b is not None and a["unit"] == b["unit"] and a["threshold"] == b["threshold"]
                      and all(m["status"] == "measured" and type(m["value"]) in (int, float)
                              and math.isfinite(m["value"]) for m in (a, b)))
        result["metricComparisons"].append({"slot": key[0], "vehicleId": key[1], "type": key[2], "metricId": key[3],
            "unit": (a or b)["unit"], "threshold": deepcopy((a or b)["threshold"]),
            "baseline": deepcopy(a), "candidate": deepcopy(b),
            "status": "compared" if comparable else "unavailable", "delta": b["value"] - a["value"] if comparable else None})
    result.update(status="compared", comparable=True)
    return result
