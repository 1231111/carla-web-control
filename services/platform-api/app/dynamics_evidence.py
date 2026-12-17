"""Validate native parameter receipts across Run, restart and report boundaries."""
from copy import deepcopy
import math
import struct

from .dynamics_contract import (DYNAMICS_SCHEMA, effective_params, expand_params,
                                expanded_dict_hash, expanded_params_hash, matches,
                                parameter_key_order, parameter_meta, parameter_names,
                                validate_profile, verify_expanded_params_hash)
from .simulation_snapshot import dynamics_resource


def _validate_params(config, row, applied, before, phase):
    profile = config["nativePhysics"]
    params = effective_params(profile)
    names = row["paramsApplied"]
    readback = row["readbackParams"]
    if row["dynamicsSchemaVersion"] != profile["schemaVersion"]:
        raise ValueError("native dynamics schema mismatch")
    if profile["schemaVersion"] == DYNAMICS_SCHEMA:
        original = row["beforeParams"]
        if phase == "rolled-back" and not row["preparationFrames"]:
            # Unsupported SDK fields rejected before writing do not have native values.
            if original != {} or readback != {} or names != []:
                raise ValueError("unexpected pre-write rollback parameters")
            return
        if type(original) is not dict or set(original) != set(params):
            raise ValueError("missing native dynamics baseline")
        validate_profile({**config, "nativePhysics": {**profile, "params": original}})
        if ("massKg" in params and not matches(original["massKg"], before)
                or parameter_names(original) != parameter_names(params)):
            raise ValueError("native dynamics baseline differs from the frozen fields")
        if "wheels" in params and ([w["position"] for w in original["wheels"]]
                                    != [w["position"] for w in params["wheels"]]):
            raise ValueError("unexpected wheel order in dynamics baseline")
        if "centerOfMassM" in params:
            if set(original["centerOfMassM"]) != {"x", "y", "z"}:
                raise ValueError("incomplete center of mass baseline")
            params["centerOfMassM"] = {**original["centerOfMassM"], **params["centerOfMassM"]}
        if phase == "restored" and (not isinstance(applied, dict) or applied.get("state") != "applied"
                                     or not matches(original, applied.get("beforeParams"))):
            raise ValueError("restore uses a different native dynamics baseline")
    else:
        original = {"massKg": before}
    if (type(names) is not list or not all(type(k) is str for k in names)
            or len(names) != len(set(names)) or set(names) != parameter_names(params)
            or not matches(readback, params if phase == "applied" else original)):
        raise ValueError("native dynamics readback differs from the bound parameters")


def _measurement(value):
    return type(value) in (int, float) and 0 <= value < 2**53 and math.isfinite(value)


def validate_receipt(resource, before, row, phase, *, applied=None):
    """Use the same strict evidence checks at the wire, recovery and replay boundaries."""
    profile = validate_profile(resource["value"])
    target = effective_params(profile).get("massKg", before)
    expected = {"resourceId": resource["id"], "resourceVersion": resource["version"],
                "resourceSha256": resource["sha256"], "blueprintId": profile["blueprintId"], "state": phase}
    fields = {*expected, "beforeMassKg", "targetMassKg", "readbackMassKg", "driftDetected", "preparationFrames"}
    extended = fields | {"dynamicsSchemaVersion", "paramsApplied", "readbackParams"}
    if profile["schemaVersion"] == DYNAMICS_SCHEMA:
        extended.add("beforeParams")
        allowed = (extended, extended | {"targetCarlaVersion", "carlaServerVersion"})
    else:
        allowed = (fields, extended,  # historical V1 mass-only receipts and newer V1 gateways
                   extended | {"targetCarlaVersion", "carlaServerVersion"})
    if (type(row) is not dict or set(row) not in allowed
            or any(type(row[k]) is not type(v) or row[k] != v for k, v in expected.items())
            or type(row["driftDetected"]) is not bool or phase == "applied" and row["driftDetected"]):
        raise ValueError("native dynamics receipt does not match the frozen resource")
    if not _measurement(before) or before <= 0:
        raise ValueError("invalid native mass baseline")
    for key, mass in (("beforeMassKg", before), ("targetMassKg", target),
                      ("readbackMassKg", target if phase == "applied" else before)):
        if not _measurement(row[key]) or row[key] <= 0 or not math.isclose(row[key], mass, rel_tol=1e-6):
            raise ValueError(f"unexpected native mass receipt {phase}.{key}")
    if "targetCarlaVersion" in row and (
            row["targetCarlaVersion"] != profile.get("targetCarlaVersion")
            or row["carlaServerVersion"] is not None
            and type(row["carlaServerVersion"]) is not str):
        raise ValueError("native dynamics receipt version does not match the frozen profile")
    if set(row) >= extended:
        _validate_params(resource["value"], row, applied, before, phase)
    frames = row["preparationFrames"]
    if phase == "rolled-back" and frames == []:
        return
    if type(frames) is not list or not 2 <= len(frames) <= (8 if phase == "rolled-back" else 4):
        raise ValueError("missing or excessive native preparation frames")
    for index, item in enumerate(frames):
        if (type(item) is not dict or set(item) != {"frame", "simulationTime", "readbackMassKg"}
                or type(item["frame"]) is not int or not _measurement(item["frame"])
                or not _measurement(item["simulationTime"])
                or not _measurement(item["readbackMassKg"]) or item["readbackMassKg"] <= 0
                or index and (item["frame"] != frames[index - 1]["frame"] + 1
                              or abs(item["simulationTime"] - frames[index - 1]["simulationTime"] - .05) > 1e-6)
                or index >= len(frames) - 2 and not math.isclose(item["readbackMassKg"], row["readbackMassKg"], rel_tol=1e-6)):
            raise ValueError("invalid native preparation frame evidence")


def validate_receipts(snapshot, receipts, *, start=None, end=None, traffic_cleanup=None):
    resource = dynamics_resource(snapshot) if snapshot else None
    if resource is None:
        if receipts is not None:
            raise ValueError("unbound dynamics evidence")
        return None
    if not isinstance(receipts, dict) or set(receipts) != {"initialize", "stop"}:
        raise ValueError("missing native dynamics application or restore evidence")
    original = snapshot["components"]["vehicle"]["value"]["physics"]["massKg"]
    for name, phase in (("initialize", "applied"), ("stop", "restored")):
        row = receipts[name]
        validate_receipt(resource, original, row, phase, applied=receipts["initialize"])
        frames = row["preparationFrames"]
        boundary = start if name == "initialize" else end
        if boundary is not None:
            offset = 0 if name == "initialize" else 1
            measured = frames[-1] if offset == 0 else frames[0]
            # Stop restores dynamics after traffic cleanup ticks, so the
            # first restore frame follows the cleanup frame, not end+1.
            expected_frame = boundary["frame"] + offset
            if name == "stop" and traffic_cleanup is not None:
                if type(traffic_cleanup.get("frame")) is not int:
                    raise ValueError("dynamics preparation clock conflicts with business frames")
                expected_frame = traffic_cleanup["frame"] + 1
                offset = expected_frame - boundary["frame"]
            if (not isinstance(boundary, dict) or type(boundary.get("frame")) is not int
                    or type(boundary.get("simulationTime")) not in (int, float)
                    or not 0 <= boundary["simulationTime"] < 2**53
                    or measured["frame"] != expected_frame
                    or abs(measured["simulationTime"] - boundary["simulationTime"] - offset * .05) > 1e-6):
                raise ValueError("dynamics preparation clock conflicts with business frames")
    return receipts


def validate_replay_dynamics(record):
    snapshot = record.get("simulationSnapshot")
    recording = record.get("recording")
    if not isinstance(recording, dict):
        if snapshot:
            raise ValueError("missing native recording")
        return
    receipts = recording.get("dynamicsReceipts")
    if receipts is not None and (not recording.get("start") or not recording.get("end")):
        raise ValueError("missing dynamics boundaries")
    validate_receipts(snapshot, receipts, start=recording.get("start"), end=recording.get("end"),
                      traffic_cleanup=recording.get("trafficCleanup"))


# --- per-parameter receipt rows + expanded-params hash evidence -------------
#
# Existing receipt shape (gateway native_dynamics._receipt):
#   initialize: beforeParams (original engine readback), paramsApplied
#               (positional names), readbackParams (applied readback)
#   stop:       beforeParams (same original), readbackParams (restored)
# There are no originalParams/restoredParams fields on the wire; the
# builders below map that shape to original/target/readback/restored rows.
#
# Tolerance caliber: the per-parameter verdict uses the real-machine report
# rule — max(0.1% of |expected|, one float32 step at the expected value).
# That is deliberately looser than the platform's strict receipt validation
# (``matches``: relative 1e-6), which is unchanged and still gates whether a
# receipt is accepted at all.  Each row therefore also carries
# ``strictReadbackMatched`` / ``strictRestoredMatched`` so a "pass" verdict
# is never mistaken for strict evidence acceptance.  (For normal magnitudes
# the float32 step is ~1e-7 relative, so 0.1% dominates; the step only
# matters at/near zero, where it keeps the tolerance non-zero.)

PARAMETER_RECEIPT_SCHEMA = "aw-hil.dynamics-parameter-receipt/1"
RECEIPT_RELATIVE_TOLERANCE = 0.001
_VERDICT_ZH = {"pass": "通过", "fail": "不通过", "missing": "缺失", "unexpected": "多余字段"}


def float32_step(value):
    """Spacing between adjacent float32 values at ``value`` (one ULP32)."""
    if type(value) not in (int, float) or not math.isfinite(value):
        raise ValueError("float32 step requires a finite number")
    try:
        packed = struct.pack("<f", float(value))
    except OverflowError:
        raise ValueError("value outside float32 range") from None
    bits = struct.unpack("<I", packed)[0]
    nearest = struct.unpack("<f", packed)[0]
    if not math.isfinite(nearest):
        raise ValueError("value outside float32 range")
    # Sign-magnitude layout: bits+1 is the next float32 away from zero for
    # both signs, and the smallest subnormal when value rounds to zero.
    stepped = struct.unpack("<f", struct.pack("<I", bits + 1))[0]
    return abs(stepped - nearest)


def parameter_tolerance(expected):
    """Verdict tolerance for one numeric leaf; None for boolean switches."""
    if type(expected) is bool:
        return None
    if type(expected) not in (int, float) or not math.isfinite(expected):
        raise ValueError("parameter tolerance requires a finite numeric target")
    return max(RECEIPT_RELATIVE_TOLERANCE * abs(expected), float32_step(expected))


def _compare(expected, actual):
    """One expected-vs-actual leaf comparison (error/tolerance/verdict)."""
    if expected is None:
        verdict = "unexpected" if actual is not None else "missing"
        return {"error": None, "absError": None, "relativeError": None,
                "tolerance": None, "verdict": verdict}
    if actual is None:
        return {"error": None, "absError": None, "relativeError": None,
                "tolerance": parameter_tolerance(expected)
                if type(expected) in (int, float) else None,
                "verdict": "missing"}
    if type(expected) is bool or type(actual) is bool:
        verdict = "pass" if type(expected) is type(actual) and expected == actual else "fail"
        return {"error": None, "absError": None, "relativeError": None,
                "tolerance": None, "verdict": verdict}
    if type(expected) not in (int, float) or type(actual) not in (int, float) \
            or not math.isfinite(expected) or not math.isfinite(actual):
        return {"error": None, "absError": None, "relativeError": None,
                "tolerance": None, "verdict": "fail"}
    error = actual - expected
    tolerance = parameter_tolerance(expected)
    return {"error": error, "absError": abs(error),
            "relativeError": abs(error) / abs(expected) if expected else None,
            "tolerance": tolerance,
            "verdict": "pass" if abs(error) <= tolerance else "fail"}


def _complete_target(original_params, target_params):
    """Complete a sparse center of mass from the baseline axes.

    The gateway writes the completed center of mass and the readback is
    checked against it, so the receipt target must show the completed
    value; completed axes are reported separately, never silently
    presented as profile-declared.  Returns (target, completed_keys).
    """
    target = deepcopy(target_params)
    completed = []
    original_com = (original_params or {}).get("centerOfMassM")
    target_com = target.get("centerOfMassM")
    if type(original_com) is dict and type(target_com) is dict:
        for axis, value in original_com.items():
            if axis not in target_com:
                target_com[axis] = deepcopy(value)
                completed.append(f"centerOfMassM.{axis}")
    return target, sorted(completed, key=parameter_key_order)


def _applied(key, applied_names):
    if applied_names is None:
        return None
    if key in applied_names:
        return True
    # paramsApplied names containers for curves/ratios/center-of-mass
    # (e.g. "torqueCurve") and positional leaves for wheels.
    return any(key.startswith(f"{name}.") or key.startswith(f"{name}[")
               for name in applied_names)


def build_parameter_receipts(original_params, target_params, readback_params,
                             restored_params=None, *, applied_names=None):
    """Per-parameter original/target/readback/restored rows with verdicts.

    Every leaf of the complete expansion gets one row (wheels per position,
    center-of-mass per axis, gear ratios and curve points per index), in
    canonical order.  ``error``/``tolerance``/``verdict`` judge the applied
    readback against the target; ``restored*`` judge the restored readback
    against the original.  Missing sides stay explicit (verdict
    ``missing``); leaves present only in a readback are ``unexpected``.
    A sparse center-of-mass target is completed from the original axes
    and marked ``targetSource="baseline-completed"``.
    """
    target_params, completed = _complete_target(original_params, target_params or {})
    expanded = {name: expand_params(params) if params else {}
                for name, params in (("original", original_params),
                                     ("target", target_params),
                                     ("readback", readback_params),
                                     ("restored", restored_params))}
    keys = sorted(set().union(*(set(values) for values in expanded.values())),
                  key=parameter_key_order)
    rows = []
    for key in keys:
        values = {name: expanded[name].get(key) for name in expanded}
        readback = _compare(values["target"], values["readback"])
        restored = _compare(values["original"], values["restored"])
        rows.append({
            "key": key, **parameter_meta(key),
            "original": deepcopy(values["original"]),
            "target": deepcopy(values["target"]),
            "readback": deepcopy(values["readback"]),
            "restored": deepcopy(values["restored"]),
            "targetSource": "baseline-completed" if key in completed else "profile",
            "applied": _applied(key, applied_names),
            **readback, "verdictZh": _VERDICT_ZH[readback["verdict"]],
            "strictReadbackMatched": (matches(values["readback"], values["target"])
                                      if values["readback"] is not None
                                      and values["target"] is not None else None),
            "restoredError": restored["error"], "restoredAbsError": restored["absError"],
            "restoredRelativeError": restored["relativeError"],
            "restoredTolerance": restored["tolerance"],
            "restoredVerdict": restored["verdict"],
            "restoredVerdictZh": _VERDICT_ZH[restored["verdict"]],
            "strictRestoredMatched": (matches(values["restored"], values["original"])
                                      if values["restored"] is not None
                                      and values["original"] is not None else None),
        })
    return rows


def _receipt_params(receipt, *, mass_key):
    """Params dict from a receipt, with the legacy mass-only fallback."""
    if not receipt:
        return None
    params = receipt.get("beforeParams" if mass_key == "beforeMassKg" else "readbackParams")
    if params is not None:
        return params
    if receipt.get(mass_key) is not None:
        return {"massKg": receipt[mass_key]}
    return None


def _hash_or_none(params):
    return expanded_params_hash(params) if params is not None else None


def build_receipt_evidence(config, initialize=None, stop=None):
    """Expanded-params hashes + per-parameter rows for one bound vehicle.

    ``config`` is the frozen profile config (``{model, nativePhysics}``);
    ``initialize``/``stop`` are the gateway receipts (either may be None
    for bound-not-applied / incomplete Runs — nothing is fabricated).
    ``declaredExpandedParamsSha256`` hashes the profile's effective
    expansion and is verifiable from the profile alone;
    ``expandedParamsSha256`` hashes the completed target actually applied
    (sparse center of mass completed from the original readback).
    Capability enforcement is off, matching the report builder: historical
    receipts must stay readable even for needs-verification fields.
    """
    profile = validate_profile(config, enforce_capability=False)
    declared_target = effective_params(profile)
    original = _receipt_params(initialize, mass_key="beforeMassKg")
    readback = _receipt_params(initialize, mass_key="readbackMassKg")
    restored = _receipt_params(stop, mass_key="readbackMassKg")
    completed_target, completed = _complete_target(original, declared_target)
    expanded_target = expand_params(completed_target)
    applied_names = (initialize or {}).get("paramsApplied")
    rows = build_parameter_receipts(original, declared_target, readback, restored,
                                    applied_names=applied_names)
    counts = {verdict: sum(row["verdict"] == verdict for row in rows)
              for verdict in _VERDICT_ZH}
    restored_counts = {verdict: sum(row["restoredVerdict"] == verdict for row in rows)
                       for verdict in _VERDICT_ZH}
    if counts["fail"] or counts["unexpected"] or restored_counts["fail"] \
            or restored_counts["unexpected"]:
        verdict = "fail"
    elif counts["missing"] or restored_counts["missing"] or not rows:
        verdict = "incomplete"
    else:
        verdict = "pass"
    original_hash, restored_hash = _hash_or_none(original), _hash_or_none(restored)
    return {
        "schemaVersion": PARAMETER_RECEIPT_SCHEMA,
        "toleranceRule": {
            "relativeTolerance": RECEIPT_RELATIVE_TOLERANCE,
            "float32Step": True,
            "ruleZh": "逐参数判定容差取目标值（恢复判定取原始值）的 0.1% 与 float32 步长较大者，"
                      "与真机报告口径一致；平台回执严格校验（相对 1e-6）不变，"
                      "逐行 strictReadbackMatched/strictRestoredMatched 单独给出，"
                      "判定通过不替代严格校验",
        },
        "declaredExpandedParams": expand_params(declared_target),
        "declaredExpandedParamsSha256": expanded_params_hash(declared_target),
        "expandedParams": expanded_target,
        "expandedParamsSha256": expanded_dict_hash(expanded_target),
        "targetCompletedFromBaseline": completed,
        "originalExpandedParamsSha256": original_hash,
        "readbackExpandedParamsSha256": _hash_or_none(readback),
        "restoredExpandedParamsSha256": restored_hash,
        "restoredHashMatchesOriginal": (
            restored_hash == original_hash
            if restored_hash is not None and original_hash is not None else None),
        "parameters": rows,
        "summary": {"parameterCount": len(rows), "verdict": verdict,
                    "verdictZh": {"pass": "通过", "fail": "不通过",
                                  "incomplete": "证据不完整"}[verdict],
                    "readback": counts, "restored": restored_counts},
        "productionAccepted": False,
    }


def verify_receipt_evidence(config, evidence):
    """Re-verify stored receipt evidence against the frozen profile.

    Checks the declared expansion hash against the profile, the completed
    expansion against its stored hash, and every row target against the
    completed expansion.  Returns False on any mismatch or malformed
    evidence instead of raising, for archive/report boundary use.
    """
    try:
        if type(evidence) is not dict \
                or evidence.get("schemaVersion") != PARAMETER_RECEIPT_SCHEMA:
            return False
        profile = validate_profile(config, enforce_capability=False)
        if not verify_expanded_params_hash(effective_params(profile),
                                           evidence.get("declaredExpandedParamsSha256")):
            return False
        expanded = evidence.get("expandedParams")
        if type(expanded) is not dict \
                or expanded_dict_hash(expanded) != evidence.get("expandedParamsSha256"):
            return False
        rows = evidence.get("parameters")
        if type(rows) is not list or {row.get("key") for row in rows} != set(expanded):
            return False
        return all(type(row) is dict and matches(row.get("target"), expanded[row["key"]])
                   for row in rows)
    except (ValueError, TypeError, KeyError, AttributeError, OverflowError):
        return False
