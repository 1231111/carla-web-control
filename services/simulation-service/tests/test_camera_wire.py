"""Offline frame correlation guards at the S1/I1 boundary."""
import unittest
from unittest.mock import Mock
import uuid

from cluster_runtime import camera_wire as wire
from cluster_runtime.camera_profiles import get_model_profile


class CameraWireTests(unittest.TestCase):
    profile = get_model_profile("yolox_s").metadata(intra_op_threads=4)
    frame = dict(width=2, height=1, source=(5, 7, 8, True), frame=19, payload_bytes=8,
                 measurement_time=1.25, submitted_at=100., geometry_version=3)

    def test_refuse_invalid_length_geometry_and_noninteger_source(self):
        header = dict(self.frame, model_profile=self.profile, request_id=str(uuid.uuid4()))
        for change in ({"payload_bytes": 7}, {"width": 1}, {"source": [True, 7, 8]},
                       {"geometry_version": -1}, {"request_id": "unknown"},
                       {"ego_exclusion": {"source": [5, 7, 7, True]}}):
            with self.subTest(change=change), self.assertRaises(ValueError):
                wire.decode_request(wire._pack({**header, **change}, bytes(8)))

    def test_reply_must_match_request_frame_and_profile(self):
        endpoint = Mock()

        def answer(method, path, body, **kwargs):
            head, raw = wire.decode_request(body)
            self.assertEqual((method, path, len(raw)), ("POST", wire.INFER_PATH, 8))
            result = {**head, "type": "result", "image_width": 2, "image_height": 1,
                      "preview_width": 2, "preview_height": 1, "image_frame": 19,
                      "payload_bytes": 4, "inference_ms": 2., "detections": [], **change}
            return wire.encode_result(result, b"\xff\xd8\xff\xd9")

        endpoint.request.side_effect = answer
        for change in ({"request_id": str(uuid.uuid4())}, {"image_frame": 20},
                       {"geometry_version": 4}, {"measurement_time": 0.}, {"submitted_at": 101.},
                       {"source": [5, 7, 9, True]}, {"model_profile": get_model_profile("yolox_nano").metadata()}):
            with self.subTest(change=change), self.assertRaises(ValueError):
                wire.infer_remote(endpoint, self.profile, self.frame, bytes(8))
