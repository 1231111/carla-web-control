"""Sampled native-centre geometry tests; no physical collision or CARLA claim."""
from copy import deepcopy
from pathlib import Path
import sys
import unittest

SERVICE=next(p for p in Path(__file__).resolve().parents if (p/'app/main.py').is_file())
ROOT=next(p for p in SERVICE.parents if (p/'cluster_runtime').is_dir())
for path in (ROOT,SERVICE):
    if str(path)not in sys.path:sys.path.insert(0,str(path))

from modules.platform.modules.evaluation.domain.cloud_conflict_truth import measure_conflict_truth
from modules.platform.modules.evaluation.domain.exam_evaluation import _cloud,_Measurements
from .test_exam_evaluation import fixture,vector


VEHICLES={'v1','v2','v3','v4'}


def constraints():
    return {'priorityOrder':['v1','v2','v3','v4'],'conflictZones':[{'id':'crossing',
        'polygon':[vector(0,0),vector(2,0),vector(2,2),vector(0,2)]}]}


def native_frames(samples):
    frames=[]
    for index,sample in enumerate(samples):
        frame={'runId':'native-run','frameId':50+index,'simTimeSec':3.+index*.05,'worldId':'12','vehicles':[]}
        for vehicle in sorted(VEHICLES):
            position=sample.get(vehicle,vector(-4,-4))
            frame['vehicles'].append({'vehicleId':vehicle,'groundTruth':{
                'contractVersion':'aw-hil.ground-truth/1','runId':'native-run','vehicleId':vehicle,
                'frameId':frame['frameId'],'simTimeSec':frame['simTimeSec'],'ego':{'position':position},
                'coverage':{'ego':{'source':'carla-actor-snapshot','complete':True}}}})
        frames.append(frame)
    return frames


class CloudConflictTruthTests(unittest.TestCase):
    def measure(self,samples,binding=None):
        return measure_conflict_truth(native_frames(samples),VEHICLES,binding or constraints())

    def test_pair_occupancy_counts_episodes_once_and_order_from_actual_entry(self):
        samples=[{}, {'v1':vector(1,1)}, {'v1':vector(1,1),'v2':vector(1.5,1)},
            {'v1':vector(1,1),'v2':vector(1.5,1)}, {},
            {'v1':vector(1,1),'v2':vector(1.5,1)}]
        observed=self.measure(samples)
        self.assertEqual(observed['conflictCount'],2)
        self.assertEqual(observed['zones'][0]['pairEpisodes'][0]['episodes'],
            [{'firstFrameId':52,'lastFrameId':53},{'firstFrameId':55,'lastFrameId':55}])
        self.assertIsNone(observed['orderViolationCount']) # re-entry cannot prove one passage
        observed=self.measure(samples[:5])
        self.assertEqual(observed['orderViolationCount'],0)
        self.assertEqual(observed['zones'][0]['entries'],[{'vehicleId':'v1','frameId':51},{'vehicleId':'v2','frameId':52}])

    def test_reversed_actual_order_is_pair_inversion_and_same_frame_tie_unavailable(self):
        observed=self.measure([{}, {'v2':vector(1,1)}, {}, {'v1':vector(1,1)}])
        self.assertEqual(observed['conflictCount'],0)
        self.assertEqual(observed['orderViolationCount'],1)
        tied=self.measure([{}, {'v2':vector(1,1),'v1':vector(1,1)}])
        self.assertEqual(tied['conflictCount'],1)
        self.assertIsNone(tied['orderViolationCount'])

    def test_initial_inside_or_no_second_entry_does_not_establish_priority(self):
        for samples in ([{'v1':vector(1,1)}, {'v2':vector(1,1)}],
                [{}, {'v1':vector(1,1)}], [{},{}]):
            with self.subTest(samples=samples):
                result=self.measure(samples)
                self.assertEqual(result['conflictCount'],0)
                self.assertIsNone(result['orderViolationCount'])
                self.assertEqual(result['zones'][0]['observedEntryCount'],sum(1 for i,sample in enumerate(samples)
                    for vehicle in VEHICLES if i and vehicle in sample and vehicle not in samples[i-1]))

    def test_every_zone_needs_order_observation_and_empty_or_invalid_zone_cannot_prove_zero(self):
        binding=constraints();binding['conflictZones'].append({'id':'unused','polygon':[
            vector(10,10),vector(12,10),vector(12,12),vector(10,12)]})
        observed=self.measure([{}, {'v1':vector(1,1)}, {}, {'v2':vector(1,1)}],binding)
        self.assertEqual(observed['conflictCount'],0)
        self.assertIsNone(observed['orderViolationCount'])
        for polygon in ([],[vector(0,0),vector(2,2),vector(0,2),vector(2,0)],
                [vector(0,0),vector(4,3),vector(0,4),vector(3,0)],
                [vector(0,0),vector(1,0),vector(2,0)],
                [vector(0,0),vector(1,0),vector(float('nan'),2)]):
            binding=constraints();binding['conflictZones'][0]['polygon']=polygon
            result=self.measure([{},{}],binding)
            self.assertIsNone(result['conflictCount']);self.assertIsNone(result['orderViolationCount'])
        binding=constraints();binding['conflictZones']=[]
        self.assertIsNone(self.measure([{},{}],binding)['conflictCount'])

    def test_boundary_is_included_and_height_is_explicitly_projected_xy(self):
        result=self.measure([{}, {'v1':vector(0,1,10)}, {'v1':vector(0,1,10),'v2':vector(2,2,-10)}])
        self.assertEqual(result['conflictCount'],1)
        self.assertEqual(result['orderViolationCount'],0)
        self.assertEqual(result['zones'][0]['pairEpisodes'][0]['episodes'][0]['firstFrameId'],52)

    def test_shared_four_passage_needs_each_vehicle_enter_and_exit_same_polygon(self):
        samples = [{}]
        for vehicle in sorted(VEHICLES):
            samples.extend([{vehicle:vector(1,1)}, {}])
        observed = self.measure(samples)
        self.assertEqual(observed['sharedPassageCompletionRate'], 1.)
        self.assertTrue(observed['sharedPassageComplete'])
        self.assertEqual(observed['orderViolationCount'], 0)
        self.assertEqual(observed['conflictCount'], 0)
        passages = observed['zones'][0]['passages']
        self.assertEqual([p['vehicleId'] for p in passages], sorted(VEHICLES))
        self.assertTrue(all(p['completed'] and len(p['entryFrames']) == len(p['exitFrames']) == 1 for p in passages))
        self.assertEqual(len(observed['zones'][0]['occupancyTimeline']), len(samples))
        missing_exit = self.measure(samples[:-1])
        self.assertEqual(missing_exit['sharedPassageCompletionRate'], .75)
        self.assertFalse(missing_exit['sharedPassageComplete'])
        # Four disjoint approach areas cannot count as one shared passage.
        approaches = constraints()
        approaches['conflictZones'] *= 2
        approaches['conflictZones'][1] = deepcopy(approaches['conflictZones'][1])
        approaches['conflictZones'][1]['id'] = 'different-zone'
        self.assertIsNone(self.measure(samples, approaches)['sharedPassageCompletionRate'])

    def test_missing_duplicate_or_mismatched_truth_frames_and_coverage_are_unavailable(self):
        original=native_frames([{}, {'v1':vector(1,1)}, {'v2':vector(1,1)}])
        mutations=[lambda f:f.pop(1),lambda f:f[1].update(frameId=50),lambda f:f[1].update(simTimeSec=3.1),
            lambda f:f[1].update(runId='other'),lambda f:f[1].update(worldId='13'),
            lambda f:f[1]['vehicles'].append(deepcopy(f[1]['vehicles'][0])),
            lambda f:f[1]['vehicles'][0]['groundTruth'].update(frameId=49),
            lambda f:f[1]['vehicles'][0]['groundTruth'].update(runId='other'),
            lambda f:f[1]['vehicles'][0]['groundTruth'].update(vehicleId='v2'),
            lambda f:f[1]['vehicles'][0]['groundTruth'].update(simTimeSec=9.),
            lambda f:f[1]['vehicles'][0]['groundTruth']['coverage']['ego'].update(complete=False),
            lambda f:f[1]['vehicles'][0]['groundTruth']['coverage']['ego'].update(source='claimed')]
        for mutate in mutations:
            with self.subTest(mutation=mutate):
                frames=deepcopy(original);mutate(frames)
                result=measure_conflict_truth(frames,VEHICLES,constraints())
                self.assertIsNone(result['conflictCount']);self.assertIsNone(result['orderViolationCount'])

    def test_cloud_scorer_ignores_tampered_count_labels_and_keeps_all_truth_frame_references(self):
        frozen,source=fixture('cloud_control',4,'conflict_count',0)
        frozen['testedVehicleIds']=sorted(VEHICLES)
        frozen['cloudBinding']={'constraints':constraints()}
        frames=native_frames([{}, {'v2':vector(1,1)}, {'v2':vector(1,1),'v1':vector(1,1)},{}])
        records=[]
        for index,frame in enumerate(frames):
            exchange=deepcopy(source[index]['vehicles'][0]['exchanges'][0])
            exchange['output']['commands']=[{'vehicleId':v}for v in sorted(VEHICLES)]
            exchange['input']['inputs']['cloud_bsm']['data']['vehicles']=[{'vehicleId':v}for v in sorted(VEHICLES)]
            frame['cloudCoverage']={'source':'carla-conflict-zone-observer','complete':True,
                'runId':frame['runId'],'frameId':frame['frameId'],'simTimeSec':frame['simTimeSec'],
                'conflictCount':0,'orderViolationCount':0}
            records.append((frame,frame['vehicles'][0],exchange,True))
        m=_Measurements('cloud_control',frozen['evaluation']['thresholds']['cloud_control'],{})
        _cloud(m,records,frozen)
        measured={item['metricId']:item for item in m.metrics}
        self.assertEqual(measured['conflict_count']['value'],1)
        self.assertFalse(measured['conflict_count']['passed'])
        self.assertEqual(measured['order_violation_count']['value'],1)
        self.assertEqual(len(measured['conflict_count']['frameRefs']),16)
        for frame in frames:
            frame['cloudCoverage'].update(conflictCount=999,orderViolationCount=999)
        second=_Measurements('cloud_control',frozen['evaluation']['thresholds']['cloud_control'],{})
        _cloud(second,records,frozen)
        self.assertEqual(m.metrics,second.metrics)


if __name__=='__main__':unittest.main()
