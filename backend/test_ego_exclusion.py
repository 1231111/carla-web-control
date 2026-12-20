"""Rigid projection/self-rejection tests; no live engine or image alteration."""
from __future__ import annotations

import ast
from copy import deepcopy
import io
import math
from pathlib import Path
import threading
import time
from types import SimpleNamespace as NS
import unittest

from PIL import Image

from backend.infrastructure.perception.ego_exclusion import project_ego, exclude_ego, pose_dict
from backend.infrastructure.perception.camera_detector import CameraDetector
from backend.infrastructure.carla.camera_geometry import relative_camera_mount


SOURCE=(32,26,7,True)
BOX={'location':{'x':0,'y':0,'z':1},'rotation':{'pitch':0,'yaw':0,'roll':0},'extent':{'x':2,'y':1,'z':1}}
MOUNT={'location':{'x':-6,'y':0,'z':1},'rotation':{'pitch':0,'yaw':0,'roll':0}}


def pose(data):
    return NS(location=NS(**data['location']),rotation=NS(**data['rotation']))


def detection(label,box):
    return {'label':label,'bbox':box,'confidence':.8,'distance_m':None}


class ProjectionTests(unittest.TestCase):
    def test_measured_intrinsics_and_full_bbox_project_to_expected_pixels(self):
        geometry=project_ego(SOURCE,BOX,MOUNT,1000,500,90)
        self.assertEqual(geometry['status'],'ready')
        for actual,expected in zip(geometry['bbox'],[375,125,625,375]):
            self.assertAlmostEqual(actual,expected)
        self.assertEqual(geometry['source'],list(SOURCE))
        rotated=deepcopy(BOX); rotated['rotation']['yaw']=90
        geometry=project_ego(SOURCE,rotated,MOUNT,1000,500,90)
        for actual,expected in zip(geometry['bbox'],[300,150,700,350]):
            self.assertAlmostEqual(actual,expected)

    def test_front_and_rear_mounts_use_geometry_not_fixed_central_region(self):
        front=deepcopy(MOUNT); front['location']['x']=6; front['rotation']['yaw']=180
        geometry=project_ego(SOURCE,BOX,front,1000,500,90)
        self.assertEqual(geometry['status'],'ready')
        self.assertEqual([round(v) for v in geometry['bbox']],[375,125,625,375])
        front['rotation']['yaw']=0
        self.assertEqual(project_ego(SOURCE,BOX,front,1000,500,90)['status'],'not_visible')
        inside=deepcopy(MOUNT); inside['location']['x']=0
        self.assertEqual(project_ego(SOURCE,BOX,inside,1000,500,90)['status'],'unavailable')
        lateral=deepcopy(MOUNT); lateral['location']['y']=2
        shifted=project_ego(SOURCE,BOX,lateral,1000,500,90)
        self.assertLess(shifted['bbox'][0],375)

    def test_only_matching_vehicle_prediction_is_removed_and_overlapping_front_car_survives(self):
        geometry=project_ego(SOURCE,BOX,MOUNT,1000,500,90)
        values=[detection('car',[375,125,625,375]),detection('truck',[440,150,560,250]),
                detection('car',[370,40,620,140]),detection('car',[650,125,900,375]),
                detection('person',[375,125,625,375]),detection('traffic light',[375,125,625,375])]
        before=deepcopy(values)
        kept,report=exclude_ego(values,geometry,SOURCE,1000,500)
        self.assertEqual(kept,values[1:])
        self.assertEqual(report['excluded_count'],1)
        self.assertEqual(values,before,'filter never mutates model output or source pixels')

    def test_ambiguous_two_matching_vehicles_are_not_guessed_by_size_or_confidence(self):
        geometry=project_ego(SOURCE,BOX,MOUNT,1000,500,90)
        values=[detection('car',[375,125,625,375]),detection('bus',[376,126,624,374])]
        kept,report=exclude_ego(values,geometry,SOURCE,1000,500)
        self.assertEqual(kept,values)
        self.assertEqual(report['status'],'ambiguous')
        self.assertEqual(report['excluded_count'],0)

    def test_unavailable_malformed_or_wrong_source_geometry_never_removes_predictions(self):
        values=[detection('car',[375,125,625,375])]
        geometry=project_ego(SOURCE,BOX,MOUNT,1000,500,90)
        cases=[None,{}, {**geometry,'source':[32,26,8,True]}, {**geometry,'image_width':2000},
               {**geometry,'status':'unavailable'}, {**geometry,'polygon':[[math.nan,0]]}]
        for item in cases:
            with self.subTest(item=item):
                kept,report=exclude_ego(values,item,SOURCE,1000,500)
                self.assertEqual(kept,values)
                self.assertEqual(report['excluded_count'],0)
        invalid=deepcopy(BOX); invalid['extent']['x']=math.inf
        self.assertEqual(project_ego(SOURCE,invalid,MOUNT,1000,500,90)['status'],'unavailable')


class BindingTests(unittest.TestCase):
    def test_geometry_is_source_bound_cleared_on_source_change_and_old_version_rejected(self):
        clock=[10.]
        detector=CameraDetector(monotonic=lambda:clock[0])
        detector.set_source(SOURCE)
        geometry=project_ego(SOURCE,BOX,MOUNT,1000,500,90)
        self.assertFalse(detector.set_exclusion_geometry((32,26,8,True),geometry))
        self.assertTrue(detector.set_exclusion_geometry(SOURCE,geometry))
        self.assertTrue(detector.submit(bytes(16),2,2,1,1.,SOURCE))
        pending=detector._pending
        self.assertEqual(pending['ego_exclusion']['source'],list(SOURCE))
        geometry['polygon'][0][0]=-999
        self.assertNotEqual(pending['ego_exclusion']['polygon'][0][0],-999)
        old_version=pending['geometry_version']
        detector.set_exclusion_geometry(SOURCE,{**geometry,'status':'unavailable'})
        self.assertFalse(detector._publish({'source':SOURCE,'geometry_version':old_version},b'old'))
        detector.set_source((32,26,8,True))
        self.assertIsNone(detector._exclusion_geometry)
        self.assertIsNone(detector._pending)
        self.assertEqual(detector.snapshot()['ego_exclusion']['status'],'unavailable')
        detector.stop()

    def test_actual_model_worker_applies_bound_projection_without_altering_source_image(self):
        # Saved genuine image, with an explicitly synthetic rigid-geometry
        # fixture. This verifies the worker contract, not live mount accuracy.
        path=Path(__file__).resolve().parents[1]/'docs/models/camera-detection-verification-2026-12-03/input.jpg'
        image=Image.open(path).convert('RGB')
        body=deepcopy(BOX); body['location']['z']=.8; body['extent']={'x':2.4,'y':.95,'z':.8}
        mount=deepcopy(MOUNT); mount['location'].update(x=-6.5,z=2.8); mount['rotation']['pitch']=-14
        geometry=project_ego(SOURCE,body,mount,image.width,image.height,90)
        detector=CameraDetector()
        try:
            detector.set_source(SOURCE); detector.set_exclusion_geometry(SOURCE,geometry); detector.start()
            end=time.monotonic()+10
            while detector.snapshot()['status']=='loading' and time.monotonic()<end: time.sleep(.02)
            self.assertTrue(detector.submit(image.tobytes('raw','BGRX'),image.width,image.height,123,1.,SOURCE))
            while detector.snapshot()['image_frame']!=123 and time.monotonic()<end:
                self.assertNotEqual(detector.snapshot()['status'],'fault',detector.snapshot())
                time.sleep(.02)
            result,jpeg=detector.frame_packet(latest=True,camera_id=32,generation=7,parent_id=26)
            self.assertEqual(result['image_frame'],123)
            self.assertEqual(result['ego_exclusion']['excluded_count'],1)
            self.assertEqual(result['detections'],[])
            decoded=Image.open(io.BytesIO(jpeg))
            self.assertEqual(decoded.size,image.size)
            # No drawn masking region: the vehicle's original image pixels
            # remain in the JPEG; only its detection entry is removed.
            pixel=decoded.convert('RGB').getpixel((1280,900))
            self.assertGreater(max(pixel)-min(pixel),5)
        finally:
            self.assertTrue(detector.stop())


class CaptureTests(unittest.TestCase):
    def load(self, frames=(100,100)):
        attributes={'image_size_x':'1000','image_size_y':'500','fov':'90'}
        ego=NS(id=26,bounding_box=NS(**vars(pose(BOX)),extent=NS(**BOX['extent'])),
               get_transform=lambda:pose({'location':{'x':0,'y':0,'z':0},'rotation':{'pitch':0,'yaw':0,'roll':0}}))
        camera=NS(id=32,parent=ego,attributes=attributes,get_transform=lambda:pose(MOUNT))
        states=iter(frames)
        world=NS(id=77,get_snapshot=lambda:NS(frame=next(states)))
        detector=CameraDetector(); detector.set_source(SOURCE)
        ns={'state':NS(ego=ego,camera=camera,world=world),'_camera_detector':detector,
            'project_ego':project_ego,'pose_dict':pose_dict,'relative_camera_mount':relative_camera_mount}
        tree=ast.parse((Path(__file__).resolve().parents[1] / "services/simulation-service/bootstrap.py").read_text(encoding='utf-8-sig'))
        nodes=[n for n in tree.body if isinstance(n,ast.FunctionDef) and n.name=='cache_camera_ego_exclusion']
        exec(compile(ast.Module(body=nodes,type_ignores=[]),'isolated-capture','exec'),ns)
        return ns,ego,camera,detector

    def test_spawn_uses_actual_passed_mount_without_world_or_transform_queries(self):
        ns,ego,camera,detector=self.load(frames=())
        ego.get_transform=camera.get_transform=lambda: self.fail('spawn mount must not read transforms')
        result=ns['cache_camera_ego_exclusion'](SOURCE,mount=pose(MOUNT))
        self.assertEqual(result['status'],'ready')
        self.assertEqual(result['world_id'],'77')
        self.assertEqual(detector._exclusion_geometry['source'],list(SOURCE))
        detector.stop()

    def test_resume_requires_same_episode_before_and_after_cached_transform_reads(self):
        ns,_,_,detector=self.load()
        self.assertEqual(ns['cache_camera_ego_exclusion'](SOURCE)['status'],'ready')
        detector.stop()
        ns,_,_,detector=self.load(frames=(100,101,101,102))
        result=ns['cache_camera_ego_exclusion'](SOURCE)
        self.assertEqual(result['status'],'unavailable')
        self.assertIn('same-episode',result['reason'])
        detector.stop()

    def test_cleanup_releases_geometry_pending_and_prior_generation_source(self):
        ns,_,_,detector=self.load()
        ns['cache_camera_ego_exclusion'](SOURCE,mount=pose(MOUNT))
        state=ns['state']; state.camera_anchor=None; state.h264_encoder=None
        state.actors=[state.camera]
        state.frame_lock=threading.Lock()
        ns['cleanup_actor']=lambda actor: None
        ns['_sensor_telemetry']=NS(invalidate=lambda kind:None)
        tree=ast.parse((Path(__file__).resolve().parents[1] / "services/simulation-service/bootstrap.py").read_text(encoding='utf-8-sig'))
        node=next(n for n in tree.body if isinstance(n,ast.FunctionDef) and n.name=='cleanup_camera')
        # This test isolates cleanup geometry; shared-gate wiring is covered by
        # test_mutation_gate against the registered production wrapper.
        node.decorator_list = []
        exec(compile(ast.Module(body=[node],type_ignores=[]),'isolated-cleanup','exec'),ns)
        ns['cleanup_camera']()
        self.assertEqual(ns['_camera_ego_exclusions'],{})
        self.assertIsNone(detector._source)
        self.assertIsNone(detector._exclusion_geometry)
        self.assertIsNone(state.camera)
        self.assertEqual(state.actors, [])
        detector.stop()


if __name__=='__main__':
    unittest.main()
