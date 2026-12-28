"""Native-interface fixtures: real driving/control semantics, never CARLA evidence."""
from copy import deepcopy
from types import SimpleNamespace as NS

import pytest

from application.runtime.authoring_run_contract_v2 import SCRIPT_AUTHORING_SUPPORT
from application.runtime.execution_kernel import ExecutionError
from tests.test_authoring_transaction import make_plan, setup, utf8_hash
from tests.test_native_lane_change import Waypoint,CARLA as LANE_CARLA
from tests.test_authoring_transaction import Actor,pose,CARLA as BASE_CARLA
from hashlib import sha256


def scripted_plan():
    plan = make_plan(vehicle=True)
    doc = plan["document"]
    for actor in doc["actors"]:
        actor.update(assetDigest="2" * 64, evaluationRefs=["overtake"])
    doc["script"] = {"schemaVersion": "aw-hil.scene-script/1", "template": "overtaking",
        "stopLines": [], "events": [{"id": "lane", "name": "Native lane change", "actorId": "npc",
            "trigger": {"type": "time", "value": 0, "comparison": "at-least"},
            "action": {"type": "change-lane", "speedMps": 2, "accelerationMps2": 1,
                       "targetLane": {"roadId": "7", "laneId": -2}}, "durationS": 4}],
        "evaluations": [{"id": "overtake", "metric": "overtaking-time", "actorId": "ego", "targetId": "npc",
            "comparison": "at-most", "threshold": 5, "required": True,
            "overtaking": {"triggerDistanceM": 25, "earliestLaneChangeS": 0,
                "targetLane": {"roadId": "7", "laneId": -2}, "maxAccelerationMps2": 2, "completionGapM": 8}}]}
    plan.update(schemaVersion="aw-hil.authoring-plan/2", support=deepcopy(SCRIPT_AUTHORING_SUPPORT),
                documentSha256=utf8_hash(doc), scriptSha256=utf8_hash(doc["script"]))
    return plan


def test_lane_change_is_admitted_without_any_native_write():
    tx, world, _ = setup(scripted_plan(), baseline=lambda *args: NS(step=lambda *a: None))
    assert tx.plan["schemaVersion"] == "aw-hil.authoring-plan/2"
    assert world.writes == []


def test_lane_control_dispatch_and_native_confirmation_emit_versioned_run_evidence():
    issued=[]
    def baseline(world,actor,spec):
        def step(snapshot,speed,target):
            issued.append((snapshot.frame,speed,target))
            # Native waypoint projection is the same longitudinal coordinate;
            # update the fixture lane-centre sample as the vehicle advances.
            for point in (source,target_lane):
                point.transform.location.x=actor.pose.location.x
            return NS(throttle=.2,brake=0.,steer=.1,hand_brake=False,reverse=False)
        return NS(step=step)
    tx,world,_=setup(scripted_plan(),baseline=baseline)
    tx.run_id="run-fixture";tx._script_evidence.run_id="run-fixture"
    for name in ("LaneType","LaneChange"):setattr(tx.carla,name,getattr(LANE_CARLA,name))
    source,target_lane=Waypoint(-1,-2.),Waypoint(-2,1.5)
    source.right=target_lane;target_lane.left=source
    world.get_map=lambda:NS(get_waypoint=lambda location,**kw:source if location.y<-.25 else target_lane)
    tx.prepare(world.ego)
    first_frame=world.frame
    actions=tx.actions(world.get_snapshot(),1)
    assert len(actions)==1 and issued[-1][2]["y"]==1.5
    assert issued[-1][1]<=1.05  # speed ramp honours frozen acceleration.
    tx.scheduler.dispatch((),actions)
    snapshot=world.advance(world.frame,world.elapsed)
    first=tx.observe(snapshot)
    assert first["sceneScript"]["schemaVersion"]=="aw-hil.scene-script-frame/2"
    assert first["sceneScript"]["runId"]=="run-fixture"
    assert first["sceneScript"]["inputFrameId"]==first_frame
    assert any(e["kind"]=="change-lane-start" for e in first["sceneScript"]["eventReceipts"])
    # Explicit fixture positions stand for future native snapshots, not teleport
    # production logic: production never invokes set_transform.
    tx.actors["npc"].pose.location.y=1.5
    tx.actors["npc"].velocity.y=0.
    final=None
    for step in (2,3,4):
        actions=tx.actions(world.get_snapshot(),step);tx.scheduler.dispatch((),actions)
        snapshot=world.advance(world.frame,world.elapsed);final=tx.observe(snapshot)
    assert any(e["kind"]=="change-lane-complete" for e in final["sceneScript"]["eventReceipts"])
    assert final["sceneScript"]["nativeReadback"][-1]["stableFrames"]==3
    assert not any(write[0]=="transform" for write in world.writes)


def test_script_lane_without_valid_native_topology_rejects_before_dispatch():
    tx,world,_=setup(scripted_plan(),baseline=lambda *a:NS(step=lambda *x:NS()))
    tx.run_id="run-fixture";tx._script_evidence.run_id="run-fixture"
    for name in ("LaneType","LaneChange"):setattr(tx.carla,name,getattr(LANE_CARLA,name))
    source=Waypoint(-1,-2.);world.get_map=lambda:NS(get_waypoint=lambda *a,**kw:source)
    tx.prepare(world.ego);before=len(world.writes)
    with pytest.raises(ExecutionError,match="相邻"):tx.actions(world.get_snapshot(),1)
    assert len(world.writes)==before


def test_script_speed_ramp_accumulates_target_state_when_low_speed_native_motion_stalls():
    issued=[]
    def baseline(world,actor,spec):
        def step(snapshot,speed,target):
            issued.append(speed)
            return NS(throttle=0.,brake=1.,steer=0.,hand_brake=False,reverse=False)
        return NS(step=step)
    tx,world,_=setup(scripted_plan(),baseline=baseline)
    tx.run_id="ramp-fixture";tx._script_evidence.run_id=tx.run_id
    for name in ("LaneType","LaneChange"):setattr(tx.carla,name,getattr(LANE_CARLA,name))
    source,target=Waypoint(-1,-2.),Waypoint(-2,1.5);source.right=target;target.left=source
    world.get_map=lambda:NS(get_waypoint=lambda *args,**kwargs:source)
    tx.prepare(world.ego)
    for index in range(4):
        actions=tx.actions(world.get_snapshot(),index+1)
        tx.scheduler.dispatch((),actions)
        tx.observe(world.advance(world.frame,world.elapsed))
    assert issued==pytest.approx([1.05,1.10,1.15,1.20])
    assert tx._target_speeds["npc"]==pytest.approx(1.2)


def test_confirmed_tick_is_retained_for_acknowledged_cleanup_when_lane_semantics_fail_after_advance():
    tx,world,_=setup(scripted_plan(),baseline=lambda *a:NS(step=lambda *x:NS(throttle=.2,brake=0.,steer=.1,hand_brake=False,reverse=False)))
    tx.run_id="semantic-failure-fixture";tx._script_evidence.run_id=tx.run_id
    for name in ("LaneType","LaneChange"):setattr(tx.carla,name,getattr(LANE_CARLA,name))
    source,target=Waypoint(-1,-2.),Waypoint(-2,1.5);source.right=target;target.left=source
    world.get_map=lambda:NS(get_waypoint=lambda *args,**kwargs:source)
    tx.carla.command=NS(ApplyVehicleControl=lambda identity,control:NS(id=identity,control=control))
    batches=[]
    def batch(commands,tick_cue):
        assert tick_cue is False
        batches.append(world.frame)
        for command in commands:world.registry[command.id].apply_control(command.control)
        return [NS(error="") for _ in commands]
    tx.scheduler.batch=batch
    tx.prepare(world.ego)
    controls=tx.actions(world.get_snapshot(),1);tx.scheduler.dispatch((),controls)
    observed=world.advance(world.frame,world.elapsed)
    world.get_map=lambda:NS(get_waypoint=lambda *args,**kwargs:None)
    with pytest.raises(ExecutionError,match="actor-current-lane"):
        tx.observe(observed)
    assert tx._frame==observed.frame and tx._time==observed.timestamp.elapsed_seconds
    closed=tx.close()
    assert closed["restored"] and not closed["unknownNativeWrite"] and world.registry=={}
    assert closed["brakeSteps"][0]["frameId"]==observed.frame+1
    assert closed["brakeSteps"][0]["dispatch"]=="acknowledged-batch-no-tick"


def test_borrowed_official_signal_is_not_spawned_destroyed_or_group_frozen():
    plan=make_plan(static=True)
    other=plan["document"]["actors"][1]
    other.update(kind="traffic-light",blueprintId="traffic.traffic_light",
        nativeBinding={"schemaVersion":"aw-hil.native-actor-binding/1","nativeActorId":22,"worldId":"123",
            "nativeMapName":"TownFixture","opendriveSha256":sha256(b"fixture-road").hexdigest()})
    asset=plan["assets"][1]
    asset["config"].update(kind="traffic-light",blueprintId="traffic.traffic_light")
    asset["assetSha256"]=utf8_hash(asset["config"])
    asset["engineAssetBinding"]["blueprintId"]="traffic.traffic_light"
    plan["documentSha256"]=utf8_hash(plan["document"])
    tx,world,_=setup(plan)
    original=Actor(world,22,"traffic.traffic_light","official-map",pose(other["pose"]))
    original.signal="Green"
    original.get_state=lambda:original.signal
    def set_state(value):world.writes.append(("signal",22));original.signal=value
    original.set_state=set_state
    original.is_frozen=lambda:False
    world.registry[22]=original
    world.get_map=lambda:NS(name="TownFixture",to_opendrive=lambda:"fixture-road")
    tx.carla.TrafficLightState=NS(Red="Red",Yellow="Yellow",Green="Green",Off="Off")
    receipt=tx.prepare(world.ego)
    assert receipt["borrowedSignals"]["other"]["beforeState"]=="green"
    assert world.spawn_count==0
    original.set_state("Red")
    cleanup=tx.close()
    assert cleanup["restored"] and cleanup["borrowedSignals"]["other"]["stateRestored"]
    assert world.get_actor(22) is original and original.signal=="Green"
    assert 22 not in cleanup["destroyedActorIds"]
    assert ("destroy",22) not in world.writes


def test_signal_state_is_intent_until_next_confirmed_native_frame_then_cleanup_has_its_own_readback_tick():
    from application.runtime.authoring_run_contract_v2 import SCRIPT_AUTHORING_SUPPORT
    plan=make_plan(static=True)
    signal_spec=plan["document"]["actors"][1]
    signal_spec.update(kind="traffic-light",blueprintId="traffic.traffic_light",
        nativeBinding={"schemaVersion":"aw-hil.native-actor-binding/1","nativeActorId":22,"worldId":"123",
            "nativeMapName":"TownFixture","opendriveSha256":sha256(b"fixture-road").hexdigest()},
        assetDigest="2"*64,evaluationRefs=[])
    plan["document"]["actors"][0].update(assetDigest="2"*64,evaluationRefs=["red-count"])
    asset=plan["assets"][1];asset["config"].update(kind="traffic-light",blueprintId="traffic.traffic_light")
    asset["assetSha256"]=utf8_hash(asset["config"]);asset["engineAssetBinding"]["blueprintId"]="traffic.traffic_light"
    plan["document"]["script"]={"schemaVersion":"aw-hil.scene-script/1","template":"custom",
        "stopLines":[{"id":"stop","name":"Exact frozen line","signalActorId":signal_spec["id"],
            "start":{"x":20.,"y":0.,"z":0.},"end":{"x":20.,"y":4.,"z":0.},"approachYawDeg":0.}],
        "events":[{"id":"red","name":"Confirmed red","actorId":signal_spec["id"],
            "trigger":{"type":"time","value":0.,"comparison":"at-least"},"action":{"type":"signal-state","signalState":"red"},"durationS":2.}],
        "evaluations":[{"id":"red-count","metric":"red-light-violations","actorId":"ego","stopLineId":"stop",
            "comparison":"at-most","threshold":0.,"required":True}]}
    plan.update(schemaVersion="aw-hil.authoring-plan/2",support=deepcopy(SCRIPT_AUTHORING_SUPPORT),
        documentSha256=utf8_hash(plan["document"]),scriptSha256=utf8_hash(plan["document"]["script"]))
    tx,world,_=setup(plan)
    tx.run_id="run-light-fixture";tx._script_evidence.run_id=tx.run_id
    original=Actor(world,22,"traffic.traffic_light","official-map",pose(signal_spec["pose"]))
    original.signal="Green";pending=[]
    original.get_state=lambda:original.signal
    original.set_state=lambda value:pending.append(value)
    original.is_frozen=lambda:False
    world.registry[22]=original
    world.get_map=lambda:NS(name="TownFixture",to_opendrive=lambda:"fixture-road")
    tx.carla.TrafficLightState=NS(Red="Red",Yellow="Yellow",Green="Green",Off="Off")
    advance=world.advance
    def native_advance(frame,elapsed):
        if pending:original.signal=pending.pop()
        return advance(frame,elapsed)
    world.advance=native_advance;tx.clock=NS(advance=native_advance)
    tx.prepare(world.ego)
    controls=tx.actions(world.get_snapshot(),1)
    assert original.signal=="Green" and pending==["Red"]
    assert tx._script_native_readback[0]["applied"] is False
    tx.scheduler.dispatch((),controls)
    confirmed=tx.observe(world.advance(world.frame,world.elapsed))
    readback=confirmed["sceneScript"]["nativeReadback"][0]
    assert readback["applied"] and readback["readbackState"]=="red"
    assert original.signal=="Red" and confirmed["sceneScript"]["frameId"]==confirmed["frame"]
    closed=tx.close()
    assert closed["restored"] and original.signal=="Green" and pending==[]
    assert closed["borrowedSignalRestoreClock"]["frameId"]==closed["frame"]


def test_native_signal_source_change_is_a_prewrite_rejection():
    plan=make_plan(static=True);other=plan["document"]["actors"][1]
    other.update(kind="traffic-light",blueprintId="traffic.traffic_light",
        nativeBinding={"schemaVersion":"aw-hil.native-actor-binding/1","nativeActorId":22,"worldId":"999",
            "nativeMapName":"TownFixture","opendriveSha256":sha256(b"fixture-road").hexdigest()})
    asset=plan["assets"][1];asset["config"].update(kind="traffic-light",blueprintId="traffic.traffic_light")
    asset["assetSha256"]=utf8_hash(asset["config"]);asset["engineAssetBinding"]["blueprintId"]="traffic.traffic_light"
    plan["documentSha256"]=utf8_hash(plan["document"])
    tx,world,_=setup(plan)
    world.get_map=lambda:NS(name="TownFixture",to_opendrive=lambda:"fixture-road")
    with pytest.raises(ExecutionError,match="世界"):tx.prepare(world.ego)
    assert world.writes==[]


def test_backend_reuses_exact_official_map_for_borrowed_signal_then_restores_custody():
    from tests.test_authoring_backend import Fixture
    from tests.test_opendrive_loads import MAP
    from application.runtime.authoring_run_contract_v1 import plan_hash
    fixture=Fixture()
    plan=make_plan(static=True);digest=sha256(MAP).hexdigest()
    plan["document"]["road"].update(fileSha256=digest,sourceFileId=digest)
    plan["road"].update(fileSha256=digest,sourceFileId=digest,bytes=len(MAP))
    from application.runtime.opendrive_loads import inspect_opendrive
    plan["road"]["semanticSha256"]=inspect_opendrive(MAP)[1]
    spec=plan["document"]["actors"][1]
    spec.update(kind="traffic-light",blueprintId="traffic.traffic_light",
        nativeBinding={"schemaVersion":"aw-hil.native-actor-binding/1","nativeActorId":22,"worldId":"1",
            "nativeMapName":"IsolatedOpenDrive","opendriveSha256":digest})
    asset=plan["assets"][1];asset["config"].update(kind="traffic-light",blueprintId="traffic.traffic_light")
    asset["assetSha256"]=utf8_hash(asset["config"]);asset["engineAssetBinding"]["blueprintId"]="traffic.traffic_light"
    plan["documentSha256"]=utf8_hash(plan["document"])
    fixture.plan=plan;fixture.initial.plan=plan
    original=Actor(fixture.initial,22,"traffic.traffic_light","official-map",pose(spec["pose"]))
    original.signal="Green";original.get_state=lambda:original.signal
    original.set_state=lambda value:setattr(original,"signal",value)
    original.is_frozen=lambda:False
    fixture.initial.registry[22]=original
    fixture.backend.carla.TrafficLightState=NS(Red="Red",Yellow="Yellow",Green="Green",Off="Off")
    fixture.binding["authoringPlanHash"]=plan_hash(plan);fixture.payload["planHash"]=plan_hash(plan)
    fixture.backend.capture_preparation_source()
    prepared=fixture.prepare()
    assert fixture.generate_calls==0 and prepared["world"] is fixture.initial
    custody=next(row for row in prepared["receipt"]["actors"] if row["instanceId"]=="other")["nativeSignalCustody"]
    assert custody["binding"]==spec["nativeBinding"]
    original.set_state("Red")
    stopped=fixture.backend.stop(fixture.guard)
    row=next(row for row in stopped["authoringCleanup"]["actors"] if row["instanceId"]=="other")
    assert row["destroyed"] is False and row["absentFrames"]==[]
    assert row["nativeSignalRestored"]["readbackState"]=="green"
    assert fixture.initial.registry=={22:original}
