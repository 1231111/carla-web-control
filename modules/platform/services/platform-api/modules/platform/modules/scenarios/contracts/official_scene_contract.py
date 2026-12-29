# Published aw-hil.official-scene-plan/1 contract. DO NOT EDIT; use tools/publish-contract.py.
"""Independent official CARLA source contract; no uploaded-asset qualification.

Manifest digests identify complete native directory metadata, not GLB bytes.
Version 1 preserves native physics defaults. Version 2 closes explicitly bound
vehicle profiles while preserving native asset manifests as baseline identity.
Road friction still remains native; neither version claims physical accuracy.
This contract does not weaken authoring-plan/1 or /2 content-package gates.
"""
from __future__ import annotations

from copy import deepcopy
from hashlib import sha256
import json
import math
import re

from modules.platform.modules.scenarios.contracts.authoring_schema_v1 import SceneDocument, VehicleDynamicsReference

PLAN_SCHEMA = "aw-hil.official-scene-plan/1"
DYNAMICS_PLAN_SCHEMA = "aw-hil.official-scene-plan/2"
FOUR_PLAN_SCHEMA = "aw-hil.official-four-vut-plan/1"
FOUR_DYNAMICS_PLAN_SCHEMA = "aw-hil.official-four-vut-plan/2"
FOUR_PLAN_SCHEMAS = (FOUR_PLAN_SCHEMA, FOUR_DYNAMICS_PLAN_SCHEMA)
OFFICIAL_PLAN_SCHEMAS = (PLAN_SCHEMA, DYNAMICS_PLAN_SCHEMA, *FOUR_PLAN_SCHEMAS)
SOURCE_SCHEMA = "aw-hil.official-native-source/1"
NATIVE_DEFAULTS = "carla-native-defaults"
EDITOR_SOURCE = "carla-official-editor/1"
NATIVE_ASSET_PREFIX = "carla-native-"
NATIVE_CATALOG_SCHEMA = "aw-hil.native-asset-catalog/1"
NATIVE_CATALOG_BYTES = 8 * 1024 * 1024
VEHICLE_ROUTES_SCHEMA = "aw-hil.cloud-vehicle-routes/1"
WEATHER_REQUIRED = {"precipitation", "fog_density", "sun_altitude_angle", "sun_azimuth_angle",
                    "wetness", "cloudiness", "wind_intensity"}
WEATHER_FIELDS = WEATHER_REQUIRED | {"precipitation_deposits", "fog_distance", "fog_falloff",
    "scattering_intensity", "mie_scattering_scale", "rayleigh_scattering_scale", "dust_storm"}


def official_hash(value):
    raw = json.dumps(value, sort_keys=True, ensure_ascii=False, allow_nan=False,
                     separators=(",", ":")).encode("utf8")
    if len(raw) > 4 * 1024 * 1024:
        raise ValueError("official source/plan exceeds wire budget")
    return sha256(raw).hexdigest()


def _need(condition, message):
    if not condition:
        raise ValueError(message)


def _keys(value, expected):
    _need(type(value) is dict and set(value) == set(expected), "official contract fields differ: " + str(expected))


def _text(value, limit=256):
    _need(type(value) is str and bool(value.strip()) and len(value) <= limit, "bounded nonempty native text required")


def _number(value):
    _need(type(value) in (int, float) and math.isfinite(value), "finite native number required")


def _sha(value):
    _need(type(value) is str and re.fullmatch("[0-9a-f]{64}", value) is not None, "exact lowercase SHA256 required")


def _ordered(rows, key, maximum):
    _need(type(rows) is list and len(rows) <= maximum, "bounded native directory required")
    _need(all(type(row) is dict and key in row for row in rows), "native directory row identity required")
    values = [row[key] for row in rows]
    expected_type = str if key == "id" else int
    _need(all(type(item) is expected_type for item in values), "native directory row identity type differs")
    _need(values == sorted(values) and len(set(values)) == len(values), "native directory must be sorted and unique")


def validate_four_vehicle_routes(value, vehicle_ids, shared_zones=None):
    """Task navigation is immutable authored input, never a native control script."""
    _keys(value, {"contractVersion", "routes"})
    _need(value["contractVersion"] == VEHICLE_ROUTES_SCHEMA, "four-VUT route contract version differs")
    _need(type(vehicle_ids) in (list, set) and len(vehicle_ids) == 4 and len(set(vehicle_ids)) == 4,
          "four exact route vehicle identities required")
    routes = value["routes"]
    _need(type(routes) is list and len(routes) == 4, "one explicit navigation route per VUT required")
    seen = set()
    for row in routes:
        _keys(row, {"vehicleId", "waypoints"})
        _need(type(row["vehicleId"]) is str and row["vehicleId"] in vehicle_ids and row["vehicleId"] not in seen,
              "four-VUT route identity differs or repeats")
        seen.add(row["vehicleId"])
        points = row["waypoints"]
        _need(type(points) is list and 2 <= len(points) <= 2048, "each VUT navigation route needs 2..2048 ENU points")
        for point in points:
            _keys(point, {"x", "y", "z"})
            for item in point.values():
                _number(item); _need(abs(item) <= 1_000_000, "navigation point exceeds bounded world coordinates")
        _need(all(a != b for a, b in zip(points, points[1:])), "adjacent navigation points must differ")
    if shared_zones is not None:
        _need(type(shared_zones) is list and len(shared_zones) == 1,
              "per-VUT shared passage requires one frozen shared conflict polygon")
        polygon = shared_zones[0].get("polygon") if type(shared_zones[0]) is dict else None
        _need(type(polygon) is list and 3 <= len(polygon) <= 64, "shared navigation polygon required")
        def inside(p):
            x, y = p['x'], p['y']; result = False
            for a, b in zip(polygon, polygon[1:] + polygon[:1]):
                cross = (x-a['x'])*(b['y']-a['y'])-(y-a['y'])*(b['x']-a['x'])
                if abs(cross) <= 1e-9 and min(a['x'],b['x']) <= x <= max(a['x'],b['x']) and min(a['y'],b['y']) <= y <= max(a['y'],b['y']):return True
                if (a['y'] > y) != (b['y'] > y) and a['x']+(y-a['y'])*(b['x']-a['x'])/(b['y']-a['y']) >= x:result=not result
            return result
        def intersects(a,b,c,d):
            orient=lambda p,q,r:(q['x']-p['x'])*(r['y']-p['y'])-(q['y']-p['y'])*(r['x']-p['x'])
            return orient(a,b,c)*orient(a,b,d)<0 and orient(c,d,a)*orient(c,d,b)<0
        for row in routes:
            points=row['waypoints']
            _need(not inside(points[0]) and not inside(points[-1]), "each VUT navigation route must start and finish outside shared zone")
            crosses=any(inside(point) for point in points[1:-1]) or any(intersects(a,b,c,d)
                for a,b in zip(points,points[1:]) for c,d in zip(polygon,polygon[1:]+polygon[:1]))
            _need(crosses, "each VUT navigation route must cross the same frozen shared zone")
    return deepcopy(value)


def validate_native_source(value):
    _keys(value, {"schemaVersion", "serverVersion", "worldId", "mapName", "opendriveSha256", "blueprints",
                  "blueprintsSha256", "mapActors", "weather", "spawnPoints"})
    _need(value["schemaVersion"] == SOURCE_SCHEMA, "official native source version required")
    for field in ("serverVersion", "worldId", "mapName"):
        _text(value[field])
    _need(value["worldId"].isdigit(), "native world identity must be decimal")
    _sha(value["opendriveSha256"]); _sha(value["blueprintsSha256"])
    _ordered(value["blueprints"], "id", 4096)
    _need(bool(value["blueprints"]), "complete nonempty native blueprint inventory required")
    for row in value["blueprints"]:
        _keys(row, {"id", "tags", "attributes"}); _text(row["id"])
        _need(type(row["tags"]) is list and len(row["tags"]) <= 256, "complete native blueprint tags required")
        _need(all(type(tag) is str and len(tag) <= 256 for tag in row["tags"]), "bounded native tags required; empty native tags are preserved")
        _ordered(row["attributes"], "id", 256)
        for attr in row["attributes"]:
            _keys(attr, {"id", "type", "value", "isModifiable", "recommendedValues"})
            _text(attr["id"]); _text(attr["type"])
            _need(type(attr["value"]) is str and len(attr["value"]) <= 65536, "native attribute value required")
            _need(type(attr["isModifiable"]) is bool, "native modifiability required")
            _need(type(attr["recommendedValues"]) is list and len(attr["recommendedValues"]) <= 1024
                  and all(type(item) is str and len(item) <= 65536 for item in attr["recommendedValues"]),
                  "full native recommended values required")
    _need(official_hash(value["blueprints"]) == value["blueprintsSha256"], "native blueprint inventory digest differs")
    _ordered(value["spawnPoints"], "index", 4096)
    for row in value["spawnPoints"]:
        _keys(row, {"index", "poseENU"})
        _need(type(row["index"]) is int and row["index"] >= 0, "native spawn index required")
        _keys(row["poseENU"], {"x", "y", "z", "yawDeg"})
        for item in row["poseENU"].values(): _number(item)
    _ordered(value["mapActors"], "nativeActorId", 4096)
    for row in value["mapActors"]:
        _keys(row, {"nativeActorId", "blueprintId", "poseENU", "boundingBox"} | ({"signalTiming"} if "signalTiming" in row else set()))
        _need(type(row["nativeActorId"]) is int and row["nativeActorId"] > 0, "native actor identity required")
        _need(row["blueprintId"] == "traffic.traffic_light", "only explicitly borrowed native map lights supported")
        _keys(row["poseENU"], {"x", "y", "z", "yawDeg"})
        for item in row["poseENU"].values(): _number(item)
        _keys(row["boundingBox"], {"location", "extent", "rotation"})
        for field in ("location", "extent"):
            _keys(row["boundingBox"][field], {"x", "y", "z"})
            for item in row["boundingBox"][field].values(): _number(item)
        _need(all(item > 0 for item in row["boundingBox"]["extent"].values()), "positive native extents required")
        _keys(row["boundingBox"]["rotation"], {"pitch", "yaw", "roll"})
        for item in row["boundingBox"]["rotation"].values(): _number(item)
        if "signalTiming" in row:
            timing=row["signalTiming"]
            _keys(timing,{"openDriveId","poleIndex","group"});_text(timing["openDriveId"])
            _need(type(timing["poleIndex"]) is int and timing["poleIndex"]>=0,"native signal pole index required")
            _ordered(timing["group"],"nativeActorId",64)
            _need(row["nativeActorId"] in {peer["nativeActorId"] for peer in timing["group"]},"native timing group must include selected signal")
            for peer in timing["group"]:
                _keys(peer,{"nativeActorId","openDriveId","poleIndex","timings"});_text(peer["openDriveId"])
                _need(type(peer["nativeActorId"]) is int and peer["nativeActorId"]>0 and type(peer["poleIndex"]) is int and peer["poleIndex"]>=0,"exact native signal group identity required")
                _keys(peer["timings"],{"red","green","yellow"})
                for duration in peer["timings"].values():
                    _number(duration);_need(0<=duration<=86400,"bounded real native signal timings required")
    weather = value["weather"]
    _need(type(weather) is dict and WEATHER_REQUIRED <= weather.keys() and not weather.keys() - WEATHER_FIELDS,
          "complete native weather readback required")
    for item in weather.values(): _number(item)
    official_hash(value)
    return deepcopy(value)


def official_actor_manifest(actor, native_source):
    """Identify the native asset baseline, independently of v2 profile overrides."""
    _need(type(actor) is dict and {"id", "kind", "assetId", "assetVersion", "blueprintId", "pose"} <= actor.keys(),
          "complete official actor identity and pose required")
    if actor.get("nativeBinding"):
        binding = actor["nativeBinding"]
        _keys(binding, {"schemaVersion", "nativeActorId", "worldId", "nativeMapName", "opendriveSha256"})
        _need(binding["schemaVersion"] == "aw-hil.native-actor-binding/1", "native map actor binding version required")
        _need(actor["kind"] == "traffic-light" and binding["worldId"] == native_source["worldId"]
              and binding["nativeMapName"] == native_source["mapName"]
              and binding["opendriveSha256"] == native_source["opendriveSha256"], "borrowed map light source differs")
        matches = [row for row in native_source["mapActors"] if row["nativeActorId"] == binding["nativeActorId"]]
        kind = "map-actor"
    else:
        _need(actor["kind"] in {"vehicle", "pedestrian", "obstacle"}, "official kind requires an exact supported native source")
        matches = [row for row in native_source["blueprints"] if row["id"] == actor["blueprintId"]]
        kind = "blueprint"
    _need(len(matches) == 1, "official actor absent from exact native inventory")
    manifest = matches[0]
    _need(manifest.get("blueprintId", manifest.get("id")) == actor["blueprintId"], "official blueprint identity differs")
    if kind == "map-actor":
        _need(actor["pose"] == manifest["poseENU"], "borrowed map actor pose differs from native inventory")
    else:
        prefix = {"vehicle": "vehicle.", "pedestrian": "walker.pedestrian.", "obstacle": "static."}[actor["kind"]]
        _need(actor["blueprintId"].startswith(prefix), "official blueprint kind differs")
    return {"actorId": actor["id"], "assetId": actor["assetId"], "assetVersion": actor["assetVersion"],
            "blueprintId": actor["blueprintId"], "sourceKind": kind,
            "manifestSha256": official_hash(manifest), "defaults": NATIVE_DEFAULTS}


def dynamics_config_hash(value):
    """Match the existing platform resource hash, including ASCII JSON escaping."""
    def visit(item, depth=0):
        _need(depth <= 32, "native_dynamics_json：动力学JSON嵌套过深")
        if type(item) is dict:
            _need(all(type(key) is str for key in item), "native_dynamics_json：JSON字段名须为字符串")
            for child in item.values(): visit(child, depth + 1)
        elif type(item) is list:
            for child in item: visit(child, depth + 1)
        else:
            _need(type(item) in (str, int, float, bool, type(None)), "native_dynamics_json：须为有限JSON值")
            if type(item) is float: _need(math.isfinite(item), "native_dynamics_json：数值须有限")
    visit(value)
    raw = json.dumps(value, sort_keys=True, ensure_ascii=True, allow_nan=False,
                     separators=(",", ":")).encode("utf8")
    _need(len(raw) <= 4 * 1024 * 1024, "native_dynamics_json：动力学档案超过闭包预算")
    return sha256(raw).hexdigest()


def _validate_dynamics_directory(rows, document, source):
    """Check closure identity; parameter values are checked by platform/runtime."""
    references = [actor for actor in document["actors"] if actor.get("dynamicsProfile")]
    _need(bool(references) and type(rows) is list and 0 < len(rows) <= len(references),
          "native_dynamics_directory：须有车辆精确引用和完整冻结档案目录")
    profiles = {}
    family = ("0.9.16" if source["serverVersion"].startswith("0.9.16") else
              "1.0" if source["serverVersion"].startswith("1.0") else None)
    models = {"tesla-model3": "vehicle.tesla.model3", "nissan-patrol": "vehicle.nissan.patrol"}
    for row in rows:
        _keys(row, {"resourceId", "resourceVersion", "configSha256", "config"})
        reference = VehicleDynamicsReference.model_validate({"resourceId": row["resourceId"],
            "resourceVersion": row["resourceVersion"], "resourceType": "vehicle"})
        key = (reference.resourceId, reference.resourceVersion)
        _need(key not in profiles, "native_dynamics_directory：动力学档案身份重复")
        config = row["config"]
        _keys(config, {"model", "nativePhysics"})
        _need(type(config["model"]) is str and config["model"] in models,
              "native_dynamics_model：动力学车型尚未接入")
        settings = config["nativePhysics"]
        _need(type(settings) is dict and type(settings.get("schemaVersion")) is str and settings["schemaVersion"] in
              {"aw-hil.native-mass/1", "aw-hil.native-dynamics/2"}, "native_dynamics_schema：动力学合同版本无效")
        mass_only = settings["schemaVersion"] == "aw-hil.native-mass/1"
        _keys(settings, {"schemaVersion", "blueprintId", "source", "massKg" if mass_only else "params"}
              | ({"targetCarlaVersion"} if "targetCarlaVersion" in settings else set()))
        _need(settings["blueprintId"] == models[config["model"]], "native_dynamics_model：车型与原生蓝图不一致")
        _need(type(settings["source"]) is str and bool(settings["source"].strip())
              and re.fullmatch(r"[^\x00-\x1f\x7f]{1,160}", settings["source"]) is not None,
              "native_dynamics_source：须有明确且有界的参数来源")
        if "targetCarlaVersion" in settings:
            _need(family is not None and settings["targetCarlaVersion"] == family,
                  "native_dynamics_target：动力学目标CARLA版本与原生来源不同")
        if mass_only:
            _number(settings["massKg"])
            _need(settings["massKg"] > 0, "native_dynamics_mass：质量须为正数")
        else:
            _need(type(settings["params"]) is dict and bool(settings["params"]),
                  "native_dynamics_params：须有非空的显式动力学参数")
        _sha(row["configSha256"])
        _need(row["configSha256"] == dynamics_config_hash(config), "native_dynamics_digest：档案配置摘要不一致")
        profiles[key] = settings
    used = set()
    for actor in references:
        _need(actor["kind"] == "vehicle", "native_dynamics_actor：仅车辆可绑定动力学档案")
        reference = actor["dynamicsProfile"]
        key = (reference["resourceId"], reference["resourceVersion"])
        _need(key in profiles and profiles[key]["blueprintId"] == actor["blueprintId"],
              "native_dynamics_binding：缺少同蓝图、同编号及同版本的动力学档案")
        used.add(key)
    _need(used == set(profiles), "native_dynamics_directory：目录存在未引用的动力学档案")


def validate_official_scene_plan(value):
    four = type(value) is dict and value.get("schemaVersion") in FOUR_PLAN_SCHEMAS
    dynamics = type(value) is dict and value.get("schemaVersion") in {DYNAMICS_PLAN_SCHEMA, FOUR_DYNAMICS_PLAN_SCHEMA}
    _keys(value, {"schemaVersion", "scenarioId", "scenarioVersionId", "document", "documentSha256",
                  "nativeSource", "actors", "productionAccepted"} | ({"testedVehicleIds"} if four else set())
          | ({"dynamics"} if dynamics else set()))
    _need(value["schemaVersion"] in OFFICIAL_PLAN_SCHEMAS and value["productionAccepted"] is False,
          "independent unaccepted official scene plan required")
    _text(value["scenarioId"]); _text(value["scenarioVersionId"])
    source = validate_native_source(value["nativeSource"])
    document = SceneDocument.model_validate(value["document"]).model_dump(mode="json", exclude_none=True)
    _need(document == value["document"] and official_hash(document) == value["documentSha256"], "canonical scene document digest differs")
    _need(not dynamics or is_native_editor_document(document), "native_dynamics_provenance：动力学场景须来自显式原生编辑文档")
    if is_native_editor_document(document):
        validate_native_editor_document(document,source,require_all_native=True)
    road = document["road"]
    _need(road["source"] == "carla-map" and road["mapName"] in {source["mapName"], source["mapName"].rsplit("/", 1)[-1]}
          and not road.get("segments"), "official road must bind the exact native map; friction edits are unavailable")
    native_weather = document["environment"].get("nativeWeather")
    _need(native_weather is not None and native_weather["parameters"] == source["weather"], "official weather must remain exact native source defaults")
    expected = []
    for actor in document["actors"]:
        _need(dynamics or not actor.get("dynamicsProfile"), "official native defaults cannot carry a custom dynamics profile")
        manifest = official_actor_manifest(actor, source)
        _need(actor.get("assetDigest") == manifest["manifestSha256"], "official assetDigest must identify full native metadata, never GLB")
        expected.append(manifest)
    _need(value["actors"] == expected, "official per-actor manifest/defaults declaration differs")
    if dynamics:
        _validate_dynamics_directory(value["dynamics"], document, source)
    for event in document.get("script",{}).get("events",[]):
        if event["action"]["type"]=="signal-state":
            actor=next(actor for actor in document["actors"] if actor["id"]==event["actorId"])
            identity=actor.get("nativeBinding",{}).get("nativeActorId")
            _need(any(row["nativeActorId"]==identity and "signalTiming" in row for row in source["mapActors"]),
                  "official signal duration requires frozen native timing-group source; no implicit timer hold")
    if four:
        ids = value["testedVehicleIds"]
        _need(type(ids) is list and len(ids) == 4 and all(type(aid) is str for aid in ids)
              and len(set(ids)) == 4, "four exact unique tested vehicle identities required")
        actors = {actor["id"]: actor for actor in document["actors"]}
        _need(all(aid in actors and actors[aid]["kind"] == "vehicle" for aid in ids), "all four tested identities must be native vehicles")
        _need(all(actor["id"] in ids for actor in actors.values() if actor["role"] == "ego"), "the scene ego must be a tested VUT")
        _need(all(not actors[aid].get("behaviors") for aid in ids)
              and not any(event["actorId"] in ids for event in document.get("script", {}).get("events", [])),
              "tested VUT controls cannot also be driven by scene behaviors or scripts")
    official_hash(value)
    return deepcopy(value)


def build_official_scene_plan(scenario_id, version_id, document, native_source):
    source = validate_native_source(native_source)
    raw = deepcopy(document)
    _need(type(raw) is dict and type(raw.get("actors")) is list, "scene document actor list required")
    actors = []
    for actor in raw["actors"]:
        manifest = official_actor_manifest(actor, source)
        _need(actor.get("assetDigest", manifest["manifestSha256"]) == manifest["manifestSha256"], "official manifest already differs")
        actor["assetDigest"] = manifest["manifestSha256"]
        actors.append(manifest)
    raw = SceneDocument.model_validate(raw).model_dump(mode="json", exclude_none=True)
    return validate_official_scene_plan({"schemaVersion": PLAN_SCHEMA, "scenarioId": scenario_id,
        "scenarioVersionId": version_id, "document": raw, "documentSha256": official_hash(raw),
        "nativeSource": source, "actors": actors, "productionAccepted": False})


def validate_official_four_vut_plan(value):
    _need(type(value) is dict and value.get("schemaVersion") in FOUR_PLAN_SCHEMAS, "independent official four-VUT plan version required")
    return validate_official_scene_plan(value)


def build_official_four_vut_plan(scenario_id, version_id, document, native_source, tested_vehicle_ids, *, dynamics=None, custom_asset_ids=()):
    if dynamics is not None:
        value = build_editor_official_scene_plan(scenario_id, version_id, document, native_source,
            dynamics=dynamics, custom_asset_ids=custom_asset_ids)
        schema = FOUR_DYNAMICS_PLAN_SCHEMA if value["schemaVersion"] == DYNAMICS_PLAN_SCHEMA else FOUR_PLAN_SCHEMA
    else:
        value = build_official_scene_plan(scenario_id, version_id, document, native_source)
        schema = FOUR_PLAN_SCHEMA
    value.update(schemaVersion=schema, testedVehicleIds=deepcopy(tested_vehicle_ids))
    return validate_official_four_vut_plan(value)


def is_native_editor_document(document):
    return type(document) is dict and type(document.get("provenance")) is dict and document["provenance"].get("source") == EDITOR_SOURCE


def _native_blueprint_kind(blueprint_id):
    if type(blueprint_id) is not str:
        return None
    if blueprint_id.startswith("vehicle."):return "vehicle"
    if blueprint_id.startswith("walker.pedestrian."):return "pedestrian"
    # Trigger actors write world friction; generic mesh templates need external
    # attributes/geometry absent from SceneActor. Neither is a native prop.
    if blueprint_id.startswith("static.prop.") and blueprint_id!="static.prop.mesh":return "obstacle"
    return None


def native_asset_catalog(native_source):
    """Read-only references to the complete native metadata; never GLB assets."""
    source = validate_native_source(native_source)
    assets = []
    for row in source["blueprints"]:
        kind = _native_blueprint_kind(row["id"])
        if kind is None:
            continue
        digest = official_hash(row)
        assets.append({"assetId": NATIVE_ASSET_PREFIX + digest, "assetVersion": 1,
            "assetDigest": digest, "blueprintId": row["id"], "kind": kind,
            "name": row["id"], "sourceKind": "blueprint"})
    for row in source["mapActors"]:
        digest = official_hash(row)
        assets.append({"assetId": NATIVE_ASSET_PREFIX + digest, "assetVersion": 1,
            "assetDigest": digest, "blueprintId": row["blueprintId"], "kind": "traffic-light",
            "name": row["blueprintId"] + " #" + str(row["nativeActorId"]), "sourceKind": "map-actor",
            "nativeBinding": {"schemaVersion": "aw-hil.native-actor-binding/1",
                "nativeActorId": row["nativeActorId"], "worldId": source["worldId"],
                "nativeMapName": source["mapName"], "opendriveSha256": source["opendriveSha256"]}})
    result = {"contractVersion": NATIVE_CATALOG_SCHEMA, "source": source,
        "sourceSha256": official_hash(source), "assets": assets, "productionAccepted": False}
    _need(len(json.dumps(result,sort_keys=True,ensure_ascii=False,allow_nan=False,separators=(",", ":")).encode("utf8")) <= NATIVE_CATALOG_BYTES-64*1024,
          "native_catalog_too_large：完整原生目录及引用超过8 MiB独立目录预算，未截断来源或授予执行资格")
    return result


def validate_native_editor_document(document, native_source=None, *, custom_asset_ids=(), require_all_native=False, require_canonical=True):
    """Classify exact refs without interpreting a blueprint name as provenance.

    Without a source this validates stored metadata only, so offline historical
    reads remain possible. Every write/freeze/start supplies a fresh real source.
    That metadata-only mode never grants execution or asset qualification.
    """
    _need(is_native_editor_document(document), "native_editor_provenance：需要显式官方原生编辑来源，不得借用自制资产编号")
    canonical = SceneDocument.model_validate(document).model_dump(mode="json", exclude_none=True)
    if require_canonical:
        _need(canonical == document and official_hash(canonical)==official_hash(document),
              "native_editor_document：已发布文档必须完整且规范，不允许运行时补写摘要")
    else:
        # A new direct-publication request may use JSON integers/default fields.
        # It has no existing published hash. Identity/digest/provenance below
        # remain mandatory; normalization never invents a native reference.
        document=canonical
    pinned = document["provenance"].get("sourceSha256")
    _sha(pinned)
    source = validate_native_source(native_source) if native_source is not None else None
    if source is not None:
        _need(pinned == official_hash(source), "native_source_changed：原生目录/世界/天气/灯时长已变化，请显式重新绑定并发布新版本")
    road = document["road"]
    _need(road["source"] == "carla-map" and not road.get("segments"),
          "native_editor_road：原生编辑场景仅绑定完整CARLA地图；道路修改未接入此运行路径")
    _need(type(document["environment"].get("nativeWeather")) is dict, "native_weather_missing：需要精确原生天气来源")
    if source is not None:
        _need(road["mapName"] in {source["mapName"], source["mapName"].rsplit("/", 1)[-1]}, "native_editor_road：地图与原生来源不同")
        weather = document["environment"]["nativeWeather"]
        family = "0.9.16" if source["serverVersion"].startswith("0.9.16") else "1.0" if source["serverVersion"].startswith("1.0") else None
        _need(family is not None and weather["targetCarlaVersion"]==family, "native_weather_target：天气参数目标CARLA版本与真实目录不同")
        if weather["source"] == "native-readback":
            _need(weather["parameters"] == source["weather"], "native_source_changed：原生天气回读与编辑文档不同")
    natives, customs = [], []
    registered = set(custom_asset_ids)
    for actor in document["actors"]:
        asset_id = actor["assetId"]
        if not asset_id.startswith(NATIVE_ASSET_PREFIX):
            _need(not require_all_native, "native_asset_identity：正式官方发布只接受目录精确原生引用，自制资产不得改名或借蓝图冒充")
            customs.append(deepcopy(actor))
            continue
        _need(asset_id not in registered, "native_asset_collision：该编号已登记为自制资产，禁止当作官方资产")
        _sha(actor.get("assetDigest"))
        _need(asset_id == NATIVE_ASSET_PREFIX + actor["assetDigest"] and actor["assetVersion"] == 1,
              "native_asset_identity：原生资产编号、精确版本与完整manifest摘要不符")
        _need(not actor.get("dynamicsProfile") or actor["kind"] == "vehicle",
              "native_dynamics_actor：仅原生车辆可引用动力学档案，保存引用不授予执行资格")
        _need(actor["kind"] in {"vehicle", "pedestrian", "obstacle", "traffic-light"}, "native_asset_kind：该种类未接入原生目录")
        if actor.get("nativeBinding"):
            _need(actor["kind"]=="traffic-light" and actor["blueprintId"]=="traffic.traffic_light",
                  "native_asset_kind：地图对象仅支持精确借用原生交通灯")
        else:
            _need(_native_blueprint_kind(actor.get("blueprintId"))==actor["kind"],
                  "native_asset_kind：该蓝图不在支持目录内，触发体和需外部mesh参数的模板不可作原生障碍物")
        if source is not None:
            manifest = official_actor_manifest(actor, source)
            _need(actor["assetDigest"] == manifest["manifestSha256"], "native_asset_digest：完整原生manifest摘要与目录不符")
        natives.append(deepcopy(actor))
    _need(bool(natives), "native_asset_identity：原生编辑来源至少需要一个真实目录引用")
    return {"nativeActors": natives, "customActors": customs}


def build_editor_official_scene_plan(scenario_id, version_id, document, native_source, *, custom_asset_ids=(), dynamics=None):
    """Close the exact published editor document; do not republish or fill fields."""
    validate_native_editor_document(document, native_source, custom_asset_ids=custom_asset_ids, require_all_native=True)
    references = [actor for actor in document["actors"] if actor.get("dynamicsProfile")]
    if references:
        plan = validate_official_scene_plan({"schemaVersion": DYNAMICS_PLAN_SCHEMA, "scenarioId": scenario_id,
            "scenarioVersionId": version_id, "document": deepcopy(document), "documentSha256": official_hash(document),
            "nativeSource": deepcopy(native_source), "actors": [official_actor_manifest(actor, native_source)
                for actor in document["actors"]], "dynamics": deepcopy(dynamics), "productionAccepted": False})
    else:
        _need(dynamics in (None, []), "native_dynamics_directory：默认场景不能携带未引用的档案")
        plan = build_official_scene_plan(scenario_id, version_id, document, native_source)
    _need(plan["document"] == document and plan["documentSha256"] == official_hash(document),
          "native_editor_document：运行闭包不得改变编辑器发布原文")
    return plan
