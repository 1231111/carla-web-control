"""Freeze/ownership and public auth boundaries, using private temporary stores."""
from copy import deepcopy
from pathlib import Path
from types import SimpleNamespace as NS
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from modules.platform.modules.tasks.domain.exam_tasks import ExamTasks
from modules.platform.modules.tasks.api.exam import build_exam_router


ACTOR={"id":"operator","role":"operator"}


def fixture():
    actor={"id":"ego","role":"ego","kind":"vehicle","blueprintId":"vehicle.official","pose":{"x":0.,"y":0.,"z":.3,"yawDeg":0.},"route":[]}
    scene={"scenarioId":"scene","versionId":"version","snapshot":{}}
    closure={"road":{"fileSha256":"a"*64},"document":{"actors":[actor]}}
    source={"worldConnected":True,"map":{"name":"official-map","opendriveSha256":"a"*64}}
    obj={"id":"control","state":"ready","check":{"status":"ready"},"type":"control","implementationVersion":"1","configurationHash":"b"*64,"deadlineMs":1000.,"outputMode":"control", "selectedInputs":[{"inputId":k,"frequencyHz":20.,"required":True} for k in ("ego_state","target_speed")]}
    body={"scenarioId":"scene","scenarioVersionId":"version","algorithmIds":["control"],"mode":"single","frameCount":5,"seed":7,"sensorConfig":{},"targetSpeedMps":1.,"route":[{"x":0.,"y":0.,"z":0.},{"x":10.,"y":0.,"z":0.}],"evaluation":{"contractVersion":"aw-hil.exam-criteria/1","thresholds":{"control":{"response_rate":{"operator":">=","value":1.,"unit":"ratio"}}}}}
    return body,scene,closure,[obj],source


def test_frozen_versions_are_immutable_and_other_user_cannot_read(tmp_path):
    store=ExamTasks(tmp_path);body,scene,closure,configs,source=fixture()
    value=store.freeze(body,ACTOR,scene,closure,configs,source)
    configs[0]["implementationVersion"]="edited"
    assert store.get(value["id"],ACTOR)["frozen"]["objects"][0]["version"]=="1"
    with pytest.raises(PermissionError):store.get(value["id"],{"id":"other","role":"operator"})
    with pytest.raises(FileExistsError):store._publish("tasks",value["id"],{**value,"configurationHash":"edited"})
    assert store.list({"id":"other","role":"operator"})==[]
    binding=value["frozen"]["evaluationSensors"]["collision"]
    assert binding=={"contractVersion":"aw-hil.evaluation-sensor-binding/1","source":"carla-native-event",
        "blueprintId":"sensor.other.collision","binding":"per-tested-vehicle","algorithmInput":False}
    assert all(s["inputId"]!="collision" for obj in value["frozen"]["objects"] for s in obj["selectedInputs"])
    frozen=value["frozen"]
    assert frozen["contractVersion"] == "aw-hil.exam-run/2"
    assert frozen["determinism"] == {"contractVersion":"aw-hil.determinism/2","seed":7,"seedSource":"task-author",
        "python":{"method":"random.seed","seed":7},"numpy":{"method":"numpy.random.seed","seed":7},
        "trafficManager":{"status":"not-applicable","reason":"formal-exam-does-not-use-traffic-manager"}}
    safety=frozen["safetyObservation"]
    assert safety["contractVersion"] == "aw-hil.safety-plan/2"
    assert safety["expectedSources"] == [{"sourceId":"collision:ego","kind":"collision","participantId":"ego","sourceClass":"carla-event-only"}]
    assert safety["geometry"] == {"source":"actor.bounding_box+snapshot.find","metric":"oriented-bounding-box-overlap",
        "inflationFactor":1.0,"overlapToleranceM":1e-7,"expectedPairs":[]}
    assert safety["eventDelivery"] == {"contractVersion":"aw-hil.safety-event-delivery/1","graceFrames":2,
        "beyondGrace":"fail-and-insufficient","identicalDuplicates":"deduplicate",
        "conflictingDuplicates":"insufficient","droppedEvents":"insufficient"}


@pytest.mark.parametrize("mutate",[
    lambda body,config,source:config[0].update(state="registered"),
    lambda body,config,source:source["map"].update(opendriveSha256="c"*64),
    lambda body,config,source:config[0]["selectedInputs"][0].update(frequencyHz=10.),
    lambda body,config,source:body.update(evaluation={}),
    lambda body,config,source:body.update(route=[]),
])
def test_failed_preconditions_do_not_publish_a_task(tmp_path,mutate):
    store=ExamTasks(tmp_path);body,scene,closure,configs,source=fixture()
    mutate(body,configs,source)
    with pytest.raises(ValueError):store.freeze(body,ACTOR,scene,closure,configs,source)
    assert store.list(ACTOR)==[]


@pytest.mark.parametrize("seed", [None, -1, 2**32, True, "7"])
def test_formal_freeze_requires_a_bounded_integer_seed(tmp_path, seed):
    store=ExamTasks(tmp_path);body,scene,closure,configs,source=fixture()
    if seed is None: body.pop("seed")
    else: body["seed"]=seed
    with pytest.raises(ValueError, match="随机种子"):
        store.freeze(body,ACTOR,scene,closure,configs,source)
    assert store.list(ACTOR)==[]


def test_client_cannot_submit_safety_or_determinism_roster(tmp_path):
    store=ExamTasks(tmp_path);body,scene,closure,configs,source=fixture()
    body["safetyObservation"]={};
    with pytest.raises(ValueError, match="字段不完整"):
        store.freeze(body,ACTOR,scene,closure,configs,source)


def test_freeze_expected_roster_is_from_published_participants_lights_and_event_ids(tmp_path):
    body,scene,closure,configs,source=fixture()
    ego=closure['document']['actors'][0]
    other={**deepcopy(ego),'id':'npc','role':'traffic'}
    light={**deepcopy(ego),'id':'lamp','role':'static','kind':'traffic-light','blueprintId':'traffic.traffic_light'}
    closure['document']['actors'].extend([other,light])
    closure['document']['script']={'events':[{'id':'npc-stop','actorId':'npc','trigger':{'type':'time'}}]}
    store=ExamTasks(tmp_path)
    record=store.freeze(body,ACTOR,scene,closure,configs,source);frozen=record['frozen']
    assert [r['sourceId'] for r in frozen['safetyObservation']['expectedSources']]==[
        'collision:ego','collision:npc','script-trigger:npc-stop','traffic-light:lamp']
    assert frozen['safetyObservation']['geometry']['expectedPairs']==[
        {'sourceId':'geometry:ego:npc','egoActorId':'ego','participantActorId':'npc'}]
    assert frozen['safetyObservation']['roster'][1]=={'participantId':'npc','role':'traffic','kind':'vehicle',
        'collisionSourceId':'collision:npc','trafficLightSourceId':None,'scriptTriggerIds':['script-trigger:npc-stop']}
    assert all('sensorId' not in row for row in frozen['safetyObservation']['expectedSources'])
    assert not any(key in frozen['determinism'] for key in ('status','applicationEvidence','pythonVersion','numpyVersion'))
    original=store.get(record['id'],ACTOR)
    body['seed']=0;closure['document']['actors'].pop()
    assert store.get(record['id'],ACTOR)==original


def test_repeat_freeze_preserves_same_seed_and_policy_but_has_new_task_and_run(tmp_path):
    body,scene,closure,configs,source=fixture();store=ExamTasks(tmp_path)
    one=store.freeze(body,ACTOR,scene,closure,configs,source)
    two=store.freeze(body,ACTOR,scene,closure,configs,source)
    assert one['id']!=two['id'] and one['runId']!=two['runId']
    assert one['frozen']['determinism']==two['frozen']['determinism']
    assert one['frozen']['safetyObservation']==two['frozen']['safetyObservation']
    assert one['configurationHash']!=two['configurationHash']


def test_published_cyclist_is_a_collision_participant_and_geometry_target(tmp_path):
    body,scene,closure,configs,source=fixture()
    cyclist={**deepcopy(closure['document']['actors'][0]),'id':'bike','role':'traffic','kind':'cyclist'}
    closure['document']['actors'].append(cyclist)
    safety=ExamTasks(tmp_path).freeze(body,ACTOR,scene,closure,configs,source)['frozen']['safetyObservation']
    assert any(row['sourceId']=='collision:bike' for row in safety['expectedSources'])
    assert any(row['participantActorId']=='bike' for row in safety['geometry']['expectedPairs'])


@pytest.mark.parametrize('kind',['late','drop','duplicate'])
def test_observation_fault_requires_deliberate_freeze_and_keeps_original_request(tmp_path,kind):
    body,scene,closure,configs,source=fixture();store=ExamTasks(tmp_path)
    normal=store.freeze(body,ACTOR,scene,closure,configs,source)
    assert 'observationFault' not in normal['frozen']
    body['observationFault']={'kind':kind,'participantId':'ego'}
    faulted=store.freeze(body,ACTOR,scene,closure,configs,source)
    expected={'kind':kind,'participantId':'ego'}
    if kind=='late':expected['delayFrames']=1
    elif kind=='duplicate':expected['conflicting']=False
    assert faulted['frozen']['observationFault']==expected
    assert faulted['frozen']['determinism']==normal['frozen']['determinism']
    assert faulted['frozen']['safetyObservation']==normal['frozen']['safetyObservation']
    body['observationFault']['participantId']='edited'
    assert store.get(faulted['id'],ACTOR)['frozen']['observationFault']['participantId']=='ego'


@pytest.mark.parametrize('fault',[None,{}, {'kind':'invent','participantId':'ego'},
    {'kind':'late','participantId':'not-in-scene'},{'kind':'late','participantId':'lamp'},
    {'kind':'late','participantId':'ego','seed':1},{'kind':['late'],'participantId':'ego'},
    {'kind':'late','participantId':['ego']}])
def test_invalid_observation_fault_or_non_collider_is_rejected_before_publish(tmp_path,fault):
    body,scene,closure,configs,source=fixture();store=ExamTasks(tmp_path)
    lamp={**deepcopy(closure['document']['actors'][0]),'id':'lamp','kind':'traffic-light','role':'static'}
    closure['document']['actors'].append(lamp);body['observationFault']=fault
    with pytest.raises(ValueError,match='观测故障'):
        store.freeze(body,ACTOR,scene,closure,configs,source)
    assert store.list(ACTOR)==[]


@pytest.mark.parametrize('value',[None,0,61,True,2.5,'2'])
def test_event_grace_frames_are_frozen_bounded_integers(tmp_path,value):
    body,scene,closure,configs,source=fixture();body['eventGraceFrames']=value
    with pytest.raises(ValueError,match='事件交付宽限'):
        ExamTasks(tmp_path).freeze(body,ACTOR,scene,closure,configs,source)


@pytest.mark.parametrize('fault',[
    {'kind':'late','participantId':'ego','delayFrames':0},
    {'kind':'late','participantId':'ego','delayFrames':61},
    {'kind':'late','participantId':'ego','delayFrames':True},
    {'kind':'late','participantId':'ego','delayFrames':'1'},
    {'kind':'late','participantId':'ego','conflicting':True},
    {'kind':'drop','participantId':'ego','delayFrames':1},
    {'kind':'duplicate','participantId':'ego','conflicting':1},
    {'kind':'duplicate','participantId':'ego','delayFrames':1}])
def test_fault_type_specific_delivery_fields_are_strict(tmp_path,fault):
    body,scene,closure,configs,source=fixture();body['observationFault']=fault
    with pytest.raises(ValueError):ExamTasks(tmp_path).freeze(body,ACTOR,scene,closure,configs,source)


def test_explicit_event_delivery_and_fault_values_are_immutable(tmp_path):
    body,scene,closure,configs,source=fixture();body['eventGraceFrames']=3
    body['observationFault']={'kind':'late','participantId':'ego','delayFrames':5}
    record=ExamTasks(tmp_path/'late').freeze(body,ACTOR,scene,closure,configs,source)
    assert record['frozen']['safetyObservation']['eventDelivery']['graceFrames']==3
    assert record['frozen']['observationFault']['delayFrames']==5
    body['observationFault']={'kind':'duplicate','participantId':'ego','conflicting':True}
    record=ExamTasks(tmp_path/'conflict').freeze(body,ACTOR,scene,closure,configs,source)
    assert record['frozen']['observationFault']==body['observationFault']


@pytest.mark.parametrize('occurrence',['first','all'])
def test_multi_participant_fault_scope_and_occurrence_are_frozen_without_changing_roster(tmp_path,occurrence):
    body,scene,closure,configs,source=fixture()
    closure['document']['actors'].append({**deepcopy(closure['document']['actors'][0]),'id':'npc','role':'traffic'})
    normal=ExamTasks(tmp_path/'normal').freeze(body,ACTOR,scene,closure,configs,source)
    fault={'kind':'drop','participantId':'ego','participantIds':['ego','npc'],'occurrence':occurrence}
    body['observationFault']=deepcopy(fault)
    store=ExamTasks(tmp_path/'fault');record=store.freeze(body,ACTOR,scene,closure,configs,source)
    assert record['frozen']['observationFault']==fault
    assert record['frozen']['safetyObservation']==normal['frozen']['safetyObservation']
    assert record['frozen']['determinism']==normal['frozen']['determinism']
    body['observationFault']['participantIds'].pop()
    assert store.get(record['id'],ACTOR)['frozen']['observationFault']==fault


@pytest.mark.parametrize('extras',[
    {'participantIds':None},{'participantIds':'ego'},{'participantIds':[]},
    {'participantIds':['ego','ego']},{'participantIds':['npc','ego']},
    {'participantIds':['ego','absent']},{'participantIds':['ego','lamp']},
    {'participantIds':['ego',{}]},{'participantIds':['ego',True]},
    {'occurrence':None},{'occurrence':True},{'occurrence':[]},{'occurrence':'each'},
])
def test_fault_scope_rejects_unpublished_noncollider_duplicate_or_misordered_participants(tmp_path,extras):
    body,scene,closure,configs,source=fixture()
    actor=closure['document']['actors'][0]
    closure['document']['actors'].extend([{**deepcopy(actor),'id':'npc','role':'traffic'},
        {**deepcopy(actor),'id':'lamp','role':'static','kind':'traffic-light'}])
    body['observationFault']={'kind':'drop','participantId':'ego',**extras}
    store=ExamTasks(tmp_path)
    with pytest.raises(ValueError,match='观测故障'):store.freeze(body,ACTOR,scene,closure,configs,source)
    assert store.list(ACTOR)==[]


def test_public_exam_never_accepts_legacy_identity_header_without_redis_session(tmp_path):
    runtime=NS(principal_from_request=lambda request,users:None,users={},management_store=NS(base_dir=tmp_path),ok=lambda value:{"code":0,"data":value})
    app=FastAPI();app.include_router(build_exam_router(runtime))
    client=TestClient(app)
    for method,path in (("GET","/input-catalog"),("GET","/tasks"),("POST","/tasks"),("POST","/algorithms")):
        response=client.request(method,"/api/v1/exam"+path,headers={"X-AW-User":"admin"},json={})
        assert response.status_code==401


def test_single_stage_freezes_real_upstream_separately_from_the_tested_object(tmp_path):
    store=ExamTasks(tmp_path);body,scene,closure,configs,source=fixture()
    upstream=deepcopy(configs[0]);upstream.update(id="perception",type="perception",outputMode="objects")
    upstream["selectedInputs"]=[{"inputId":"lidar_points","frequencyHz":20.,"required":True}]
    body["supportAlgorithmIds"]=["perception"]
    body["sensorConfig"]={"lidar_points":{"attributes":{"sensor_tick":.05},"mount":{"x":0.,"y":0.,"z":2.}}}
    record=store.freeze(body,ACTOR,scene,closure,[upstream,*configs],source)
    assert record["frozen"]["testedAlgorithmIds"]==["control"]
    assert [row["id"] for row in record["frozen"]["objects"]]==["perception","control"]
    assert set(record["frozen"]["evaluation"]["thresholds"])=={"control"}


def test_unsupported_sensor_or_excess_duration_is_rejected_before_publishing(tmp_path):
    store=ExamTasks(tmp_path)
    for change in (lambda b,c:c["document"].update(durationS=.1),
                   lambda b,c:b.update(sensorConfig={"invented_sensor":{}}),
                   lambda b,c:b.update(sensorConfig={"imu":{"attributes":{"sensor_tick":.1},"mount":{"x":0.,"y":0.,"z":0.}}})):
        body,scene,closure,configs,source=fixture();change(body,closure)
        with pytest.raises(ValueError):store.freeze(body,ACTOR,scene,closure,configs,source)
    assert store.list(ACTOR)==[]


def test_evaluation_revisions_preserve_old_result_and_idempotent_content(tmp_path):
    store=ExamTasks(tmp_path);body,scene,closure,configs,source=fixture()
    task=store.freeze(body,ACTOR,scene,closure,configs,source);run=task['runId']
    first={'contractVersion':'aw-hil.exam-evaluation/1','runId':run,'verdict':'inconclusive'}
    one=store.save_evaluation(run,ACTOR,first)
    assert store.save_evaluation(run,ACTOR,deepcopy(first))==one
    old_bytes=(tmp_path/'evaluations'/(run+'.json')).read_bytes()
    revised={**first,'verdict':'failed','scriptEvaluation':{'verdict':'failed'}}
    two=store.save_evaluation(run,{'id':'admin','role':'admin'},revised)
    assert two['revisionId']!=one['revisionId']
    assert (tmp_path/'evaluations'/(run+'.json')).read_bytes()==old_bytes
    stored=store.get(two['revisionId'],ACTOR,'evaluation-revisions/'+run)
    assert stored['ownerId']==ACTOR['id']and stored['evaluation']==revised
    assert len(list((tmp_path/'evaluation-revisions'/run).glob('*.json')))==2


def test_exact_official_bound_light_provider_is_available_but_unbound_not(tmp_path):
    body,scene,closure,configs,source=fixture()
    configs[0]['selectedInputs'].append({'inputId':'traffic_light_observation','frequencyHz':20.,'required':True})
    configs[0].update(type='planning',outputMode='trajectory')
    configs[0]['selectedInputs']=[{'inputId':k,'frequencyHz':20.,'required':True}for k in ('ego_state','perception_objects','route_waypoints','traffic_light_observation')]
    perception=deepcopy(configs[0]);perception.update(id='support',type='perception',outputMode='objects')
    perception['selectedInputs']=[{'inputId':'lidar_points','frequencyHz':20.,'required':True}]
    body.update(supportAlgorithmIds=['support'],sensorConfig={'lidar_points':{'attributes':{'sensor_tick':.05},'mount':{'x':0.,'y':0.,'z':2.}}},
        evaluation={'contractVersion':'aw-hil.exam-criteria/1','thresholds':{'planning':{'response_rate':{'operator':'>=','value':1.,'unit':'ratio'}}}})
    closure.update(schemaVersion='aw-hil.official-scene-plan/1',nativeSource={'opendriveSha256':'a'*64})
    light={'id':'signal','role':'static','kind':'traffic-light','blueprintId':'traffic.traffic_light','pose':{'x':1.,'y':1.,'z':0.,'yawDeg':0.},
        'route':[],'nativeBinding':{'nativeActorId':11,'worldId':'10','nativeMapName':'official-map','opendriveSha256':'a'*64}}
    closure['document']['actors'].append(light);closure['document']['script']={'stopLines':[{'id':'line','signalActorId':'signal'}]}
    record=ExamTasks(tmp_path/'valid').freeze(body,ACTOR,scene,closure,[perception,*configs],source)
    assert any(s['inputId']=='traffic_light_observation'for s in record['frozen']['objects'][1]['selectedInputs'])
    closure['document']['actors'][1].pop('nativeBinding')
    with pytest.raises(ValueError):ExamTasks(tmp_path/'invalid').freeze(body,ACTOR,scene,closure,[perception,*configs],source)


def test_cloud_four_freezes_each_exact_route_and_never_overrides_published_routes(tmp_path):
    body, scene, closure, configs, source = fixture()
    ego = closure['document']['actors'][0]
    for index in range(1, 4):
        other = deepcopy(ego); other.update(id='v'+str(index+1), role='traffic')
        other['pose']['x'] += index*10
        closure['document']['actors'].append(other)
    ids = [a['id'] for a in closure['document']['actors']]
    closure.update(schemaVersion='aw-hil.official-four-vut-plan/1', testedVehicleIds=ids,
                   nativeSource={'opendriveSha256':'a'*64})
    control = configs[0]
    control['selectedInputs'] = [{'inputId':key,'frequencyHz':20.,'required':True}
                                for key in ('ego_state','target_speed','constraints','route_waypoints')]
    cloud = deepcopy(control); cloud.update(id='cloud',type='cloud_control',outputMode='commands')
    cloud.update(implementationVersion='shared-candidate-1',policyVersion='aw-hil.shared-conflict-reservation/1',
                 configuration={'policyVersion':'aw-hil.shared-conflict-reservation/1'})
    cloud['selectedInputs'] = [{'inputId':'cloud_bsm','frequencyHz':20.,'required':True}]
    routes = {'contractVersion':'aw-hil.cloud-vehicle-routes/1','routes':[
        {'vehicleId':v,'waypoints':[{'x':float(i),'y':0.,'z':0.},{'x':float(i),'y':20.,'z':0.}]}
        for i,v in enumerate(ids)]}
    body.update(mode='cloud-four',algorithmIds=['cloud','control'],vehicleRoutes=routes,
        cloudConstraints={'maxSpeedMps':1.,'allowedLanes':[],'priorityOrder':ids,'conflictZones':[
            {'id':'shared','polygon':[{'x':-5.,'y':5.,'z':0.},{'x':5.,'y':5.,'z':0.},
                                      {'x':5.,'y':10.,'z':0.},{'x':-5.,'y':10.,'z':0.}]}]},
        evaluation={'contractVersion':'aw-hil.exam-criteria/1','thresholds':{
            'cloud_control':{'response_rate':{'operator':'>=','value':1.,'unit':'ratio'}},
            'control':{'response_rate':{'operator':'>=','value':1.,'unit':'ratio'}}}})
    record = ExamTasks(tmp_path/'valid').freeze(body,ACTOR,scene,closure,[cloud,control],source)
    assert record['frozen']['scenario']['vehicleRoutes'] == routes
    assert record['frozen']['objects'][0]['version'] == 'shared-candidate-1'
    assert record['frozen']['objects'][0]['policyVersion'] == cloud['policyVersion']
    assert record['frozen']['cloudBinding']['policyVersion'] == cloud['policyVersion']
    bad_cloud = deepcopy(cloud);bad_cloud['configuration']['policyVersion'] = 'aw-hil.cooperative/1'
    with pytest.raises(ValueError,match='已体检对象配置不符'):
        ExamTasks(tmp_path/'invalid-policy').freeze(body,ACTOR,scene,closure,[bad_cloud,control],source)
    routes['routes'][1]['waypoints'][1]['y'] = 999.
    assert record['frozen']['scenario']['vehicleRoutes']['routes'][1]['waypoints'][1]['y'] == 20.
    closure['document']['actors'][1]['route'] = [{'x':1.,'y':1.,'z':0.},{'x':2.,'y':2.,'z':0.}]
    with pytest.raises(ValueError,match='不能覆盖已发布车辆路线'):
        ExamTasks(tmp_path/'invalid').freeze(body,ACTOR,scene,closure,[cloud,control],source)
