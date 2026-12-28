"""Four-VUT runtime protocol fixtures, not native cloud physics evidence."""
from copy import deepcopy
import math
from types import SimpleNamespace as NS
from unittest.mock import patch

import pytest

from application.runtime.cloud_exam_runtime import CloudExamRouter
from application.runtime.exam_runtime import ExamRuntime, validate_exam_plan
from application.runtime.exam_frames import FrameUnavailable
from application.runtime.mutation_gate import MutationGate
from application.runtime.official_scene_contract import build_official_four_vut_plan, validate_official_four_vut_plan
from cluster_runtime.exam_contracts import EXAM_VERSION, canonical_hash, output_header
from tests.test_official_native_source import fixture, Library
from tests.test_exam_script_integration import (Archive, Algorithms, Capture,
    with_collision_blueprint, freeze_safety_fixture)
from tests.test_authoring_backend import BackendWorld
from tests.test_authoring_transaction import CARLA


def plan():
    _, single, source = fixture()
    document = deepcopy(single["document"])
    ego = document["actors"][0]
    for index in range(1, 4):
        other = deepcopy(ego)
        other.update(id="vut-" + str(index + 1), role="traffic", name="Native VUT " + str(index + 1))
        other["pose"]["x"] += index * 10.
        document["actors"].append(other)
    ids = [actor["id"] for actor in document["actors"]]
    official = build_official_four_vut_plan("four-fixture", "four-fixture-v1", document, source, ids)
    cloud = {"id": "cloud-fixture", "type": "cloud_control", "version": "aw-hil.cooperative/1",
        "configurationHash": "2" * 64, "deadlineMs": 1000.,
        "selectedInputs": [{"inputId": "cloud_bsm", "frequencyHz": 20., "required": True}]}
    controller = {"id": "control-fixture", "type": "control", "version": "1", "deadlineMs": 1000.,
        "configurationHash": "1" * 64, "selectedInputs": [
            {"inputId": "ego_state", "frequencyHz": 20., "required": True},
            {"inputId": "target_speed", "frequencyHz": 20., "required": True},
            {"inputId": "constraints", "frequencyHz": 20., "required": True}]}
    value = {"contractVersion": "aw-hil.exam-run/1", "runId": "four-fixture-run", "taskId": "four-fixture-task",
        "mode": "cloud-four", "frameCount": 2, "sensorConfig": {}, "evaluation": {}, "objects": [cloud, controller],
        "evaluationSensors":{"collision":{"contractVersion":"aw-hil.evaluation-sensor-binding/1","source":"carla-native-event",
            "blueprintId":"sensor.other.collision","binding":"per-tested-vehicle","algorithmInput":False}},
        "testedVehicleIds": ids, "cloudBinding": {"contractVersion": "aw-hil.cloud-exam-run/1",
            "runId": "four-fixture-run", "vehicleIds": ids, "implementationVersion": cloud["version"],
            "configurationHash": cloud["configurationHash"], "selectedInputs": deepcopy(cloud["selectedInputs"]),
            "deadlineMs": cloud["deadlineMs"], "runner": "cooperative", "constraints": {
                "maxSpeedMps": 5., "allowedLanes": [], "priorityOrder": ids, "conflictZones": []}},
        "scenario": {"versionId": official["scenarioVersionId"], "authoringPlan": official, "script": None,
            "map": source["mapName"], "mapSha256": source["opendriveSha256"],
            "route": [{"x": 1., "y": 2., "z": .5}], "actors": [
                {"id": a["id"], "kind": a["kind"], "role": a["role"], "blueprint": a["blueprintId"],
                 "poseENU": {"x": a["pose"]["x"], "y": a["pose"]["y"], "z": a["pose"]["z"],
                             "yawRad": math.radians(a["pose"]["yawDeg"])}} for a in document["actors"]]}}
    return freeze_safety_fixture(value)


class Cloud:
    def __init__(self):
        self.events = []
        self.binding = None
        self.state = "ready"
        self.acks_seen = {}
        self.output = None

    def bind(self, run, binding):
        self.binding = deepcopy(binding)
        self.events.append(("bind", run))
        return self.query(run)

    def query(self, run):
        return {"binding": deepcopy(self.binding), "state": self.state, "runId": run,
            "safetyStopRequired": False, "commands": deepcopy(self.output["commands"] if self.output else []),
            "acks": deepcopy(self.acks_seen), "auditHash": "a" * 64}

    def frame(self, run, request):
        self.events.append(("frame", request["frameId"]))
        self.state = "awaiting-constraint-ack"
        self.output = {**output_header(request, "cloud_control"), "commands": [
            {"vehicleId": identity, "action": "stop", "targetSpeedMps": 0., "targetLane": None,
             "priority": index, "validUntilFrame": request["frameId"] + 1}
            for index, identity in enumerate(self.binding["vehicleIds"])]}
        return deepcopy(self.output)

    def acks(self, run, value):
        self.events.append((value["stage"], value["frameId"]))
        self.acks_seen[value["stage"]] = deepcopy(value)
        self.state = "ready" if value["stage"] == "native-readback" else "awaiting-native-ack"
        return self.query(run)

    def close(self, run):
        self.events.append(("close", run))
        self.state = "closed"
        return self.query(run)

    def abort(self, run, reason):
        self.events.append(("abort", reason))
        self.state = "aborted"
        return {**self.query(run), "safetyStopRequired": True}


def runtime_fixture(value):
    world = BackendWorld(value["scenario"]["authoringPlan"], 123)
    world.get_blueprint_library = Library
    with_collision_blueprint(world)
    world.get_map = lambda: NS(name=value["scenario"]["map"], to_opendrive=lambda: "fixture-road", get_spawn_points=lambda: [])
    carla = NS(**vars(CARLA))
    carla.WorldSettings = lambda: NS()
    carla.Rotation = lambda yaw=0., pitch=0., roll=0.: NS(yaw=yaw, pitch=pitch, roll=roll)
    archive, cloud = Archive(), Cloud()
    runtime = ExamRuntime(world, carla, MutationGate(lambda: world.id), Algorithms(), archive,
                          native_version="1.0.0", cloud_client=cloud)
    return runtime, world, archive, cloud


def test_four_vut_plan_is_distinct_and_cannot_reuse_single_ego_or_tampered_vehicle_set():
    value = plan()
    assert validate_exam_plan(value) == value
    assert validate_official_four_vut_plan(value["scenario"]["authoringPlan"])
    altered = deepcopy(value)
    altered["testedVehicleIds"][-1] = "unknown"
    with pytest.raises(ValueError): validate_exam_plan(altered)
    altered = deepcopy(value)
    altered["scenario"]["authoringPlan"]["schemaVersion"] = "aw-hil.official-scene-plan/1"
    del altered["scenario"]["authoringPlan"]["testedVehicleIds"]
    with pytest.raises(ValueError): validate_exam_plan(altered)


def test_per_vehicle_routes_are_exact_frozen_selected_navigation_and_not_shared_global_route():
    value = plan()
    value['objects'][1]['selectedInputs'].append({'inputId':'route_waypoints','frequencyHz':20.,'required':True})
    ids = value['testedVehicleIds']
    routes = {'contractVersion':'aw-hil.cloud-vehicle-routes/1','routes':[
        {'vehicleId':identity,'waypoints':[{'x':float(index),'y':0.,'z':0.},{'x':float(index),'y':20.,'z':0.}]}
        for index, identity in enumerate(ids)]}
    value['scenario']['vehicleRoutes'] = routes
    value['cloudBinding']['constraints']['conflictZones'] = [{'id':'shared','polygon':[
        {'x':-5.,'y':5.,'z':0.},{'x':5.,'y':5.,'z':0.},{'x':5.,'y':10.,'z':0.},{'x':-5.,'y':10.,'z':0.}]}]
    CloudExamRouter.validate_binding(value)
    router = CloudExamRouter(value, Cloud(), Algorithms())
    router.exchange = {'input':{'frameId':10}}
    router.commands = {identity:{'vehicleId':identity,'action':'proceed','targetSpeedMps':1.,'targetLane':None,
                               'priority':index,'validUntilFrame':10} for index,identity in enumerate(ids)}
    for index, identity in enumerate(ids):
        inputs = {}
        router.route(inputs,identity,NS(frame=10,timestamp=NS(elapsed_seconds=.5)))
        assert inputs['route_waypoints']['data'] == routes['routes'][index]['waypoints']
        assert inputs['route_waypoints']['data'] is not routes['routes'][index]['waypoints']
    bad = deepcopy(value); bad['scenario']['vehicleRoutes']['routes'][1]['vehicleId'] = ids[0]
    with pytest.raises(ValueError,match='identity'):CloudExamRouter.validate_binding(bad)
    bad = deepcopy(value);bad['objects'][1]['selectedInputs'].pop()
    with pytest.raises(ValueError,match='select route_waypoints'):CloudExamRouter.validate_binding(bad)
    bad = deepcopy(value);bad['scenario']['vehicleRoutes']['routes'][0]['waypoints'] = [
        {'x':100.,'y':0.,'z':0.},{'x':100.,'y':20.,'z':0.}]
    with pytest.raises(ValueError,match='cross the same'):CloudExamRouter.validate_binding(bad)


def test_cloud_policy_is_explicit_and_exactly_matches_frozen_registered_object():
    value = plan()
    value['objects'][0].update(version='shared-candidate-1',policyVersion='aw-hil.shared-conflict-reservation/1')
    value['cloudBinding'].update(implementationVersion='shared-candidate-1',runner='external',
                                 policyVersion='aw-hil.shared-conflict-reservation/1')
    value['cloudBinding']['constraints']['conflictZones'] = [{'id':'shared','polygon':[
        {'x':-5.,'y':5.,'z':0.},{'x':5.,'y':5.,'z':0.},{'x':5.,'y':10.,'z':0.},{'x':-5.,'y':10.,'z':0.}]}]
    CloudExamRouter.validate_binding(value)
    for change in (lambda v:v['cloudBinding'].pop('policyVersion'),
                   lambda v:v['objects'][0].pop('policyVersion'),
                   lambda v:v['cloudBinding'].update(policyVersion='aw-hil.cooperative/1')):
        bad = deepcopy(value);change(bad)
        with pytest.raises(ValueError,match='explicitly frozen'):CloudExamRouter.validate_binding(bad)


def test_four_native_vuts_share_one_clock_one_cloud_exchange_and_two_ack_stages():
    value = plan()
    runtime, world, archive, cloud = runtime_fixture(value)
    with patch("application.runtime.exam_runtime.NativeFrameCapture", Capture):
        runtime.start(value)
        result = runtime.wait(5)
    assert result["status"] == "completed", result
    assert world.spawn_count == 4 and world.registry == {}
    assert result["cleanup"]["confirmed"] and len(archive.frames) == 2
    bindings=result["evaluationSensorBindings"]
    assert {b["vehicleId"] for b in bindings}==set(value["testedVehicleIds"])
    assert len({b["sensorId"] for b in bindings})==4 and len({b["nativeActorId"] for b in bindings})==4
    assert all(b["algorithmInput"] is False and b["blueprintId"]=="sensor.other.collision" for b in bindings)
    assert {w[1] for w in world.writes if w[0]=="sensor-destroy"}=={b["sensorId"] for b in bindings}
    for frame in archive.frames:
        assert {row["vehicleId"] for row in frame["vehicles"]} == set(value["testedVehicleIds"])
        exchange = frame["cloudExchange"]
        assert exchange["input"]["frameId"] == frame["frameId"]
        assert len(exchange["input"]["inputs"]["cloud_bsm"]["data"]["vehicles"]) == 4
        for stage, key in (("constraint-applied", "constraintAck"), ("native-readback", "nativeAck")):
            request = exchange[key]["request"]
            assert request["stage"] == stage and len(request["acks"]) == 4
            for row in request["acks"]:
                command = next(command for command in exchange["output"]["commands"] if command["vehicleId"] == row["vehicleId"])
                assert row["commandHash"] == canonical_hash(command)
                assert row["nativeFrameId"] == (frame["frameId"] + 1 if key == "nativeAck" else None)
        for row in frame["vehicles"]:
            assert len(row["exchanges"]) == 1 and row["exchanges"][0]["algorithmId"] == "control-fixture"
            control_input = row["exchanges"][0]["input"]["inputs"]
            assert "collision" not in control_input
            assert control_input["target_speed"]["data"] == 0.
            assert control_input["constraints"]["data"]["cloudCommand"]["vehicleId"] == row["vehicleId"]
    assert [event[0] for event in cloud.events] == ["bind", "frame", "constraint-applied", "native-readback",
        "frame", "constraint-applied", "native-readback", "close"]
    assert not any(write[0] in {"physics", "weather"} for write in world.writes)


def test_cloud_router_cannot_ack_before_all_routes_or_claim_same_frame_native_completion():
    value = plan()
    cloud = Cloud()
    router = CloudExamRouter(value, cloud, Algorithms())
    router.open()
    actors = {identity: NS(id=index) for index, identity in enumerate(value["testedVehicleIds"], 1)}
    native = NS(get_transform=lambda: NS(location=NS(x=1., y=2., z=3.), rotation=NS(yaw=0.)),
                get_velocity=lambda: NS(x=0., y=0., z=0.))
    snapshot = NS(frame=10, timestamp=NS(elapsed_seconds=.5), find=lambda actor: native)
    router.begin(snapshot, actors, 1)
    with pytest.raises(FrameUnavailable): router.ack_constraints()
    for identity in value["testedVehicleIds"]: router.route({}, identity, snapshot)
    router.ack_constraints()
    with pytest.raises(FrameUnavailable): router.ack_native(10)
    router.ack_native(11)


def test_unconfirmed_native_cloud_ack_fails_run_and_preserves_incident_then_cleans_owned_actors():
    value = plan()
    runtime, world, archive, cloud = runtime_fixture(value)
    original = cloud.acks
    def acks(run, request):
        result = original(run, request)
        if request["stage"] == "native-readback": result["state"] = "degraded"
        return result
    cloud.acks = acks
    with patch("application.runtime.exam_runtime.NativeFrameCapture", Capture):
        runtime.start(value)
        result = runtime.wait(5)
    assert result["status"] == "failed" and "ACK" in result["reason"]
    assert len(archive.frames) == 0 and len(archive.incidents) == 1
    assert result["cleanup"]["confirmed"] and world.registry == {}
    assert result["cloudCleanupReceipt"]["state"] == "aborted"
    assert cloud.events[-1][0] == "abort"


def test_cloud_disconnect_preserves_incident_and_cleans_all_four_native_fixture_actors():
    value=plan();runtime,world,archive,cloud=runtime_fixture(value)
    def unavailable(*args):raise OSError('explicit cloud connection lost')
    cloud.frame=unavailable
    with patch('application.runtime.exam_runtime.NativeFrameCapture',Capture):
        runtime.start(value);result=runtime.wait(5)
    assert result['status']=='failed' and 'connection lost' in result['reason']
    assert result['cleanup']['confirmed'] and world.registry=={}
    assert not archive.frames and len(archive.incidents)==1
    assert result['cloudCleanupReceipt']['state']=='aborted'
    assert any(row[0]=='control' for row in world.writes) or result['safeStopReceipts']


@pytest.mark.parametrize('code,detail',[("algorithm_rejected","explicit-negative-test: reject"),
                                      ("timeout","algorithm reply deadline"),("crashed","algorithm process closed stdout")])
def test_external_registry_failure_preserves_original_code_receipt_and_native_cleanup(code,detail):
    value=plan();value['cloudBinding']['runner']='external'
    runtime,world,archive,cloud=runtime_fixture(value)
    class RefusingAlgorithms:
        def lease(self, identity, run, vehicle):return {'leaseId':identity+'-lease','configurationHashes':{identity:next(row['configurationHash']for row in value['objects']if row['id']==identity)}}
        def release(self, lease):return {'released':True}
        def exchange(self, lease, request):
            receipts=[]
            if code=='algorithm_rejected':
                output=output_header(request,'cloud_control','rejected',detail)
                receipts=[{'algorithmId':value['objects'][0]['id'],'status':'rejected','candidate_output':output}]
            return {'contractVersion':EXAM_VERSION,'leaseId':lease,'status':'rejected','output':None,
                    'reason':code,'detail':detail,'receipts':receipts,'released':True,
                    'safety':{'status':'safe-stop','reason':code}}
    runtime.algorithms=RefusingAlgorithms()
    with patch('application.runtime.exam_runtime.NativeFrameCapture',Capture):
        runtime.start(value);result=runtime.wait(5)
    assert result['status']=='failed' and code in result['reason'] and 'invalid_fields' not in result['reason']
    assert result['cleanup']['confirmed'] and world.registry=={}
    assert not archive.frames and len(archive.incidents)==1
    exchange=archive.incidents[0]['cloudExchange']
    assert exchange['failureCode']==code and exchange['failureDetail']==detail
    assert exchange['algorithmReceipt']['reason']==code and exchange['algorithmReceipt']['released']
    assert exchange['output']['status']=='rejected' if code=='algorithm_rejected' else exchange['output'] is None
    assert result['cloudCleanupReceipt']['state']=='aborted'


@pytest.mark.parametrize("action,target_lane",[("change-lane",None),("proceed","native-lane-2")])
def test_lane_maneuver_without_vehicle_semantic_ack_fails_before_constraint_ack_or_control_dispatch(action,target_lane):
    value=plan()
    value["cloudBinding"]["constraints"]["allowedLanes"]=["native-lane-2"]
    runtime,world,archive,cloud=runtime_fixture(value)
    frame=cloud.frame
    def lane_command(run,request):
        output=frame(run,request)
        output["commands"][0].update(action=action,targetLane=target_lane)
        cloud.output=deepcopy(output)
        return output
    cloud.frame=lane_command
    with patch("application.runtime.exam_runtime.NativeFrameCapture",Capture):
        runtime.start(value);result=runtime.wait(5)
    assert result["status"]=="failed" and "lane maneuver unsupported" in result["reason"]
    assert result["cleanup"]["confirmed"] and world.registry=={}
    assert not any(event[0] in {"constraint-applied","native-readback"} for event in cloud.events)
    assert len(archive.frames)==0 and len(archive.incidents)==1
    assert archive.incidents[0]["cloudExchange"]["output"]["commands"][0]["action"]==action
