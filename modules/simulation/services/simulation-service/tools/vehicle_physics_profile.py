"""Read CARLA 1.0 or bind a reference document to a vehicle resource.

No world tick, actor mutation, management write or acceptance decision.
"""
from __future__ import annotations

import argparse
import asyncio
from datetime import datetime, timezone
import hashlib
from importlib import metadata
import json
import math
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[5]
sys.path.insert(0, str(ROOT / "modules/platform/services/platform-api"))

from app.engine_gateway import EngineGatewayClient, EngineGatewayError
from app.vehicle_physics import POSITIONS, SCHEMA, axle_span, seal_profile, validate_profile


def _unique(pairs):
    obj = {}
    for name, value in pairs:
        if name in obj:
            raise ValueError(f"duplicate JSON key {name}")
        obj[name] = value
    return obj


def _read(path):
    if path.stat().st_size > 2 * 1024 * 1024:
        raise ValueError("JSON input exceeds 2 MiB")
    data = json.loads(path.read_text(encoding="utf-8-sig"), object_pairs_hook=_unique)
    if not isinstance(data, dict):
        raise ValueError("expected a JSON object")
    return data


def _file_hash(path):
    with path.open("rb") as stream:
        if not stream.read(1):
            raise ValueError("empty reference document")
        stream.seek(0)
        return hashlib.file_digest(stream, "sha256").hexdigest()


def reference(path, document):
    data = _read(path)
    source = data.get("source")
    if not isinstance(source, dict) or source.get("kind") != "reference":
        raise ValueError("expected an unsealed reference profile")
    digest = _file_hash(document)
    if source.setdefault("documentSha256", digest) != digest:
        raise ValueError("reference document sha256 mismatch")
    return seal_profile(data)


def resource_package(profile):
    source = profile["source"]
    blueprint = source["blueprintId"]
    model = "tesla-model3" if blueprint == "vehicle.tesla.model3" else "carla-vehicle"
    config = {"model": model, "physicsProfile": profile}
    validate_profile(config)
    return {"format": "aw-hil-resource-export", "formatVersion": 1,
            "resource": {"type": "vehicle", "name": f"{blueprint} [{source['kind']}]",
                         "config": config}}


def verify(path, document=None):
    data = _read(path)
    if (data.get("format") != "aw-hil-resource-export"
            or type(data.get("formatVersion")) is not int or data["formatVersion"] != 1
            or data["resource"]["type"] != "vehicle"):
        raise ValueError("expected a v1 vehicle resource export")
    profile = validate_profile(data["resource"]["config"])
    if document is not None and _file_hash(document) != profile["source"].get("documentSha256"):
        raise ValueError("reference document sha256 mismatch or wrong source kind")
    return profile


def _xyz(value):
    return {"x": value.x, "y": value.y, "z": value.z}


def _physics(actor):
    physics = actor.get_physics_control()
    if len(physics.wheels) != 4:
        raise ValueError("only four-wheel vehicles are supported")
    wheels = []
    for index, wheel in enumerate(physics.wheels):
        if wheel.wheel_index != index:
            raise ValueError("inconsistent wheel order")
        wheels.append({
            "position": POSITIONS[index], "wheelIndex": wheel.wheel_index,
            "centerWorldM": _xyz(wheel.location),
            "radiusM": wheel.wheel_radius / 100, "widthM": wheel.wheel_width / 100,
            "frictionMultiplier": wheel.friction_force_multiplier,
            "maxBrakeTorqueNm": wheel.max_brake_torque,
            "maxHandbrakeTorqueNm": wheel.max_hand_brake_torque,
            "maxSteerAngleDeg": wheel.max_steer_angle,
            "steeringEnabled": wheel.affected_by_steering,
            "brakeEnabled": wheel.affected_by_brake,
            "handbrakeEnabled": wheel.affected_by_handbrake,
            "absEnabled": wheel.abs_enabled,
            "tractionControlEnabled": wheel.traction_control_enabled,
        })
    return {"massKg": physics.mass, "wheels": wheels, "centerOfMassM": None,
            "centerOfMassSettingM": _xyz(physics.center_of_mass),
            "wheelbaseM": axle_span([tuple(w["centerWorldM"].values()) for w in wheels])}


def _check_static(before, after):
    for a, b in zip(before["wheels"], after["wheels"], strict=True):
        if not math.dist(a["centerWorldM"].values(), b["centerWorldM"].values()) <= .002:
            raise ValueError("wheel centers moved during capture")
        if {**a, "centerWorldM": b["centerWorldM"]} != b:
            raise ValueError("wheel configuration changed during capture")
    if (before["massKg"] != after["massKg"]
            or before["centerOfMassSettingM"] != after["centerOfMassSettingM"]):
        raise ValueError("vehicle configuration changed during capture")


def _check_session(session):
    clock = session["clock"]
    if (session["engine"] != "carla" or session["connected"] is not True
            or any(clock.get(key) is None for key in ("ageMs", "frame", "simulationTime"))
            or not 0 <= clock["ageMs"] <= 1000 or not session["source"]["egoId"]):
        raise ValueError("gateway has no fresh connected CARLA ego")


def _snapshot(world, actor):
    snap = world.get_snapshot()
    state = snap.find(actor.id)
    if state is None or not math.hypot(*_xyz(state.get_velocity()).values()) <= .01:
        raise ValueError("ego missing or moving, observation requires a stationary vehicle")
    return snap.frame


async def capture(client, gateway):
    if client.get_client_version() != "1.0" or client.get_server_version() != "1.0":
        raise ValueError("CARLA client and server must both be 1.0")
    first = (await gateway.observe())["session"]
    _check_session(first)
    source = first["source"]
    world = client.get_world()
    if str(world.id) != source["worldId"] or world.get_settings().synchronous_mode:
        raise ValueError("world mismatch or synchronous session in progress")
    actor = world.get_actor(source["egoId"])
    if actor is None or actor.id != source["egoId"] or not actor.type_id.startswith("vehicle."):
        raise ValueError("gateway ego actor unavailable")
    start = _snapshot(world, actor)
    before = _physics(actor)
    measured = _physics(actor)
    _check_static(before, measured)
    end = _snapshot(world, actor)
    timestamp = datetime.now(timezone.utc).isoformat()
    current = client.get_world()
    other = current.get_actor(actor.id)
    synchronous = current.get_settings().synchronous_mode
    last = (await gateway.observe())["session"]
    _check_session(last)
    if (str(current.id) != source["worldId"] or synchronous
            or other is None or other.id != actor.id or other.type_id != actor.type_id
            or first["gatewayId"] != last["gatewayId"] or source != last["source"]
            or last["clock"]["frame"] < first["clock"]["frame"]
            or last["clock"]["simulationTime"] < first["clock"]["simulationTime"]
            or end < start):
        raise ValueError("gateway, actor, world or clock changed during capture")
    return seal_profile({"schemaVersion": SCHEMA, **measured, "source": {
        "kind": "carla-native", "blueprintId": actor.type_id, "engineVersion": "1.0",
        "gatewayId": first["gatewayId"], "worldId": source["worldId"],
        "actorId": actor.id, "frameStart": start, "frameEnd": end, "observedAt": timestamp}})


def connect_local(args):
    if not all(1 <= port <= 65535 for port in (args.carla_port, args.gateway_port)):
        raise ValueError("invalid port")
    if metadata.version("carla") != "1.0":
        raise ValueError("select the matching CARLA 1.0 Python package")
    import carla
    client = carla.Client("127.0.0.1", args.carla_port, 2)
    client.set_timeout(4.)
    gateway = EngineGatewayClient(f"http://127.0.0.1:{args.gateway_port}")
    return client, gateway, carla


def _live(args):
    client, gateway, _ = connect_local(args)
    return asyncio.run(capture(client, gateway))


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="action", required=True)
    live = commands.add_parser("capture", help="observe the local stationary CARLA ego")
    live.add_argument("--carla-port", type=int, default=2000)
    live.add_argument("--gateway-port", type=int, default=8001)
    live.add_argument("--out", type=Path, required=True)
    ref = commands.add_parser("reference", help="seal a reference with its source document")
    ref.add_argument("input", type=Path)
    ref.add_argument("--document", type=Path, required=True)
    ref.add_argument("--out", type=Path, required=True)
    review = commands.add_parser("verify", help="verify current profile integrity only")
    review.add_argument("input", type=Path)
    review.add_argument("--document", type=Path)
    args = parser.parse_args(argv)
    try:
        if args.action == "capture":
            profile = _live(args)
        elif args.action == "reference":
            profile = reference(args.input, args.document)
        else:
            profile = verify(args.input, args.document)
        if args.action != "verify":
            payload = json.dumps(resource_package(profile), allow_nan=False, ensure_ascii=False, indent=2)
            with args.out.open("x", encoding="utf-8") as output:
                output.write(payload + "\n")
        print(json.dumps({"source": profile["source"]["kind"], "sha256": profile["sha256"],
                          "documentChecked": bool(getattr(args, "document", None)),
                          "calibrationStatus": "not-verified"}))
        return 0
    except (OSError, RuntimeError, ValueError, TypeError, AttributeError, KeyError, OverflowError,
            ImportError, EngineGatewayError) as exc:
        print(f"vehicle physics: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
