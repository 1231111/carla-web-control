"""Native-scene parameter execution against explicit native-interface fixtures."""
from copy import deepcopy
import math
from types import SimpleNamespace as NS
from unittest.mock import patch

import pytest

from application.runtime.authoring_transaction import AuthoringTransaction, role_name
from application.runtime.execution_kernel import ExecutionError, ExecutionNotApplied
from application.runtime.official_scene_contract import (
    DYNAMICS_PLAN_SCHEMA, EDITOR_SOURCE, build_editor_official_scene_plan,
    dynamics_config_hash, official_actor_manifest, official_hash)
from tests.test_official_native_source import fixture, transaction
from tests.test_official_native_source import Library
from tests.test_authoring_transaction import CARLA
from tests.test_authoring_backend import BackendWorld
from tests.test_exam_script_integration import (
    Archive, Algorithms, Capture, plan as exam_fixture, freeze_safety_fixture, with_collision_blueprint)
from application.runtime.exam_runtime import ExamRuntime, validate_exam_plan
from application.runtime.mutation_gate import MutationGate


def native_dynamics_fixture():
    world, legacy, source = fixture()
    document = deepcopy(legacy["document"])
    document["provenance"] = {"source": EDITOR_SOURCE, "sourceSha256": official_hash(source)}
    for actor in document["actors"]:
        digest = official_actor_manifest(actor, source)["manifestSha256"]
        actor.update(assetId="carla-native-" + digest, assetVersion=1, assetDigest=digest)
    document["actors"][0]["dynamicsProfile"] = {
        "resourceId": "scene-dynamics", "resourceVersion": 1, "resourceType": "vehicle"}
    config = {"model": "tesla-model3", "nativePhysics": {
        "schemaVersion": "aw-hil.native-dynamics/2", "blueprintId": "vehicle.tesla.model3",
        "targetCarlaVersion": "1.0", "source": "接口执行测试，非物理标定",
        "params": {"massKg": 1750., "wheels": [{"position": "FL", "frictionMultiplier": .7}]}}}
    plan = build_editor_official_scene_plan("native-dynamics-scene", "native-dynamics-version", document, source,
        dynamics=[{"resourceId": "scene-dynamics", "resourceVersion": 1,
                   "configSha256": dynamics_config_hash(config), "config": config}])
    world.plan = plan
    world.ego.attributes["role_name"] = role_name(plan, "ego")
    return world, plan


def test_native_editor_applies_selected_parameters_without_implicit_road_mu_and_restores():
    world, plan = native_dynamics_fixture()
    before = deepcopy(world.ego.store)
    original = deepcopy(plan)
    tx = transaction(world, plan)
    prepared = tx.prepare(world.ego)
    try:
        assert plan["schemaVersion"] == DYNAMICS_PLAN_SCHEMA and plan == original
        assert world.ego.store.mass == 1750.
        assert world.ego.store.wheels[0].friction_force_multiplier == .7
        assert world.ego.store.wheels[1].friction_force_multiplier == before.wheels[1].friction_force_multiplier
        receipt = prepared["dynamicsReceipts"]["ego"]
        assert receipt["resourceId"] == "scene-dynamics" and receipt["resourceVersion"] == 1
        assert receipt["physicsWritten"] is True and receipt["roadFrictionWritten"] is False
        assert receipt["readbackParams"]["massKg"] == 1750.
        assert len(receipt["preparationFrames"]) >= 2
        assert prepared["roadMuEquivalence"] == {} and prepared["officialSource"]["nativeDefaults"] is False
        assert prepared["officialSource"]["roadMu"]["applied"] is False
    finally:
        closed = tx.close()
    assert closed["restored"] and closed["dynamicsRestored"]["ego"]["state"] == "restored", closed
    assert closed["dynamicsRestored"]["ego"]["fullPhysicsReadbackMatched"] is True
    assert tx.dynamics["ego"].original.mass == before.mass
    assert world.registry == {}
    assert any(kind == "physics" for kind, *_ in world.writes)


def test_native_editor_invalid_frozen_parameter_fails_before_creating_or_writing_actors():
    world, plan = native_dynamics_fixture()
    plan["dynamics"][0]["config"]["nativePhysics"]["params"]["inventedSetting"] = 1.
    plan["dynamics"][0]["configSha256"] = dynamics_config_hash(plan["dynamics"][0]["config"])
    with pytest.raises(ExecutionError) as caught:
        transaction(world, plan)
    assert caught.value.code == "invalid_dynamics_resource"
    assert world.writes == []


def test_native_editor_source_drift_still_prevents_parameter_writes():
    world, plan = native_dynamics_fixture()
    tx = transaction(world, plan)
    world.weather.wetness += 1.
    with pytest.raises(ValueError, match="source drift"):
        tx.prepare(world.ego)
    assert world.writes == []


def test_native_editor_runtime_drift_is_rejected_and_guarded_restore_remains_possible():
    world, plan = native_dynamics_fixture()
    tx = transaction(world, plan)
    tx.prepare(world.ego)
    world.ego.store.mass += 5.
    with pytest.raises(ExecutionNotApplied) as caught:
        tx.dynamics["ego"].verify(world.ego)
    assert caught.value.code == "dynamics_drift"
    closed = tx.close()
    assert closed["restored"] and closed["dynamicsRestored"]["ego"]["driftDetected"] is True


def test_native_editor_corrupt_profile_digest_is_rejected_without_writes():
    world, plan = native_dynamics_fixture()
    plan["dynamics"][0]["config"]["nativePhysics"]["params"]["massKg"] += 1.
    with pytest.raises(ValueError, match="native_dynamics_digest"):
        transaction(world, plan)
    assert world.writes == []


def test_second_vehicle_prewrite_failure_rolls_back_first_vehicle_without_claiming_application():
    world, base = native_dynamics_fixture()
    document = deepcopy(base["document"])
    npc = deepcopy(document["actors"][0])
    npc.update(id="npc", role="traffic", pose={**npc["pose"], "x": 20.},
               dynamicsProfile={"resourceId": "missing-native-field", "resourceVersion": 1, "resourceType": "vehicle"})
    document["actors"].append(npc)
    resource = deepcopy(base["dynamics"][0])
    resource["resourceId"] = "missing-native-field"
    resource["config"]["nativePhysics"]["params"] = {"dragAreaM2": 2.4}
    resource["configSha256"] = dynamics_config_hash(resource["config"])
    plan = build_editor_official_scene_plan(base["scenarioId"], base["scenarioVersionId"], document,
        base["nativeSource"], dynamics=[*base["dynamics"], resource])
    world.plan = plan
    world.ego.attributes["role_name"] = role_name(plan, "ego")
    original = deepcopy(world.ego.store)
    tx = transaction(world, plan)
    with pytest.raises(ExecutionError) as caught:
        tx.prepare(world.ego)
    assert caught.value.code == "dynamics_field_unavailable"
    assert world.ego.store.mass == 1750. and tx.dynamics["npc"].attempted is False
    closed = tx.close()
    assert closed["restored"] and closed["unknownNativeWrite"] is False, closed
    assert closed["dynamicsRestored"]["ego"]["state"] == "rolled-back"
    assert closed["dynamicsRestored"]["ego"]["fullPhysicsReadbackMatched"] is True
    assert world.ego.store.mass == original.mass and world.registry == {}
    assert [row for row in world.writes if row[0] == "physics"] == [("physics", 7), ("physics", 7)]


@pytest.mark.parametrize("failure", ["setter", "readback"])
def test_unconfirmed_native_write_does_not_retry_or_claim_restore(failure):
    world, plan = native_dynamics_fixture()
    tx = transaction(world, plan)
    if failure == "setter":
        world.fail_physics = True
    else:
        def ignore_physics(value):
            world.writes.append(("physics", world.ego.id))
        world.ego.apply_physics_control = ignore_physics
    with pytest.raises((RuntimeError, ExecutionError)) as caught:
        tx.prepare(world.ego)
    if failure == "readback":
        assert caught.value.code == "dynamics_readback_failed"
    closed = tx.close()
    assert closed["restored"] is False and closed["unknownNativeWrite"] is True
    assert "unknown-native-write" in closed["errors"] and closed["dynamicsRestored"] == {}
    assert [row for row in world.writes if row[0] == "physics"] == [("physics", 7)]
    assert world.registry == {}


def test_formal_native_dynamics_run_archives_application_frames_and_confirmed_restore():
    source_world, authored = native_dynamics_fixture()
    value = exam_fixture()
    native = authored["nativeSource"]
    value["scenario"] = {"versionId": authored["scenarioVersionId"], "authoringPlan": authored,
        "script": None, "map": native["mapName"], "mapSha256": native["opendriveSha256"],
        "targetSpeedMps": 0., "route": [{"x": 1., "y": 2., "z": .5}], "actors": [
            {"id": actor["id"], "kind": actor["kind"], "role": actor["role"],
             "blueprint": actor["blueprintId"], "poseENU": {
                 "x": actor["pose"]["x"], "y": actor["pose"]["y"], "z": actor["pose"]["z"],
                 "yawRad": math.radians(actor["pose"]["yawDeg"])}}
            for actor in authored["document"]["actors"]]}
    value = freeze_safety_fixture(value)
    assert validate_exam_plan(value) == value
    world = BackendWorld(authored, 123)
    world.get_blueprint_library = Library
    world.get_map = source_world.get_map
    with_collision_blueprint(world)
    carla = NS(**vars(CARLA))
    carla.WorldSettings = lambda: NS()
    carla.Rotation = lambda yaw=0., pitch=0., roll=0.: NS(yaw=yaw, pitch=pitch, roll=roll)
    archive = Archive()
    observed = []

    class PhysicsCapture(Capture):
        def collect(self, *args, **kwargs):
            observed.append((self.ego.store.mass, self.ego.store.wheels[0].friction_force_multiplier))
            return super().collect(*args, **kwargs)

    runtime = ExamRuntime(world, carla, MutationGate(lambda: world.id), Algorithms(), archive,
                          native_version="1.0.0")
    with patch("application.runtime.exam_runtime.NativeFrameCapture", PhysicsCapture):
        runtime.start(value)
        result = runtime.wait(5)
    assert result["status"] == "completed", result
    assert len(archive.frames) == 2 and observed == [(1750., .7), (1750., .7)]
    preparation = result["authoringPreparation"]
    assert preparation["officialSource"]["schemaVersion"] == DYNAMICS_PLAN_SCHEMA
    assert preparation["dynamicsReceipts"]["ego"]["readbackParams"]["massKg"] == 1750.
    assert preparation["dynamicsReceipts"]["ego"]["configurationSource"] == "frozen-native-dynamics"
    cleanup = result["authoringCleanup"]
    assert cleanup["restored"] and cleanup["dynamicsRestored"]["ego"]["fullPhysicsReadbackMatched"]
    assert archive.result["authoringPreparation"] == preparation
    assert archive.result["authoringCleanup"] == cleanup
    assert archive.execution["frozen"] == value
    assert archive.released and result["cleanup"]["confirmed"]
    assert world.registry == {} and world.spawn_count == 1
