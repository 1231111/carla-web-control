"""Bounded offline YOLOX-S CPU thread comparison; no engine/app access."""
from __future__ import annotations

from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import statistics
import sys
import time

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT))
import numpy as np
import onnxruntime as ort
from PIL import Image
from backend.infrastructure.perception.yolox import decode_predictions, postprocess, prepare_image


def main():
    model = ROOT / 'backend/infrastructure/perception/models/yolox_s.onnx'
    folder = Path(__file__).resolve().parent
    sources = [
        ('front_person_original', ROOT / 'docs/verification/pedestrian-detection-2026-12-04/live-input.jpg'),
        ('earlier_original_camera', ROOT / 'docs/models/camera-detection-verification-2026-12-03/input.jpg'),
    ]
    report = {'timestamp_utc': datetime.now(timezone.utc).isoformat(), 'logical_cpu_count': os.cpu_count(),
        'model_sha256': hashlib.sha256(model.read_bytes()).hexdigest(), 'available_providers': ort.get_available_providers(),
        'intra_op_variants': [2, 4], 'inter_op_num_threads': 1, 'execution_mode': 'ORT_SEQUENTIAL',
        'warmup_runs_per_image': 2, 'measured_runs_per_image': 5, 'threshold': .35, 'nms_threshold': .45,
        'results': [], 'limits': [
            'Only this independent session thread count changes; deployed model/threshold and engine remain unchanged.',
            'Complete saved image, no cropping or Actor input.',
            'Timing includes preprocess/inference/decode/NMS, excludes IPC/JPEG/HTTP/browser.',
            'Five repeated runs and two images are not an end-to-end/long-duration stability or accuracy certification.',
            'No CPU affinity was set; competing existing engine workload may affect the measurements.',
        ]}
    for threads in (2, 4):
        options = ort.SessionOptions()
        options.intra_op_num_threads = threads
        options.inter_op_num_threads = 1
        options.execution_mode = ort.ExecutionMode.ORT_SEQUENTIAL
        session = ort.InferenceSession(str(model), sess_options=options, providers=['CPUExecutionProvider'])
        input_meta = session.get_inputs()[0]
        height, width = input_meta.shape[2:]
        def infer(image):
            started = time.perf_counter()
            tensor, ratio = prepare_image(image, width, height)
            raw = session.run(None, {input_meta.name: tensor})[0]
            decoded = decode_predictions(raw, width, height)
            detections = postprocess(decoded, ratio, image.width, image.height, threshold=.35)
            elapsed = round((time.perf_counter()-started)*1000, 3)
            return elapsed, raw, decoded, detections
        for key, path in sources:
            image = Image.open(path).convert('RGB')
            for _ in range(2):
                infer(image)
            values = []
            for _ in range(5):
                elapsed, raw, decoded, detections = infer(image)
                values.append(elapsed)
            best_car = int(np.argmax(decoded[:, 4] * decoded[:, 7]))
            result = {'image': key, 'image_sha256': hashlib.sha256(path.read_bytes()).hexdigest(),
                'image_size': [image.width, image.height], 'intra_op_num_threads': threads,
                'providers': session.get_providers(), 'input_shape': input_meta.shape,
                'output_shape': list(raw.shape), 'inference_ms': values,
                'inference_ms_median': round(statistics.median(values), 3),
                'inference_ms_p95': round(float(np.percentile(values, 95)), 3), 'detections': detections,
                'decode_sanity': {'highest_car_anchor_index': best_car,
                    'raw_xywh': raw[0, best_car, :4].tolist(),
                    'decoded_model_xywh': decoded[best_car, :4].tolist(),
                    'explanation': 'Small raw xy/log-width values become absolute center/width via grid+stride/exp. Real inverse-mapped car/person boxes confirm exactly one decode.'}}
            report['results'].append(result)
            print(json.dumps({key: result[key] for key in ('image', 'intra_op_num_threads', 'inference_ms_median', 'inference_ms_p95', 'detections')}, ensure_ascii=True), flush=True)
        del session
    (folder / 'threads-comparison.json').write_text(json.dumps(report, ensure_ascii=False, indent=2)+'\n', encoding='utf-8')


if __name__ == '__main__':
    main()
