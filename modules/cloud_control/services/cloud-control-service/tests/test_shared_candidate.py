"""Real NDJSON candidate process checks; synthetic BSMs, no CARLA Run claim."""
from copy import deepcopy
import json
from pathlib import Path
import subprocess
import sys
import runpy
import os
import pytest

ROOT=next(p for p in Path(__file__).resolve().parents if (p/'cluster_runtime').is_dir())
sys.path.insert(0,str(ROOT))
from cluster_runtime.input_catalog import fixed_check_frame
from cluster_runtime.exam_contracts import validate_output


def cloud_frames():
    selected=[{'inputId':'cloud_bsm','frequencyHz':20.,'required':True}]
    health=fixed_check_frame('cloud_control',selected)
    request=deepcopy(health)
    request.update(runId='shared-candidate-protocol',vehicleId='v1',frameId=10,simTimeSec=.5)
    bsm=request['inputs']['cloud_bsm'];bsm.pop('fixture',None);bsm.update(frameId=10,simTimeSec=.5)
    vehicles=['v1','v2','v3','v4']
    constraints={'maxSpeedMps':2.,'allowedLanes':[],'priorityOrder':vehicles,'conflictZones':[
        {'id':'shared','polygon':[{'x':0.,'y':0.,'z':0.},{'x':5.,'y':0.,'z':0.},
                                 {'x':5.,'y':5.,'z':0.},{'x':0.,'y':5.,'z':0.}]}]}
    bsm['data']={'vehicles':[{'vehicleId':v,'position':{'x':float(-10-i*5),'y':-10.,'z':0.},
        'speedMps':0.,'headingRad':0.,'intent':'proceed','sequence':1}for i,v in enumerate(vehicles)],
        'constraints':constraints,'conflictZones':constraints['conflictZones']}
    return health, request


def test_shared_candidate_fixed_health_then_actual_shape_has_no_health_data_reuse():
    health, request = cloud_frames()
    source=Path(__file__).resolve().parents[1]/'tools/reference_exam_cloud.py'
    completed=subprocess.run([sys.executable,'-B',str(source),'--shared-reservation'],
        input='\n'.join(json.dumps(row)for row in (health,request))+'\n',text=True,capture_output=True,timeout=5,check=True)
    outputs=[json.loads(line)for line in completed.stdout.splitlines()]
    assert len(outputs)==2
    for output,frame in zip(outputs,(health,request)):validate_output(output,frame,'cloud_control')
    assert all(command['action']=='stop'for command in outputs[0]['commands'])
    assert [command['action']for command in outputs[1]['commands']]==['proceed','yield','yield','yield']
    assert outputs[1]['runId']==request['runId'] and outputs[1]['frameId']==10


def test_zipapp_freezes_all_project_imports_and_executes_without_site_or_repository(tmp_path):
    builder = runpy.run_path(str(Path(__file__).resolve().parents[1]/'tools/build_exam_candidate.py'))
    raw, manifest = builder['candidate_bytes']()
    assert builder['candidate_bytes']()[0] == raw
    bundle = tmp_path/'shared-candidate.pyz'
    builder['build'](bundle)
    assert 'aw_cloud_control/reservation.py' in {row['path'] for row in manifest['files']}
    assert 'cluster_runtime/exam_contracts.py' in {row['path'] for row in manifest['files']}
    # Poison both cwd and PYTHONPATH; isolated execution must use embedded code.
    poison = tmp_path/'cluster_runtime';poison.mkdir()
    (poison/'__init__.py').write_text("raise RuntimeError('external project package was imported')")
    health=fixed_check_frame('cloud_control',[{'inputId':'cloud_bsm','frequencyHz':20.,'required':True}])
    completed=subprocess.run([sys.executable,'-I','-S','-B',str(bundle),'--shared-reservation'],
        input=json.dumps(health)+'\n',text=True,capture_output=True,timeout=5,check=True,
        cwd=tmp_path,env={**os.environ,'PYTHONPATH':str(tmp_path)})
    output=json.loads(completed.stdout)
    validate_output(output,health,'cloud_control')
    assert all(command['action']=='stop'for command in output['commands'])


def test_control_zipapp_embeds_unchanged_reference_and_uses_only_embedded_project_code(tmp_path):
    import zipfile
    builder = runpy.run_path(str(Path(__file__).resolve().parents[1]/'tools/build_exam_candidate.py'))
    bundle = tmp_path/'control-candidate.pyz'
    result = builder['build'](bundle,'control')
    source = ROOT/'modules/algorithm_center/services/algorithm-service/tools/reference_exam.py'
    with zipfile.ZipFile(bundle) as archive:
        assert archive.read('aw_hil_candidate/reference.py') == source.read_bytes()
        assert archive.read('cluster_runtime/transport.py') == (ROOT/'cluster_runtime/transport.py').read_bytes()
    assert {'cluster_runtime/exam_contracts.py','cluster_runtime/transport.py','cluster_runtime/input_catalog.py'} <= {row['path'] for row in result['manifest']['files']}
    frame=fixed_check_frame('control',[{'inputId':k,'frequencyHz':20.,'required':True}
                                      for k in ('ego_state','target_speed','constraints','route_waypoints')])
    frame.update(runId='bundle-control-protocol')
    for observation in frame['inputs'].values(): observation.pop('fixture',None)
    poison=tmp_path/'cluster_runtime';poison.mkdir()
    (poison/'__init__.py').write_text("raise RuntimeError('external package imported')")
    raw=json.dumps(frame)+'\n'
    completed=subprocess.run([sys.executable,'-I','-S','-B',str(bundle)],input=raw,text=True,
        capture_output=True,timeout=5,check=True,cwd=tmp_path,env={**os.environ,'PYTHONPATH':str(tmp_path)})
    baseline=subprocess.run([sys.executable,'-B',str(source)],input=raw,text=True,
        capture_output=True,timeout=5,check=True)
    output=json.loads(completed.stdout)
    validate_output(output,frame,'control')
    assert output == json.loads(baseline.stdout)
    assert output['control']['steer'] == 0.


@pytest.mark.parametrize('fault',['reject','timeout','crash'])
def test_explicit_fault_bundle_health_is_untouched_and_failure_starts_after_frozen_frame_count(tmp_path,fault):
    builder = runpy.run_path(str(Path(__file__).resolve().parents[1]/'tools/build_exam_candidate.py'))
    bundle=tmp_path/'fault-candidate.pyz';builder['build'](bundle)
    health, first=cloud_frames()
    second=deepcopy(first);second.update(frameId=11,simTimeSec=.55)
    second['inputs']['cloud_bsm'].update(frameId=11,simTimeSec=.55)
    for row in second['inputs']['cloud_bsm']['data']['vehicles']:row['sequence']=2
    command=[sys.executable,'-I','-S','-B','-u',str(bundle),'--shared-reservation','--fault',fault,'--after','1']
    wire='\n'.join(json.dumps(frame)for frame in (health,health,first,second))+'\n'
    if fault=='timeout':
        with pytest.raises(subprocess.TimeoutExpired) as error:
            subprocess.run(command,input=wire,text=True,capture_output=True,timeout=.7,cwd=tmp_path)
        raw=error.value.stdout.decode() if isinstance(error.value.stdout,bytes) else error.value.stdout
        outputs=[json.loads(line)for line in raw.splitlines()]
        assert len(outputs)==3  # no output within the fourth frame's deadline
    else:
        completed=subprocess.run(command,input=wire,text=True,capture_output=True,timeout=5,cwd=tmp_path)
        outputs=[json.loads(line)for line in completed.stdout.splitlines()]
        assert completed.returncode==(17 if fault=='crash' else 0)
        assert len(outputs)==(3 if fault=='crash' else 4)
        if fault=='reject':
            validate_output(outputs[3],second,'cloud_control')
            assert outputs[3]['status']=='rejected' and outputs[3]['reason']=='explicit-negative-test: reject'
    for index,frame in enumerate((health,health,first)):
        validate_output(outputs[index],frame,'cloud_control')
        assert outputs[index]['status']=='ok'
    assert all(command['action']=='stop'for command in outputs[0]['commands'])
    assert [command['action']for command in outputs[2]['commands']]==['proceed','yield','yield','yield']
