"""Offline same-image YOLOX comparison. No app imports or engine access.

The front-person regions are human-inspected search windows, not ground-truth
annotations and not model inputs. All predictions use the complete image.
"""
from __future__ import annotations

import argparse
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import statistics
import sys
import time

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT))
import numpy as np
from PIL import Image, ImageDraw
from backend.infrastructure.perception.yolox import (
    CLASSES, YoloXDetector, decode_predictions, postprocess, prepare_image,
)

MODELS = {
    'nano416': ROOT / 'backend/infrastructure/perception/models/yolox_nano.onnx',
    's640': ROOT / 'backend/infrastructure/perception/models/yolox_s.onnx',
}
SOURCES = [
    ('front_person_original', ROOT / 'docs/verification/pedestrian-detection-2026-12-04/live-input.jpg', [1200, 470, 1380, 730]),
    ('user_crop_with_ui', Path('C:/Users/abc/AppData/Local/Temp/codex-clipboard-e0056380-23e7-4bb1-817b-de7aebda3993.png'), [320, 90, 380, 225]),
    ('earlier_original_camera', ROOT / 'docs/models/camera-detection-verification-2026-12-03/input.jpg', None),
    ('earlier_detection_cache', ROOT / 'docs/verification/sensor-completion-2026-12-03/live-detection-frame.jpg', None),
]


def within(item, region):
    if region is None:
        return False
    x1, y1, x2, y2 = item['bbox']
    cx, cy = (x1+x2)/2, (y1+y2)/2
    return region[0] <= cx <= region[2] and region[1] <= cy <= region[3]


def diagnose(detector, image, region):
    tensor, ratio = prepare_image(image, detector.width, detector.height)
    output = detector.session.run(None, {detector.input_name: tensor})[0]
    prediction = decode_predictions(output, detector.width, detector.height)
    scores = prediction[:, 4:5] * prediction[:, 5:]
    class_ids = np.argmax(scores, axis=1)
    person_ids = np.flatnonzero(class_ids == 0)
    person_ids = person_ids[np.argsort(-scores[person_ids, 0])]
    front = []
    for index in person_ids:
        cx, cy, width, height = [float(v) / ratio for v in prediction[index, :4]]
        item = {'index': int(index), 'label': CLASSES[0], 'confidence': float(scores[index, 0]),
                'bbox': [cx-width/2, cy-height/2, cx+width/2, cy+height/2],
                'objectness': float(prediction[index, 4]), 'person_class_score': float(prediction[index, 5])}
        if within(item, region):
            front.append(item)
            if len(front) == 3:
                break
    detections = postprocess(prediction, ratio, image.width, image.height, threshold=.35)
    return {'output_actual_shape': list(output.shape), 'content_size': [int(image.width*ratio), int(image.height*ratio)],
            'ratio': ratio, 'front_person_raw_candidates': front,
            'front_person_published': [item for item in detections if item['label'] == 'person' and within(item, region)],
            'detections': detections}


def preview(image, detections, destination, title):
    result = image.copy()
    draw = ImageDraw.Draw(result)
    for item in detections:
        color = '#ffcf4d' if item['label'] == 'person' else '#2dd4bf'
        draw.rectangle(item['bbox'], outline=color, width=max(2, image.width//640))
        draw.text(item['bbox'][:2], f"{item['label']} {item['confidence']:.3f}", fill=color)
    result.thumbnail((1600, 1000), Image.Resampling.LANCZOS)
    draw = ImageDraw.Draw(result)
    draw.rectangle((0, 0, result.width, 25), fill='#000000')
    draw.text((5, 5), title, fill='white')
    result.save(destination, quality=95)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path, default=Path(__file__).resolve().parent)
    parser.add_argument('--runs', type=int, default=5)
    args = parser.parse_args()
    if not 5 <= args.runs <= 50:
        raise ValueError('Benchmark runs must be 5..50')
    args.output.mkdir(parents=True, exist_ok=True)
    images = [(key, path, region, Image.open(path).convert('RGB')) for key, path, region in SOURCES]
    report = {'timestamp_utc': datetime.now(timezone.utc).isoformat(), 'threshold': .35, 'nms_threshold': .45,
        'warmup_runs_per_image': 2, 'measured_runs_per_image': args.runs,
        'whole_image_only': True, 'source': 'Saved image-only test; no scene Actors or online application imports',
        'models': {}, 'images': {}, 'limits': [
            'A tiny convenience sample is not a labeled independent dataset or an accuracy/recall benchmark.',
            'The user screenshot is a cropped, UI-annotated image and not the original online detector input.',
            'Cached JPEG inference is not bit-identical to raw BGRA inference.',
            'Front-person search regions are human-inspected diagnostic windows, not ground-truth boxes.',
            'CPU inference timing includes preprocessing/decode/NMS but not camera transfer, worker IPC, JPEG or browser display.',
            'Five measured runs per image do not prove long-duration performance or an end-to-end latency target.',
            'Runtime source image dimensions, camera quality/rate and detector threshold were not changed.',
        ]}
    for key, path, region, image in images:
        report['images'][key] = {'path': str(path), 'sha256': hashlib.sha256(path.read_bytes()).hexdigest(),
            'size': [image.width, image.height], 'human_inspected_front_search_region': region, 'results': {}}
    for model_key, model_path in MODELS.items():
        detector = YoloXDetector(model_path)
        report['models'][model_key] = {'path': str(model_path), 'sha256': detector.sha256,
            'bytes': model_path.stat().st_size, 'input_size': [detector.width, detector.height],
            'input_shape': detector.session.get_inputs()[0].shape,
            'output_shape': detector.session.get_outputs()[0].shape,
            'providers': detector.session.get_providers(),
            'onnx_threads': {'intra_op_num_threads': 1, 'inter_op_num_threads': 1},
            'preprocessing': 'Official BGR float32 0..255, top-left letterbox 114, CHW',
            'decode': 'Actual un-decoded 85-channel output; strides 8/16/32',
        }
        for image_key, path, region, image in images:
            for _ in range(2):
                detector.infer(image)
            timings = []
            for _ in range(args.runs):
                start = time.perf_counter()
                detector.infer(image)
                timings.append(round((time.perf_counter()-start)*1000, 3))
            result = diagnose(detector, image, region)
            result['inference_ms'] = timings
            result['inference_ms_median'] = round(statistics.median(timings), 3)
            result['inference_ms_p95'] = round(float(np.percentile(timings, 95)), 3)
            result['detection_count'] = len(result['detections'])
            result['person_count'] = sum(item['label'] == 'person' for item in result['detections'])
            report['images'][image_key]['results'][model_key] = result
            preview(image, result['detections'], args.output / f'{image_key}-{model_key}.jpg',
                f'Offline same whole image | {model_key} | confidence >=0.35 | not live or accuracy certification')
            print(json.dumps({'image': image_key, 'model': model_key,
                'front_person_published': result['front_person_published'], 'person_count': result['person_count'],
                'median_ms': result['inference_ms_median'], 'p95_ms': result['inference_ms_p95']}, ensure_ascii=True), flush=True)
        del detector
    (args.output / 'model-comparison.json').write_text(json.dumps(report, ensure_ascii=False, indent=2)+'\n', encoding='utf-8')


if __name__ == '__main__':
    main()
