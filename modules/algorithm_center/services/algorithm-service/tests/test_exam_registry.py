"""Actual child processes and strict six-object slot orchestration, no CARLA/hardware."""
from __future__ import annotations
import asyncio
from copy import deepcopy
import importlib.util
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
SPEC = importlib.util.spec_from_file_location("_exam_algorithm_service", ROOT / "main.py")
service = importlib.util.module_from_spec(SPEC); SPEC.loader.exec_module(service)
from cluster_runtime.exam_contracts import ContractError, canonical_hash, contract_for, output_header, safe_stop, validate_output, no_ground_truth
from cluster_runtime.input_catalog import CATALOG, fixed_check_frame, get_input_catalog, select_frame_inputs, validate_selected_inputs
registry_module = importlib.import_module("_aw_hil_algorithm_service.application.exam_registry")
ExamRegistry = registry_module.ExamRegistry
AdapterError = registry_module.AdapterError

SELECT = {
 "perception": ["camera_image"], "localization": ["gnss", "imu"],
 "planning": ["localization_pose", "perception_objects", "route_waypoints"],
 "control": ["ego_state", "target_speed"], "end_to_end": ["camera_image"], "cloud_control": ["cloud_bsm"]}

def selections(kind): return [dict(inputId=k, frequencyHz=20., required=True) for k in SELECT[kind]]

def registration(kind, command, *, mode=None):
    return dict(name="test-"+kind, type=kind, contractVersion=contract_for(kind), implementationVersion="fixture-1",
        transport={"kind":"process", "command":command}, selectedInputs=selections(kind), timeoutMs=1000.,
        resource={"cpuCores":1.,"memoryMb":128,"gpuCount":0}, outputMode=mode or {"perception":"objects","localization":"pose","planning":"trajectory","control":"control","end_to_end":"control","cloud_control":"commands"}[kind])

WORKER = r'''
import json,sys,os,time
for line in sys.stdin:
 f=json.loads(line); kind=f['contractVersion'].split('/')[0]
 if 'crash' in sys.argv: sys.exit(7)
 if 'timeout' in sys.argv: time.sleep(2)
 out={k:f[k] for k in ('contractVersion','runId','vehicleId','frameId','simTimeSec','deadlineMs')}
 out.update(type=kind,status='ok',reason='fixed-protocol-fixture')
 v={'x':0.,'y':0.,'z':0.}
 if kind=='perception':out['objects']=[]
 elif kind=='localization':out.update(pose={'positionM':v,'orientationRad':v},velocityMps=v,confidence=1.)
 elif kind=='planning' or kind=='end_to_end' and 'trajectory' in sys.argv:out.update(trajectory=[{'timeSec':0.,'positionM':v,'headingRad':0.,'speedMps':0.}],targetSpeedMps=0.,**({'behavior':'stop'} if kind=='planning' else {}))
 elif kind in ('control','end_to_end'):out['control']={'throttle':0.,'brake':1.,'steer':0.}
 else:out['commands']=[{'vehicleId':r['vehicleId'],'action':'stop','targetSpeedMps':0.,'targetLane':None,'priority':0,'validUntilFrame':f['frameId']}for r in f['inputs']['cloud_bsm']['data']['vehicles']]
 if 'wrong' in sys.argv:out['frameId']+=1
 if 'nan' in sys.argv:out['control']['steer']=float('nan')
 if f['runId']!='health-fixture' and 'formal-crash' in sys.argv:sys.exit(8)
 if f['runId']!='health-fixture' and 'formal-slow' in sys.argv:time.sleep(.08)
 if f['runId']!='health-fixture' and 'formal-jump' in sys.argv:out['control']['steer']=.8
 if f['runId']!='health-fixture' and 'formal-reject' in sys.argv:
  out.pop('control',None);out.update(status='rejected',reason='camera detections missing; token=private-value')
 if 'stderr-secret' in sys.argv:print('SENSITIVE_TOKEN',file=sys.stderr)
 print(json.dumps(out),flush=True)
'''

class ExamContractsTests(unittest.TestCase):
    def test_catalog_selection_truth_and_frequency_fail_closed(self):
        self.assertEqual(len(get_input_catalog()),22)
        for kind in SELECT:
            frame=fixed_check_frame(kind,selections(kind));self.assertEqual(set(frame['inputs']),set(SELECT[kind]))
            for observation in frame['inputs'].values():self.assertTrue(observation['fixture'])
        for kind in SELECT:
            with self.assertRaises(ContractError):validate_selected_inputs(kind,[dict(inputId='gt_objects',frequencyHz=20,required=True)])
        with self.assertRaises(ContractError):validate_selected_inputs('control',selections('control'),{'ego_state':10.,'target_speed':20.})
        with self.assertRaises(ContractError):no_ground_truth({'nested':{'gt_traffic_lights':[]}})
        with self.assertRaises(ContractError):validate_selected_inputs('end_to_end',[dict(inputId='perception_objects',frequencyHz=20,required=True)])

    def test_selected_only_and_same_frame_binary_hash_and_units(self):
        frame=fixed_check_frame('perception',selections('perception'))
        frame['inputs']['ego_state']=fixed_check_frame('control',selections('control'))['inputs']['ego_state']
        picked=select_frame_inputs(frame,'perception',selections('perception'));self.assertEqual(set(picked['inputs']),{'camera_image'})
        for edit in [lambda f:f['inputs']['camera_image'].update(frameId=2),lambda f:f['inputs']['camera_image']['data'].update(sha256='bad'),lambda f:f['inputs']['camera_image'].update(unit='m'),lambda f:f['inputs']['camera_image']['data'].update(payload=[1,2])]:
            bad=deepcopy(picked);edit(bad)
            with self.assertRaises(ContractError):select_frame_inputs(bad,'perception',selections('perception'))
        safety=safe_stop(picked,'timeout');self.assertEqual(safety['status'],'safe-stop');self.assertEqual(safety['control']['brake'],1)

    def test_georeference_is_static_map_metadata_and_rejects_degenerate_plane(self):
        selected = [dict(inputId='gnss', frequencyHz=20., required=True), dict(inputId='map_lanes', frequencyHz=20., required=True)]
        frame = fixed_check_frame('localization', selected)
        geo = dict(latitudeDeg=30., longitudeDeg=106., altitudeM=5., latitudePerMeterEast=0., latitudePerMeterNorth=.00001, longitudePerMeterEast=.00001, longitudePerMeterNorth=0.)
        frame['inputs']['map_lanes']['data']['georeference'] = geo
        self.assertEqual(select_frame_inputs(frame, 'localization', selected)['inputs']['map_lanes']['data']['georeference'], geo)
        geo['longitudePerMeterEast'] = 0.
        with self.assertRaises(ContractError): select_frame_inputs(frame, 'localization', selected)

    def test_observed_lights_allow_only_bounded_frozen_perpendicular_stop_lines(self):
        selected=selections('planning')+[dict(inputId='traffic_light_observation',frequencyHz=20.,required=True)]
        frame=fixed_check_frame('planning',selected)
        line={'id':'stop-1','start':{'x':10.,'y':-2.,'z':0.},'end':{'x':10.,'y':2.,'z':0.},'approachYawDeg':0.}
        light={'id':'signal-1','position':{'x':10.,'y':0.,'z':3.},'state':'red','stopLines':[line]}
        frame['inputs']['traffic_light_observation']['data']=[light]
        self.assertEqual(select_frame_inputs(frame,'planning',selected)['inputs']['traffic_light_observation']['data'][0]['stopLines'],[line])
        for edit in (lambda light:light['stopLines'][0].update(end=deepcopy(line['start'])),lambda light:light['stopLines'][0].update(approachYawDeg=90),lambda light:light['stopLines'].append(deepcopy(line)),lambda light:light.update(stopLines=[deepcopy(line)]*17),lambda light:light.update(scriptIntendedState='red')):
            bad=deepcopy(frame);edit(bad['inputs']['traffic_light_observation']['data'][0])
            with self.assertRaises(ContractError):select_frame_inputs(bad,'planning',selected)

class RegistryProcessTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.addCleanup(self.temp.cleanup)
        self.worker=Path(self.temp.name)/'fixture.py';self.worker.write_text(WORKER,encoding='utf8')
        self.registry=ExamRegistry(Path(self.temp.name)/'registry',slots=8);self.addCleanup(self.registry.close)
    def config(self,kind,*args):return registration(kind,[sys.executable,'-B','-u',str(self.worker),*args])
    def ready(self,kind):
        record=self.registry.register(self.config(kind));checked=self.registry.check(record['id'])
        self.assertEqual(checked['state'],'ready',checked);self.assertTrue(checked['check']['restartRecoveryChecked']);return record['id']
    def test_actual_process_health_all_six_and_immutable_persistent_version(self):
        for kind in SELECT:
            identity=self.ready(kind);record=self.registry.get(identity)
            self.assertEqual(record['type'],kind);self.assertNotIn('command',record['configuration']['transport'])
            lease=self.registry.lease(dict(algorithmId=identity,runId='run'))
            frame=fixed_check_frame(kind,selections(kind));frame['runId']='run';frame['deadlineMs']=1000.
            result=self.registry.execute(lease['leaseId'],frame)
            self.assertEqual(result['status'],'ok',result);self.assertEqual(result['output']['frameId'],1)
            self.assertEqual(result['receipts'][0]['implementationVersion'],'fixture-1')
            self.registry.release(lease['leaseId']);self.assertEqual(self.registry.get(identity)['state'],'released')
        restored=ExamRegistry(Path(self.temp.name)/'registry');self.assertEqual(len(restored.list_algorithms()),6)
        self.assertTrue(all(r['state']=='registered' for r in restored.list_algorithms()))
        with self.assertRaises(ContractError):restored.lease(dict(algorithmId=identity,runId='bad'))

    def test_display_name_accepts_localized_text_but_rejects_control_characters(self):
        config=self.config('control');config['name']='真实控制算法 版本一'
        row=self.registry.register(config);self.assertEqual(row['configuration']['name'],config['name'])
        for name in ('','   ','control\nsecret'):
            with self.assertRaises(ContractError):self.registry.register({**config,'name':name})
    def test_changed_implementation_requires_new_version_and_no_service_secret_in_child(self):
        identity=self.ready('control')
        self.worker.write_text(WORKER+'\n# changed bytes\n',encoding='utf8')
        with self.assertRaises(ContractError):self.registry.lease(dict(algorithmId=identity,runId='run'))
        self.assertEqual(self.registry.check(identity)['check']['code'],'implementation_changed')
        script=Path(self.temp.name)/'env.py'
        script.write_text("import os,sys,json\nfor line in sys.stdin:\n f=json.loads(line); assert 'AW_HIL_ALGORITHM_TOKEN_FILE' not in os.environ; out={k:f[k] for k in ('contractVersion','runId','vehicleId','frameId','simTimeSec','deadlineMs')}; out.update(type='control',status='ok',reason='isolated',control={'throttle':0,'brake':1,'steer':0});print(json.dumps(out),flush=True)\n")
        r=self.registry.register(registration('control',[sys.executable,'-B','-u',str(script)]))
        with patch.dict('os.environ',{'AW_HIL_ALGORITHM_TOKEN_FILE':'must-not-leak'}):self.assertEqual(self.registry.check(r['id'])['state'],'ready')

    def test_explicit_cloud_policy_is_immutable_and_not_an_implementation_version(self):
        config = self.config('cloud_control')
        config.update(implementationVersion='shared-candidate-1', policyVersion='aw-hil.shared-conflict-reservation/1')
        record = self.registry.register(config)
        self.assertEqual(record['policyVersion'], config['policyVersion'])
        self.assertEqual(record['configuration']['policyVersion'], config['policyVersion'])
        legacy = deepcopy(config);legacy.pop('policyVersion')
        other = self.registry.register(legacy)
        self.assertNotEqual(record['configurationHash'], other['configurationHash'])
        for change in ({'policyVersion':'shared-candidate-1'}, {'implementationVersion':'aw-hil.shared-conflict-reservation/1'}):
            with self.assertRaises(ContractError):self.registry.register({**config,**change})
        with self.assertRaises(ContractError):self.registry.register({**self.config('control'),'policyVersion':config['policyVersion']})

    def test_frozen_cloud_zipapp_health_is_independent_and_changed_bundle_cannot_lease(self):
        import runpy
        root = next(path for path in Path(__file__).resolve().parents if (path/'cluster_runtime').is_dir())
        builder = runpy.run_path(str(root/'modules/cloud_control/services/cloud-control-service/tools/build_exam_candidate.py'))
        bundle = Path(self.temp.name)/'cloud-candidate.pyz'
        builder['build'](bundle)
        config = registration('cloud_control',[sys.executable,'-I','-S','-B','-u',str(bundle),'--shared-reservation'])
        config.update(implementationVersion='shared-candidate-1', policyVersion='aw-hil.shared-conflict-reservation/1')
        record = self.registry.register(config)
        result = self.registry.check(record['id'])
        self.assertEqual(result['state'],'ready',result)
        self.assertEqual([Path(row['path']).name for row in self.registry.records[record['id']]['implementationArtifacts']],
                         [Path(sys.executable).name,bundle.name])
        # Every project dependency is embedded in this checked argv artifact.
        import zipfile
        with zipfile.ZipFile(bundle,'a') as archive:archive.writestr('changed-project-dependency.txt','modified')
        with self.assertRaises(ContractError):self.registry.lease(dict(algorithmId=record['id'],runId='bundle-run'))
        self.assertEqual(self.registry.check(record['id'])['check']['code'],'implementation_changed')

    def test_wrong_frame_timeout_crash_nan_not_ready_and_resource_release(self):
        for mode in ('wrong','timeout','crash','nan'):
            config=self.config('control',mode);config['timeoutMs']=50 if mode=='timeout' else 1000
            record=self.registry.register(config);checked=self.registry.check(record['id'])
            self.assertEqual(checked['state'],'failed',checked);self.assertTrue(checked['check']['resourceReleaseConfirmed'])
            with self.assertRaises(ContractError):self.registry.lease(dict(algorithmId=record['id'],runId='run'))
        kind='control';identity=self.ready(kind)
        lease=self.registry.lease(dict(algorithmId=identity,runId='run'));frame=fixed_check_frame(kind,selections(kind));frame['runId']='other'
        rejected=self.registry.execute(lease['leaseId'],frame)
        self.assertEqual(rejected['status'],'rejected');self.assertTrue(rejected['released']);self.assertEqual(rejected['safety']['control']['brake'],1)
        self.assertFalse(any(not r['released']for r in self.registry.leases.values()))
        self.assertEqual(self.registry.check(identity)['state'],'ready')

    def test_restricted_child_environment_preserves_windows_tls_system_context(self):
        script=Path(self.temp.name)/'tls_context.py'
        script.write_text("import os,sys,json,ssl\nassert not any(key.startswith('AW_HIL_') for key in os.environ)\ncontext=ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)\nassert context.check_hostname and context.verify_mode==ssl.CERT_REQUIRED\nfor line in sys.stdin:\n f=json.loads(line);out={k:f[k] for k in ('contractVersion','runId','vehicleId','frameId','simTimeSec','deadlineMs')};out.update(type='control',status='ok',reason='tls-context-constructed',control={'throttle':0,'brake':1,'steer':0});print(json.dumps(out),flush=True)\n",encoding='utf8')
        config=registration('control',[sys.executable,'-B','-u',str(script)]);config['resource']['memoryMb']=256
        record=self.registry.register(config)
        with patch.dict('os.environ',{'AW_HIL_ALGORITHM_TOKEN_FILE':'must-not-leak'}):
            result=self.registry.check(record['id'])
        self.assertEqual(result['state'],'ready',result)
    def test_slot_pool_parallel_tasks_and_stale_frame_reject(self):
        identity=self.ready('control');self.registry.capacity=2
        leases=[self.registry.lease(dict(algorithmId=identity,runId='run-'+str(i)))for i in range(2)]
        with self.assertRaises(ContractError):self.registry.lease(dict(algorithmId=identity,runId='run-3'))
        def run(i):
            f=fixed_check_frame('control',selections('control'));f['runId']='run-'+str(i)
            return self.registry.execute(leases[i]['leaseId'],f)
        from concurrent.futures import ThreadPoolExecutor
        with ThreadPoolExecutor(2)as pool:results=list(pool.map(run,range(2)))
        self.assertTrue(all(r['status']=='ok'for r in results),results)
        stale=run(0);self.assertEqual(stale['reason'],'stale_frame');self.assertTrue(stale['released'])
    def test_full_stack_routes_same_frame_selected_outputs(self):
        ids=[self.ready(k)for k in ('perception','localization','planning','control')]
        comp=self.registry.create_composition(dict(mode='full_stack',algorithms=ids))
        lease=self.registry.lease(dict(compositionId=comp['id'],runId='stack'))
        source=fixed_check_frame('control',selections('control'));source['runId']='stack'
        for kind in ('perception','localization','planning'):
            source['inputs'].update(fixed_check_frame(kind,selections(kind))['inputs'])
        result=self.registry.execute(lease['leaseId'],source)
        self.assertEqual(result['status'],'ok',result);self.assertEqual([r['type']for r in result['receipts']],['perception','localization','planning','control'])
        self.assertEqual({r['frameId']for r in result['receipts']},{1})
    def test_cloud_four_vehicle_never_routes_pedals_from_cloud(self):
        cloud=self.ready('cloud_control');control=self.ready('control')
        comp=self.registry.create_composition(dict(mode='cloud_four_vehicle',algorithms=[cloud,control]))
        lease=self.registry.lease(dict(compositionId=comp['id'],runId='four'));self.assertEqual(lease['slots'],5)
        frame=fixed_check_frame('cloud_control',selections('cloud_control'));frame['runId']='four'
        result=self.registry.execute(lease['leaseId'],frame)
        self.assertEqual(result['status'],'ok',result);self.assertEqual(len(result['output']['controls']),4);self.assertEqual(len(result['output']['acks']),4)
    def test_grpc_container_hil_missing_environment_report_blocked(self):
        for kind in ('grpc','hil','container'):
            config=self.config('control')
            config['transport']=dict(kind=kind,target='127.0.0.1:18999',caFile='/missing-ca',certFile='/missing-cert',keyFile='/missing-key',tokenFile='/missing-token')if kind!='container'else dict(kind='container',image='fixture@sha256:'+'a'*64)
            if kind=='hil':
                config['transport'].pop('target');config['transport'].update(url='https://127.0.0.1:18999',deviceId='no-real-device',deviceConfigurationHash='a'*64,mappingVersion='map-1')
            if kind in ('grpc','hil'):
                for key in ('caFile','certFile','keyFile','tokenFile'):config['transport'][key]=str(Path(self.temp.name)/key)
            r=self.registry.register(config)
            with patch('shutil.which',return_value=None):result=self.registry.check(r['id'])
            self.assertEqual(result['state'],'offline',result);self.assertEqual(result['check']['status'],'blocked')

    def shadow_pair(self,*candidate_args):
        active=self.ready('control')
        candidate=self.registry.register(self.config('control','candidate',*candidate_args))
        self.assertEqual(self.registry.check(candidate['id'])['state'],'ready')
        lease=self.registry.lease(dict(algorithmId=active,runId='switch-run'))
        policy=dict(algorithmId=candidate['id'],configurationHash=candidate['configurationHash'],vehicleId='ego',stableFrames=2,maxControlDelta=dict(throttle=.1,brake=.1,steer=.1))
        shadow=self.registry.begin_shadow(lease['leaseId'],policy)
        return lease['leaseId'],shadow,policy

    def shadow_step(self,active,shadow,frame_id,deadline=1000):
        frame=fixed_check_frame('control',selections('control'));frame.update(runId='switch-run',vehicleId='ego',frameId=frame_id,simTimeSec=frame_id*.05,deadlineMs=deadline)
        for observation in frame['inputs'].values():observation.update(frameId=frame_id,simTimeSec=frame['simTimeSec'])
        output=self.registry.execute(active,frame);self.assertEqual(output['status'],'ok',output)
        receipt=self.registry.shadow_frame(active,shadow['shadowId'],dict(frame=frame,activeOutput=output['output']))
        return receipt,frame,output['output']

    def test_shadow_stability_exact_next_frame_token_and_single_use_handoff(self):
        active,shadow,policy=self.shadow_pair()
        receipt,_,_=self.shadow_step(active,shadow,1);self.assertEqual(receipt['stableFramesObserved'],1);self.assertNotIn('switchToken',receipt)
        receipt,_,_=self.shadow_step(active,shadow,2);self.assertEqual(receipt['status'],'stable');token=receipt['switchToken'];self.assertEqual(receipt['atFrameId'],3)
        premature=dict(switchToken=token,atFrameId=3,vehicleId='ego',inputHash=receipt['inputHash'],outputHash=receipt['outputHash'])
        with self.assertRaises(ContractError):self.registry.commit_shadow(active,shadow['shadowId'],premature)
        receipt,frame,_=self.shadow_step(active,shadow,3);self.assertEqual(receipt['status'],'prepared');self.assertEqual(receipt['switchToken'],token)
        commit=dict(switchToken=token,atFrameId=3,vehicleId='ego',inputHash=receipt['inputHash'],outputHash=receipt['outputHash'])
        with self.assertRaises(ContractError):self.registry.commit_shadow(active,shadow['shadowId'],{**commit,'inputHash':'a'*64})
        switched=self.registry.commit_shadow(active,shadow['shadowId'],commit)
        self.assertTrue(self.registry.leases[active]['released']);self.assertFalse(self.registry.leases[switched['leaseId']]['released'])
        self.assertEqual(switched['algorithm']['algorithmId'],policy['algorithmId']);self.assertEqual(switched['event']['frozenShadow']['candidate']['configurationHash'],policy['configurationHash'])
        self.assertEqual(switched['output']['frameId'],3);self.assertEqual(switched['event']['frameId'],3)
        with self.assertRaises(ContractError):self.registry.commit_shadow(active,shadow['shadowId'],commit)
        frame.update(frameId=4,simTimeSec=.2)
        for observation in frame['inputs'].values():observation.update(frameId=4,simTimeSec=.2)
        self.assertEqual(self.registry.execute(switched['leaseId'],frame)['status'],'ok')

    def test_shadow_wrong_active_output_drift_and_frame_gap_never_prepare(self):
        active,shadow,_=self.shadow_pair('formal-jump')
        for frame_id in (1,2,3):
            receipt,frame,output=self.shadow_step(active,shadow,frame_id)
            self.assertEqual(receipt['stableFramesObserved'],0);self.assertNotIn('switchToken',receipt)
        with self.assertRaises(ContractError):self.registry.shadow_frame(active,shadow['shadowId'],dict(frame=frame,activeOutput={**output,'reason':'forged'}))
        self.registry.cancel_shadow(active,shadow['shadowId']);self.assertFalse(self.registry.leases[active]['released']);self.assertTrue(self.registry.leases[shadow['candidateLeaseId']]['released'])
        candidate=self.registry.register(self.config('control','candidate-two'));self.registry.check(candidate['id'])
        shadow=self.registry.begin_shadow(active,dict(algorithmId=candidate['id'],configurationHash=candidate['configurationHash'],vehicleId='ego',stableFrames=2,maxControlDelta=dict(throttle=.1,brake=.1,steer=.1)))
        self.shadow_step(active,shadow,4)
        receipt,_,_=self.shadow_step(active,shadow,6);self.assertEqual(receipt['stableFramesObserved'],1);self.assertNotIn('switchToken',receipt)
        self.registry.release(active);self.assertTrue(self.registry.leases[shadow['candidateLeaseId']]['released'])

    def test_shadow_failure_or_shared_deadline_releases_only_candidate(self):
        for mode,deadline in (('formal-crash',1000),('formal-slow',40)):
            with self.subTest(mode=mode):
                active,shadow,_=self.shadow_pair(mode)
                receipt,_,_=self.shadow_step(active,shadow,1,deadline)
                self.assertEqual(receipt['status'],'rejected');self.assertTrue(receipt['shadowOnly']);self.assertTrue(receipt['activeUnaffected'])
                self.assertFalse(self.registry.leases[active]['released']);self.assertTrue(self.registry.leases[shadow['candidateLeaseId']]['released'])
                self.registry.release(active)

    def test_shadow_commit_expires_when_active_moves_past_prepared_frame(self):
        active,shadow,_=self.shadow_pair()
        self.shadow_step(active,shadow,1);self.shadow_step(active,shadow,2)
        receipt,frame,_=self.shadow_step(active,shadow,3)
        frame.update(frameId=4,simTimeSec=.2)
        for observation in frame['inputs'].values():observation.update(frameId=4,simTimeSec=.2)
        self.assertEqual(self.registry.execute(active,frame)['status'],'ok')
        with self.assertRaises(ContractError):self.registry.commit_shadow(active,shadow['shadowId'],dict(switchToken=receipt['switchToken'],atFrameId=3,vehicleId='ego',inputHash=receipt['inputHash'],outputHash=receipt['outputHash']))

    def test_shadow_cannot_change_the_frozen_input_deadline(self):
        active=self.ready('control')
        lease=self.registry.lease(dict(algorithmId=active,runId='switch-run'))
        config=self.config('control','faster');config['timeoutMs']=900
        candidate=self.registry.register(config);self.registry.check(candidate['id'])
        with self.assertRaises(ContractError) as raised:
            self.registry.begin_shadow(lease['leaseId'],dict(algorithmId=candidate['id'],configurationHash=candidate['configurationHash'],vehicleId='ego',stableFrames=2,maxControlDelta=dict(throttle=.1,brake=.1,steer=.1)))
        self.assertEqual(raised.exception.code,'switch_deadline_mismatch')

    def test_cold_shadow_warmup_reserves_capacity_without_blocking_active_frames(self):
        from concurrent.futures import ThreadPoolExecutor
        active=self.ready('control');lease=self.registry.lease(dict(algorithmId=active,runId='live'))
        config=self.config('control','blocked-warmup');candidate=self.registry.register(config);self.registry.check(candidate['id'])
        entered,permit=threading.Event(),threading.Event()
        factory=self.registry.adapter_factory
        class ColdAdapter:
            def __init__(self,config):self.child=factory(config)
            def exchange(self,frame,timeout):
                entered.set()
                if not permit.wait(3):raise RuntimeError('test warmup gate timeout')
                return self.child.exchange(frame,timeout)
            def close(self):self.child.close()
        self.registry.adapter_factory=lambda config:ColdAdapter(config) if 'blocked-warmup' in config['transport']['command'] else factory(config)
        self.registry.capacity=2
        policy=dict(algorithmId=candidate['id'],configurationHash=candidate['configurationHash'],vehicleId='ego',stableFrames=2,maxControlDelta=dict(throttle=.1,brake=.1,steer=.1))
        with ThreadPoolExecutor(2) as pool:
            cold=pool.submit(self.registry.begin_shadow,lease['leaseId'],policy)
            try:
                self.assertTrue(entered.wait(2),'candidate did not reach the controlled cold start')
                with self.assertRaises(ContractError) as full:self.registry.lease(dict(algorithmId=active,runId='overbook'))
                self.assertEqual(full.exception.code,'slot_pool_busy')
                frame=fixed_check_frame('control',selections('control'));frame.update(runId='live',deadlineMs=200.)
                result=pool.submit(self.registry.execute,lease['leaseId'],frame).result(timeout=.5)
                self.assertEqual(result['status'],'ok',result)
                self.assertFalse(permit.is_set(),'active frame only completed after unblocking unrelated cold start')
            finally:permit.set()
            prepared=cold.result(timeout=3)
        self.registry.cancel_shadow(lease['leaseId'],prepared['shadowId'])

    def test_formal_rejection_keeps_safe_reason_and_rejected_output_hash(self):
        obj=self.registry.register(self.config('control','formal-reject'));self.registry.check(obj['id'])
        lease=self.registry.lease(dict(algorithmId=obj['id'],runId='formal'))
        frame=fixed_check_frame('control',selections('control'));frame['runId']='formal'
        result=self.registry.execute(lease['leaseId'],frame)
        self.assertEqual(result['reason'],'algorithm_rejected');self.assertIn('camera detections missing',result['detail'])
        self.assertNotIn('private-value',json.dumps(result))
        receipt=result['receipts'][0];self.assertEqual(receipt['status'],'rejected');self.assertNotIn('control',receipt['candidate_output'])
        self.assertEqual(receipt['outputHash'],canonical_hash(receipt['candidate_output']))
        self.assertTrue(receipt['reasonRedacted']);self.assertNotEqual(receipt['rawOutputHash'],receipt['outputHash'])

class AuthenticatedApiTests(unittest.TestCase):
    def test_runtime_shadow_requires_both_independent_credentials(self):
        from fastapi.testclient import TestClient
        from cluster_runtime.transport import VERSION,VERSION_HEADER
        registry=ExamRegistry()
        with tempfile.TemporaryDirectory() as temporary:
            credential=Path(temporary)/'runtime-secret';credential.write_text('r'*40)
            with patch.dict('os.environ',{'AW_HIL_EXAM_SHADOW_TOKEN_FILE':str(credential)}):
                app=service.create_app('m'*40,exam_registry=registry)
                with TestClient(app,base_url='https://exam.test') as client:
                    path='/internal/v1/exam/slots/nonexistent/shadow'
                    headers={VERSION_HEADER:VERSION,'Authorization':'Bearer '+'m'*40}
                    self.assertEqual(client.post(path,json={},headers=headers).status_code,403)
                    self.assertEqual(client.post(path,json={},headers={**headers,'X-AW-Exam-Runtime':'wrong'}).status_code,403)
                    self.assertEqual(client.post(path,json={},headers={**headers,'X-AW-Exam-Runtime':'r'*40}).status_code,422)
                    self.assertEqual(client.post(path,json={},headers={VERSION_HEADER:VERSION,'X-AW-Exam-Runtime':'r'*40}).status_code,401)
                credential.write_text('m'*40)
                with self.assertRaises(ValueError):service.create_app('m'*40,exam_registry=registry)

    def test_no_anonymous_catalog_and_registered_check_routes_use_service_tls(self):
        from fastapi.testclient import TestClient
        from cluster_runtime.transport import VERSION,VERSION_HEADER
        registry=ExamRegistry();app=service.create_app('exam-secret-token',exam_registry=registry)
        with TestClient(app,base_url='https://exam.test')as client:
            self.assertEqual(client.get('/internal/v1/exam/input-catalog',headers={VERSION_HEADER:VERSION}).status_code,401)
            headers={VERSION_HEADER:VERSION,'Authorization':'Bearer exam-secret-token'}
            response=client.get('/internal/v1/exam/input-catalog',headers=headers)
            self.assertEqual(response.status_code,200);self.assertEqual(len(response.json()['inputs']),22)
            self.assertEqual(client.post('/internal/v1/exam/slots/nonexistent/shadow',json={},headers=headers).status_code,404)
            bad=client.post('/internal/v1/exam/algorithms',json={},headers=headers)
            self.assertEqual(bad.status_code,422)


class HilGatewayAdapterTests(unittest.TestCase):
    def test_qualified_device_binding_exact_version_frame_and_release(self):
        import ssl
        from cluster_runtime.transport import Endpoint
        adapters=importlib.import_module('_aw_hil_algorithm_service.infrastructure.exam_adapters')
        with tempfile.TemporaryDirectory() as temporary:
            files={key:str(Path(temporary)/key) for key in ('caFile','certFile','keyFile','tokenFile')}
            for path in files.values():Path(path).write_text('a'*40)
            config=registration('control',[sys.executable])
            config['transport']={**files,'kind':'hil','url':'https://hil.test:18107','deviceId':'device-1','deviceConfigurationHash':'a'*64,'mappingVersion':'map-1'}
            calls=[]
            hilmap={'version':'map-1','signals':[]};mapsha=canonical_hash(hilmap)
            def gateway(method,path,payload=None,**options):
                calls.append((method,path,payload))
                if path.endswith('/signal-maps'):return {'signalMaps':[{**hilmap,'sha256':mapsha}]}
                if method=='GET':return {'configurationHash':'a'*64,'configuration':{'mappingVersion':'map-1'}}
                if path.endswith('/check'):return {'state':'ready','check':{'status':'ready','fixtureOnly':False}}
                if path.endswith('/bind'):return {'id':'session-1','runId':payload['runId'],'deviceId':'device-1','configurationHash':'a'*64,'mappingVersion':'map-1'}
                if path.endswith('/frame'):
                    state={**{k:'fixture-1'for k in('model','serialNumber','firmwareVersion','softwareVersion')},'mappingVersion':'map-1',
                        'powered':True,'heartbeatSequence':2,'voltage':24.,'temperatureC':25.,'faultCodes':[],'emergencyStop':False,
                        'interlock':True,'signalReadback':True,'emergencyStopTestPassed':True,'fixtureOnly':False}
                    monitoring={**{k:state[k]for k in('voltage','temperatureC','faultCodes','heartbeatSequence','fixtureOnly')},'latencyMs':1.,'frameId':payload['frameId']}
                    evidence={'contractVersion':'aw-hil.hil-frame-evidence/1',**{k:payload[k]for k in('runId','vehicleId','frameId','simTimeSec')},
                        'deviceId':'device-1','sessionId':'session-1','mappingVersion':'map-1','mappingSha256':mapsha,'configurationHash':'a'*64,
                        'status':'ok','reason':'','observationStatus':'received','inputSignals':{},'outputSignals':{'throttle':0.,'brake':1.,'steer':0.},
                        'headerReadback':{k:payload[k]for k in('contractVersion','runId','vehicleId','frameId','simTimeSec','deadlineMs')},
                        'statusReadback':state,'monitoring':monitoring,'safety':None,'hardwareStop':None,'productionAccepted':False}
                    return {'status':'ok','output':{**output_header(payload,'control'),'control':{'throttle':0.,'brake':1.,'steer':0.}},
                        'hardwareEvidence':evidence,'monitoring':monitoring,'mappingSha256':mapsha,'configurationHash':'a'*64}
                return {'released':True}
            from unittest.mock import Mock
            endpoint=Mock();endpoint.json.side_effect=gateway;context=Mock()
            with patch('ssl.create_default_context',return_value=context),patch.object(adapters,'Path',Path),patch('cluster_runtime.transport.Endpoint',return_value=endpoint):
                adapter=adapters.HilAdapter(config)
                adapter.prepare_run('formal-run')
                frame=fixed_check_frame('control',selections('control'));frame['runId']='formal-run'
                self.assertEqual(adapter.exchange(frame,1.)['frameId'],1)
                adapter.close()
            self.assertTrue(any(path.endswith('/bind')for _,path,_ in calls));self.assertTrue(any(path.endswith('/release')for _,path,_ in calls))
            self.assertTrue(all(not (payload or {}).get('runId')=='health-fixture' for _,_,payload in calls))
