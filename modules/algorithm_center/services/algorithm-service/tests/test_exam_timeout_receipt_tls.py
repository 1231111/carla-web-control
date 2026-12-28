"""Independent mTLS service returns timeout receipt within bounded network grace."""
from pathlib import Path
import sys
import tempfile
import time
import unittest

ROOT=next(p for p in Path(__file__).resolve().parents if (p/'deploy/cluster/test_tls_helpers.py').is_file())
sys.path.insert(0,str(ROOT/'deploy/cluster'))
sys.path.insert(0,str(ROOT/'modules/simulation/services/simulation-service'))
from test_tls_helpers import TestTLS,service_entry
from application.runtime.exam_clients import ExamAlgorithmClient
from cluster_runtime.input_catalog import fixed_check_frame
from cluster_runtime.transport import Endpoint


WORKER=r'''
import json,sys,threading
for line in sys.stdin:
 f=json.loads(line)
 if f['runId']!='health-fixture':threading.Event().wait()
 out={k:f[k]for k in ('contractVersion','runId','vehicleId','frameId','simTimeSec','deadlineMs')}
 out.update(type='control',status='ok',reason='',control={'throttle':0.,'brake':1.,'steer':0.})
 print(json.dumps(out),flush=True)
'''


def test_actual_tls_timeout_returns_safety_release_receipt_without_extending_candidate_deadline():
    with tempfile.TemporaryDirectory()as td:
        folder=Path(td);tls=TestTLS(folder);token=tls.token_file('algorithm-timeout')
        script=folder/'timeout-worker.py';script.write_text(WORKER,encoding='utf8')
        with tls.service(service_entry('algorithm-runtime'),'algorithm-runtime',{
            'AW_HIL_ALGORITHM_TOKEN_FILE':token,'AW_HIL_EXAM_ALGORITHM_DIR':folder/'registry'},token)as url:
            endpoint=tls.endpoint(url,token)
            try:
                client=ExamAlgorithmClient(endpoint)
                selected=[{'inputId':k,'frequencyHz':20.,'required':True}for k in ('ego_state','target_speed')]
                candidate=endpoint.json('POST','/internal/v1/exam/algorithms',{'name':'explicit-timeout-fixture','type':'control',
                    'contractVersion':'control/1','implementationVersion':'timeout-1','transport':{'kind':'process','command':[sys.executable,'-B','-u',str(script)]},
                    'selectedInputs':selected,'timeoutMs':1000.,'resource':{'cpuCores':1.,'memoryMb':128,'gpuCount':0},'outputMode':'control'})
                checked=endpoint.json('POST',f"/internal/v1/exam/algorithms/{candidate['id']}/check",{},timeout=10)
                assert checked['state']=='ready',checked
                lease=client.lease(candidate['id'],'formal-timeout-run','ego')
                request=fixed_check_frame('control',selected);request.update(runId='formal-timeout-run',vehicleId='ego',deadlineMs=1000.)
                start=time.monotonic();result=client.exchange(lease['leaseId'],request);elapsed=time.monotonic()-start
                assert result['status']=='rejected'and result['reason']=='timeout'and result['released']
                assert result['output']is None and result['safety']['frameId']==request['frameId']
                assert result['safety']['runId']==request['runId']and result['safety']['control']=={'throttle':0.,'brake':1.,'steer':0.}
                assert request['deadlineMs']==1000. and 1.<=elapsed<1.5
                assert client.release(lease['leaseId'])['replayed']is True
            finally:endpoint.close()


class ReceiptWindowTests(unittest.TestCase):
    def test_client_uses_bounded_grace_for_frame_and_shadow_only(self):
        class Recorder:
            def __init__(self):self.calls=[]
            def json(self,*args,**kwargs):self.calls.append((args,kwargs));return {}
        endpoint=Recorder();client=ExamAlgorithmClient(endpoint,'shadow-fixture-secret')
        frame={'deadlineMs':30000.}
        client.exchange('lease',frame)
        self.assertEqual(endpoint.calls[-1][1]['timeout'],30.5)
        client.shadow_frame('lease','shadow',{'frame':frame,'activeOutput':{}})
        self.assertEqual(endpoint.calls[-1][1]['timeout'],30.5)
        self.assertEqual(frame['deadlineMs'],30000.)
        client.begin_shadow('lease',{})
        self.assertEqual(endpoint.calls[-1][1]['timeout'],30.)
    def test_generic_endpoint_does_not_allow_grace_on_other_paths(self):
        import ssl
        endpoint=Endpoint('https://127.0.0.1:9',ssl.create_default_context(),'fixture-token')
        with self.assertRaises(ValueError):endpoint.request('GET','/internal/v1/capabilities',timeout=30.5)
        with self.assertRaises(ValueError):endpoint.request('POST','/internal/v1/exam/slots/lease/frame',timeout=30.6)
