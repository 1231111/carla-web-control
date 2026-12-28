"""Real subprocess faults after health/lease warm-up; no CARLA or fake workers."""
from copy import deepcopy
from pathlib import Path
import sys
import tempfile
import unittest

sys.path.insert(0,str(Path(__file__).resolve().parent))
from test_exam_registry import ExamRegistry, registration, selections, service
from cluster_runtime.exam_contracts import ContractError
from cluster_runtime.input_catalog import fixed_check_frame


WORKER = r'''
import json,sys,os,threading
mode=sys.argv[1]
for line in sys.stdin:
 f=json.loads(line)
 if f['runId']!='health-fixture':
  if mode=='timeout':threading.Event().wait()
  if mode=='crash':os._exit(23)
 out={k:f[k]for k in ('contractVersion','runId','vehicleId','frameId','simTimeSec','deadlineMs')}
 out.update(type='control',status='ok',reason='',control={'throttle':0.,'brake':1.,'steer':0.})
 if f['runId']!='health-fixture':
  if mode=='invalid-output':out['control']['steer']=2.
  if mode=='wrong-version':out['contractVersion']='control/2'
 print(json.dumps(out,allow_nan=False),flush=True)
'''


class ActualProcessFailureTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.addCleanup(self.temp.cleanup)
        self.worker=Path(self.temp.name)/'runtime-fault.py';self.worker.write_text(WORKER,encoding='utf8')
        self.registry=ExamRegistry(Path(self.temp.name)/'registry',slots=1)
        self.addCleanup(self.registry.close)
    def ready(self,mode):
        config=registration('control',[sys.executable,'-B','-u',str(self.worker),mode])
        # Include actual interpreter startup in health checks. The timeout
        # fault blocks forever only on a formal Run, so1000ms remains decisive.
        config['timeoutMs']=1000.
        identity=self.registry.register(config)['id']
        checked=self.registry.check(identity)
        self.assertEqual(checked['state'],'ready',checked)
        lease=self.registry.lease({'runId':'fault-run','algorithmId':identity})
        adapter=self.registry.leases[lease['leaseId']]['workers'][0]['adapter']
        self.assertIsNone(adapter.process.poll())
        return identity,lease,adapter
    def request(self,lease,identity):
        f=fixed_check_frame('control',selections('control'))
        f.update(runId='fault-run',vehicleId='tested-ego',frameId=91,simTimeSec=4.55,
            deadlineMs=self.registry.get(identity)['deadlineMs'])
        for value in f['inputs'].values():value.update(frameId=91,simTimeSec=4.55)
        return f
    def test_timeout_crash_invalid_output_and_incompatible_reply_close_child_and_free_slot(self):
        expected={'timeout':'timeout','crash':'crashed','invalid-output':'invalid_number','wrong-version':'contract_version'}
        for mode in expected:
            with self.subTest(mode=mode):
                identity,lease,adapter=self.ready(mode)
                f=self.request(lease,identity)
                result=self.registry.execute(lease['leaseId'],f)
                self.assertEqual(result['status'],'rejected',result)
                self.assertEqual(result['reason'],expected[mode],result)
                self.assertTrue(result['released']);self.assertIsNone(result['output'])
                self.assertEqual(result['safety']['runId'],'fault-run');self.assertEqual(result['safety']['vehicleId'],'tested-ego')
                self.assertEqual(result['safety']['frameId'],91);self.assertEqual(result['safety']['control'],{'throttle':0.,'brake':1.,'steer':0.})
                self.assertIsNotNone(adapter.process.poll())
                self.assertTrue(self.registry.leases[lease['leaseId']]['released'])
                self.assertFalse(any(not l['released']for l in self.registry.leases.values()))
                self.assertEqual(self.registry.get(identity)['state'],'failed')
                # The exact immutable candidate remains re-checkable; a new
                # checked version is not necessary merely to recover a worker.
                self.assertEqual(self.registry.check(identity)['state'],'ready')
                again=self.registry.lease({'runId':'new-run','algorithmId':identity})
                self.assertNotEqual(again['leaseId'],lease['leaseId'])
                self.registry.release(again['leaseId'])
    def test_checked_object_process_offline_before_frame_rejected_with_safety_and_release(self):
        identity,lease,adapter=self.ready('normal')
        adapter.process.kill();adapter.process.wait(timeout=3)
        result=self.registry.execute(lease['leaseId'],self.request(lease,identity))
        self.assertEqual(result['status'],'rejected');self.assertEqual(result['reason'],'crashed')
        self.assertTrue(result['released']);self.assertEqual(result['safety']['control']['brake'],1.)
        self.assertTrue(adapter.closed);self.assertFalse(any(not l['released']for l in self.registry.leases.values()))
        self.assertEqual(self.registry.check(identity)['state'],'ready')
    def test_incompatible_registration_cannot_create_object_or_lease(self):
        config=registration('control',[sys.executable,'-B','-u',str(self.worker),'normal'])
        config['contractVersion']='control/2'
        with self.assertRaises(ContractError):self.registry.register(config)
        self.assertEqual(self.registry.list_algorithms(),[])
    def test_real_service_frame_rejection_does_not_expose_lingering_executable(self):
        from fastapi.testclient import TestClient
        from cluster_runtime.transport import VERSION,VERSION_HEADER
        identity,lease,adapter=self.ready('invalid-output')
        app=service.create_app('runtime-failure-fixture-token',exam_registry=self.registry)
        headers={VERSION_HEADER:VERSION,'Authorization':'Bearer runtime-failure-fixture-token'}
        with TestClient(app,base_url='https://algorithm.test')as client:
            response=client.post(f"/internal/v1/exam/slots/{lease['leaseId']}/frame",headers=headers,json=self.request(lease,identity))
            self.assertEqual(response.status_code,200,response.text)
            result=response.json();self.assertEqual(result['status'],'rejected');self.assertTrue(result['released'])
            self.assertIsNotNone(adapter.process.poll());self.assertEqual(result['safety']['frameId'],91)


if __name__=='__main__':unittest.main()
