"""Model upgrade contracts and real offline worker regression; no engine app."""
from __future__ import annotations

from copy import deepcopy
import hashlib
import io
from pathlib import Path
import tempfile
import time
import unittest
from unittest.mock import patch

from PIL import Image

from infrastructure.perception.camera_detector import CameraDetector, _validate_worker_ready
import sys as _sys
_sys.path.insert(0, str(Path(__file__).resolve().parents[5] / 'modules/algorithm_center/services/algorithm-service/tools/perception'))
from download_model import download
from model_profiles import MODEL_PROFILES, get_model_profile
import sys as _sys
_sys.path.insert(0, str(Path(__file__).resolve().parents[5] / 'modules/algorithm_center/services/algorithm-service/tools/perception'))
from yolox import YoloXDetector


ROOT = Path(__file__).resolve().parents[5]
REGRESSION_IMAGE = ROOT / 'docs/verification/pedestrian-detection-2026-12-04/live-input.jpg'


def wait_for(predicate, timeout=15):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if predicate():
            return
        time.sleep(.01)
    raise AssertionError('Detector failed to finish within its bounded test deadline')


class ProfileContracts(unittest.TestCase):
    def test_two_artifacts_have_distinct_pinned_hash_size_and_geometry(self):
        self.assertEqual(set(MODEL_PROFILES), {'yolox_s', 'yolox_nano'})
        for key, shape in [('yolox_s', [1, 8400, 85]), ('yolox_nano', [1, 3549, 85])]:
            spec = get_model_profile(key)
            self.assertEqual(spec.path.stat().st_size, spec.size_bytes)
            self.assertEqual(hashlib.sha256(spec.path.read_bytes()).hexdigest(), spec.sha256)
            self.assertEqual(spec.metadata()['output_shape'], shape)
            self.assertEqual(spec.threshold, .35)
        self.assertNotEqual(get_model_profile('yolox_s').sha256, get_model_profile('yolox_nano').sha256)

    def test_unknown_model_and_unbounded_thread_counts_are_not_silently_accepted(self):
        for key in (None, '', 'YOLOX', '../yolox_s', [], True):
            with self.assertRaises(ValueError):
                CameraDetector(model_profile=key)
        for threads in (0, 5, -1, 1.5, True, '4', None):
            with self.assertRaises(ValueError):
                CameraDetector(model_profile='yolox_s', intra_op_threads=threads)

    def test_snapshot_names_the_selected_artifact_even_when_it_is_disabled(self):
        for key, threads in [('yolox_nano', 1), ('yolox_s', 4)]:
            detector = CameraDetector(model_profile=key, intra_op_threads=threads)
            result = detector.snapshot()
            for field, value in get_model_profile(key).metadata(intra_op_threads=threads).items():
                self.assertEqual(result[field], value)
            self.assertEqual(result['status'], 'disabled')
            self.assertEqual(result['detections'], [])

    def test_worker_handshake_checks_hash_shape_provider_decode_and_threshold(self):
        profile = get_model_profile('yolox_s')
        ready = {'type': 'ready', **profile.metadata(intra_op_threads=4)}
        _validate_worker_ready(ready, profile, 4)
        for field in profile.metadata(intra_op_threads=4):
            wrong = deepcopy(ready)
            wrong[field] = None
            with self.subTest(field=field), self.assertRaisesRegex(ValueError, field):
                _validate_worker_ready(wrong, profile, 4)
        with self.assertRaisesRegex(RuntimeError, 'fixture failed'):
            _validate_worker_ready({'type': 'fault', 'error': 'fixture failed'}, profile, 4)

    def test_s_model_cannot_be_loaded_under_a_nano_profile(self):
        detector = CameraDetector(get_model_profile('yolox_s').path, model_profile='yolox_nano')
        try:
            detector.start()
            wait_for(lambda: detector.snapshot()['status'] == 'fault')
            result = detector.snapshot()
            self.assertIn('SHA-256', result['error'])
            self.assertIsNone(detector._process)
            self.assertEqual(result['detections'], [])
        finally:
            detector.stop()

    def test_missing_selected_s_model_is_explicit_fault_without_nano_fallback(self):
        with tempfile.TemporaryDirectory() as directory:
            detector = CameraDetector(Path(directory) / 'missing.onnx', model_profile='yolox_s')
            try:
                detector.start()
                wait_for(lambda: detector.snapshot()['status'] == 'fault')
                result = detector.snapshot()
                self.assertEqual(result['model_id'], 'yolox_s')
                self.assertIsNotNone(result['error'])
                self.assertEqual(result['detections'], [])
            finally:
                detector.stop()

    def test_existing_pinned_download_does_not_access_network(self):
        with patch('urllib.request.urlopen', side_effect=AssertionError('Unexpected network')):
            for key in MODEL_PROFILES:
                self.assertEqual(download(model_profile=key), get_model_profile(key).path)

    def test_failed_download_preserves_existing_file_and_cleans_temporary_file(self):
        with tempfile.TemporaryDirectory() as directory:
            target = Path(directory) / 'model.onnx'
            target.write_bytes(b'existing artifact')
            with patch('urllib.request.urlopen', return_value=io.BytesIO(b'wrong artifact')):
                with self.assertRaisesRegex(ValueError, 'SHA-256'):
                    download(target, model_profile='yolox_s')
            self.assertEqual(target.read_bytes(), b'existing artifact')
            self.assertFalse(target.with_suffix('.download').exists())

    def test_model_geometry_and_probability_arguments_are_checked(self):
        spec = get_model_profile('yolox_s')
        with self.assertRaisesRegex(ValueError, 'input size'):
            YoloXDetector(spec.path, expected_size=(416, 416))
        with self.assertRaisesRegex(ValueError, 'SHA-256'):
            YoloXDetector(spec.path, expected_sha256=get_model_profile('yolox_nano').sha256)
        for threshold in (0, -1, float('nan'), float('inf'), 2, True):
            with self.assertRaisesRegex(ValueError, 'threshold'):
                YoloXDetector(spec.path, threshold=threshold)


class RealSWorkerRegression(unittest.TestCase):
    def test_original_whole_frame_pedestrian_is_detected_and_exact_pair_survives_source_checks(self):
        # Manually observed target area on the saved, full-size camera image;
        # this is a regression sample, not an independent accuracy benchmark.
        image = Image.open(REGRESSION_IMAGE).convert('RGB')
        detector = CameraDetector(model_profile='yolox_s', intra_op_threads=4)
        source = (42, 34, 19, True)
        detector.set_source(source)
        process = None
        try:
            detector.start()
            wait_for(lambda: detector.snapshot()['status'] in {'waiting', 'fault'})
            self.assertEqual(detector.snapshot()['status'], 'waiting', detector.snapshot())
            process = detector._process
            self.assertTrue(detector.submit(image.tobytes('raw', 'BGRX'), image.width, image.height,
                718545, 100., source))
            wait_for(lambda: detector.snapshot()['image_frame'] is not None or detector.snapshot()['status'] == 'fault')
            result, jpeg = detector.frame_packet(718545, camera_id=42, generation=19, parent_id=34)
            self.assertEqual(result['image_frame'], 718545, result)
            self.assertEqual(result['confidence_threshold'], .35)
            self.assertEqual(result['intra_op_threads'], 4)
            self.assertEqual(result['model_sha256'], get_model_profile('yolox_s').sha256)
            self.assertEqual((result['input_width'], result['input_height']), (640, 640))
            self.assertEqual(Image.open(io.BytesIO(jpeg)).size, (2560, 1440))
            self.assertTrue(any(item['label'] == 'person' and item['confidence'] >= .35
                and 1240 < (item['bbox'][0] + item['bbox'][2]) / 2 < 1330
                and 500 < (item['bbox'][1] + item['bbox'][3]) / 2 < 710
                for item in result['detections']), result['detections'])
            self.assertTrue(all(item['distance_m'] is None for item in result['detections']))
            self.assertIsNone(detector.frame_packet(718545, camera_id=42, generation=20)[1])
            detector.set_source((43, 34, 20, True))
            self.assertEqual(detector.snapshot()['detections'], [])
            self.assertFalse(detector._publish({'source': source, 'image_frame': 718546}, b'old'))
        finally:
            self.assertTrue(detector.stop())
        self.assertIsNotNone(process)
        self.assertIsNotNone(process.poll(), 'Offline model process must really exit')


if __name__ == '__main__':
    unittest.main()
