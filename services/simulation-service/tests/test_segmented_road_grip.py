"""Same-clock native-interface substitutes; no contact or physical accuracy claim."""
from copy import deepcopy
from hashlib import sha256
import math
from types import SimpleNamespace as NS
import xml.etree.ElementTree as ET
from pathlib import Path
import json

import pytest

from application.runtime.actor_scheduler import ActorScheduler
from application.runtime.authoring_run_contract_v1 import SEGMENTED_AUTHORING_SUPPORT, plan_hash
from application.runtime.authoring_road_material_binding import build_road_material_index
from application.runtime.authoring_transaction import AuthoringTransaction
from application.runtime.execution_kernel import ExecutionError
from application.runtime.segmented_road_grip import select
from tests.test_authoring_transaction import make_plan, utf8_hash, World, CARLA

RAW = b'<OpenDRIVE><header revMajor="1" revMinor="6"/><road id="1" length="40" junction="-1"><planView><geometry s="0" x="0" y="0" hdg="0" length="40"><line/></geometry></planView><lanes><laneSection s="0"><center><lane id="0" type="none"/></center><right><lane id="-1" type="driving"><width sOffset="0" a="3.5" b="0" c="0" d="0"/><material sOffset="0" friction="0.4"/><material sOffset="10" friction="0.2"/><material sOffset="20" friction="0.6"/><material sOffset="25" friction="0.4"/></lane></right></laneSection></lanes></road></OpenDRIVE>'


def plan_fixture(*, x=10., yaw=0., family="1.0"):
    plan = make_plan()
    road = plan["document"]["road"]
    road.update(sourceFileId=sha256(RAW).hexdigest(), fileSha256=sha256(RAW).hexdigest(), segments=[
        {"roadId": "1", "startM": 10., "endM": 20., "roadMu": .2},
        {"roadId": "1", "startM": 20., "endM": 25., "roadMu": .6}])
    plan["document"]["actors"][0]["pose"].update(x=x, yawDeg=yaw)
    plan["document"]["environment"]["nativeWeather"]["targetCarlaVersion"] = family
    plan["dynamics"][0]["config"]["nativePhysics"]["targetCarlaVersion"] = family
    plan["dynamics"][0]["configSha256"] = plan_hash(plan["dynamics"][0]["config"])
    plan["assets"][0]["engineAssetBinding"]["targetCarlaVersion"] = family
    plan["documentSha256"] = utf8_hash(plan["document"])
    plan["road"] = {key: deepcopy(road[key]) for key in ("source", "sourceFileId", "fileSha256", "roadMu", "segments")}
    plan["road"].update(bytes=len(RAW), semanticSha256=sha256(ET.canonicalize(RAW.decode(), strip_text=True).encode()).hexdigest())
    plan["roadMaterialIndex"] = build_road_material_index(RAW, road)
    plan["support"] = deepcopy(SEGMENTED_AUTHORING_SUPPORT)
    return plan


def rig(*, x=10., yaw=0., family="1.0", segmented=True):
    plan = plan_fixture(x=x, yaw=yaw, family=family)
    if not segmented:
        from application.runtime.authoring_run_contract_v1 import AUTHORING_SUPPORT
        plan["document"]["road"]["segments"] = []
        plan["road"]["segments"] = []
        plan.pop("roadMaterialIndex")
        plan["support"] = AUTHORING_SUPPORT
        plan["documentSha256"] = utf8_hash(plan["document"])
    world = World(plan)
    owner = {"valid": True}
    def guard():
        if not owner["valid"]: raise RuntimeError("isolated owner revoked")
    sdk = NS(**vars(CARLA), LaneType=NS(Driving="Driving"))
    def waypoint(location, **kwargs):
        assert kwargs == {"project_to_road": False, "lane_type": "Driving"}
        return NS(road_id=1, section_id=0, lane_id=-1, s=location.x, lane_type="Driving", is_junction=False)
    road_map = NS(get_waypoint=waypoint)
    world.get_map = lambda: road_map
    actor = world.ego
    native_read = actor.get_physics_control
    def physics():
        value = native_read()
        angle = math.radians(actor.pose.rotation.yaw)
        for index, wheel in enumerate(value.wheels):
            local_x, local_y = (1.4 if index < 2 else -1.4), (-.8 if index % 2 == 0 else .8)
            center = NS(x=actor.pose.location.x+local_x*math.cos(angle)-local_y*math.sin(angle),
                        y=actor.pose.location.y+local_x*math.sin(angle)+local_y*math.cos(angle), z=actor.pose.location.z+.35)
            if family == "1.0":
                wheel.location = center
            else:
                wheel.position = NS(**{key: getattr(center, key)*100. for key in "xyz"})
                if hasattr(wheel, "location"): del wheel.location
        return value
    actor.get_physics_control = physics
    transaction = AuthoringTransaction(plan, world=world, carla=sdk, guard=guard, scheduler=ActorScheduler(guard, sdk),
        clock=NS(advance=world.advance), native_version=family)
    return transaction, world, owner, road_map


def step(transaction, world):
    before = world.frame
    transaction.actions(world.get_snapshot(), transaction._step+1)
    assert world.frame == before
    snapshot = world.advance(world.frame, world.elapsed)
    result = transaction.observe(snapshot)
    assert world.frame == before+1
    return result


def test_half_open_boundary_adjacency_base_and_invalid_lane():
    index = plan_fixture()["roadMaterialIndex"]
    for station, segment, mu in [(0., None, .4), (9.999, None, .4), (10., 0, .2), (19.999, 0, .2), (20., 1, .6), (25., None, .4)]:
        row = select(index, {"roadId": "1", "sectionId": 0, "laneId": -1, "sM": station})
        assert (row["segmentIndex"], row["roadMu"]) == (segment, mu)
    for fields in [dict(sM=40.), dict(sM=-1.), dict(laneId=1), dict(sectionId=1), dict(roadId="2")]:
        with pytest.raises(ExecutionError): select(index, {"roadId": "1", "sectionId": 0, "laneId": -1, "sM": 12., **fields})


@pytest.mark.parametrize("family", ["1.0", "0.9.16"])
@pytest.mark.parametrize("yaw,expected", [(0., [.2, .2, .4, .4]), (180., [.4, .4, .2, .2])])
def test_each_wheel_straddles_road_boundary_and_reverse_s_is_not_reversed(family, yaw, expected):
    tx, world, _, _ = rig(yaw=yaw, family=family)
    prepared = tx.prepare(world.ego)
    proof = prepared["roadGripFrame"]
    assert [row["requestedMu"] for row in proof["actors"][0]["wheels"]] == expected
    assert [row["readbackMultiplier"] for row in proof["actors"][0]["wheels"]] == [mu/.8 for mu in expected]
    assert proof["physicalContactVerified"] is False
    assert prepared["dynamicsReceipts"]["ego"]["resourceSha256"] == tx.plan["dynamics"][0]["configSha256"]
    assert tx.close()["restored"] is True


def test_business_transition_has_one_tick_and_reuses_fixed_baseline_not_previous_target():
    tx, world, _, _ = rig(x=8.)
    tx.prepare(world.ego)
    world.ego.velocity = NS(x=10., y=0., z=0.)
    original = deepcopy(tx.dynamics["ego"]._original_params)
    first = step(tx, world)["roadGripFrame"]
    second = step(tx, world)["roadGripFrame"]
    third = step(tx, world)["roadGripFrame"]
    assert first["actors"][0]["wheels"][0]["targetMultiplier"] == .5
    assert second["actors"][0]["wheels"][0]["targetMultiplier"] == .5
    row = third["actors"][0]["wheels"][0]
    assert row["targetMultiplier"] == .25
    assert row["baselineMultiplier"] == 1.
    assert row["previousTargetMultiplier"] == .5
    assert third["actors"][0]["inputClock"]["frame"] + 1 == third["frame"]
    assert tx.dynamics["ego"]._original_params == original
    assert world.ego.store.untouched == 42
    assert tx.close()["restored"] is True


def test_initial_speed_confirmation_crossing_different_mu_rejects_without_repreparing():
    tx, world, _, _ = rig(x=8.59)
    tx.specs["ego"]["speedMps"] = 1.
    with pytest.raises(ExecutionError, match="准备期间跨过"):
        tx.prepare(world.ego)
    assert tx._ready is False
    assert len([row for row in world.writes if row[0] == "physics"]) == 1
    assert tx.close()["restored"] is True


def test_offroad_junction_and_foreign_tick_do_not_write_a_fallback_mu():
    for failure in ("offroad", "junction", "clock"):
        tx, world, _, road_map = rig()
        tx.prepare(world.ego)
        count = len([row for row in world.writes if row[0] == "physics"])
        original = road_map.get_waypoint
        if failure == "offroad": road_map.get_waypoint = lambda *args, **kwargs: None
        elif failure == "junction":
            def lookup(*args, **kwargs):
                result = original(*args, **kwargs); result.is_junction = True; return result
            road_map.get_waypoint = lookup
        else:
            def lookup(*args, **kwargs):
                world.frame += 1; return original(*args, **kwargs)
            road_map.get_waypoint = lookup
        with pytest.raises(ExecutionError): tx.actions(world.get_snapshot(), 1)
        assert len([row for row in world.writes if row[0] == "physics"]) == count


def test_drift_refuses_new_step_but_restores_original_configuration():
    tx, world, _, _ = rig()
    tx.prepare(world.ego)
    world.ego.store.wheels[0].friction_force_multiplier = .99
    with pytest.raises(ExecutionError, match="drift"): tx.actions(world.get_snapshot(), 1)
    assert tx.close()["restored"] is True
    assert world.ego.store.wheels[0].friction_force_multiplier == 1.


def test_unknown_dynamic_write_retains_custody_and_never_repeats_apply_or_cleanup():
    tx, world, _, _ = rig(x=8.)
    tx.prepare(world.ego)
    world.ego.pose.location.x = 11.
    world.fail_physics = True
    with pytest.raises(RuntimeError): tx.actions(world.get_snapshot(), 1)
    assert tx.custody()["unknownNativeWrite"] is True
    count = len([row for row in world.writes if row[0] == "physics"])
    with pytest.raises(ExecutionError): tx.actions(world.get_snapshot(), 1)
    closed = tx.close()
    assert closed["restored"] is False and closed["unknownNativeWrite"] is True
    assert len([row for row in world.writes if row[0] == "physics"]) == count


@pytest.mark.parametrize("family", ["1.0", "0.9.16"])
def test_moving_world_wheel_centers_do_not_corrupt_full_configuration_restore(family):
    tx, world, _, _ = rig(family=family, segmented=False)
    tx.prepare(world.ego)
    world.ego.velocity = NS(x=5., y=0., z=0.)
    step(tx, world)
    assert world.ego.pose.location.x != 10.
    assert tx.close()["restored"] is True
    assert world.ego.store.mass == 1500.
    assert world.ego.store.untouched == 42


def test_negative_matrix_evidence_is_explicit_and_non_authorizing():
    cases = []
    for name, mutate in (("offroad", lambda road: setattr(road, "get_waypoint", lambda *args, **kwargs: None)),
                         ("junction", lambda road: setattr(road, "get_waypoint", lambda *args, **kwargs: NS(
                             road_id=1, section_id=0, lane_id=-1, s=5., lane_type="Driving", is_junction=True))),
                         ("foreign-tick", lambda road: setattr(road, "get_waypoint", lambda *args, **kwargs: NS(
                             road_id=1, section_id=0, lane_id=-1, s=5., lane_type="Driving", is_junction=False)))):
        tx, world, _, road = rig()
        tx.prepare(world.ego)
        if name == "foreign-tick":
            old = road.get_waypoint
            road.get_waypoint = lambda *args, **kwargs: (setattr(world, "frame", world.frame + 1) or old(*args, **kwargs))
        else:
            mutate(road)
        try:
            tx.actions(world.get_snapshot(), 1)
        except BaseException as error:
            cases.append({"name": name, "status": type(error).__name__, "error": str(error), "physicsWrites": [
                row for row in world.writes if row[0] == "physics"], "productionAccepted": False})
        else:
            pytest.fail(name + " unexpectedly accepted")
    tx, world, _, _ = rig(); tx.prepare(world.ego); world.ego.store.wheels[0].friction_force_multiplier = .99
    try: tx.actions(world.get_snapshot(), 1)
    except BaseException as error: cases.append({"name": "dynamics-drift", "status": type(error).__name__, "error": str(error), "productionAccepted": False})
    tx, world, _, _ = rig(x=8.); tx.prepare(world.ego); world.ego.pose.location.x=11.; world.fail_physics = True
    try: tx.actions(world.get_snapshot(), 1)
    except BaseException as error: cases.append({"name": "unknown-physics-write", "status": type(error).__name__, "error": str(error), "custodyRetained": tx.custody()["unknownNativeWrite"], "productionAccepted": False})
    assert {case["name"] for case in cases} == {"offroad", "junction", "foreign-tick", "dynamics-drift", "unknown-physics-write"}
    assert cases[-1]["custodyRetained"] is True
    path = Path(__file__).resolve().parents[3] / "modules/scene-editor/docs/evidence/production-completion/stage4/segmented-road-negative-cases.json"
    path.parent.mkdir(parents=True, exist_ok=True); path.write_text(json.dumps({"cases": cases, "productionAccepted": False}, sort_keys=True, indent=2), encoding="utf-8")
