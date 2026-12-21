"""R02a immutable candidate bindings and observation-only execution checks.

No adapter, task store, Run state machine or write transport is imported here.
Resolvers and the single bounded gateway client are injected by the platform.
"""
from __future__ import annotations

import copy
import hashlib
import json
import re
import time
import uuid

from .engine_gateway import EngineGatewayError, validate_session
from .braking_plugin_contract import validate_braking_registration
from .sensor_rest_contract import is_sensor_rest, sensor_rest_sensors, validate_sensor_rest_registration


EXECUTION_TARGETS = ("carla-gateway",)
ALGORITHM_CONFIGURATION = ("type", "protocol", "contract", "params", "environment")


def execution_target(value):
    if value is None:
        return None
    if type(value) is not str or value not in EXECUTION_TARGETS:
        raise ValueError("executionTarget must be carla-gateway")
    return value


def content_hash(value):
    encoded = json.dumps(value, sort_keys=True, separators=(",", ":"),
                         ensure_ascii=True, allow_nan=False).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


def algorithm_configuration(record):
    if not all(key in record for key in ("id", "version", *ALGORITHM_CONFIGURATION)):
        raise ValueError("algorithm version lacks a complete configuration snapshot")
    snapshot = {key: copy.deepcopy(record[key])
                for key in ("id", "version", *ALGORITHM_CONFIGURATION)}
    # Retain optional execution configuration from older registered records,
    # without freezing mutable health/observation timestamps as configuration.
    for key in ("endpoint", "mode", "entrypoint", "command", "arguments", "image"):
        if key in record:
            snapshot[key] = copy.deepcopy(record[key])
    content_hash(snapshot)  # finite JSON only, before it becomes a binding
    return snapshot


def algorithm_binding(record):
    snapshot = algorithm_configuration(record)
    return {"reference": f"{snapshot['id']}@v{snapshot['version']}",
            "snapshot": snapshot, "snapshotHash": content_hash(snapshot)}


def gateway_binding(session):
    return copy.deepcopy({"gatewayId": session["gatewayId"], "source": session["source"],
        "sensors": [{key: row[key] for key in ("kind", "sensorId", "parentId", "generation")}
                    for row in session["sensors"]],
        "clock": session["clock"], "observedAt": session["observedAt"]})


def same_gateway(expected, actual):
    """Compare ownership identity, not advancing frame/age observations."""
    if not isinstance(expected, dict) or not isinstance(expected.get("source"), dict):
        return False
    try:
        if type(expected.get("gatewayId")) is not str or str(uuid.UUID(expected["gatewayId"])) != expected["gatewayId"].lower():
            return False
    except ValueError:
        return False
    source = expected["source"]
    if set(source) != {"worldId", "egoId", "cameraId"}:
        return False
    world = source["worldId"]
    if type(world) is not str or not re.fullmatch(r"(?:0|[1-9][0-9]{0,19})", world) or int(world) > 2**64 - 1:
        return False
    for key in ("egoId", "cameraId"):
        if key == "cameraId" and source[key] is None:
            continue
        if type(source[key]) is not int or not 0 <= source[key] <= 2**53 - 1:
            return False
    if expected.get("gatewayId") != actual["gatewayId"] or expected["source"] != actual["source"]:
        return False
    if "sensors" not in expected:
        return False
    if "sensors" in expected:
        if not isinstance(expected["sensors"], list):
            return False
        kinds = set()
        for row in expected["sensors"]:
            if not isinstance(row, dict) or not all(key in row for key in ("kind", "sensorId", "parentId", "generation")):
                return False
            if type(row["kind"]) is not str or not row["kind"] or row["kind"] in kinds:
                return False
            kinds.add(row["kind"])
            for key in ("sensorId", "parentId", "generation"):
                if row[key] is not None and (type(row[key]) is not int or not 0 <= row[key] <= 2**53 - 1):
                    return False
        def identities(rows):
            return sorted((row.get("kind"), row.get("sensorId"), row.get("parentId"), row.get("generation"))
                          for row in rows if isinstance(row, dict))
        try:
            if len(expected["sensors"]) != len(actual["sensors"]) or identities(expected["sensors"]) != identities(actual["sensors"]):
                return False
        except TypeError:
            return False
    return True


async def preflight(config, *, resolve_scene, resolve_algorithm, gateway,
                    bound=None, clock=time.time, transport_enabled=False):
    """Produce candidate bindings; existing bindings never silently rebind.

    The caller can persist the returned deep copy on an explicitly created
    Run. Reading this report itself does not create or mutate any business
    entity. executionReady is true only when every gating check passes;
    the algorithm-runtime observation is informational (a matching
    execution receipt verifies the bound plugin at run time).
    """
    target = execution_target(config.get("executionTarget"))
    checks = []
    def check(name, passed, detail, gating=True):
        checks.append({"name": name, "passed": bool(passed),
                       "detail": str(detail), "gating": gating})
    check("execution_target", target is not None,
          f"explicit target: {target}" if target else "legacy/undeclared target; this is not a real gateway declaration")
    binding = copy.deepcopy(bound) if bound is not None else {"scene": None, "algorithm": None, "gateway": None}
    if bound is None:
        try:
            scene = resolve_scene(config.get("scenarioId"), config.get("versionId"))
            if scene.get("snapshot") is not None:
                binding["scene"] = copy.deepcopy(scene)
                binding["scene"]["snapshotHash"] = content_hash(scene["snapshot"])
            check("scene_binding", binding["scene"] is not None, "scene snapshot bound" if binding["scene"] else "no scene snapshot was supplied")
        except Exception as exc:
            check("scene_binding", False, getattr(exc, "detail", str(exc)))
        try:
            reference = config.get("algorithmVersionId")
            if reference:
                binding["algorithm"] = algorithm_binding(resolve_algorithm(reference))
            check("algorithm_binding", binding["algorithm"] is not None,
                  "complete algorithm version bound" if binding["algorithm"] else "no external algorithm version was supplied")
        except Exception as exc:
            check("algorithm_binding", False, getattr(exc, "detail", str(exc)))
    else:
        for key in ("scene", "algorithm"):
            check(f"{key}_binding", binding.get(key) is not None,
                  f"retained immutable {key} binding" if binding.get(key) else f"original Run has no {key} binding; create a new Run to bind one")
    algorithm = (binding.get("algorithm") or {}).get("snapshot")
    scene_snapshot = (binding.get("scene") or {}).get("snapshot") or {}
    if (scene_snapshot.get("metadata") or {}).get("source") == "scene-editor-document/1":
        check("authoring_execution", False,
              "制作场景尚未通过受控导入和引擎回读，不得执行兼容投影代替完整编排")
    contract = (algorithm or {}).get("contract") or {}
    contract_types = {"number", "string", "boolean", "object", "array", "integer"}
    valid_contract = isinstance(contract, dict) and all(isinstance(contract.get(side), dict) and bool(contract[side])
        and all(isinstance(field, dict) and isinstance(field.get("type"), str) and field.get("type") in contract_types
                for field in contract[side].values()) for side in ("input", "output"))
    try:
        validate_braking_registration(algorithm or {})
        validate_sensor_rest_registration(algorithm or {})
    except ValueError as exc:
        valid_contract = False
        invalid_detail = str(exc)
    else:
        invalid_detail = "complete input/output field contracts with supported types are required"
    external_sensor_control = is_sensor_rest(algorithm)
    if external_sensor_control and target != "carla-gateway":
        valid_contract = False
        invalid_detail = "sensor REST requires the carla-gateway execution target"
    check("algorithm_contract", valid_contract, "declared input/output structure is valid; no live connection is implied" if valid_contract else invalid_detail)
    check("algorithm_runtime", False, "read-only preflight does not call the algorithm; a matching execution receipt verifies the bound plugin", gating=False)
    if target == "carla-gateway":
        try:
            observed = await gateway.observe()
            session = validate_session(observed["session"])
            current = gateway_binding(session)
            check("gateway_available", True, "versioned CARLA gateway observed; this does not start a Run")
            check("gateway_connected", session["connected"], "gateway connection is confirmed" if session["connected"] else "gateway reports disconnected")
            expected = binding.get("gateway") if bound is not None else config.get("expectedGateway")
            identity_matches = same_gateway(expected, current) if expected is not None else bound is None
            check("gateway_identity", identity_matches,
                  "gateway/source/sensor generations match" if identity_matches else "gateway/source identity changed or the original Run had no bound gateway; create a new Run")
            if bound is None and identity_matches and session["connected"]:
                binding["gateway"] = current
            clock_known = all(session["clock"][key] is not None for key in ("frame", "simulationTime", "ageMs"))
            fresh = clock_known and session["clock"]["ageMs"] <= 1500
            check("gateway_clock", fresh,
                  f"observed frame={session['clock']['frame']}, simulationTime={session['clock']['simulationTime']}, ageMs={session['clock']['ageMs']}; no timing performance is certified")
            check("gateway_run_lifecycle", session["capabilities"]["runLifecycle"],
                  "gateway Run lifecycle is declared" if session["capabilities"]["runLifecycle"] else "gateway Run lifecycle is not implemented")
            if external_sensor_control and valid_contract:
                requested = set(algorithm["params"]["sensors"])
                available = sensor_rest_sensors(current, requested)
                detail = sorted(requested - set(available))
                check("gateway_algorithm_sensors", not detail and identity_matches and session["connected"],
                      f"Requested native sensor identity is missing: {', '.join(detail)}" if detail
                      else "Requested native sensor actors are frozen; frame cadence and live response remain to be verified")
        except EngineGatewayError as exc:
            check("gateway_available", False, str(exc))
    else:
        check("gateway_observation", False, "no gateway request is made without a declared CARLA gateway target")
    check("platform_execution_transport", transport_enabled,
          "explicit external-step transport is enabled; no automatic algorithm loop or recording is implied" if transport_enabled
          else "production execution transport is disabled; no initialize/start/step/control/recording request will be sent")
    ready = all(c["passed"] for c in checks if c["gating"])
    return {"executionTarget": target, "executionReady": ready, "checks": checks,
            "binding": binding, "checkedAt": clock()}
