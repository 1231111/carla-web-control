"""Production exam loop with bounded port fixtures; no CARLA/HIL acceptance."""
from copy import deepcopy
from types import SimpleNamespace as NS
from unittest.mock import patch

from cluster_runtime.exam_contracts import canonical_hash, output_header
from application.runtime.exam_runtime import ExamRuntime
from application.runtime.mutation_gate import MutationGate
from application.runtime.exam_switching_runtime import event_digest
from tests.test_exam_script_integration import plan, Capture, Archive, with_collision_blueprint
from tests.test_authoring_backend import BackendWorld
from tests.test_authoring_transaction import CARLA
from tests.test_native_lane_change import Waypoint, CARLA as LANE_CARLA


class SwitchingAlgorithms:
    def __init__(self):self.calls=[];self.count=0;self.shadow=None;self.latest=None
    def lease(self,identity,run,vehicle):return {'leaseId':'old-lease','configurationHashes':{identity:'1'*64}}
    def release(self,lease):self.calls.append(('release',lease))
    def configuration(self,identity):return {'id':identity,'configurationHash':'2'*64}
    def exchange(self,lease,frame):
        self.calls.append(('exchange',lease,frame['frameId']))
        return {'status':'ok','output':{**output_header(frame,'control'),'control':{'throttle':0.,'brake':1.,'steer':0.}}}
    def begin_shadow(self,lease,payload):
        selected=plan()['objects'][0]['selectedInputs']
        def identity(name,version,sha):return {'algorithmId':name,'implementationVersion':version,'configurationHash':sha,'type':'control','contractVersion':'control/1','outputMode':'control','selectedInputs':selected,'deadlineMs':100.}
        self.frozen={'contractVersion':'aw-hil.exam-shadow/1','runId':'exam-fixture','vehicleId':payload['vehicleId'],'activeLeaseId':lease,'candidateLeaseId':'new-lease','active':identity('control-fixture','1','1'*64),'candidate':identity(payload['algorithmId'],'2','2'*64),'policy':{'stableFrames':2,'maxControlDelta':payload['maxControlDelta']}}
        self.shadow='shadow-fixture'
        return {'contractVersion':'aw-hil.exam-shadow/1','shadowId':self.shadow,'shadowOnly':True,'candidateLeaseId':'new-lease','frozen':self.frozen,'frozenSha256':canonical_hash(self.frozen)}
    def shadow_frame(self,lease,identity,payload):
        self.count+=1;frame=payload['frame'];output=deepcopy(payload['activeOutput'])
        state='warming' if self.count<2 else 'stable' if self.count==2 else 'prepared'
        if self.count==2:self.switch_frame=frame['frameId']+1
        receipt={'contractVersion':'aw-hil.exam-shadow/1','shadowId':identity,'runId':frame['runId'],'vehicleId':frame['vehicleId'],'frameId':frame['frameId'],'simTimeSec':frame['simTimeSec'],'shadowOnly':True,'status':state,'stableFramesObserved':self.count,'requiredStableFrames':2,'withinBounds':True,'inputHash':canonical_hash(frame),'activeOutputHash':canonical_hash(payload['activeOutput']),'outputHash':canonical_hash(output),'shadowOutput':output,'receipts':[],'frozenSha256':canonical_hash(self.frozen)}
        if self.count>=2:receipt.update(switchToken='single-use',atFrameId=self.switch_frame)
        self.latest=receipt
        return receipt
    def commit_shadow(self,lease,identity,payload):
        self.calls.append(('commit',payload['atFrameId']))
        event={'contractVersion':'aw-hil.exam-controller-switch/1','event':'controller-switch','runId':self.latest['runId'],'vehicleId':self.latest['vehicleId'],'frameId':self.latest['frameId'],'simTimeSec':self.latest['simTimeSec'],'shadowId':identity,'frozenShadow':self.frozen,'frozenShadowSha256':canonical_hash(self.frozen),'stableFramesObserved':self.count,'inputHash':self.latest['inputHash'],'activeOutputHash':self.latest['activeOutputHash'],'outputHash':self.latest['outputHash'],'productionAccepted':False}
        return {'contractVersion':'aw-hil.exam-controller-switch/1','leaseId':'new-lease','algorithm':self.frozen['candidate'],'output':self.latest['shadowOutput'],'event':event}
    def cancel_shadow(self,*args):return {'state':'cancelled'}


def test_exam_loop_shadows_then_switches_exact_version_at_native_frame_boundary():
    value=plan();value['frameCount']=5;value['objects'][0]['outputMode']='control'
    world=BackendWorld(value['scenario']['authoringPlan'],123)
    with_collision_blueprint(world)
    source,target=Waypoint(-1,-2.),Waypoint(-2,1.5);source.right=target;target.left=source
    world.get_map=lambda:NS(name='TownFixture',to_opendrive=lambda:'fixture-road',get_waypoint=lambda location,**kw:source if location.y<-.25 else target)
    carla=NS(**vars(CARLA));carla.WorldSettings=lambda:NS()
    carla.Rotation=lambda yaw=0.,pitch=0.,roll=0.:NS(yaw=yaw,pitch=pitch,roll=roll)
    carla.LaneType,carla.LaneChange=LANE_CARLA.LaneType,LANE_CARLA.LaneChange
    algorithms=SwitchingAlgorithms()
    class OrderedArchive(Archive):
        def __init__(self):super().__init__();self.transitions=[];self.order=[]
        def event(self,run,event):
            self.transitions.append(deepcopy(event));self.order.append(('event',event['frameId']))
            return {**{key:event[key] for key in ('runId','shadowId','frameId')},'sha256':event_digest(event)}
        def append_frame(self,run,frame):
            super().append_frame(run,frame);self.order.append(('frame',frame['frameId']))
            if len(self.frames)==1:
                ledger=runtime.prepare_shadow(run,{'algorithmId':'candidate','configurationHash':'2'*64,'vehicleId':frame['vehicles'][0]['vehicleId'],'stableFrames':2,'maxControlDelta':{'throttle':.1,'brake':.1,'steer':.1}})
                runtime.activate_shadow(run,{'shadowId':ledger['shadowId']})
    archive=OrderedArchive()
    controller=lambda world,actor,spec:NS(step=lambda snap,speed,point:CARLA.VehicleControl(throttle=.2,brake=0.,steer=.1))
    runtime=ExamRuntime(world,carla,MutationGate(lambda:world.id),algorithms,archive,traffic_controller_factory=controller,native_version='1.0')
    with patch('application.runtime.exam_runtime.NativeFrameCapture',Capture):runtime.start(value);result=runtime.wait(5)
    assert result['status']=='completed',result
    assert len(archive.transitions)==1 and not archive.incidents
    event=archive.transitions[0];switch_frame=event['frameId']
    assert archive.order.index(('event',switch_frame))<archive.order.index(('frame',switch_frame))
    assert value['objects'][0]['id']=='control-fixture' and value['objects'][0]['configurationHash']=='1'*64
    for frame in archive.frames:
        exchange=frame['vehicles'][0]['exchanges'][0]
        assert exchange['algorithmId']==('candidate' if frame['frameId']>=switch_frame else 'control-fixture')
        if frame['frameId']>=switch_frame:assert exchange['configurationHash']=='2'*64
    switched=next(f for f in archive.frames if f['frameId']==switch_frame)['vehicles'][0]
    assert switched['shadowComparisons'][0]['receipt']['status']=='prepared'
    assert switched['events'][0]==event
    assert any(call[0]=='exchange' and call[1]=='new-lease' for call in algorithms.calls)
