"""Camera model and process tests; never imports bootstrap or controls CARLA."""
from __future__ import annotations

from copy import deepcopy
import hashlib
import io
import json
from pathlib import Path
import struct
import sys
import tempfile
import threading
import time
import unittest

import numpy as np
from PIL import Image

from infrastructure.perception.camera_detector import (
    CameraDetector, DEFAULT_MODEL, MODEL_SHA256, _read_exact, _read_packet, _receive_packet,
    _exchange_packet, _worker_launch)
import sys as _sys
_sys.path.insert(0, str(Path(__file__).resolve().parents[5] / 'modules/algorithm_center/services/algorithm-service/tools/perception'))
from yolox import (
    prepare_image, decode_predictions, postprocess, YoloXDetector, CLASSES, ROAD_CLASSES)


def until(predicate, timeout=15):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        if predicate():
            return
        time.sleep(.02)
    raise AssertionError('Timed out waiting for model worker')


class CameraPipeReadTests(unittest.TestCase):
    def test_complete_payload_reuses_the_bytes_from_the_pipe(self):
        raw = bytes(1280 * 720 * 4)
        self.assertIs(_read_exact(io.BytesIO(raw), len(raw)), raw)
        self.assertEqual(_read_exact(io.BytesIO(), 0), b'')

    def test_partial_reads_still_require_the_exact_payload(self):
        class ShortRead(io.BytesIO):
            def read(self, count):
                return super().read(min(count, 2))

        self.assertEqual(_read_exact(ShortRead(b'abcdefg'), 7), b'abcdefg')
        with self.assertRaises(EOFError):
            _read_exact(ShortRead(b'abcdef'), 7)


class ImageDetectionTests(unittest.TestCase):
    def test_official_model_hash_and_input_geometry_are_pinned(self):
        self.assertEqual(hashlib.sha256(DEFAULT_MODEL.read_bytes()).hexdigest(), MODEL_SHA256)
        detector = YoloXDetector(DEFAULT_MODEL)
        self.assertEqual((detector.width, detector.height), (416, 416))
        options = detector.session.get_session_options()
        self.assertEqual(options.get_session_config_entry('session.intra_op.allow_spinning'), '0')
        self.assertEqual(options.get_session_config_entry('session.inter_op.allow_spinning'), '0')

    def test_rgb_input_is_bgr_255_and_top_left_letterbox(self):
        image = Image.new('RGB', (4, 2), (255, 20, 10))
        blob, ratio = prepare_image(image, 8, 8)
        self.assertEqual(ratio, 2)
        self.assertEqual(blob.shape, (1, 3, 8, 8))
        np.testing.assert_equal(blob[0, :, 0, 0], [10, 20, 255])
        np.testing.assert_equal(blob[0, :, 4, 0], [114, 114, 114])
        self.assertEqual(blob.dtype, np.float32)
        self.assertTrue(blob.flags.c_contiguous)

    def test_letterbox_is_identical_to_rgb_resize_then_channel_conversion(self):
        rgba = np.arange(9 * 5 * 4, dtype=np.uint8).reshape(5, 9, 4)
        for image in (Image.fromarray(rgba), Image.fromarray(rgba[:, :, :3])):
            blob, ratio = prepare_image(image, 12, 12)
            reference = np.full((12, 12, 3), 114, dtype=np.float32)
            resized = image.convert('RGB').resize((12, 6), Image.Resampling.BILINEAR)
            reference[:6] = np.asarray(resized, dtype=np.float32)[:, :, ::-1]
            self.assertEqual(ratio, 12 / 9)
            np.testing.assert_array_equal(blob, reference.transpose(2, 0, 1)[None])

    def test_decode_stride_geometry_and_invalid_model_output(self):
        raw = np.zeros((1, 21, 85), dtype=np.float32)
        decoded = decode_predictions(raw, 32, 32)
        np.testing.assert_equal(decoded[0, :4], [0, 0, 8, 8])
        np.testing.assert_equal(decoded[1, :4], [8, 0, 8, 8])
        np.testing.assert_equal(decoded[-1, :4], [0, 0, 32, 32])
        with self.assertRaises(ValueError):
            decode_predictions(np.zeros((1, 22, 85)), 32, 32)
        with self.assertRaises(ValueError):
            decode_predictions(np.zeros((21, 85)), 32, 32)

    def test_original_image_coordinates_class_aware_nms_and_missing_distance(self):
        prediction = np.zeros((4, 85), dtype=np.float32)
        prediction[:, :4] = [100, 100, 80, 80]
        prediction[:, 4] = 1
        prediction[0, 7] = .9  # car, highest
        prediction[1, 7] = .8  # duplicate car suppressed
        prediction[2, 5] = .7  # person, overlap retained
        prediction[3, 7] = .1  # below threshold
        result = postprocess(prediction, .25, 2560, 1440)
        self.assertEqual(len(result), 2)
        self.assertEqual(result[0]['label'], 'car')
        self.assertEqual(result[0]['display_label'], '汽车')
        self.assertEqual(result[0]['category'], 'vehicle')
        self.assertEqual(result[1]['label'], 'person')
        self.assertEqual(result[0]['bbox'], [240, 240, 560, 560])
        self.assertIsNone(result[0]['distance_m'])

    def test_road_whitelist_keeps_only_actual_supported_best_class(self):
        supported = ('person', 'bicycle', 'car', 'motorcycle', 'bus', 'truck', 'traffic light', 'stop sign')
        unsupported = ('train', 'dog', 'cat', 'horse', 'bench', 'fire hydrant', 'airplane', 'chair')
        labels = supported + unsupported
        prediction = np.zeros((len(labels), 85), dtype=np.float32)
        prediction[:, :4] = [100, 100, 40, 40]
        prediction[:, 4] = 1
        for index, label in enumerate(labels):
            prediction[index, 5 + CLASSES.index(label)] = .9
            # An unsupported winner must not be remapped to a road class.
            if label in unsupported:
                prediction[index, 5 + CLASSES.index('car')] = .8
        result = postprocess(prediction, 1, 640, 480)
        self.assertEqual({item['label'] for item in result}, set(supported))
        self.assertEqual(set(ROAD_CLASSES), set(supported))
        self.assertEqual(len(result), 8)
        for item in result:
            self.assertEqual((item['category'], item['display_label']), ROAD_CLASSES[item['label']])
            self.assertNotIn(item['label'], ('obstacle', 'cone', 'barrier'))

    def test_nonfinite_degenerate_and_outside_boxes_cannot_become_detections(self):
        prediction = np.zeros((3, 85), dtype=np.float32)
        prediction[:, 4:6] = 1
        prediction[0, :4] = [float('nan'), 1, 1, 1]
        prediction[1, :4] = [-1000, -1000, 1, 1]
        prediction[2, :4] = [10, 10, 0, 0]
        self.assertEqual(postprocess(prediction, 1, 640, 480), [])

    def test_real_model_runs_on_saved_actual_camera_image_without_actor_truth(self):
        path = Path(__file__).resolve().parents[5] / 'docs/models/camera-detection-verification-2026-12-03/input.jpg'
        image = Image.open(path).convert('RGB')
        detected, elapsed = YoloXDetector(DEFAULT_MODEL).infer(image)
        self.assertTrue(detected, 'Saved real camera frame should exercise actual model output')
        self.assertGreater(elapsed, 0)
        for item in detected:
            self.assertTrue(0 <= item['class_id'] < 80)
            self.assertTrue(.35 <= item['confidence'] <= 1)
            x1, y1, x2, y2 = item['bbox']
            self.assertTrue(0 <= x1 < x2 <= image.width)
            self.assertTrue(0 <= y1 < y2 <= image.height)
            self.assertIsNone(item['distance_m'])


class CameraQueueTests(unittest.TestCase):
    def setUp(self):
        self.clock = [10.]
        self.detector = CameraDetector(monotonic=lambda: self.clock[0], clock=lambda: 100 + self.clock[0])
        self.source = (32, 26, 7, True)
        self.detector.set_source(self.source)

    def tearDown(self):
        self.detector.stop()

    def test_latest_only_pending_admission_limits_and_source_guard(self):
        self.assertTrue(self.detector.submit(bytes(16), 2, 2, 10, 1., self.source))
        self.assertFalse(self.detector.submit(bytes(16), 2, 2, 11, 1., self.source))
        self.clock[0] += .3
        self.assertTrue(self.detector.submit(bytes(16), 2, 2, 12, 1., self.source))
        self.assertEqual(self.detector._pending['frame'], 12)
        self.assertEqual(self.detector.snapshot()['dropped'], 1)
        self.clock[0] += .3
        self.assertFalse(self.detector.submit(bytes(16), 2, 2, 11, 1., self.source))
        self.assertFalse(self.detector.submit(bytes(16), 2, 2, 13, 1., (99, 26, 7, True)))
        for raw, width, height, frame, timestamp in [(None, 2, 2, 13, 1.), (bytes(4), 2, 2, 13, 1.),
                (bytes(16), 2, 2, 13, float('nan')), (bytes(16), True, 2, 13, 1.)]:
            self.assertFalse(self.detector.submit(raw, width, height, frame, timestamp, self.source))

    def test_image_submit_checks_rate_and_source_before_accessing_large_raw_data(self):
        class Image:
            width, height, frame, timestamp = 1920, 1080, 20, 2.
            reads = 0
            @property
            def raw_data(self):
                self.reads += 1
                return bytes(self.width * self.height * 4)
        image = Image()
        self.assertTrue(self.detector.submit_image(image, self.source))
        self.assertEqual(image.reads, 1)
        later = Image(); later.frame = 21
        self.assertFalse(self.detector.submit_image(later, self.source))
        self.assertEqual(later.reads, 0, 'fps admission happens before copying or fetching the CARLA payload')
        wrong = Image()
        self.clock[0] += .3
        self.assertFalse(self.detector.submit_image(wrong, (99, 26, 7, True)))
        self.assertEqual(wrong.reads, 0, 'source validation happens before reading the CARLA payload')

    def result(self, source=None, frame=15):
        return {'source': source or self.source, 'image_frame': frame, 'submitted_at': 109.,
                'image_width': 2560, 'image_height': 1440, 'preview_width': 2560, 'preview_height': 1440,
                'measurement_time': 1., 'inference_ms': 50., 'input_age_ms': 1000., 'detections': []}

    def test_result_age_includes_queue_and_inference_time_and_preview_is_exact_frame(self):
        self.assertTrue(self.detector._publish(self.result(), b'jpeg-15'))
        self.assertEqual(self.detector.snapshot()['age_ms'], 1000)
        self.assertEqual(self.detector.preview(15), b'jpeg-15')
        self.assertEqual(self.detector.preview(15, camera_id=32, generation=7), b'jpeg-15')
        self.assertIsNone(self.detector.preview(15, camera_id=33, generation=7))
        self.assertIsNone(self.detector.preview(15, camera_id=32, generation=8))
        self.assertIsNone(self.detector.preview(14))
        self.clock[0] += 2.1
        self.assertEqual(self.detector.snapshot()['status'], 'stale')
        self.assertEqual(self.detector.snapshot()['age_ms'], 3100)
        self.assertEqual(self.detector.snapshot()['received_at'], 109.)

    def test_source_change_clears_pending_result_preview_and_rejects_old_results(self):
        self.detector.submit(bytes(16), 2, 2, 10, 1., self.source)
        self.detector._publish(self.result(), b'jpeg')
        replacement = (35, 26, 8, True)
        self.detector.set_source(replacement)
        self.assertIsNone(self.detector._pending)
        self.assertIsNone(self.detector.preview(15))
        self.assertFalse(self.detector._publish(self.result(), b'old'))
        self.assertEqual(self.detector.snapshot()['detections'], [])
        self.assertEqual(self.detector.snapshot()['camera_id'], 35)

    def test_preview_retention_and_out_of_order_results_are_bounded(self):
        for frame in range(15, 28):
            self.detector._publish(self.result(frame=frame), str(frame).encode())
            self.clock[0] += .05
        self.assertIsNone(self.detector.preview(15))
        self.assertEqual(self.detector.preview(16), b'16')
        self.assertFalse(self.detector._publish(self.result(frame=16), b'old'))
        self.assertEqual(self.detector.snapshot()['image_frame'], 27)
        self.assertEqual(len(self.detector._preview), 12)

    def test_preview_time_bound_expires_without_substituting_another_frame(self):
        self.detector._publish(self.result(frame=15), b'15')
        self.clock[0] += 1.5
        self.detector._publish(self.result(frame=16), b'16')
        self.clock[0] += .51
        self.assertIsNone(self.detector.preview(15))
        self.assertEqual(self.detector.preview(16), b'16')
        self.clock[0] += 1.5
        self.assertIsNone(self.detector.preview(16))
        self.assertFalse(self.detector.snapshot()['preview_available'])
        self.assertIsNone(self.detector.snapshot()['preview_frame'])

    def test_worker_framing_refuses_invalid_lengths_and_incomplete_packets(self):
        for value in (0, 1024 * 1024 + 1):
            with self.assertRaises(ValueError):
                _read_packet(io.BytesIO(struct.pack('<I', value)))
        with self.assertRaises(EOFError):
            _read_packet(io.BytesIO(b'\x01'))

    def test_frame_packet_returns_current_exact_pair_and_latest_ignores_old_requested_frame(self):
        self.detector._publish(self.result(frame=15), b'jpeg15')
        result, jpeg = self.detector.frame_packet(15, camera_id=32, generation=7, parent_id=26)
        self.assertEqual((result['image_frame'], jpeg), (15, b'jpeg15'))
        result['detections'].append({'label': 'caller-only'})
        self.assertEqual(self.detector.snapshot()['detections'], [])
        self.detector._publish(self.result(frame=16), b'jpeg16')
        result, jpeg = self.detector.frame_packet(15, camera_id=32, generation=7, latest=True)
        self.assertEqual((result['image_frame'], jpeg), (16, b'jpeg16'))

    def test_frame_packet_rejects_wrong_identity_and_inactive_source(self):
        self.detector._publish(self.result(), b'jpeg15')
        for identity in ({'camera_id': 33, 'generation': 7}, {'camera_id': 32, 'generation': 8},
                         {'camera_id': 32, 'generation': 7, 'parent_id': 99}):
            result, jpeg = self.detector.frame_packet(latest=True, **identity)
            self.assertEqual(result['camera_id'], 32)
            self.assertIsNone(jpeg)
        self.detector.set_source(None)
        result, jpeg = self.detector.frame_packet(latest=True, camera_id=32, generation=7)
        self.assertIsNone(result['image_frame'])
        self.assertIsNone(jpeg)

    def test_frame_packet_never_pairs_old_cached_jpeg_with_current_detections(self):
        self.detector._publish(self.result(frame=15), b'jpeg15')
        self.detector._publish(self.result(frame=16), b'jpeg16')
        self.assertEqual(self.detector.preview(15), b'jpeg15', 'legacy exact preview remains unchanged')
        for frame in (None, 15, 99, True):
            result, jpeg = self.detector.frame_packet(frame, camera_id=32, generation=7)
            self.assertEqual(result['image_frame'], 16)
            self.assertIsNone(jpeg)

    def test_frame_packet_missing_latest_image_does_not_fall_back_and_expired_images_stay_absent(self):
        self.detector._publish(self.result(frame=15), b'jpeg15')
        self.detector._publish(self.result(frame=16), b'')
        result, jpeg = self.detector.frame_packet(latest=True, camera_id=32, generation=7)
        self.assertEqual(result['image_frame'], 16)
        self.assertIsNone(jpeg, 'never substitute frame15 under frame16 metadata')
        self.clock[0] += 2.01
        result, jpeg = self.detector.frame_packet(16, camera_id=32, generation=7)
        self.assertFalse(result['preview_available'])
        self.assertIsNone(jpeg)

    def test_frame_packet_holds_one_lock_across_metadata_and_preview_read(self):
        self.detector._publish(self.result(frame=15), b'jpeg15')
        original_preview = self.detector.preview
        attempting, changed = threading.Event(), threading.Event()
        threads = []
        def replace_source():
            attempting.set()
            self.detector.set_source((35, 26, 8, True))
            changed.set()
        def checked_preview(*args, **kwargs):
            thread = threading.Thread(target=replace_source)
            threads.append(thread)
            thread.start()
            self.assertTrue(attempting.wait(.5))
            self.assertFalse(changed.wait(.02), 'source cannot change between snapshot and JPEG selection')
            return original_preview(*args, **kwargs)
        self.detector.preview = checked_preview
        try:
            result, jpeg = self.detector.frame_packet(latest=True, camera_id=32, generation=7, parent_id=26)
            self.assertEqual((result['camera_id'], result['generation'], result['image_frame'], jpeg),
                             (32, 7, 15, b'jpeg15'))
        finally:
            for thread in threads:
                thread.join(timeout=1)
            self.detector.preview = original_preview
        self.assertTrue(changed.is_set())
        self.assertEqual(self.detector.snapshot()['camera_id'], 35)

    def test_stalled_worker_is_terminated_at_deadline_and_reports_timeout(self):
        released = threading.Event()
        class BlockingStream:
            def read(self, count):
                released.wait(1)
                return b''
        class Process:
            stdout = BlockingStream()
            terminated = False
            def poll(self): return 1 if self.terminated else None
            def terminate(self): self.terminated = True; released.set()
        process = Process()
        with self.assertRaisesRegex(TimeoutError, 'deadline'):
            _receive_packet(process, .02)
        self.assertTrue(process.terminated)

    def test_write_deadline_also_terminates_a_worker_which_never_reads_input(self):
        released = threading.Event()
        class BlockingInput:
            def write(self, data):
                released.wait(1)
                raise BrokenPipeError('fixture worker terminated')
            def flush(self): pass
        class Process:
            stdin = BlockingInput()
            terminated = False
            def poll(self): return 1 if self.terminated else None
            def terminate(self): self.terminated = True; released.set()
        process = Process()
        with self.assertRaisesRegex(TimeoutError, 'deadline'):
            _exchange_packet(process, {'frame': 1}, b'raw', timeout=.02)
        self.assertTrue(process.terminated)

    def test_worker_launch_targets_actual_interpreter_with_venv_wheels(self):
        command, environment = _worker_launch(Path('camera_worker.py'), DEFAULT_MODEL)
        self.assertEqual(command[0], getattr(sys, '_base_executable', None) or sys.executable)
        self.assertIn('site-packages', environment['PYTHONPATH'])


class ActualProcessTests(unittest.TestCase):
    def test_real_worker_inference_same_frame_preview_and_clean_stop(self):
        detector = CameraDetector(max_hz=5)
        source = (32, 26, 71, True)
        detector.set_source(source)
        try:
            self.assertTrue(detector.start())
            self.assertFalse(detector.start())
            until(lambda: detector.snapshot()['status'] in {'waiting', 'fault'})
            self.assertEqual(detector.snapshot()['status'], 'waiting', detector.snapshot())
            actual_process = detector._process
            self.assertEqual(actual_process.args[0], getattr(sys, '_base_executable', None) or sys.executable)
            path = Path(__file__).resolve().parents[5] / 'docs/models/camera-detection-verification-2026-12-03/input.jpg'
            image = Image.open(path).convert('RGB')
            raw = image.tobytes('raw', 'BGRX')
            self.assertTrue(detector.submit(raw, image.width, image.height, 12345, 99., source))
            until(lambda: detector.snapshot()['image_frame'] is not None or detector.snapshot()['status'] == 'fault')
            result = detector.snapshot()
            self.assertEqual(result['image_frame'], 12345, result)
            self.assertEqual(result['camera_id'], 32)
            self.assertTrue(result['detections'])
            preview = Image.open(io.BytesIO(detector.preview(12345)))
            self.assertEqual(preview.size, (result['preview_width'], result['preview_height']))
            self.assertEqual(preview.size, image.size)
            self.assertEqual(result['supported_classes'], list(ROAD_CLASSES))
            self.assertTrue(all(item['label'] in ROAD_CLASSES for item in result['detections']))
            self.assertEqual((result['image_width'], result['image_height']), image.size)
            self.assertIsNone(detector.preview(12346))
            detector.set_source(None)
            self.assertIsNone(detector.preview(12345))
        finally:
            self.assertTrue(detector.stop())
        self.assertIsNone(detector._process)
        self.assertIsNotNone(actual_process.poll(), 'The process owning the model and pipe handles must really exit')
        self.assertEqual(detector.snapshot()['status'], 'disabled')

    def test_missing_or_wrong_model_is_explicit_fault(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / 'wrong.onnx'
            path.write_bytes(b'not-a-model')
            detector = CameraDetector(path)
            try:
                detector.start()
                until(lambda: detector.snapshot()['status'] == 'fault')
                self.assertIn('SHA-256', detector.snapshot()['error'])
                self.assertEqual(detector.snapshot()['detections'], [])
            finally:
                detector.stop()


if __name__ == '__main__':
    unittest.main()
