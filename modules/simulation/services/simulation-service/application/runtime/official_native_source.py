"""Read-only official CARLA inventory; every value comes from native SDK reads."""
from __future__ import annotations

from copy import deepcopy
from hashlib import sha256
import math

from .official_scene_contract import (SOURCE_SCHEMA, WEATHER_FIELDS, official_hash,
    validate_native_source, official_actor_manifest)
from .native_source_ready import ready_native_snapshot
from .native_signal_hold import timing_manifest


def _pose(transform):
    location, rotation = transform.location, transform.rotation
    return {"x": float(location.x), "y": -float(location.y), "z": float(location.z),
            "yawDeg": math.remainder(-float(rotation.yaw), 360.)}


def _vector(value):
    return {axis: float(getattr(value, axis)) for axis in "xyz"}


def blueprint_manifest(blueprint):
    return {"id": str(blueprint.id), "tags": [str(value) for value in blueprint.tags],
            "attributes": sorted([{"id": str(attr.id), "type": str(attr.type), "value": str(attr),
                 "isModifiable": bool(attr.is_modifiable),
                 "recommendedValues": [str(value) for value in attr.recommended_values]}
                for attr in blueprint], key=lambda row: row["id"])}


def map_actor_manifest(actor):
    box = actor.bounding_box
    result={"nativeActorId": int(actor.id), "blueprintId": str(actor.type_id), "poseENU": _pose(actor.get_transform()),
            "boundingBox": {"location": _vector(box.location), "extent": _vector(box.extent),
                "rotation": {field: float(getattr(box.rotation, field)) for field in ("pitch", "yaw", "roll")}}}
    if all(callable(getattr(actor,name,None)) for name in ("get_opendrive_id","get_pole_index","get_group_traffic_lights")):
        result["signalTiming"]=timing_manifest(actor)
    return result


def capture_native_source(world, server_version, *, guard=lambda: None):
    guard()
    ready_native_snapshot(world, guard=guard)
    world_id = world.id
    native_map = world.get_map()
    weather = world.get_weather()
    blueprints = sorted([blueprint_manifest(bp) for bp in world.get_blueprint_library()], key=lambda row: row["id"])
    value = {"schemaVersion": SOURCE_SCHEMA, "serverVersion": server_version, "worldId": str(world_id),
        "mapName": native_map.name, "opendriveSha256": sha256(native_map.to_opendrive().encode("utf8")).hexdigest(),
        "blueprints": blueprints, "blueprintsSha256": official_hash(blueprints),
        "mapActors": sorted([map_actor_manifest(actor) for actor in world.get_actors()
                              if actor.type_id == "traffic.traffic_light" and actor.is_alive], key=lambda row: row["nativeActorId"]),
        "spawnPoints": [{"index": index, "poseENU": _pose(transform)}
                        for index, transform in enumerate(native_map.get_spawn_points())],
        "weather": {field: float(getattr(weather, field)) for field in sorted(WEATHER_FIELDS) if hasattr(weather, field)}}
    guard()
    if world.id != world_id:
        raise ValueError("official native world changed during source readback")
    return validate_native_source(value)


def verify_official_source(plan, world, server_version, *, guard=lambda: None):
    """Independently reread identity and every frozen actor's complete metadata."""
    current = capture_native_source(world, server_version, guard=guard)
    frozen = plan["nativeSource"]
    from .official_scene_contract import is_native_editor_document, official_hash
    if is_native_editor_document(plan["document"]) and official_hash(current)!=official_hash(frozen):
        raise ValueError("official editor complete native source drift")
    for field in ("serverVersion", "worldId", "mapName", "opendriveSha256", "blueprintsSha256", "weather"):
        if current[field] != frozen[field]:
            raise ValueError("official native source drift: " + field)
    for actor, expected in zip(plan["document"]["actors"], plan["actors"]):
        if official_actor_manifest(actor, current) != expected:
            raise ValueError("official native actor manifest drift: " + actor["id"])
    return deepcopy(current)
