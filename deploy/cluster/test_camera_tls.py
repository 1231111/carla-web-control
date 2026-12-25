"""Replay a saved image through the S1 detector and the isolated I1 ONNX worker."""
from contextlib import closing
import io
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import time
import unittest
from unittest.mock import patch


ROOT = Path(__file__).resolve().parents[2]
IMAGE = ROOT / "docs/verification/pedestrian-detection-2026-12-04/live-input.jpg"


def _wait_for(detector, predicate, timeout):
    deadline = time.monotonic() + timeout
    while True:
        result = detector.snapshot()
        if predicate(result) or result["status"] == "fault":
            return result
        if time.monotonic() >= deadline:
            raise AssertionError(f"Camera response deadline elapsed: {result}")
        time.sleep(.01)


def _gateway_probe():
    # -I excludes the checkout, its backend import shims and ambient PYTHONPATH.
    # In a release the gateway must provide all its own application imports.
    gateway = Path.cwd().resolve()
    sys.path.insert(0, str(gateway))
    if gateway == (ROOT / "modules/simulation/services/simulation-service").resolve():
        sys.path.insert(1, str(ROOT))
    from PIL import Image
    from cluster_runtime.camera_profiles import get_model_profile
    from cluster_runtime.transport import Endpoint
    from infrastructure.perception.camera_detector import CameraDetector

    source = (42, 34, 19, True)
    with Image.open(IMAGE) as saved:
        image = saved.convert("RGB")
    with closing(Endpoint.from_env("AW_HIL_ALGORITHM")) as endpoint, \
            patch.object(subprocess, "Popen", side_effect=AssertionError("S1 cannot launch a local model")):
        detector = CameraDetector(model_profile="yolox_s", intra_op_threads=4, remote=endpoint)
        detector.set_source(source)
        try:
            assert detector.start()
            ready = _wait_for(detector, lambda value: value["status"] == "waiting", 20.)
            assert ready["status"] == "waiting", ready
            assert detector.submit(image.tobytes("raw", "BGRX"), image.width, image.height,
                                   718545, 100., source)
            _wait_for(detector, lambda value: value["image_frame"] is not None, 10.)
            result, jpeg = detector.frame_packet(718545, camera_id=42, parent_id=34, generation=19)
            assert result["image_frame"] == 718545 and result["measurement_time"] == 100., result
            assert result["model_sha256"] == get_model_profile("yolox_s").sha256
            assert result["intra_op_threads"] == 4 and result["source"] == "onnx"
            assert result["inference_ms"] > 0 and jpeg, result
            with Image.open(io.BytesIO(jpeg)) as preview:
                assert preview.format == "JPEG" and preview.size == image.size == (2560, 1440)
                preview.verify()
            # Same annotated pedestrian area as the existing local YOLOX-S regression.
            assert any(item["label"] == "person" and item["confidence"] >= .35
                       and 1240 < (item["bbox"][0] + item["bbox"][2]) / 2 < 1330
                       and 500 < (item["bbox"][1] + item["bbox"][3]) / 2 < 710
                       for item in result["detections"]), result["detections"]
            assert all(item["distance_m"] is None for item in result["detections"])
            assert detector.frame_packet(718545, camera_id=42, generation=20)[1] is None
            assert detector.frame_packet(718544, camera_id=42, generation=19)[1] is None
            detector.set_source((43, 34, 20, True))
            assert detector.snapshot()["detections"] == []
        finally:
            assert detector.stop()

        # A server running the S artifact cannot satisfy a Nano handshake.
        other = CameraDetector(model_profile="yolox_nano", intra_op_threads=4, remote=endpoint)
        other.set_source(source)
        try:
            assert other.start()
            fault = _wait_for(other, lambda value: value["status"] == "waiting", 20.)
            assert fault["status"] == "fault" and fault["error"], fault
            assert fault["image_frame"] is None and not fault["preview_available"]
        finally:
            assert other.stop()


class CameraNetworkTests(unittest.TestCase):
    def test_pinned_remote_inference_and_source_correlation(self):
        sys.path.insert(0, str(Path(__file__).resolve().parent))
        from test_tls_helpers import TestTLS, service_entry
        from cluster_runtime.camera_wire import INFER_PATH, MEDIA_TYPE, READY_PATH
        from cluster_runtime.transport import ServiceUnavailable

        tls = TestTLS(Path(self.enterContext(TemporaryDirectory())))
        token = tls.token_file("algorithm")
        settings = {"AW_HIL_ALGORITHM_TOKEN_FILE": token, "AISTAR_CAMERA_MODEL": "yolox_s",
                    "AISTAR_CAMERA_INTRA_THREADS": "4"}
        url = self.enterContext(tls.service(service_entry("algorithm-runtime"), "algorithm-runtime",
                                            settings, token))
        with closing(tls.endpoint(url, tls.token_file("unrelated"))) as invalid:
            with self.assertRaisesRegex(ServiceUnavailable, "HTTP 401"):
                invalid.json("GET", READY_PATH)
            with self.assertRaisesRegex(ServiceUnavailable, "HTTP 401"):
                invalid.request("POST", INFER_PATH, b"invalid", headers={"Content-Type": MEDIA_TYPE},
                                accept=MEDIA_TYPE)
        release = os.environ.get("AW_TEST_RELEASE_ROOT")
        gateway = Path(release) / "gateway" if release else ROOT / "modules/simulation/services/simulation-service"
        env = {k: v for k, v in os.environ.items()
               if not k.upper().startswith(("AW_HIL_", "AISTAR_", "AW_CLOUD_", "CARLA_", "PYTHON", "SSLKEYLOGFILE"))}
        env.update(tls.client_env("AW_HIL_ALGORITHM", url, token))
        probe = subprocess.run([sys.executable, "-IB", "-X", "utf8", str(Path(__file__).resolve()), "--probe"],
                               cwd=gateway, env=env, capture_output=True, encoding="utf-8", timeout=60)
        self.assertEqual(probe.returncode, 0, probe.stderr)


if __name__ == "__main__":
    if sys.argv[1:] == ["--probe"]:
        _gateway_probe()
    else:
        unittest.main()
