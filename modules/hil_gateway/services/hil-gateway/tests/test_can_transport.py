"""Mapped CAN encode/decode and device lifecycle through an injected software bus."""
from copy import deepcopy
from pathlib import Path
from types import SimpleNamespace
import sys
import unittest

sys.path.insert(0,str(Path(__file__).resolve().parent))
from test_devices import config, mapping, frame, HilDevices
from cluster_runtime.exam_contracts import canonical_hash
import importlib
can_contract = importlib.import_module('_aw_hil_gateway_service.contracts.can_mapping')
can_module = importlib.import_module('_aw_hil_gateway_service.infrastructure.can_transport')
transport = importlib.import_module('_aw_hil_gateway_service.infrastructure.device_transport')
validate_can_mapping = can_contract.validate_can_mapping


def encoding(signal_map, *, byte_order='little'):
    """Explicit software-fixture map; not a claimed vendor DBC or approved map."""
    messages=[];next_id=0x100
    text_lengths={'mappingVersion':16,'mappingSha256':64,'header.contractVersion':32,'header.runId':160,'header.vehicleId':160,
        'status.model':32,'status.serialNumber':32,'status.firmwareVersion':16,'status.softwareVersion':16,'status.mappingVersion':16}
    units={'operation':'code','requestSequence':'count','header.frameId':'frame','header.simTimeSec':'s','header.deadlineMs':'ms',
        'status.heartbeatSequence':'count','status.voltage':'V','status.temperatureC':'degC','status.faultCode':'code'}
    units.update({p:'bool'for p in can_contract.BOOL_PATHS})
    units.update({p:'utf8'for p in text_lengths})
    units.update({'signals.'+s['name']:s['unit']for s in signal_map['signals']})
    def numeric(path,start,width,scale=1.,signed=False):
        return {'path':path,'bitOffset':start,'bitWidth':width,'byteOrder':byte_order,'signed':signed,'scale':scale,'offset':0.,
            'unit':units[path],'codec':'number','textOffset':None,'textBytes':None}
    for direction in ('tx','rx'):
        for operation in ('check','frame','emergency-stop'):
            required={'mappingVersion','mappingSha256'}
            if operation=='frame':required|=can_contract.FRAME_PATHS
            if direction=='rx':required|={'emergencyStop','applied'}if operation=='emergency-stop'else can_contract.STATUS_PATHS
            if operation=='frame':required|={'signals.'+s['name']for s in signal_map['signals']if s['direction']==('to-device'if direction=='tx'else'from-device')}
            for path in sorted(required):
                total=text_lengths.get(path)
                for offset in range(0,total,4)if total else [None]:
                    signals=[numeric('operation',0,8),numeric('requestSequence',8,24)]
                    if total:
                        signals.append({'path':path,'bitOffset':32,'bitWidth':32,'byteOrder':byte_order,'signed':False,'scale':1.,'offset':0.,'unit':'utf8','codec':'utf8','textOffset':offset,'textBytes':total})
                    else:
                        scale=.000001 if path=='header.simTimeSec'else .001 if path in {'status.voltage','status.temperatureC'}or path.startswith('signals.')else 1.
                        signals.append(numeric(path,32,32,scale,signed=path=='status.temperatureC'or path=='signals.steer'))
                    messages.append({'name':'m'+str(next_id),'canId':next_id,'isExtended':False,'dlc':8,'direction':direction,'operations':[operation],'signals':signals})
                    next_id+=1
    return {'contractVersion':'aw-hil.hil-can-map/1','version':signal_map['version'],'fd':False,'messages':messages}


class SoftwareBus:
    def __init__(self, configuration, *, fixture=False, fault=None):
        self.c=configuration;self.encoding=configuration['transport']['encoding'];self.fixture=fixture;self.fault=fault
        self.sent=[];self.queue=[];self.shutdown_called=False;self.generated=False;self.filters=[];self.heartbeat=0
    def set_filters(self,filters):self.filters=filters
    def send(self,message,timeout):self.sent.append(message)
    def recv(self,timeout):
        if timeout==0:
            if self.queue:return self.queue.pop(0)
            if self.generated:self.sent=[];self.generated=False
            return None
        if not self.generated:
            self.generated=True
            first=next(m for m in self.encoding['messages']if m['direction']=='tx'and m['canId']==self.sent[0].arbitration_id)
            op=int(can_module._get(self.sent[0].data,first['signals'][0]));operation=next(k for k,v in can_contract.OPERATIONS.items()if v==op)
            specs={m['canId']:m for m in self.encoding['messages']if m['direction']=='tx'and operation in m['operations']}
            fields=can_module.decode_messages([(specs[m.arbitration_id],m.data)for m in self.sent]);self.heartbeat+=1
            fields.update({'status.'+key:self.c[key]for key in ('model','serialNumber','firmwareVersion','softwareVersion','mappingVersion')})
            fields.update({'status.powered':True,'status.heartbeatSequence':self.heartbeat,'status.voltage':24.,'status.temperatureC':25.,
                'status.faultCode':0,'status.emergencyStop':False,'status.interlock':True,'status.signalReadback':True,
                'status.emergencyStopTestPassed':True,'status.fixtureOnly':self.fixture,'emergencyStop':True,'applied':True,
                'signals.throttle':0.,'signals.brake':1.,'signals.steer':0.})
            if self.fault=='identity':fields['status.model']='wrong-device'
            if self.fault=='frame'and operation=='frame':fields['header.frameId']+=1
            if self.fault=='contract'and operation=='frame':fields['header.contractVersion']='planning/1'
            if self.fault=='deadline'and operation=='frame':fields['header.deadlineMs']=9999.
            if self.fault=='mapping':fields['mappingSha256']='f'*64
            if self.fault=='sequence':fields['requestSequence']-=1
            if self.fault=='voltage':fields['status.voltage']=10.
            for spec in self.encoding['messages']:
                if spec['direction']=='rx'and operation in spec['operations']:
                    data=can_module.encode_message(spec,fields)
                    if self.fault=='truncated':data=data[:-1]
                    self.queue.append(SimpleNamespace(arbitration_id=spec['canId'],is_extended_id=spec['isExtended'],is_fd=False,
                        is_error_frame=False,is_remote_frame=False,data=data))
            if self.fault=='missing':self.queue.pop()
        return self.queue.pop(0)if self.queue else None
    def shutdown(self):self.shutdown_called=True


class CanMappingTests(unittest.TestCase):
    def config(self,**options):
        from _aw_hil_gateway_service.contracts.signals import validate_mapping
        c=config('can');m=validate_mapping(mapping());c['signalMapping']=m;c['transport']['encoding']=encoding(m,**options)
        return c
    def test_explicit_map_endian_signed_scale_encode_decode_and_no_guessed_identity(self):
        for byte_order in ('little','big'):
            c=self.config(byte_order=byte_order);validate_can_mapping(c['transport']['encoding'],c['signalMapping'])
            spec=next(m for m in c['transport']['encoding']['messages']if any(s['path']=='signals.steer'for s in m['signals']))
            data=can_module.encode_message(spec,{'operation':2,'requestSequence':5,'signals.steer':-.125})
            self.assertEqual(can_module.decode_messages([(spec,data)])['signals.steer'],-.125)
            with self.assertRaises(transport.DeviceFailure):can_module.encode_message(spec,{'operation':2,'requestSequence':5,'signals.steer':.0001})
    def test_required_status_run_frame_time_and_emergency_mapping_not_optional(self):
        c=self.config();original=c['transport']['encoding']
        for path in ('header.contractVersion','header.runId','header.vehicleId','header.frameId','header.simTimeSec','header.deadlineMs','status.heartbeatSequence','status.voltage','status.temperatureC','status.faultCode','status.emergencyStop','emergencyStop','applied'):
            bad=deepcopy(original);bad['messages']=[m for m in bad['messages']if all(s['path']!=path for s in m['signals'])]
            with self.subTest(path=path),self.assertRaises(ValueError):validate_can_mapping(bad,c['signalMapping'])
        bad=deepcopy(original);bad['messages'][0]['signals'][1]['bitOffset']=0
        with self.assertRaises(ValueError):validate_can_mapping(bad,c['signalMapping'])
    def device(self,**options):
        c=self.config();bus=SoftwareBus(c,**options)
        d=can_module.MappedCanDevice(c,bus_factory=lambda **kwargs:bus,message_factory=lambda **kwargs:SimpleNamespace(**kwargs))
        return c,bus,d
    def test_actual_encoder_bus_exchange_header_status_control_and_emergency_ack(self):
        c,bus,d=self.device()
        status=d.exchange('check',{},1.);self.assertEqual(status['model'],c['model']);self.assertFalse(status['fixtureOnly'])
        f=frame();payload={'header':{k:f[k]for k in ('contractVersion','runId','vehicleId','frameId','simTimeSec','deadlineMs')},
            'mappingVersion':'map-1','mappingSha256':c['signalMapping']['sha256'],'signals':{'vehicle-speed':0.}}
        result=d.exchange('frame',payload,1.)
        self.assertEqual(result['header'],payload['header']);self.assertEqual(result['signals']['brake'],1.)
        self.assertEqual(d.exchange('emergency-stop',{},1.),{'emergencyStop':True,'applied':True})
        d.close();self.assertTrue(bus.shutdown_called);self.assertTrue(bus.filters)
    def test_nonintegral_native_time_quantises_only_at_declared_microsecond_precision(self):
        c,bus,d=self.device();f=frame();f['simTimeSec']=12.123456789
        payload={'header':{k:f[k]for k in ('contractVersion','runId','vehicleId','frameId','simTimeSec','deadlineMs')},'signals':{'vehicle-speed':0.}}
        self.assertEqual(d.exchange('frame',payload,1.)['header']['simTimeSec'],f['simTimeSec'])
        bad=deepcopy(c['transport']['encoding'])
        for message in bad['messages']:
            for signal in message['signals']:
                if signal['path']=='header.simTimeSec':signal['scale']=.001
        with self.assertRaises(ValueError):validate_can_mapping(bad,c['signalMapping'])
    def test_missing_wrong_sequence_identity_mapping_dlc_and_frame_fail_closed(self):
        for fault in ('missing','sequence','identity','mapping','truncated','frame','contract','deadline'):
            c,bus,d=self.device(fault=fault)
            f=frame();payload={'header':{k:f[k]for k in ('contractVersion','runId','vehicleId','frameId','simTimeSec','deadlineMs')},'signals':{'vehicle-speed':0.}}
            with self.subTest(fault=fault),self.assertRaises(transport.DeviceFailure):d.exchange('frame',payload,.1)
            self.assertTrue(bus.shutdown_called)
    def test_virtual_bus_remains_fixture_and_manager_cannot_bind(self):
        c=self.config();c['transport']['interface']='virtual';c.pop('signalMapping')
        buses=[]
        def factory(configuration):
            bus=SoftwareBus(configuration);buses.append(bus)
            return can_module.MappedCanDevice(configuration,bus_factory=lambda **kw:bus,message_factory=lambda **kw:SimpleNamespace(**kw))
        manager=HilDevices(factory=factory);manager.add_mapping(mapping());row=manager.register(c)
        checked=manager.check(row['id']);self.assertEqual(checked['check']['status'],'blocked');self.assertTrue(checked['check']['fixtureOnly'])
        with self.assertRaises(ValueError):manager.bind(row['id'],'test-run')
    def test_same_http_registration_accepts_exact_can_map_and_rejects_missing_heartbeat(self):
        from fastapi.testclient import TestClient
        from test_devices import service,VERSION,VERSION_HEADER
        manager=HilDevices();app=service.create_app('can-registration-fixture-token',devices=manager)
        with TestClient(app,base_url='https://hil.test')as client:
            headers={VERSION_HEADER:VERSION,'Authorization':'Bearer can-registration-fixture-token'}
            self.assertEqual(client.post('/internal/v1/hil/signal-maps',json=mapping(),headers=headers).status_code,200)
            c=self.config();c.pop('signalMapping')
            response=client.post('/internal/v1/hil/devices',json=c,headers=headers)
            self.assertEqual(response.status_code,200,response.text)
            bad=deepcopy(c);bad['transport']['encoding']['messages']=[m for m in bad['transport']['encoding']['messages']if all(s['path']!='status.heartbeatSequence'for s in m['signals'])]
            response=client.post('/internal/v1/hil/devices',json=bad,headers=headers)
            self.assertEqual(response.status_code,422,response.text)
            for missing in ('header.contractVersion','header.deadlineMs'):
                bad=deepcopy(c);bad['transport']['encoding']['messages']=[m for m in bad['transport']['encoding']['messages']if all(s['path']!=missing for s in m['signals'])]
                response=client.post('/internal/v1/hil/devices',json=bad,headers=headers)
                self.assertEqual(response.status_code,422,(missing,response.text))
    def test_can_manager_complete_mapping_and_range_fault_use_existing_safety_path(self):
        c=self.config();c.pop('signalMapping');adapters=[]
        def factory(configuration):
            bus=SoftwareBus(configuration);adapter=can_module.MappedCanDevice(configuration,bus_factory=lambda **kw:bus,message_factory=lambda **kw:SimpleNamespace(**kw));adapters.append((adapter,bus));return adapter
        manager=HilDevices(factory=factory);manager.add_mapping(mapping());row=manager.register(c)
        self.assertEqual(manager.check(row['id'])['state'],'ready')
        bound=manager.bind(row['id'],'test-run')
        # Check and formal-session CAN objects are distinct; session heartbeat
        # must increase relative to observed check, never fabricated by gateway.
        adapters[-1][1].heartbeat=1
        self.assertEqual(manager.frame(bound['id'],frame())['status'],'ok')
        next_frame=frame();next_frame.update(frameId=2,simTimeSec=.05)
        for observation in next_frame['inputs'].values():observation.update(frameId=2,simTimeSec=.05)
        adapters[-1][1].fault='voltage'
        rejected=manager.frame(bound['id'],next_frame)
        self.assertEqual(rejected['status'],'rejected');self.assertEqual(rejected['safety']['control']['brake'],1.)
        self.assertTrue(manager.sessions[bound['id']]['released'])
    def test_can_heartbeat_interruption_watchdog_sends_mapped_emergency_and_releases(self):
        c=self.config();c.pop('signalMapping');adapters=[];now=[10.]
        def factory(configuration):
            bus=SoftwareBus(configuration);adapter=can_module.MappedCanDevice(configuration,bus_factory=lambda **kw:bus,message_factory=lambda **kw:SimpleNamespace(**kw))
            adapters.append((adapter,bus));return adapter
        manager=HilDevices(factory=factory,clock=lambda:now[0]);manager.add_mapping(mapping());record=manager.register(c)
        self.assertEqual(manager.check(record['id'])['state'],'ready')
        bound=manager.bind(record['id'],'test-run');adapters[-1][1].heartbeat=1
        self.assertEqual(manager.frame(bound['id'],frame())['status'],'ok')
        now[0]+=.3
        reports=manager.monitor();self.assertEqual(len(reports),1)
        self.assertEqual(reports[0]['reason'],'heartbeat_missing');self.assertTrue(reports[0]['hardwareStopConfirmed'])
        self.assertTrue(manager.sessions[bound['id']]['released']);self.assertTrue(adapters[-1][1].shutdown_called)
        self.assertEqual(manager.devices[record['id']]['state'],'released')


if __name__=='__main__':unittest.main()
