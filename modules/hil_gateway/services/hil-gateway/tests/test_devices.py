"""Isolated HIL device protocol tests; never physical acceptance evidence."""
from copy import deepcopy
import importlib.util
import json
from pathlib import Path
import socket
import ssl
import struct
import subprocess
import tempfile
import threading
import time
import unittest
from unittest.mock import patch
import sys

ROOT=Path(__file__).resolve().parents[1]
SPEC=importlib.util.spec_from_file_location('_hil_test_main',ROOT/'main.py')
service=importlib.util.module_from_spec(SPEC);SPEC.loader.exec_module(service)
module=importlib.import_module('_aw_hil_gateway_service.application.devices')
HilDevices=module.HilDevices
from cluster_runtime.exam_contracts import ContractError,canonical_hash
from cluster_runtime.input_catalog import fixed_check_frame
from cluster_runtime.transport import VERSION,VERSION_HEADER


def mapping(version='map-1'):
    return {'version':version,'signals':[{'name':'vehicle-speed','direction':'to-device','inputId':'ego_state','field':'speedMps','unit':'m,m/s,rad','scale':1.,'offset':0.,'min':0.,'max':150.},
        *[{'name':k,'direction':'from-device','inputId':None,'field':k,'unit':'1','scale':1.,'offset':0.,'min':-1. if k=='steer'else 0.,'max':1.}for k in ('throttle','brake','steer')]]}

def config(kind='fixture',directory=None):
    transport={'kind':kind}
    if kind=='ethernet':transport.update(host='localhost',port=19999,**{key:str(Path(directory)/key)for key in ('caFile','certFile','keyFile','tokenFile')})
    elif kind=='can':transport.update(channel='can0',interface='socketcan',bitrate=500000)
    return dict(name='test-device',model='fixture-dut',serialNumber='test-serial',firmwareVersion='1',softwareVersion='1',mappingVersion='map-1',transport=transport,
        cycleMs=50.,timeoutMs=1000.,power={'voltageMin':20.,'voltageMax':28.,'temperatureMaxC':80.},safety={'emergencyStopRequired':True,'interlockRequired':True,'heartbeatMs':200.})

def status(configuration,sequence=1,**changes):
    c=configuration
    return {**{key:c[key]for key in ('model','serialNumber','firmwareVersion','softwareVersion','mappingVersion')},'powered':True,'heartbeatSequence':sequence,'voltage':24.,'temperatureC':25.,'faultCodes':[],
        'emergencyStop':False,'interlock':True,'signalReadback':True,'emergencyStopTestPassed':True,'fixtureOnly':False,**changes}

class CheckedProtocolFixture:
    """Reports physical-shaped messages only inside an explicit isolated test."""
    mode='healthy'
    def __init__(self,c):self.c=c;self.sequence=1;self.closed=False;self.calls=[]
    def exchange(self,op,payload,timeout):
        self.calls.append(op)
        if op=='check':return status(self.c)
        if op=='emergency-stop':return {'emergencyStop':True,'applied':True}
        self.sequence+=1
        head=deepcopy(payload['header']);state=status(self.c,self.sequence)
        if self.mode=='wrong':head['frameId']+=1
        if self.mode=='wrong-contract':head['contractVersion']='planning/1'
        if self.mode=='wrong-deadline':head['deadlineMs']=9999.
        if self.mode=='voltage':state['voltage']=10.
        if self.mode=='temperature':state['temperatureC']=100.
        if self.mode=='interlock':state['interlock']=False
        if self.mode=='fixture':state['fixtureOnly']=True
        if self.mode=='fault':state['faultCodes']=['unsafe']
        if self.mode=='heartbeat':state['heartbeatSequence']=1
        signals={'throttle':0.,'brake':1.,'steer':0.}
        if self.mode=='range':signals['steer']=2.
        return {'header':head,'status':state,'signals':signals}
    def close(self):self.closed=True

SELECT=[{'inputId':'ego_state','frequencyHz':20.,'required':True},{'inputId':'target_speed','frequencyHz':20.,'required':True}]
def frame():
    result=fixed_check_frame('control',SELECT);result['runId']='test-run';return result

class DeviceLifecycleTests(unittest.TestCase):
    def setUp(self):self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup)
    def test_fixture_and_can_blocked_and_no_formal_binding(self):
        manager=HilDevices();manager.add_mapping(mapping())
        for kind in ('fixture','can'):
            row=manager.register(config(kind));checked=manager.check(row['id'])
            self.assertEqual(checked['state'],'offline',checked);self.assertEqual(checked['check']['status'],'blocked')
            with self.assertRaises(ContractError):manager.bind(row['id'],'test-run')
    def test_immutable_mapping_registration_and_persistent_recheck(self):
        manager=HilDevices(self.tmp.name);manager.add_mapping(mapping())
        changed=mapping();changed['signals'][0]['scale']=2
        with self.assertRaises(ContractError):manager.add_mapping(changed)
        truth=mapping('truth');truth['signals'][0]['inputId']='gt_ego'
        with self.assertRaises(ContractError):manager.add_mapping(truth)
        row=manager.register(config());self.assertNotIn('host',row['configuration']['transport'])
        restored=HilDevices(self.tmp.name);self.assertEqual(restored.get(row['id'])['state'],'registered')
    def ready(self,mode='healthy',clock=time.monotonic):
        adapters=[]
        def factory(c):
            adapter=CheckedProtocolFixture(c);adapter.mode=mode;adapters.append(adapter);return adapter
        manager=HilDevices(factory=factory,clock=clock);manager.add_mapping(mapping())
        c=config('ethernet',self.tmp.name);row=manager.register(c);self.assertEqual(manager.check(row['id'])['state'],'ready')
        binding=manager.bind(row['id'],'test-run');return manager,binding,adapters
    def test_same_frame_signal_mapping_monitoring_and_manual_emergency_stop(self):
        manager,binding,adapters=self.ready();f=frame();result=manager.frame(binding['id'],f)
        self.assertEqual(result['status'],'ok',result);self.assertEqual(result['output']['control']['brake'],1.)
        self.assertFalse(result['monitoring']['fixtureOnly']);self.assertEqual(result['monitoring']['frameId'],1)
        evidence=result['hardwareEvidence'];self.assertEqual(evidence['headerReadback']['runId'],'test-run')
        self.assertEqual(evidence['inputSignals']['vehicle-speed'],0.);self.assertEqual(evidence['outputSignals']['brake'],1.)
        self.assertEqual(evidence['statusReadback']['voltage'],result['monitoring']['voltage'])
        stopped=manager.emergency_stop(binding['id'],'operator-test');self.assertTrue(stopped['hardwareStopConfirmed']);self.assertTrue(adapters[-1].closed)
    def test_faults_stale_frames_power_interlock_heartbeat_and_bounds_safe_stop(self):
        for mode in ('wrong','wrong-contract','wrong-deadline','voltage','temperature','interlock','fault','heartbeat','range','fixture'):
            manager,binding,adapters=self.ready(mode);result=manager.frame(binding['id'],frame())
            self.assertEqual(result['status'],'rejected',result);self.assertEqual(result['safety']['control']['brake'],1.)
            evidence=result['hardwareEvidence'];self.assertEqual(evidence['runId'],'test-run')
            if mode in ('wrong','wrong-contract','wrong-deadline'):
                self.assertEqual(evidence['observationStatus'],'received-invalid')
                self.assertNotEqual(evidence['headerReadback'],{k:frame()[k]for k in module.HEADER_FIELDS})
            self.assertEqual(evidence['hardwareStop']['hardwareStopConfirmed'],result['hardwareStop']['hardwareStopConfirmed'])
            self.assertTrue(result['hardwareStop']['hardwareStopConfirmed']);self.assertTrue(binding['id']in manager.sessions)
            self.assertTrue(manager.sessions[binding['id']]['released']);self.assertTrue(adapters[-1].closed)
        manager,binding,_=self.ready();self.assertEqual(manager.frame(binding['id'],frame())['status'],'ok')
        self.assertEqual(manager.frame(binding['id'],frame())['status'],'rejected')
    def test_watchdog_heartbeat_missing_releases_only_own_session(self):
        now=[10.];manager,binding,adapters=self.ready(clock=lambda:now[0]);now[0]+=1
        reports=manager.monitor();self.assertEqual(len(reports),1);self.assertEqual(reports[0]['reason'],'heartbeat_missing');self.assertTrue(adapters[-1].closed)
    def test_http_mtls_service_auth_and_fixture_no_real_success(self):
        from fastapi.testclient import TestClient
        manager=HilDevices();app=service.create_app('hil-token',devices=manager)
        with TestClient(app,base_url='https://hil.test')as client:
            h={VERSION_HEADER:VERSION,'Authorization':'Bearer hil-token'}
            self.assertEqual(client.get('/internal/v1/hil/devices',headers={VERSION_HEADER:VERSION}).status_code,401)
            self.assertEqual(client.post('/internal/v1/hil/signal-maps',json=mapping(),headers=h).status_code,200)
            r=client.post('/internal/v1/hil/devices',json=config(),headers=h);self.assertEqual(r.status_code,200)
            identity=r.json()['id'];checked=client.post('/internal/v1/hil/devices/'+identity+'/check',headers=h)
            self.assertEqual(checked.json()['check']['status'],'blocked')
            self.assertEqual(client.post('/internal/v1/hil/devices/'+identity+'/bind',json={'runId':'test-run'},headers=h).status_code,422)

class EthernetTransportTests(unittest.TestCase):
    def test_actual_local_mutual_tls_length_protocol_is_fixture_only(self):
        with tempfile.TemporaryDirectory()as td:
            d=Path(td)
            import shutil
            openssl=shutil.which('openssl')or('C:/Program Files/Git/usr/bin/openssl.exe'if Path('C:/Program Files/Git/usr/bin/openssl.exe').is_file()else None)
            if openssl is None:self.fail('TLS integration test requires the existing openssl tool')
            subprocess.run([openssl,'req','-x509','-newkey','rsa:2048','-nodes','-keyout',str(d/'keyFile'),'-out',str(d/'certFile'),'-days','1','-subj','/CN=localhost','-addext','subjectAltName=DNS:localhost,IP:127.0.0.1','-addext','basicConstraints=critical,CA:TRUE'],check=True,capture_output=True,timeout=10)
            (d/'caFile').write_bytes((d/'certFile').read_bytes());(d/'tokenFile').write_text('isolated-fixture-service-token-'*3)
            listener=socket.socket();listener.bind(('127.0.0.1',0));listener.listen();port=listener.getsockname()[1];seen=[]
            c=config('ethernet',d);c['transport'].update(port=port,host='127.0.0.1')
            def server():
                context=ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER);context.load_cert_chain(str(d/'certFile'),str(d/'keyFile'));context.load_verify_locations(str(d/'caFile'));context.verify_mode=ssl.CERT_REQUIRED
                with context.wrap_socket(listener.accept()[0],server_side=True)as conn:
                    def exact(n):
                        raw=b''
                        while len(raw)<n:raw+=conn.recv(n-len(raw))
                        return raw
                    n=struct.unpack('>I',exact(4))[0];request=json.loads(exact(n));seen.append(request['operation'])
                    response=status(c,fixtureOnly=True);raw=json.dumps(response).encode();conn.sendall(struct.pack('>I',len(raw))+raw)
                listener.close()
            thread=threading.Thread(target=server,daemon=True);thread.start()
            manager=HilDevices();manager.add_mapping(mapping());row=manager.register(c);checked=manager.check(row['id']);thread.join(3)
            self.assertEqual(seen,['check']);self.assertEqual(checked['check']['status'],'blocked',checked);self.assertTrue(checked['check']['fixtureOnly'])
