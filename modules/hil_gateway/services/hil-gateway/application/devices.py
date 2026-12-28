"""Checked hardware ownership, signal mapping, heartbeat and fail-safe interlock."""
from __future__ import annotations
from copy import deepcopy
import json
import os
from pathlib import Path
import tempfile
import threading
import time
import uuid

from cluster_runtime.exam_contracts import (ContractError, HEADER_FIELDS, canonical_hash, keys, number, safe_stop,
    validate_header, validate_output, no_ground_truth, output_header)
from cluster_runtime.input_catalog import CATALOG, validate_input_value
from cluster_runtime.hil_evidence import VERSION as EVIDENCE_VERSION, validate_hil_evidence
try:
    from ..contracts.signals import VERSION, validate_mapping, validate_device
    from ..infrastructure.device_transport import DeviceBlocked, DeviceFailure, device_transport
except ImportError:
    from contracts.signals import VERSION, validate_mapping, validate_device
    from infrastructure.device_transport import DeviceBlocked, DeviceFailure, device_transport

class HilDevices:
    def __init__(self,directory=None,*,factory=device_transport,clock=time.monotonic):
        self.directory=Path(directory)if directory else None;self.factory=factory;self.clock=clock
        self.devices={};self.mappings={};self.adapters={};self.sessions={};self.lock=threading.RLock()
        if self.directory and (self.directory/'devices.json').is_file():
            data=json.loads((self.directory/'devices.json').read_bytes());self.mappings=data.get('mappings',{})
            self.devices={r['id']:{**r,'state':'registered','check':None}for r in data.get('devices',[])}
    def _save(self):
        if self.directory is None:return
        self.directory.mkdir(parents=True,exist_ok=True)
        fd,tmp=tempfile.mkstemp(prefix='hil-',suffix='.tmp',dir=self.directory)
        try:
            with os.fdopen(fd,'w',encoding='utf8')as f:json.dump({'contractVersion':VERSION,'devices':list(self.devices.values()),'mappings':self.mappings},f,indent=2,allow_nan=False)
            os.replace(tmp,self.directory/'devices.json')
        finally:Path(tmp).unlink(missing_ok=True)
    def add_mapping(self,payload):
        mapping=validate_mapping(payload)
        with self.lock:
            old=self.mappings.get(mapping['version'])
            if old and old!=mapping:raise ContractError('immutable_mapping','register a new mapping version')
            self.mappings[mapping['version']]=mapping;self._save()
            return deepcopy(mapping)
    def register(self,payload):
        config=validate_device(payload)
        with self.lock:
            if config['mappingVersion']not in self.mappings:raise ContractError('mapping_missing','register exact signal-map version first')
            if config['transport']['kind']=='can' and 'encoding' in config['transport']:
                try:from ..contracts.can_mapping import validate_can_mapping
                except ImportError:from contracts.can_mapping import validate_can_mapping
                validate_can_mapping(config['transport']['encoding'],self.mappings[config['mappingVersion']])
            identity=str(uuid.uuid4());row={'id':identity,'configuration':config,'configurationHash':canonical_hash(config),'state':'registered','check':None}
            self.devices[identity]=row;self._save();return self.get(identity)
    def get(self,identity):
        row=self.devices[identity];config=deepcopy(row['configuration']);config['transport']={'kind':config['transport']['kind'],'configured':True}
        return {**deepcopy(row),'configuration':config,'productionAccepted':False}
    def list_devices(self):return [self.get(i)for i in self.devices]
    def _adapter(self,configuration):
        config=deepcopy(configuration)
        if config['transport']['kind']=='can':config['signalMapping']=deepcopy(self.mappings[config['mappingVersion']])
        return self.factory(config)
    def _status(self,row,status,*,checking=False):
        required={'model','serialNumber','firmwareVersion','softwareVersion','mappingVersion','powered','heartbeatSequence','voltage','temperatureC','faultCodes','emergencyStop','interlock','signalReadback','emergencyStopTestPassed','fixtureOnly'}
        keys(status,required,field='hardware status')
        c=row['configuration']
        for key in ('model','serialNumber','firmwareVersion','softwareVersion','mappingVersion'):
            if status[key]!=c[key]:raise DeviceFailure('hardware identity or mapping readback differs: '+key)
        if type(status['fixtureOnly'])is not bool:raise DeviceFailure('fixture flag missing')
        if (status['powered']is not True or status['interlock']is not True or status['signalReadback']is not True
            or status['emergencyStopTestPassed']is not True or status['emergencyStop']is not False):raise DeviceFailure('power, signal readback, emergency-stop test and healthy interlock required')
        if type(status['heartbeatSequence'])is not int or status['heartbeatSequence']<0:raise DeviceFailure('heartbeat sequence')
        number(status['voltage'],c['power']['voltageMin'],c['power']['voltageMax'],'voltage')
        number(status['temperatureC'],-40,c['power']['temperatureMaxC'],'temperature')
        if status['faultCodes']!=[]:raise DeviceFailure('device fault codes active')
        return status
    def check(self,identity):
        with self.lock:
            row=self.devices[identity]
            if row['state']in('bound','running'):raise ContractError('device_busy','active device cannot be rechecked')
            row['state']='checking';c=deepcopy(row['configuration'])
        adapter=None
        try:
            adapter=self._adapter(c)
            before=self.clock();status=adapter.exchange('check',{'mapping':self.mappings[c['mappingVersion']],'readOnly':True},c['timeoutMs']/1000.)
            self._status(row,status,checking=True)
            if (self.clock()-before)*1000>c['timeoutMs']:raise DeviceFailure('check timeout')
            if status['fixtureOnly']or c['transport']['kind']=='fixture':
                result={'status':'blocked','reason':'fixture protocol validated; no real powered domain controller','fixtureOnly':True,'hardwareAccepted':False,'statusReadback':status}
            else:result={'status':'ready','reason':'identity/power/heartbeat/readback/interlock observed','fixtureOnly':False,'hardwareAccepted':False,'statusReadback':status}
        except DeviceBlocked as e:result={'status':'blocked','reason':str(e),'fixtureOnly':c['transport']['kind']=='fixture','hardwareAccepted':False}
        except (DeviceFailure,ContractError,OSError)as e:result={'status':'failed','reason':getattr(e,'code',type(e).__name__),'fixtureOnly':c['transport']['kind']=='fixture','hardwareAccepted':False}
        finally:
            if adapter is not None:adapter.close()
        with self.lock:
            row['check']=result;row['state']='ready'if result['status']=='ready'else'offline'if result['status']=='blocked'else'failed';self._save();return self.get(identity)
    def bind(self,identity,run_id):
        from cluster_runtime.exam_contracts import identifier
        identifier(run_id,"runId")
        with self.lock:
            row=self.devices[identity]
            if row['state']!='ready'or not row['check']or row['check']['status']!='ready':raise ContractError('device_not_ready','real fixed check required')
            if row['configuration']['transport']['kind']=='fixture':raise ContractError('fixture_only','fixture cannot bind a formal Run')
            session={'id':str(uuid.uuid4()),'deviceId':identity,'runId':run_id,'mappingVersion':row['configuration']['mappingVersion'],'configurationHash':row['configurationHash'],'lastFrame':None,'lastTime':None,'lastHeartbeat':self.clock(),'heartbeatSequence':row['check']['statusReadback']['heartbeatSequence'],'released':False,'lock':threading.Lock()}
            self.sessions[session['id']]=session;self.adapters[session['id']]=self._adapter(row['configuration']);row['state']='bound'
            return {k:v for k,v in session.items()if k!='lock'}
    def emergency_stop(self,session_id,reason):
        session=self.sessions[session_id];adapter=self.adapters.get(session_id);confirmed=False
        try:
            if adapter:
                r=adapter.exchange('emergency-stop',{'runId':session['runId'],'reason':reason},.1)
                confirmed=r.get('emergencyStop')is True and r.get('applied')is True
        except (DeviceFailure,DeviceBlocked,OSError):pass
        finally:self.release(session_id)
        return {'contractVersion':VERSION,'sessionId':session_id,'status':'stopped','reason':reason,'hardwareStopConfirmed':confirmed,'released':True}
    def release(self,session_id):
        with self.lock:
            session=self.sessions[session_id]
            if session['released']:return {'sessionId':session_id,'released':True,'replayed':True}
            session['released']=True;adapter=self.adapters.pop(session_id,None)
            if adapter:adapter.close()
            self.devices[session['deviceId']]['state']='released';self._save()
            return {'sessionId':session_id,'released':True,'replayed':False}
    def frame(self,session_id,frame):
        session=self.sessions[session_id];row=self.devices[session['deviceId']];c=row['configuration']
        if session['released']:raise ContractError('session_released','bind a new checked device session')
        if not session['lock'].acquire(blocking=False):raise ContractError('device_busy','one outstanding hardware frame')
        start=self.clock()
        mapping=self.mappings[session['mappingVersion']];signals={};response=None
        def evidence(status,reason="",stop=None):
            received=isinstance(response,dict) and set(response)=={'header','status','signals'}
            state=response['status'] if received else None
            try:
                monitoring=({'latencyMs':(self.clock()-start)*1000,'voltage':state['voltage'],'temperatureC':state['temperatureC'],
                    'faultCodes':deepcopy(state['faultCodes']),'heartbeatSequence':state['heartbeatSequence'],'frameId':frame['frameId'],
                    'fixtureOnly':state['fixtureOnly']}if received else None)
            except (KeyError,TypeError):received=False;state=None;monitoring=None
            item={'contractVersion':EVIDENCE_VERSION,'runId':frame['runId'],'vehicleId':frame['vehicleId'],'frameId':frame['frameId'],
                'simTimeSec':frame['simTimeSec'],'deviceId':session['deviceId'],'sessionId':session_id,'mappingVersion':session['mappingVersion'],
                'mappingSha256':mapping['sha256'],'configurationHash':row['configurationHash'],'status':status,'reason':reason,
                'observationStatus':'received'if received else'unavailable','inputSignals':deepcopy(signals),
                'outputSignals':deepcopy(response['signals'])if received else None,'headerReadback':deepcopy(response['header'])if received else None,
                'statusReadback':deepcopy(state),'monitoring':monitoring,'safety':safe_stop(frame,reason)if status=='rejected'else None,
                'hardwareStop':deepcopy(stop),'productionAccepted':False}
            try:return validate_hil_evidence(item,frame)
            except (ValueError,TypeError,KeyError):
                if received and status=='rejected':
                    item['observationStatus']='received-invalid'
                    try:return validate_hil_evidence(item,frame)
                    except (ValueError,TypeError,KeyError):pass
                # Unstructured device bytes cannot become trusted frame data.
                item.update(observationStatus='unavailable',outputSignals=None,headerReadback=None,statusReadback=None,monitoring=None)
                return validate_hil_evidence(item,frame)
        try:
            validate_header(frame);no_ground_truth(frame)
            if frame['runId']!=session['runId']:raise ContractError('frame_mismatch','run differs from hardware binding')
            if session['lastFrame']is not None and (frame['frameId']!=session['lastFrame']+1 or frame['simTimeSec']<=session['lastTime']):raise ContractError('stale_frame','no reused or dropped hardware frame')
            if (start-session['lastHeartbeat'])*1000>c['safety']['heartbeatMs']:raise DeviceFailure('hardware heartbeat missing')
            for signal in mapping['signals']:
                if signal['direction']!='to-device':continue
                key=signal['inputId'];obs=frame.get('inputs',{}).get(key)
                if obs is None:raise ContractError('missing_input',key)
                validate_input_value(key,obs,frame)
                if obs['health']!='healthy':raise DeviceFailure('required mapped input unhealthy')
                value=obs['data']
                for part in signal['field'].split('.'):
                    if isinstance(value,dict):value=value.get(part)
                    else:break
                if isinstance(value,(int,float))and not isinstance(value,bool):
                    number(value,signal['min'],signal['max'],signal['name']);value=value*signal['scale']+signal['offset'];number(value)
                elif isinstance(value,dict)and set(value)>={'uri','bytes','sha256','encoding'}:pass
                else:raise ContractError('invalid_signal','map a numeric field or binary reference')
                signals[signal['name']]=value
            timeout=min(c['timeoutMs'],frame['deadlineMs'])/1000.
            response=self.adapters[session_id].exchange('frame',{'header':{k:frame[k]for k in HEADER_FIELDS},'mappingVersion':session['mappingVersion'],'mappingSha256':mapping['sha256'],'signals':signals},timeout)
            keys(response,{'header','status','signals'},field='device frame')
            keys(response['header'],HEADER_FIELDS,field='hardware frame header')
            validate_header(response['header'])
            for key in HEADER_FIELDS:
                if response['header'].get(key)!=frame[key]:raise DeviceFailure('hardware output frame mismatch')
            self._status(row,response['status'])
            if response['status']['fixtureOnly'] is not False:raise DeviceFailure('fixture observation cannot drive a formal hardware session')
            seq=response['status']['heartbeatSequence']
            if seq<=session['heartbeatSequence']:raise DeviceFailure('heartbeat sequence did not increase')
            if (self.clock()-start)>timeout:raise DeviceFailure('hardware output deadline')
            values={}
            for signal in mapping['signals']:
                if signal['direction']=='from-device':
                    raw=response['signals'].get(signal['name']);number(raw,signal['min'],signal['max'],signal['name'])
                    value=(raw-signal['offset'])/signal['scale'];number(value);values[signal['field']]=value
            output={**output_header(frame,'control'),'control':values};validate_output(output,{**frame,'contractVersion':'control/1'},'control','control')
            session.update(lastFrame=frame['frameId'],lastTime=frame['simTimeSec'],lastHeartbeat=self.clock(),heartbeatSequence=seq);row['state']='running'
            observed=evidence('ok')
            return {'contractVersion':VERSION,'status':'ok','output':output,'monitoring':observed['monitoring'],
                'hardwareEvidence':observed,'mappingSha256':mapping['sha256'],'configurationHash':row['configurationHash'],'productionAccepted':False}
        except (ContractError,DeviceFailure,DeviceBlocked,OSError)as exc:
            reason=getattr(exc,'code',str(exc));stop=self.emergency_stop(session_id,reason)
            return {'contractVersion':VERSION,'status':'rejected','reason':reason,'output':None,'safety':safe_stop(frame,reason),
                'hardwareStop':stop,'hardwareEvidence':evidence('rejected',reason,stop),'productionAccepted':False}
        finally:session['lock'].release()
    def monitor(self):
        reports=[]
        for sid,s in list(self.sessions.items()):
            if not s['released']:
                c=self.devices[s['deviceId']]['configuration']
                if (self.clock()-s['lastHeartbeat'])*1000>c['safety']['heartbeatMs']:
                    if s['lock'].acquire(blocking=False):
                        try:reports.append(self.emergency_stop(sid,'heartbeat_missing'))
                        finally:s['lock'].release()
        return reports
    def close(self):
        for sid in list(self.sessions):
            if not self.sessions[sid]['released']:self.emergency_stop(sid,'gateway_shutdown')
