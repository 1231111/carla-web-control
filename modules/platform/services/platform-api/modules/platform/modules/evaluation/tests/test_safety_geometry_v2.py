"""Plan-bound raw geometry protocol fixtures, never formal native Run evidence."""
from copy import deepcopy
import math
from pathlib import Path
import sys
from types import SimpleNamespace as NS

import pytest

HERE=Path(__file__).resolve().parent
sys.path.insert(0,str(HERE))

from cluster_runtime.safety_observation import (SAFETY_PLAN_VERSION, SAFETY_OBSERVATION_VERSION,
    native_obb, obb_overlap_3d, safety_plan_sha256, validate_safety_plan,
    validate_geometry_observation, validate_geometry_observation_v2, geometry_observation_proof,
    event_path_clean, dual_path_collision_status)
from test_exam_evaluation import fixture, row, vector, measurement
from modules.platform.modules.evaluation.api.exam import evaluate_exam


def safety_plan():
    return {"contractVersion":SAFETY_PLAN_VERSION,
        "roster":[{"participantId":v,"role":"ego" if v=="ego" else "traffic","kind":"vehicle",
                   "collisionSourceId":"collision:"+v,"trafficLightSourceId":None,"scriptTriggerIds":[]}for v in ("ego","other")],
        "expectedSources":[{"sourceId":"collision:"+v,"kind":"collision","participantId":v,"sourceClass":"carla-event-only"}for v in ("ego","other")],
        "geometry":{"source":"actor.bounding_box+snapshot.find","metric":"oriented-bounding-box-overlap",
            "inflationFactor":1.,"overlapToleranceM":1e-7,
            "expectedPairs":[{"sourceId":"geometry:ego:other","egoActorId":"ego","participantActorId":"other"}]}}


def callback_receipt(run,vehicle,number,stamp,sensor):
    source="carla-collision:"+str(sensor)
    return {"contractVersion":"aw-hil.safety-observation-receipt/1","runId":run,"vehicleId":vehicle,"frameId":number,"simTimeSec":stamp,
        "expectedSources":[source],"sources":[{"sourceId":source,"kind":"collision","sensorId":sensor,"sourceClass":"carla-event-only",
            "receivedCount":0,"sequenceThrough":0,"drainedThroughFrameId":None,"complete":False,
            "reason":"native-collision-frame-watermark-unavailable","completionProof":None}],
        "receivedCount":0,"missingSources":[source],"complete":False,"anomalies":[],"droppedCount":0,"diagnosticOverflowCount":0}


def obb(actor_id,native_id,number,stamp,x=0.,z=0.,yaw=0.):
    state=NS(id=native_id,get_transform=lambda:NS(location=NS(x=x,y=0.,z=z),rotation=NS(pitch=0.,yaw=yaw,roll=0.)))
    bbox=NS(location=NS(x=0.,y=0.,z=0.),extent=NS(x=1.,y=1.,z=1.),rotation=NS(pitch=0.,yaw=0.,roll=0.))
    return native_obb(actor_id,state,bbox,frame_id=number,sim_time_sec=stamp,world_id="17")


def geometry(frozen,number=100,stamp=5.,overlap=False):
    plan=frozen["safetyObservation"];ego=obb("ego",32,number,stamp);other=obb("other",35,number,stamp,x=1. if overlap else 10.)
    sat=obb_overlap_3d(ego,other,tolerance=plan["geometry"]["overlapToleranceM"])
    sources=[]
    for logical,native,sensor in (("ego",32,47),("other",35,48)):
        source=next(s for s in plan["expectedSources"]if s["participantId"]==logical)
        sources.append({**source,"status":"observed","frameId":number,"simTimeSec":stamp,"receivedCount":0,"reason":None,
            "sequence":number,"completeness":"observed","observation":{"sensorId":sensor,"nativeActorId":native,
                "callbackReceipt":callback_receipt(frozen["runId"],logical,number,stamp,sensor),"events":[]}})
    value={"contractVersion":SAFETY_OBSERVATION_VERSION,"runId":frozen["runId"],"vehicleId":"ego","worldId":"17",
        "frameId":number,"simTimeSec":stamp,"source":"carla-native-snapshot.find","safetyPlanSha256":safety_plan_sha256(plan),
        "egoBox":ego,"sources":sources,"complete":True,"bboxPolicy":{k:v for k,v in plan["geometry"].items()if k!="expectedPairs"},
        "expectedPairs":deepcopy(plan["geometry"]["expectedPairs"]),"overlaps":[{"sourceId":"geometry:ego:other","egoActorId":"ego",
            "participantActorId":"other","frameId":number,"simTimeSec":stamp,"egoBox":ego,"participantBox":other,
            "overlap":sat["overlap"],"status":"overlap" if sat["overlap"] else "separated","signedGapM":sat["signedGapM"],
            "penetrationDepthM":sat["penetrationDepthM"],"separatingAxis":sat["separatingAxis"],"source":"carla-native-snapshot.find"}],
        "missingSources":[],"trafficLights":{"expectedSources":[],"observations":[],"missingSources":[],"complete":True},
        "scriptTriggers":{"expectedSources":[],"observations":[],"missingSources":[],"complete":True}}
    value["frameReceipt"]={"contractVersion":"aw-hil.safety-frame-receipt/2","runId":frozen["runId"],"vehicleId":"ego",
        "frameId":number,"simTimeSec":stamp,"expectedSources":[source["sourceId"]for source in plan["expectedSources"]]+["geometry:ego:other"],
        "receivedCount":3,"missingSources":[],"complete":True}
    aggregate=callback_receipt(frozen["runId"],"ego",number,stamp,47)
    peer=callback_receipt(frozen["runId"],"other",number,stamp,48)
    aggregate["sources"]+=peer["sources"];aggregate["expectedSources"]+=peer["expectedSources"];aggregate["missingSources"]+=peer["missingSources"]
    return value,aggregate


def sample(kind="planning",overlap=False):
    frozen,frames=fixture(kind,3,"collision_count" if kind=="planning" else "response_rate",0 if kind=="planning" else 1.)
    frozen["contractVersion"]="aw-hil.exam-run/2";frozen["safetyObservation"]=safety_plan()
    frozen["scenario"]["actors"]=[{"id":"ego","role":"ego","kind":"vehicle"},{"id":"other","role":"traffic","kind":"vehicle"}]
    for frame in frames:
        observed,receipt=geometry(frozen,frame["frameId"],frame["simTimeSec"],overlap)
        row(frame)["groundTruth"]["coverage"]["geometry"]=observed
        row(frame)["groundTruth"]["coverage"]["collision"]["receipt"]=receipt
        row(frame)["controlReadback"]={"nativeFrameId":frame["frameId"]+1,**row(frame)["control"]}
        frame["authoringFrame"]={"frame":frame["frameId"]+1,"simulationTime":frame["simTimeSec"]+.05,
            "actors":[{"actorId":"ego","nativeActorId":32},{"actorId":"other","nativeActorId":35}],
            "sceneScript":{"schemaVersion":"aw-hil.scene-script-frame/2","runId":frozen["runId"],"frameId":frame["frameId"]+1,
                "simTimeSec":frame["simTimeSec"]+.05,"inputFrameId":frame["frameId"],"eventReceipts":[],"coverage":{}}}
    return frozen,frames


def test_clean_continuous_geometry_and_silent_native_event_path_pass_without_drain():
    frozen,frames=sample();result=evaluate_exam(frozen,frames)
    assert result["verdict"]=="passed",result["gaps"]
    metric=measurement(result,"collision_count")
    assert metric["value"]==0 and metric["passed"] is True
    assert result["safetyObservation"]["complete"] and not result["safetyObservation"]["eventDrainRequired"]
    observed=row(frames[0])["groundTruth"];g=observed["coverage"]["geometry"]
    assert dual_path_collision_status(observed["coverage"]["collision"]["receipt"],g,plan=frozen["safetyObservation"],frame=observed)["status"]=="clear"


def test_geometric_overlap_fails_even_without_event_and_retains_path_disagreement():
    frozen,frames=sample(overlap=True);frozen["evaluation"]["thresholds"]["planning"]["collision_count"]["value"]=100
    result=evaluate_exam(frozen,frames)
    assert result["verdict"]=="failed" and measurement(result,"collision_count")["passed"] is False
    assert measurement(result,"collision_count")["value"]==3
    assert any(g["code"]=="safety-evidence-incomplete" for g in result["gaps"])


@pytest.mark.parametrize("change",[lambda g:g["overlaps"][0].update(overlap=True),lambda g:g["overlaps"].append(deepcopy(g["overlaps"][0])),
    lambda g:g["egoBox"]["axes"][0].update(x=2.),lambda g:g["overlaps"][0]["participantBox"].update(nativeActorId=32),
    lambda g:g.update(safetyPlanSha256="0"*64),lambda g:g["sources"][0].update(sourceClass="fixture")])
def test_tampered_sat_duplicate_identity_hash_or_provenance_never_proves_clear(change):
    frozen,frames=sample();truth=row(frames[0])["groundTruth"];g=truth["coverage"]["geometry"];change(g)
    with pytest.raises(ValueError):validate_geometry_observation_v2(g,frozen["safetyObservation"],truth)
    result=evaluate_exam(frozen,frames)
    assert result["verdict"]=="inconclusive"


@pytest.mark.parametrize("kind",["late","duplicate","missing"])
def test_event_anomaly_blocks_zero_even_when_raw_geometry_is_complete(kind):
    frozen,frames=sample()
    for frame in frames[1:]:
        receipt=row(frame)["groundTruth"]["coverage"]["collision"]["receipt"]
        receipt["sources"][0]["sequenceThrough"]=1
    receipt=row(frames[1])["groundTruth"]["coverage"]["collision"]["receipt"]
    receipt["anomalies"]=[{"kind":kind,"sourceId":receipt["expectedSources"][0],"eventFrameId":frames[0]["frameId"],
        "receivedAtFrameId":frames[1]["frameId"],"sequence":1,"reason":"explicit-test-anomaly","event":None}]
    result=evaluate_exam(frozen,frames)
    assert result["verdict"]=="inconclusive" and measurement(result,"collision_count")["value"] is None


def test_event_positive_and_separated_geometry_fails_with_inconsistency_retained():
    frozen,frames=sample();frame=frames[1];truth=row(frame)["groundTruth"];receipt=truth["coverage"]["collision"]["receipt"]
    event={"contractVersion":"aw-hil.safety-event/1","frameId":frame["frameId"],"simTimeSec":frame["simTimeSec"],
        "nativeTimestampSec":frame["simTimeSec"],"sourceId":receipt["expectedSources"][0],"sequence":1,
        "sequenceKind":"callback-receive-order","completeness":"observed","actorId":"32","otherActorId":"35","impulse":vector(1.)}
    truth["collisions"]=[event];receipt["receivedCount"]=receipt["sources"][0]["receivedCount"]=1
    for value in frames[1:]:row(value)["groundTruth"]["coverage"]["collision"]["receipt"]["sources"][0]["sequenceThrough"]=1
    result=evaluate_exam(frozen,frames)
    assert result["verdict"]=="failed" and measurement(result,"collision_count")["value"]==1
    assert result["safetyObservation"]["vehicles"][0]["pathAgreement"] is False


def test_separated_rows_do_not_become_script_collisions_and_complete_geometry_can_prove_zero():
    frozen,frames=sample("control")
    frozen["scenario"]["script"]={"schemaVersion":"aw-hil.scene-script/1","evaluations":[{"id":"zero","metric":"collision-count",
        "actorId":"ego","comparison":"at-most","threshold":0.,"required":True}]}
    result=evaluate_exam(frozen,frames)
    assert result["verdict"]=="passed",result
    metric=result["scriptEvaluation"]["metrics"][0]
    assert metric["actual"]==0 and metric["passed"] is True and not metric["geometryOverlapRefs"]


def test_true_3d_sat_retains_vertical_separation_and_rotated_overlap():
    a=obb("a",1,1,.05);b=obb("b",2,1,.05,z=2.1)
    assert obb_overlap_3d(a,b)["overlap"] is False
    b=obb("b",2,1,.05,x=1.,yaw=45.)
    assert obb_overlap_3d(a,b)["overlap"] is True


def test_single_ego_empty_pair_roster_still_requires_raw_ego_and_exact_frame_receipt():
    frozen,frames=sample()
    plan=frozen["safetyObservation"]
    plan["roster"]=plan["roster"][:1];plan["expectedSources"]=plan["expectedSources"][:1];plan["geometry"]["expectedPairs"]=[]
    frozen["scenario"]["actors"]=frozen["scenario"]["actors"][:1]
    for frame in frames:
        truth=row(frame)["groundTruth"];g=truth["coverage"]["geometry"]
        g.update(safetyPlanSha256=safety_plan_sha256(plan),sources=g["sources"][:1],expectedPairs=[],overlaps=[])
        g["frameReceipt"].update(expectedSources=["collision:ego"],receivedCount=1)
        receipt=truth["coverage"]["collision"]["receipt"]
        receipt["expectedSources"]=receipt["expectedSources"][:1];receipt["sources"]=receipt["sources"][:1];receipt["missingSources"]=receipt["missingSources"][:1]
    assert evaluate_exam(frozen,frames)["verdict"]=="passed"
    row(frames[1])["groundTruth"]["coverage"]["geometry"]["frameReceipt"]["receivedCount"]=0
    assert evaluate_exam(frozen,frames)["verdict"]=="inconclusive"


def test_missing_whole_frame_does_not_erase_a_real_overlap_failure():
    frozen,frames=sample(overlap=True)
    result=evaluate_exam(frozen,[frames[0],frames[2]])
    assert result["verdict"]=="failed"
    assert any(g["code"]=="safety-evidence-incomplete"for g in result["gaps"])
    assert "frozen safety frame count incomplete" in result["safetyObservation"]["vehicles"][0]["reasons"]


@pytest.mark.parametrize("kind",["missing","duplicate","overflow"])
def test_diagnostic_native_contact_is_failure_even_if_callback_not_in_main_event_array(kind):
    frozen,frames=sample();receipt=row(frames[1])["groundTruth"]["coverage"]["collision"]["receipt"]
    frame=frames[0]
    event={"contractVersion":"aw-hil.safety-event/1","frameId":frame["frameId"],"simTimeSec":frame["simTimeSec"],
        "nativeTimestampSec":frame["simTimeSec"],"sourceId":receipt["expectedSources"][0],"sequence":1,
        "sequenceKind":"callback-receive-order","completeness":"observed","actorId":"32","otherActorId":"35","impulse":vector(1.)}
    for f in frames[1:]:row(f)["groundTruth"]["coverage"]["collision"]["receipt"]["sources"][0]["sequenceThrough"]=1
    receipt["anomalies"]=[{"kind":kind,"sourceId":event["sourceId"],"eventFrameId":event["frameId"],
        "receivedAtFrameId":frames[1]["frameId"],"sequence":1,"reason":"frozen-observation-fault:drop-native-callback","event":event}]
    result=evaluate_exam(frozen,frames)
    assert result["verdict"]=="failed" and measurement(result,"collision_count")["value"]==1
    assert result["gaps"]


def test_non_vut_terminal_contact_and_loss_are_not_discarded():
    frozen,frames=sample();frame=frames[-1]
    event={"contractVersion":"aw-hil.safety-event/1","frameId":frame["frameId"],"simTimeSec":frame["simTimeSec"],
        "nativeTimestampSec":frame["simTimeSec"],"sourceId":"carla-collision:48","sequence":1,
        "sequenceKind":"callback-receive-order","completeness":"observed","actorId":"35","otherActorId":"32","impulse":vector(1.)}
    terminal={"contractVersion":"aw-hil.safety-observation-terminal/1","runId":frozen["runId"],"vehicleId":"other",
        "sourceId":event["sourceId"],"lastCollectedFrameId":frame["frameId"],"sequenceThrough":1,"droppedCount":0,
        "diagnosticOverflowCount":0,"complete":False,"reason":"native-collision-frame-watermark-unavailable",
        "pendingAnomalies":[{"kind":"late","sourceId":event["sourceId"],"eventFrameId":frame["frameId"],
            "receivedAtFrameId":frame["frameId"],"sequence":1,"reason":"callback-after-frame-receipt","event":event}]}
    incident={"runId":frozen["runId"],"vehicleId":"other","safetyObservationTerminal":terminal}
    result=evaluate_exam(frozen,frames,incidents=[incident])
    assert result["verdict"]=="failed" and measurement(result,"collision_count")["value"]==1
    assert result["safetyObservation"]["vehicles"][0]["eventDiagnostics"]["late"]==1


def test_forged_roster_or_inconsistent_receipt_keeps_positive_safety_failure_and_gaps():
    frozen,frames=sample(overlap=True)
    frozen["safetyObservation"]["geometry"]["expectedPairs"]=[]
    result=evaluate_exam(frozen,frames)
    assert result["verdict"]=="failed" and result["gaps"]
    frozen,frames=sample(overlap=True)
    for frame in frames:
        # Forging the result label cannot suppress raw geometry contact proof.
        pair=row(frame)["groundTruth"]["coverage"]["geometry"]["overlaps"][0]
        pair.update(overlap=False,status="separated",signedGapM=10.,penetrationDepthM=0.)
    result=evaluate_exam(frozen,frames)
    assert result["verdict"]=="failed" and result["gaps"]
    frozen,frames=sample(overlap=True)
    receipt=row(frames[1])["groundTruth"]["coverage"]["collision"]["receipt"]
    receipt["receivedCount"]=10  # no corresponding payload; independent OBB remains positive
    result=evaluate_exam(frozen,frames)
    assert result["verdict"]=="failed" and result["gaps"]


def test_all_auxiliary_frozen_sources_and_frame_counts_are_exact_not_received_inferred():
    frozen,frames=sample();plan=frozen["safetyObservation"]
    light={"sourceId":"traffic-light:signal","kind":"traffic-light","participantId":"signal","sourceClass":"native-traffic-light-state"}
    trigger={"sourceId":"script-trigger:move","kind":"script-trigger","participantId":"other","sourceClass":"native-script-trigger","eventId":"move"}
    plan["expectedSources"].extend([light,trigger]);plan["roster"].append({"participantId":"signal","role":"static","kind":"traffic-light",
        "collisionSourceId":None,"trafficLightSourceId":light["sourceId"],"scriptTriggerIds":[]})
    plan["roster"][1]["scriptTriggerIds"]=[trigger["sourceId"]]
    frozen["scenario"]["actors"].append({"id":"signal","role":"static","kind":"traffic-light"})
    for frame in frames:
        g=row(frame)["groundTruth"]["coverage"]["geometry"]
        for source,obs in ((light,{"nativeActorId":40,"state":"red"}),
                           (trigger,{"eventId":"move","state":"waiting","trigger":{"kind":"simulation-time","timeSec":10},"sampledAtFrameId":frame["frameId"]})):
            g["sources"].append({**source,"status":"observed","frameId":frame["frameId"],"simTimeSec":frame["simTimeSec"],"receivedCount":1,
                "reason":None,"observation":obs,"sequence":frame["frameId"],"completeness":"observed"})
        g["safetyPlanSha256"]=safety_plan_sha256(plan)
        for key,kind in (("trafficLights","traffic-light"),("scriptTriggers","script-trigger")):
            g[key]={"expectedSources":[s for s in plan["expectedSources"]if s["kind"]==kind],
                    "observations":[s for s in g["sources"]if s["kind"]==kind],"missingSources":[],"complete":True}
        g["frameReceipt"]["expectedSources"]=[s["sourceId"]for s in plan["expectedSources"]]+["geometry:ego:other"]
        g["frameReceipt"]["receivedCount"]=5
    assert evaluate_exam(frozen,frames)["verdict"]=="passed"
    g=row(frames[1])["groundTruth"]["coverage"]["geometry"]
    g["trafficLights"]["expectedSources"]=[]
    assert evaluate_exam(frozen,frames)["verdict"]=="inconclusive"


def test_native_source_change_across_frames_blocks_zero_even_with_valid_individual_frames():
    frozen,frames=sample()
    for frame in frames[1:]:
        g=row(frame)["groundTruth"]["coverage"]["geometry"]
        g["egoBox"]["nativeActorId"]=66
        g["sources"][0]["observation"]["nativeActorId"]=66
    result=evaluate_exam(frozen,frames)
    assert result["verdict"]=="inconclusive"
    assert "safety source native identity changed" in result["safetyObservation"]["vehicles"][0]["reasons"]


def test_cloud_mode_safety_is_independent_of_quality_response_and_zone_zero_labels():
    frozen,frames=sample("control")
    frozen.update(mode="cloud-four",testedVehicleIds=["ego","other"])
    # This reduced protocol fixture exercises the safety gate for both row
    # identities; no cloud success or four-native-vehicle Run is claimed.
    plan=frozen["safetyObservation"]
    plan["geometry"]["expectedPairs"].append({"sourceId":"geometry:other:ego","egoActorId":"other","participantActorId":"ego"})
    for frame in frames:
        original=row(frame);g=original["groundTruth"]["coverage"]["geometry"]
        g["safetyPlanSha256"]=safety_plan_sha256(plan)
        other=deepcopy(original);other["vehicleId"]=other["groundTruth"]["vehicleId"]="other"
        for exchange in other["exchanges"]:exchange["input"]["vehicleId"]=exchange["output"]["vehicleId"]="other"
        other["groundTruth"]["coverage"]["collision"]["receipt"]["vehicleId"]="other"
        peer=other["groundTruth"]["coverage"]["geometry"];peer["vehicleId"]="other"
        peer["egoBox"]=deepcopy(peer["overlaps"][0]["participantBox"])
        pair=peer["overlaps"][0];pair.update(sourceId="geometry:other:ego",egoActorId="other",participantActorId="ego",
            egoBox=deepcopy(peer["egoBox"]),participantBox=deepcopy(g["egoBox"]))
        result=obb_overlap_3d(pair["egoBox"],pair["participantBox"])
        pair.update(signedGapM=result["signedGapM"],penetrationDepthM=result["penetrationDepthM"],separatingAxis=result["separatingAxis"])
        peer["expectedPairs"]=[deepcopy(plan["geometry"]["expectedPairs"][-1])]
        peer["frameReceipt"].update(vehicleId="other",expectedSources=["collision:ego","collision:other","geometry:other:ego"])
        frame["vehicles"].append(other)
    result=evaluate_exam(frozen,frames)
    assert result["verdict"]=="passed",result["gaps"]
    assert len(result["safetyObservation"]["vehicles"])==2
    # Dropping the second row's source receipt blocks whole-Run safety even
    # though both control response quality metrics remain 1/passed.
    frames[1]["vehicles"][1]["groundTruth"]["coverage"]["geometry"]["sources"].pop()
    result=evaluate_exam(frozen,frames)
    assert result["verdict"]=="inconclusive"
    assert all(metric["passed"]is True for metric in result["metrics"]if metric["metricId"]=="response_rate")
