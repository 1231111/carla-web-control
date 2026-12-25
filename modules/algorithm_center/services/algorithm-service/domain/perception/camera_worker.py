"""Dedicated model process with bounded framed input/output, never imports app."""
from __future__ import annotations

import io
import json
import os
from pathlib import Path
import struct
import sys

for name in ('OMP_NUM_THREADS', 'OPENBLAS_NUM_THREADS', 'MKL_NUM_THREADS', 'NUMEXPR_NUM_THREADS'):
    os.environ[name] = '1'

from PIL import Image
from yolox import YoloXDetector, ROAD_CLASSES
_root = Path(__file__).resolve().parents[2]
import importlib.util as _layout_import
_layout_spec = _layout_import.spec_from_file_location('_aw_algorithm_service_worker_layout', _root / "source_layout.py")
_layout = _layout_import.module_from_spec(_layout_spec)
_layout_spec.loader.exec_module(_layout)
sys.path.insert(0, str(_layout.shared_root().parent))
from cluster_runtime.camera_geometry import exclude_ego
from cluster_runtime.camera_profiles import get_model_profile


def read_exact(stream, count):
    data = bytearray()
    while len(data) < count:
        chunk = stream.read(count - len(data))
        if not chunk:
            raise EOFError('Detection input closed')
        data.extend(chunk)
    return bytes(data)


def write_packet(header, payload=b''):
    header['payload_bytes'] = len(payload)
    body = json.dumps(header, ensure_ascii=False, allow_nan=False, separators=(',', ':')).encode('utf-8')
    sys.stdout.buffer.write(struct.pack('<I', len(body)) + body + payload)
    sys.stdout.buffer.flush()


def main():
    try:
        profile = get_model_profile(sys.argv[2] if len(sys.argv) > 2 else 'yolox_nano')
        threads = int(sys.argv[3]) if len(sys.argv) > 3 else 1
        detector = YoloXDetector(sys.argv[1], threshold=profile.threshold, nms_threshold=profile.nms_threshold,
            expected_size=(profile.width, profile.height), expected_sha256=profile.sha256,
            intra_op_threads=threads)
        write_packet({'type': 'ready', **profile.metadata(intra_op_threads=threads)})
    except Exception as exc:
        write_packet({'type': 'fault', 'error': f'Model initialization failed: {exc}'})
        return
    while True:
        try:
            size = struct.unpack('<I', read_exact(sys.stdin.buffer, 4))[0]
            if not 0 < size <= 65536:
                raise ValueError('Invalid detection header size')
            header = json.loads(read_exact(sys.stdin.buffer, size))
            width, height = header['width'], header['height']
            count = header['payload_bytes']
            if not isinstance(width, int) or not isinstance(height, int) or count != width * height * 4 or not 0 < count <= 64 * 1024 * 1024:
                raise ValueError('Invalid BGRA frame dimensions or byte length')
            raw = read_exact(sys.stdin.buffer, count)
            image = Image.frombytes('RGB', (width, height), raw, 'raw', 'BGRX')
            detections, inference_ms = detector.infer(image)
            detections, exclusion = exclude_ego(detections, header.get('ego_exclusion'), header['source'], width, height)
            # This image replaces the main driving view: preserve the camera's
            # source dimensions. The model letterbox never changes it.
            out = io.BytesIO(); image.save(out, format='JPEG', quality=85, subsampling=2)
            write_packet({'type': 'result', 'image_frame': header['frame'], 'measurement_time': header['measurement_time'],
                'source': header['source'], 'submitted_at': header['submitted_at'], 'image_width': width,
                'image_height': height, 'inference_ms': inference_ms, 'detections': detections,
                'ego_exclusion': exclusion, 'geometry_version': header.get('geometry_version'),
                'supported_classes': list(ROAD_CLASSES),
                'preview_width': width, 'preview_height': height}, out.getvalue())
        except EOFError:
            return
        except Exception as exc:
            write_packet({'type': 'fault', 'error': str(exc)})
            return


if __name__ == '__main__':
    main()
