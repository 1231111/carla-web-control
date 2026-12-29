import importlib.util,sys,threading,json,tempfile,subprocess
from pathlib import Path
from unittest.mock import patch
root=Path(sys.argv[1]);sys.path.insert(0,str(root))
spec=importlib.util.spec_from_file_location('_exam_algorithm_service',root/'modules/algorithm_center/services/algorithm-service/main.py');m=importlib.util.module_from_spec(spec);spec.loader.exec_module(m)
from cluster_runtime.exam_contracts import contract_for,output_header
from cluster_runtime.input_catalog import fixed_check_frame
regmod=sys.modules['_aw_hil_algorithm_service.application.exam_registry'];switchmod=sys.modules['_aw_hil_algorithm_service.application.exam_switching'];adapters=sys.modules['_aw_hil_algorithm_service.infrastructure.exam_adapters']
select=[dict(inputId=k,frequencyHz=20.,required=True)for k in ['ego_state','target_speed']]
def cfg(name):return dict(name=name,type='control',contractVersion=contract_for('control'),implementationVersion='review-fixture',transport={'kind':'process','command':[sys.executable]},selectedInputs=select,timeoutMs=1000.,resource={'cpuCores':1.,'memoryMb':128,'gpuCount':0},outputMode='control')
class Fake:
 def __init__(self,c):self.closed=False;self.gate=None
 def exchange(self,f,t):return {**output_header(f,'control'),'status':'ok','reason':'in-memory audit fixture','control':{'throttle':0.,'brake':1.,'steer':0.}}
 def close(self):
  if self.gate:self.gate[0].set();assert self.gate[1].wait(3)
  self.closed=True
results={'scope':'in-memory adapters and mocked Docker only; no services, engines or external candidate processes started'}
# Deterministic pause after commit has read candidate.released but before its time check.
r=regmod.ExamRegistry(adapter_factory=Fake,slots=2)
a=r.register(cfg('a'));b=r.register(cfg('b'));r.check(a['id']);r.check(b['id']);active=r.lease({'runId':'audit','algorithmId':a['id']})['leaseId']
s=r.begin_shadow(active,dict(algorithmId=b['id'],configurationHash=b['configurationHash'],vehicleId='ego',stableFrames=2,maxControlDelta=dict(throttle=.1,brake=.1,steer=.1)))
for i in range(1,4):
 f=fixed_check_frame('control',select);f.update(runId='audit',vehicleId='ego',frameId=i,simTimeSec=i*.05,deadlineMs=1000.)
 for v in f['inputs'].values():v.update(frameId=i,simTimeSec=i*.05)
 out=r.execute(active,f);receipt=r.shadow_frame(active,s['shadowId'],{'frame':f,'activeOutput':out['output']})
payload={k:receipt[k] for k in ['switchToken','vehicleId','inputHash','outputHash']};payload['atFrameId']=receipt['atFrameId']
entered=threading.Event();resume=threading.Event();original=switchmod.time.monotonic;hits=[0];race={}
def pause():
 if threading.current_thread().name=='audit-commit':
  hits[0]+=1
  if hits[0]==2:entered.set();assert resume.wait(3)
 return original()
def commit():
 try:race['commit']=r.commit_shadow(active,s['shadowId'],payload)
 except Exception as e:race['error']=type(e).__name__+':'+str(e)
switchmod.time.monotonic=pause
try:
 t=threading.Thread(target=commit,name='audit-commit');t.start();assert entered.wait(3);race['cancel']=r.cancel_shadow(active,s['shadowId']);resume.set();t.join(3);assert not t.is_alive()
 results['commit_cancel_race']={'cancel':race['cancel'],'commitSucceeded':'commit'in race,'activeReleased':r.leases[active]['released'],'candidateReleased':r.leases[s['candidateLeaseId']]['released'],'shadowState':r.shadows[s['shadowId']]['state']}
finally:switchmod.time.monotonic=original;r.close()
# Health checks do not reserve the declared slot/resource pool.
entered=threading.Event();resume=threading.Event();lock=threading.Lock();stats={'live':0,'peak':0}
class Checking(Fake):
 def __init__(self,c):
  super().__init__(c)
  with lock:stats['live']+=1;stats['peak']=max(stats['peak'],stats['live'])
 def exchange(self,f,t):
  with lock:
   if stats['live']>=2:entered.set()
  assert resume.wait(3);return super().exchange(f,t)
 def close(self):
  if not self.closed:
   self.closed=True
   with lock:stats['live']-=1
r=regmod.ExamRegistry(adapter_factory=Checking,slots=1,cpu_cores=1.,memory_mb=128)
rows=[r.register(cfg(name))for name in('a','b')];threads=[threading.Thread(target=r.check,args=(v['id'],))for v in rows]
for t in threads:t.start()
assert entered.wait(3);resume.set()
for t in threads:t.join(3);assert not t.is_alive()
results['health_budget_bypass']={'slots':r.capacity,'peakWorkers':stats['peak'],'ready':sum(v['state']=='ready'for v in r.records.values())};r.close()
# Capacity is reusable before old resource cleanup finishes.
r=regmod.ExamRegistry(adapter_factory=Fake,slots=1,cpu_cores=1.,memory_mb=128);a=r.register(cfg('a'));r.check(a['id']);old=r.lease({'runId':'old','algorithmId':a['id']})['leaseId'];adapter=r.leases[old]['workers'][0]['adapter'];gate=(threading.Event(),threading.Event());adapter.gate=gate
t=threading.Thread(target=r.release,args=(old,));t.start();assert gate[0].wait(3);new=r.lease({'runId':'new','algorithmId':a['id']})['leaseId']
results['capacity_before_cleanup']={'capacity':r.capacity,'oldAdapterClosed':adapter.closed,'newLeaseSucceeded':bool(new),'oldReleasedFlag':r.leases[old]['released']}
gate[1].set();t.join(3);r.close()
# Relative script is allowed but not included in implementationArtifacts.
with tempfile.TemporaryDirectory()as d:
 path=Path(d)/'candidate.py';path.write_text('BEFORE',encoding='utf8');c=cfg('relative');c['transport'].update(command=[sys.executable,'-u','candidate.py'],cwd=d)
 r=regmod.ExamRegistry(adapter_factory=Fake);a=r.register(c);r.check(a['id']);path.write_text('AFTER',encoding='utf8');leased=r.lease({'runId':'changed-relative','algorithmId':a['id']})
 results['relative_artifact_not_frozen']={'registeredArtifacts':[v['path']for v in r.records[a['id']]['implementationArtifacts']],'changedCandidateLeased':bool(leased),'configurationHashUnchanged':r.get(a['id'])['configurationHash']==a['configurationHash']};r.close()
# Shared file has no cross-instance ownership or lock; not the default deployment.
with tempfile.TemporaryDirectory()as d:
 first=regmod.ExamRegistry(d,adapter_factory=Fake);second=regmod.ExamRegistry(d,adapter_factory=Fake);one=first.register(cfg('first'));two=second.register(cfg('second'));restored=regmod.ExamRegistry(d,adapter_factory=Fake)
 results['two_instances_same_directory']={'firstInstanceCount':len(first.records),'secondInstanceCount':len(second.records),'persistedCount':len(restored.records),'firstRegistrationLost':one['id']not in restored.records}
r=regmod.ExamRegistry();c=cfg('container-timeout');c['transport']={'kind':'container','image':'test@sha256:'+'a'*64};a=r.register(c)
with patch.object(adapters.shutil,'which',return_value=str(Path(sys.executable))),patch.object(adapters.subprocess,'run',side_effect=[subprocess.CompletedProcess([],0,b'1',b''),subprocess.TimeoutExpired('inspect',3),subprocess.CompletedProcess([],0,b'',b'')]):
 try:r.check(a['id'])
 except Exception as e:results['container_inspect_timeout']={'exception':type(e).__name__,'finalState':r.get(a['id'])['state']}
encoded=json.dumps(results,ensure_ascii=False,indent=2);Path(sys.argv[2]).write_text(encoded,encoding='utf8');print(encoded)

