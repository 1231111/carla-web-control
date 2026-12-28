"""Native-interface substitutes for the distinct official-source execution path."""
from copy import deepcopy
from types import SimpleNamespace as NS
from unittest.mock import patch

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from application.runtime.actor_scheduler import ActorScheduler
from application.runtime.authoring_transaction import AuthoringTransaction, role_name
from application.runtime.official_native_source import capture_native_source, verify_official_source
from application.runtime.official_scene_contract import (build_official_scene_plan,
    official_hash, validate_native_source, validate_official_scene_plan,
    build_editor_official_scene_plan, EDITOR_SOURCE, official_actor_manifest)
from interfaces.http.exam_controller import create_exam_router
from tests.test_authoring_transaction import World, CARLA, make_plan
from tests.test_authoring_backend import BackendWorld
from tests.test_exam_script_integration import (Archive, Algorithms, Capture,
    with_collision_blueprint, freeze_safety_fixture)
from application.runtime.exam_runtime import ExamRuntime, validate_exam_plan
from application.runtime.mutation_gate import MutationGate
import math


class Attribute:
    id = "role_name"
    type = "String"
    is_modifiable = True
    recommended_values = []
    def __str__(self): return "default-native-role"


class Blueprint:
    id = "vehicle.tesla.model3"
    tags = ["vehicle", "", "tesla", "vehicle"]
    def __iter__(self): return iter([Attribute()])
    def has_attribute(self, key): return key == "role_name"
    def set_attribute(self, key, value): setattr(self, key, value)


class Library:
    def __iter__(self): return iter([Blueprint()])
    def find(self, key):
        assert key == Blueprint.id
        return Blueprint()


def fixture():
    world = World(make_plan())
    world.get_blueprint_library = Library
    world.get_map = lambda: NS(name="/Game/Carla/Maps/Town10HD_Opt", to_opendrive=lambda: "fixture-road",
        get_spawn_points=lambda: [NS(location=NS(x=1., y=-2., z=.5), rotation=NS(yaw=-30.))])
    source = capture_native_source(world, "1.0.0")
    document = deepcopy(world.plan["document"])
    document["road"] = {"source": "carla-map", "mapName": "Town10HD_Opt", "roadMu": .4}
    document["environment"]["nativeWeather"]["parameters"] = deepcopy(source["weather"])
    for actor in document["actors"]:
        actor.pop("dynamicsProfile", None)
    plan = build_official_scene_plan("official-fixture", "official-fixture-v1", document, source)
    world.ego.attributes["role_name"] = role_name(plan, "ego")
    return world, plan, source


def transaction(world, plan):
    guard = lambda: None
    return AuthoringTransaction(plan, world=world, carla=CARLA, guard=guard,
        scheduler=ActorScheduler(guard, CARLA), clock=NS(advance=world.advance), native_version="1.0.0")


def test_native_source_has_complete_metadata_exact_digest_and_readonly_spawn_positions():
    world, plan, source = fixture()
    assert world.writes == []
    assert source["spawnPoints"] == [{"index": 0, "poseENU": {"x": 1., "y": 2., "z": .5, "yawDeg": 30.}}]
    assert source["blueprints"][0]["attributes"][0]["value"] == "default-native-role"
    assert source["blueprints"][0]["tags"] == Blueprint.tags
    assert official_hash(source["blueprints"]) == source["blueprintsSha256"]
    assert validate_official_scene_plan(plan) == plan
    assert verify_official_source(plan, world, "1.0.0") == source


def test_editor_native_source_rechecks_whole_directory_including_spawn_positions_without_rewriting_legacy():
    world,legacy,source=fixture();document=deepcopy(legacy['document'])
    document['provenance']={'source':EDITOR_SOURCE,'sourceSha256':official_hash(source)}
    for actor in document['actors']:
        digest=official_actor_manifest(actor,source)['manifestSha256']
        actor.update(assetId='carla-native-'+digest,assetVersion=1,assetDigest=digest)
    plan=build_editor_official_scene_plan('editor-scene','editor-version',document,source)
    assert verify_official_source(plan,world,'1.0.0')==source
    changed=deepcopy(source);changed['spawnPoints'][0]['poseENU']['x']+=1.
    with patch('application.runtime.official_native_source.capture_native_source',return_value=changed):
        with pytest.raises(ValueError,match='complete native source drift'):
            verify_official_source(plan,world,'1.0.0')
        # An old sealed contract keeps its historical interpretation and bytes.
        before=deepcopy(legacy)
        assert verify_official_source(legacy,world,'1.0.0')==changed
        assert legacy==before
    assert world.writes==[]


@pytest.mark.parametrize("alteration", ["inventory-digest", "extra", "duplicate", "physics-profile", "asset-digest", "weather", "mu-segments", "accepted"])
def test_official_contract_rejects_tampered_inventory_custom_physics_and_fabricated_acceptance(alteration):
    world, plan, source = fixture()
    if alteration == "inventory-digest":
        source["blueprints"][0]["attributes"][0]["value"] = "tampered"
        with pytest.raises(ValueError): validate_native_source(source)
        return
    if alteration == "extra": plan["nativeSource"]["qualityReviewed"] = True
    elif alteration == "duplicate": plan["nativeSource"]["spawnPoints"] *= 2
    elif alteration == "physics-profile": plan["document"]["actors"][0]["dynamicsProfile"] = {"resourceId": "bad", "resourceVersion": 1}
    elif alteration == "asset-digest": plan["document"]["actors"][0]["assetDigest"] = "1" * 64
    elif alteration == "weather": plan["document"]["environment"]["nativeWeather"]["parameters"]["wetness"] += 1
    elif alteration == "mu-segments": plan["document"]["road"]["segments"] = [{"roadId": "1", "startM": 0., "endM": 10., "roadMu": .2}]
    elif alteration == "accepted": plan["productionAccepted"] = True
    plan["documentSha256"] = official_hash(plan["document"])
    with pytest.raises(ValueError): validate_official_scene_plan(plan)
    assert world.writes == []


def test_official_transaction_reads_native_physics_and_never_writes_weather_physics_or_mu():
    world, plan, _ = fixture()
    before = deepcopy(world.ego.store)
    tx = transaction(world, plan)
    prepared = tx.prepare(world.ego)
    assert prepared["schemaVersion"] == "aw-hil.official-scene-preparation/1"
    receipt = prepared["dynamicsReceipts"]["ego"]
    assert receipt["physicsWritten"] is False and receipt["roadFrictionWritten"] is False
    assert receipt["physicsSha256"] == official_hash(receipt["physics"])
    assert prepared["officialSource"]["roadMu"] == {"requested": .4, "status": "unavailable", "applied": False}
    assert prepared["actors"][0]["officialManifestSha256"] == plan["actors"][0]["manifestSha256"]
    assert "sourceSha256" not in prepared["actors"][0]
    closed = tx.close()
    assert closed["restored"] and closed["dynamicsRestored"]["ego"]["defaultsRetained"]
    assert not any(write[0] in {"physics", "weather"} for write in world.writes)
    assert world.registry == {} and before.mass == receipt["physics"]["mass"]


def test_frozen_source_drift_is_rejected_before_any_native_transaction_write():
    world, plan, _ = fixture()
    tx = transaction(world, plan)
    world.weather.wetness += 1
    with pytest.raises(ValueError, match="source drift"):
        tx.prepare(world.ego)
    assert world.writes == []


def test_external_physics_change_is_not_silently_overwritten_or_claimed_restored():
    world, plan, _ = fixture()
    tx = transaction(world, plan)
    tx.prepare(world.ego)
    world.ego.store.mass += 1
    closed = tx.close()
    assert not closed["restored"] and "native-defaults-changed-ego" in closed["errors"]
    assert not any(write[0] in {"physics", "weather"} for write in world.writes)


def test_confirmed_native_wheel_motion_is_evidence_but_not_a_changed_physics_configuration():
    world, plan, _ = fixture()
    for wheel in world.ego.store.wheels:
        wheel.old_location = NS(x=0., y=0., z=0.)
        wheel.velocity = NS(x=0., y=0., z=0.)
    tx = transaction(world, plan)
    prepared = tx.prepare(world.ego)
    receipt = prepared["dynamicsReceipts"]["ego"]
    assert receipt["fullNativePhysics"]["wheels"][0]["old_location"] == {"x": 0., "y": 0., "z": 0.}
    assert "old_location" not in receipt["physics"]["wheels"][0]
    for wheel in world.ego.store.wheels:
        wheel.old_location.x = 1.
        wheel.velocity.y = 2.
    assert tx.close()["restored"]


def test_native_settling_uses_observed_speed_three_consecutive_frames_before_ready():
    world, plan, _ = fixture()
    advance = world.advance
    count = 0
    def native_advance(frame, elapsed):
        nonlocal count
        count += 1
        snapshot = advance(frame, elapsed)
        # Explicit native-interface fixture for initial gravity/ground contact.
        if count <= 4: world.ego.velocity.z = -.2
        return snapshot
    world.advance = native_advance
    tx = transaction(world, plan)
    prepared = tx.prepare(world.ego)
    steps = [step for step in prepared["preparationSteps"] if step["phase"]=="native-defaults-braked-settling"]
    assert [step["withinStopTolerance"] for step in steps] == [False, False, False, True, True, True]
    assert steps[-1]["consecutiveStableFrames"] == 3
    assert all(step["formalExamFrame"] is False for step in steps)
    assert tx.close()["restored"]


def test_native_source_endpoint_requires_deployment_identity_and_performs_no_start_or_tick():
    calls = []
    app = FastAPI()
    def factory():
        calls.append("factory")
        return NS(native_source=lambda: {"native": "source"})
    app.include_router(create_exam_router(factory, execution_key="fixture-key", enabled=True))
    with TestClient(app) as client:
        assert client.get("/api/engine/exam/native-source").status_code == 401
        assert client.get("/api/engine/exam/native-source", headers={"x-aistar-execution-key": "wrong"}).status_code == 401
        assert calls == []
        response = client.get("/api/engine/exam/native-source", headers={"x-aistar-execution-key": "fixture-key"})
        assert response.status_code == 200 and response.json() == {"native": "source"}
        assert calls == ["factory"]


def test_official_exam_uses_one_native_spawn_clock_and_preserves_defaults_through_cleanup():
    _, official, _ = fixture()
    native = official["nativeSource"]
    value = {"contractVersion": "aw-hil.exam-run/1", "runId": "official-fixture-run", "taskId": "task-fixture",
        "mode": "single", "frameCount": 2, "sensorConfig": {}, "evaluation": {},
        "evaluationSensors":{"collision":{"contractVersion":"aw-hil.evaluation-sensor-binding/1","source":"carla-native-event",
            "blueprintId":"sensor.other.collision","binding":"per-tested-vehicle","algorithmInput":False}},
        "objects": [{"id": "control-fixture", "type": "control", "version": "1", "deadlineMs": 100.,
            "configurationHash": "1" * 64, "selectedInputs": [
                {"inputId": "ego_state", "frequencyHz": 20., "required": True},
                {"inputId": "target_speed", "frequencyHz": 20., "required": True}]}],
        "scenario": {"versionId": official["scenarioVersionId"], "authoringPlan": official, "script": None,
            "map": native["mapName"], "mapSha256": native["opendriveSha256"], "targetSpeedMps": 0.,
            "route": [{"x": 1., "y": 2., "z": .5}], "actors": [
                {"id": a["id"], "kind": a["kind"], "role": a["role"], "blueprint": a["blueprintId"],
                 "poseENU": {"x": a["pose"]["x"], "y": a["pose"]["y"], "z": a["pose"]["z"],
                             "yawRad": math.radians(a["pose"]["yawDeg"])}} for a in official["document"]["actors"]]}}
    value = freeze_safety_fixture(value)
    assert validate_exam_plan(value) == value
    world = BackendWorld(official, 123)
    world.get_blueprint_library = Library
    with_collision_blueprint(world)
    world.get_map = lambda: NS(name=native["mapName"], to_opendrive=lambda: "fixture-road", get_spawn_points=lambda: [])
    carla = NS(**vars(CARLA))
    carla.WorldSettings = lambda: NS()
    carla.Rotation = lambda yaw=0., pitch=0., roll=0.: NS(yaw=yaw, pitch=pitch, roll=roll)
    archive = Archive()
    runtime = ExamRuntime(world, carla, MutationGate(lambda: world.id), Algorithms(), archive, native_version="1.0.0")
    with patch("application.runtime.exam_runtime.NativeFrameCapture", Capture):
        runtime.start(value)
        result = runtime.wait(5)
    assert result["status"] == "completed", result
    assert result["cleanup"]["confirmed"] and len(archive.frames) == 2
    assert world.spawn_count == 1 and world.registry == {}
    assert not any(write[0] in {"physics", "weather"} for write in world.writes)
    assert result["authoringPreparation"]["officialSource"]["nativeDefaults"]
    assert result["authoringCleanup"]["dynamicsRestored"]["ego"]["defaultsRetained"]
