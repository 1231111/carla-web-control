"""Restore one preferred vehicle through the verified empty-world transaction."""
from __future__ import annotations

import json
import os
from pathlib import Path
import re
import time
from urllib.parse import urlencode
from uuid import UUID, uuid4

import carla_gateway as gateway
import launcher_runtime as runtime
import platform_services as platform
from infrastructure.carla.ego_preference import SUPPORTED_BLUEPRINTS
from infrastructure.carla.existing_session import SENSOR_TYPES
from shared.config import require_carla_version

_SENSORS = {**SENSOR_TYPES, "collision": "sensor.other.collision"}
_SPAWN = "spawn/if-empty/"


class EgoRestoreBlocked(RuntimeError):
    """No write attempted. An automatic startup may continue in observer mode."""


def _bridge(path, **kwargs):
    return platform._request(platform.WORKSTATION, "/engine-api/" + path,
                             require_platform_proxy=True, **kwargs)


def _positive_id(value):
    return type(value) is int and value > 0


def _timestamp(value):
    return type(value) in (float, int) and 0 < value < float("inf")


def _empty_world(source):
    # No native writes or ticks. The gateway repeats its own checks under the mutation gate.
    client = gateway._client(4)
    require_carla_version(client)
    world = client.get_world()
    if str(world.id) != source["worldId"] or world.get_settings().synchronous_mode is not False:
        raise RuntimeError("Ego restore requires the same asynchronous world.")
    actors = {actor.id: actor for actor in world.get_actors()
              if actor.type_id.startswith(("vehicle.", "sensor.", "walker.", "controller."))}
    camera = actors.get(source["cameraId"])
    anchor = camera.parent if camera else None
    if (len(actors) != 2 or not camera or camera.type_id != SENSOR_TYPES["camera"]
            or not anchor or anchor.id not in actors or anchor.type_id != SENSOR_TYPES["gnss"]
            or anchor.parent is not None or str(world.id) != source["worldId"]):
        raise EgoRestoreBlocked("World contains other actors or an unverified observer. Left unchanged.")


def _idle(session, key):
    management = platform._data(platform._request(platform.WORKSTATION, "/api/v1/engine/status",
                                                   limit=4 * 1024 * 1024))
    record = management.get("runRecord")
    execution_info = record.get("gatewayExecution") if isinstance(record, dict) else None
    if (management.get("adapter") != "carla-gateway" or management.get("reason") is not None
            or management.get("connected") is not False or "runRecord" not in management
            or not (management.get("status") == "idle" and record is None
                    or isinstance(record, dict) and record.get("state") in ("STOPPED", "COMPLETED", "FAILED")
                    and management.get("status") == record["state"].lower()
                    and not record.get("gatewayOutcomeUnknown")
                    and (execution_info is None or isinstance(execution_info, dict)
                         and execution_info.get("lease") is None and execution_info.get("pending") is None))):
        raise EgoRestoreBlocked("Cannot confirm an idle management Run before ego restore.")
    execution = runtime.get_json(platform.GATEWAY + "/api/engine/execution/status",
                                 headers={"X-AIStar-Execution-Key": key})
    gate = execution.get("mutationGate") or {}
    if (not isinstance(gate, dict) or execution.get("enabled") is not True or execution.get("inFlight") is not False
            or execution.get("lease", True) is not None or gate.get("owned") is not False
            or gate.get("ownerId", True) is not None or gate.get("safetyLatched") is not False
            or gate.get("legacyInFlight") != 0 or gate.get("executionInFlight") != 0):
        raise EgoRestoreBlocked("Execution lease, mutation or safety lock prevents ego restore.")
    status = _bridge("status", limit=4 * 1024 * 1024) or {}
    queue = status.get("operation_queue") or {}
    manual = _bridge("manual-driving/traffic-review") or {}
    connected = status.get("connected_at")
    ai, safety, workspace = status.get("ai_loop"), status.get("safety"), status.get("platform", {})

    def settled(op):
        return op is None or isinstance(op, dict) and op.get("status") in ("succeeded", "failed", "cancelled")

    if (status.get("connected") is not True or status.get("ego", True) is not None
            or not _timestamp(connected)
            or status.get("autopilot_enabled") is not False or manual.get("active") is not False
            or manual.get("worldId") != session["source"]["worldId"] or manual.get("egoId") is not None
            or not isinstance(ai, dict) or ai.get("enabled") is not False
            or not isinstance(safety, dict) or safety.get("emergency_stop") is not False
            or not isinstance(queue, dict) or queue.get("pending_count") != 0 or queue.get("waiting") != []
            or not settled(queue.get("current")) or not settled(status.get("operation"))
            or not isinstance(workspace, dict) or not isinstance(workspace.get("tasks", []), list)
            or any(not isinstance(task, dict) or task.get("status") in ("pending", "queued", "running")
                   for task in workspace.get("tasks", []))):
        raise EgoRestoreBlocked("Cannot confirm idle controls and an empty workstation queue.")
    _empty_world(session["source"])
    fresh = _bridge("engine/session")
    if (not gateway.gateway_ready(fresh) or fresh["gatewayId"] != session["gatewayId"]
            or fresh["source"] != session["source"] or fresh.get("connected") is not False):
        raise RuntimeError("Gateway or spectator source changed before ego restore.")
    return connected


def _sensor_plan(plan):
    return (isinstance(plan, dict) and {"camera", "collision"} <= plan.keys()
            and all(kind in _SENSORS and _SENSORS[kind] == model for kind, model in plan.items()))


def _readback(session, identity, actor, camera):
    target = {"worldId": identity["worldId"], "egoId": actor, "cameraId": camera}
    if session.get("connected") is True and session["source"] != target:
        raise RuntimeError("An existing vehicle differs from the unresolved restore. Left unchanged.")
    deadline = time.monotonic() + 5
    while True:
        fresh = _bridge("engine/session")
        status = _bridge("status", limit=4 * 1024 * 1024) or {}
        observed = status.get("ego")
        if fresh and status:
            if (not gateway.gateway_ready(fresh) or fresh["gatewayId"] != session["gatewayId"]
                    or fresh["source"] not in (session["source"], target)
                    or status.get("connected_at") != identity["connectedAt"]
                    or observed is not None and (not isinstance(observed, dict)
                        or not _positive_id(observed.get("id")) or observed["id"] != actor
                        or observed.get("type") != identity["blueprint"])):
                break
            if (fresh.get("connected") is True and fresh["source"] == target and observed
                    and status.get("connected") is True):
                return fresh
        if time.monotonic() >= deadline:
            break
        time.sleep(.2)
    raise RuntimeError(f"Live vehicle or gateway differs from ego restore receipt {identity['operationId']}.")


def _confirm(session, claim, path, receipt):
    identity = claim["identity"]
    op = identity["operationId"]
    deadline = time.monotonic() + 5
    while not receipt or receipt.get("state") == "pending":
        receipt = _bridge(_SPAWN + "operations/" + op)
        if (receipt and receipt.get("state") != "pending") or time.monotonic() >= deadline:
            break
        time.sleep(.2)
    if not receipt or any(receipt.get(k) != v for k, v in identity.items()):
        raise RuntimeError(f"Ego restore {op} has no matching receipt. No write will be repeated.")
    if receipt.get("state") == "rolledBack" and receipt.get("ok") is False:
        path.unlink()
        raise RuntimeError(f"Ego restore {op} was rolled back by the gateway.")
    actor = receipt.get("actorId")
    ego, sensors = receipt.get("ego") or {}, receipt.get("sensors")
    if (receipt.get("state") != "committed" or receipt.get("ok") is not True
            or not _positive_id(actor) or not isinstance(ego, dict) or not _positive_id(ego.get("id"))
            or ego["id"] != actor or ego.get("type") != identity["blueprint"]
            or not isinstance(sensors, dict) or sensors.keys() != claim["sensors"].keys()):
        raise RuntimeError(f"Ego restore {op} is unconfirmed. No write will be repeated.")
    ids = {actor}
    for kind, model in claim["sensors"].items():
        row = sensors[kind]
        if (not isinstance(row, dict) or not _positive_id(row.get("id")) or row["id"] in ids
                or row.get("type") != model or not _positive_id(row.get("parentId")) or row["parentId"] != actor):
            raise RuntimeError(f"Ego restore {op} returned an invalid {kind} attachment.")
        ids.add(row["id"])
    fresh = _readback(session, identity, actor, sensors["camera"]["id"])
    path.unlink()
    print(f"[ego] Confirmed operation {op}: {identity['blueprint']} actor {actor}, "
          f"world {identity['worldId']}.", flush=True)
    return fresh, sensors


def _journal(session, state_dir):
    world = session["source"].get("worldId")
    if not isinstance(world, str) or not re.fullmatch(r"0|[1-9][0-9]{0,19}", world) or int(world) >= 1 << 64:
        raise RuntimeError("Invalid CARLA world ID.")
    return Path(state_dir) / f"ego-restore-{world}.json"


def reconcile_ego(session, state_dir, *, requested_blueprint=None):
    """After a possible launcher crash, only read the prior operation, even if an ego is now visible."""
    path = _journal(session, state_dir)
    if not path.exists():
        return session, None
    claim = json.loads(path.read_text(encoding="utf-8"))
    identity = claim.get("identity") if isinstance(claim, dict) else None
    if (not isinstance(identity, dict) or set(identity) != {"operationId", "worldId", "connectedAt", "blueprint"}
            or identity["worldId"] != session["source"]["worldId"] or not _timestamp(identity["connectedAt"])
            or not isinstance(identity["blueprint"], str) or identity["blueprint"] not in SUPPORTED_BLUEPRINTS
            or not _sensor_plan(claim.get("sensors")) or not isinstance(identity["operationId"], str)
            or str(UUID(identity["operationId"])) != identity["operationId"]):
        raise RuntimeError(f"Unresolved ego restore journal at {path}. No write attempted.")
    if requested_blueprint and identity["blueprint"] != requested_blueprint:
        raise RuntimeError(f"Resolve the prior {identity['blueprint']} restore before selecting another vehicle.")
    return _confirm(session, claim, path, None)


def restore_ego(session, key, blueprint, state_dir):
    """Called under the startup lock only after blueprint selection and route verification."""
    if (not gateway.gateway_ready(session) or session.get("connected") is not False
            or not isinstance(blueprint, str) or blueprint not in SUPPORTED_BLUEPRINTS
            or session["source"].get("egoId", True) is not None or not _positive_id(session["source"].get("cameraId"))):
        raise RuntimeError("Ego restore requires a supported blueprint and an empty spectator session.")
    path = _journal(session, state_dir)
    if path.exists():
        return reconcile_ego(session, state_dir, requested_blueprint=blueprint)

    world = session["source"]["worldId"]
    connected = _idle(session, key)
    command = {"expected_world_id": world, "expected_connected_at": connected, "blueprint_filter": blueprint}
    check = _bridge(_SPAWN + "check?" + urlencode(command)) or {}
    identity = {"worldId": world, "connectedAt": connected, "blueprint": blueprint}
    if (check.get("ok") is not True or any(check.get(k) != v for k, v in identity.items())
            or not _positive_id(check.get("spawnPoints")) or not _sensor_plan(check.get("sensors"))):
        raise RuntimeError("Empty-world preflight failed or returned a different source. No vehicle created.")
    identity["operationId"] = str(uuid4())
    claim = {"identity": identity, "sensors": check["sensors"]}
    with path.open("x", encoding="utf-8") as journal:
        json.dump(claim, journal)
        journal.flush()
        os.fsync(journal.fileno())
    try:
        receipt = _bridge(_SPAWN + "verified", body={**command, "operation_id": identity["operationId"]},
                          timeout=31, raise_rejected=True)
    except platform.RequestRejected:
        path.unlink()
        raise
    return _confirm(session, claim, path, receipt)
