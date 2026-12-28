"""Real mTLS gateway→HilAdapter→registry→archive protocol, no physical HIL claim."""
from contextlib import contextmanager
from copy import deepcopy
import importlib
from pathlib import Path
import sys
import tempfile
import threading
import time
from types import SimpleNamespace
import unittest

ROOT=next(p for p in Path(__file__).resolve().parents if (p/'deploy/cluster/test_tls_helpers.py').is_file())
for path in (ROOT/'deploy/cluster',ROOT/'modules/hil_gateway/services/hil-gateway/tests',ROOT/'modules/data_storage/services/archive-service',Path(__file__).resolve().parent):
    sys.path.insert(0,str(path))
from test_tls_helpers import TestTLS
from test_exam_registry import ExamRegistry,registration,selections
from test_devices import service as hil_service,HilDevices,CheckedProtocolFixture,mapping,config
from cluster_runtime.input_catalog import fixed_check_frame
from cluster_runtime.hil_evidence import validate_hil_evidence
from cluster_runtime.exam_contracts import safe_stop
from cold_archive.exam_archive import ExamArchive


@contextmanager
def tls_gateway(app,tls):
    import socket,ssl,uvicorn
    listener=socket.socket();listener.bind(('127.0.0.1',0));listener.listen();port=listener.getsockname()[1]
    settings=uvicorn.Config(app,host='127.0.0.1',port=port,log_level='error',ssl_certfile=str(tls.path/'server.crt'),
        ssl_keyfile=str(tls.path/'server.key'),ssl_ca_certs=str(tls.path/'ca.crt'),ssl_cert_reqs=ssl.CERT_REQUIRED,proxy_headers=False)
    server=uvicorn.Server(settings);thread=threading.Thread(target=lambda:server.run(sockets=[listener]),daemon=True);thread.start()
    deadline=time.monotonic()+5
    while not server.started and thread.is_alive()and time.monotonic()<deadline:time.sleep(.01)
    if not server.started:raise RuntimeError('isolated mTLS HIL listener failed')
    try:yield f'https://127.0.0.1:{port}'
    finally:
        server.should_exit=True;thread.join(5);listener.close()


class HilEvidencePipelineTests(unittest.TestCase):
    def test_tls_raw_signals_monitoring_map_and_rejected_hardware_stop_survive_archive(self):
        with tempfile.TemporaryDirectory()as temporary:
            folder=Path(temporary);tls=TestTLS(folder);token=tls.token_file('hil-evidence');secret=Path(token).read_text(encoding='ascii')
            state={'mode':'healthy','stopMissing':False};adapters=[]
            def factory(configuration):
                class Protocol(CheckedProtocolFixture):
                    def exchange(self,op,payload,timeout):
                        if op=='frame'and self.mode=='timeout':
                            from test_devices import module
                            time.sleep(timeout)
                            raise module.DeviceFailure('explicit software hardware-link timeout')
                        if op=='emergency-stop'and state['stopMissing']:
                            from test_devices import module
                            raise module.DeviceFailure('explicit software stop ACK missing')
                        return super().exchange(op,payload,timeout)
                instance=Protocol(configuration);instance.mode=state['mode'];adapters.append(instance);return instance
            devices=HilDevices(folder/'devices',factory=factory);mapped=devices.add_mapping(mapping())
            device=devices.register(config('ethernet',folder))
            # Explicit software-qualified protocol stub: fixtureOnly=false
            # exercises strict wire handling only, never physical acceptance.
            app=hil_service.create_app(secret,devices=devices)
            with tls_gateway(app,tls)as url:
                selected=selections('control');candidate=registration('control',[sys.executable]);candidate['transport']={
                    'kind':'hil','url':url,'caFile':str(tls.path/'ca.crt'),'certFile':str(tls.path/'client.crt'),
                    'keyFile':str(tls.path/'client.key'),'tokenFile':token,'deviceId':device['id'],
                    'deviceConfigurationHash':device['configurationHash'],'mappingVersion':'map-1'}
                registry=ExamRegistry(slots=1)
                try:
                    identity=registry.register(candidate)['id'];checked=registry.check(identity)
                    self.assertEqual(checked['state'],'ready',checked)
                    binding=checked['hardwareBinding'];self.assertEqual(binding['mappingSha256'],mapped['sha256'])
                    lease=registry.lease({'runId':'hardware-run','algorithmId':identity})
                    # Sequence must be genuinely increasing across check and
                    # bind; this stub explicitly models the device counter.
                    adapters[-1].sequence=2
                    request=fixed_check_frame('control',selected);request.update(runId='hardware-run',vehicleId='ego')
                    result=registry.execute(lease['leaseId'],request)
                    self.assertEqual(result['status'],'ok',result)
                    evidence=result['receipts'][0]['hardwareEvidence'];validate_hil_evidence(evidence,request,binding=binding)
                    for changed in ({'contractVersion':'planning/1'},{'deadlineMs':9999.}):
                        bad=deepcopy(evidence);bad['headerReadback'].update(changed)
                        with self.assertRaises(ValueError):validate_hil_evidence(bad,request,binding=binding)
                    self.assertEqual(evidence['inputSignals'],{'vehicle-speed':0.})
                    self.assertEqual(evidence['outputSignals'],{'throttle':0.,'brake':1.,'steer':0.})
                    self.assertEqual(evidence['statusReadback']['voltage'],24.)
                    self.assertFalse(evidence['productionAccepted'])
                    frozen={'contractVersion':'aw-hil.exam-run/1','runId':'hardware-run','objects':[{'id':identity,'type':'control','version':candidate['implementationVersion'],
                        'configurationHash':checked['configurationHash'],'selectedInputs':selected,'deadlineMs':1000.,'outputMode':'control','hardwareBinding':binding}],
                        'scenario':{'actors':[{'id':'ego','role':'ego'}]}}
                    archive=ExamArchive(folder/'archive');archive.freeze('hardware-run',frozen)
                    truth={'contractVersion':'aw-hil.ground-truth/1','runId':'hardware-run','vehicleId':'ego','frameId':1,'simTimeSec':0.,'ego':{},'objects':[],'trafficLights':[],'collisions':[],'coverage':{}}
                    exchanged={'algorithmId':identity,'implementationVersion':candidate['implementationVersion'],'configurationHash':checked['configurationHash'],
                        'input':request,'output':result['output'],'latencyMs':result['elapsedMs'],'status':'ok','reason':'','receipts':result['receipts']}
                    frame={'contractVersion':'aw-hil.exam-evidence-frame/1','runId':'hardware-run','frameId':1,'simTimeSec':0.,'worldId':'1',
                        'vehicles':[{'vehicleId':'ego','groundTruth':truth,'control':result['output']['control'],'exchanges':[exchanged]}]}
                    archive.append_frame('hardware-run',frame)
                    for mutate in (lambda v:v.update(deviceId='different-device'),lambda v:v.update(mappingSha256='f'*64),
                            lambda v:v.update(configurationHash='c'*64),lambda v:v.update(frameId=2),
                            lambda v:v.update(token='credential-must-not-leak')):
                        bad=deepcopy(frame);mutate(bad['vehicles'][0]['exchanges'][0]['receipts'][0]['hardwareEvidence'])
                        with self.assertRaises(ValueError):archive.append_frame('hardware-run',bad)
                    bad=deepcopy(frame);rejected=bad['vehicles'][0]['exchanges'][0]['receipts'][0]['hardwareEvidence']
                    rejected.update(status='rejected',reason='device rejected',safety=safe_stop(request,'device rejected'),
                        hardwareStop={'contractVersion':'aw-hil.hil/1','sessionId':evidence['sessionId'],'status':'stopped',
                            'reason':'device rejected','hardwareStopConfirmed':False,'released':True})
                    with self.assertRaisesRegex(ValueError,'successful exchange conflicts'):archive.append_frame('hardware-run',bad)
                    adapters[-1].mode='voltage'
                    next_frame=deepcopy(request);next_frame.update(frameId=2,simTimeSec=.05)
                    for observation in next_frame['inputs'].values():observation.update(frameId=2,simTimeSec=.05)
                    refused=registry.execute(lease['leaseId'],next_frame)
                    self.assertEqual(refused['status'],'rejected',refused)
                    raw=refused['receipts'][0]['hardwareEvidence']
                    self.assertEqual(raw['statusReadback']['voltage'],10.)
                    self.assertTrue(raw['hardwareStop']['hardwareStopConfirmed'])
                    self.assertTrue(refused['released'])
                    incident={'runId':'hardware-run','frameId':2,'simTimeSec':.05,'reason':'protocol voltage fault','vehicles':[{'vehicleId':'ego',
                        'exchanges':[{**exchanged,'input':next_frame,'output':None,'status':'rejected','reason':refused['reason'],'receipts':refused['receipts']}]}]}
                    archive.incident('hardware-run',incident)
                    bad=deepcopy(incident);bad['vehicles'][0]['exchanges'][0]['receipts'][0]['hardwareEvidence']['mappingSha256']='f'*64
                    with self.assertRaises(ValueError):archive.incident('hardware-run',bad)
                    archive.seal('hardware-run',{'runId':'hardware-run','status':'failed'})
                    read=archive.archive('hardware-run')
                    self.assertEqual(read['timeline'][0]['vehicles'][0]['exchanges'][0]['receipts'][0]['hardwareEvidence'],evidence)
                    self.assertEqual(read['incidents'][0]['vehicles'][0]['exchanges'][0]['receipts'][0]['hardwareEvidence'],raw)
                    # Transport failure received from the gateway still carries
                    # honest unavailable readback and unconfirmed hardware stop.
                    self.assertEqual(registry.check(identity)['state'],'ready')
                    lease2=registry.lease({'runId':'timeout-hardware-run','algorithmId':identity})
                    adapters[-1].mode='timeout';state['stopMissing']=True
                    timeout_request=deepcopy(request);timeout_request['runId']='timeout-hardware-run'
                    failed=registry.execute(lease2['leaseId'],timeout_request)
                    self.assertEqual(failed['status'],'rejected')
                    received=failed['receipts'][0]['hardwareEvidence']
                    self.assertEqual(received['observationStatus'],'unavailable')
                    self.assertIsNone(received['monitoring']);self.assertIsNone(received['statusReadback'])
                    self.assertFalse(received['hardwareStop']['hardwareStopConfirmed'])
                    self.assertTrue(failed['released'])
                    self.assertEqual(failed['reason'],'hil_frame_rejected')
                finally:registry.close()
