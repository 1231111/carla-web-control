"""Read-only cached JPEG capture and offline inference; never imports the engine app."""
from __future__ import annotations

import argparse
import base64
import hashlib
import io
import json
from pathlib import Path
import sys
from urllib.error import HTTPError
from urllib.parse import urlencode
from urllib.request import ProxyHandler, build_opener

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT))
import numpy as np
from PIL import Image, ImageDraw
from backend.infrastructure.perception.camera_detector import DEFAULT_MODEL
from backend.infrastructure.perception.yolox import CLASSES, YoloXDetector, decode_predictions, postprocess, prepare_image


def dump(path, value):
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')


def capture(base, folder):
    opener = build_opener(ProxyHandler({}))
    for attempt in range(2):
        with opener.open(base + '/camera/detection', timeout=12) as response:
            meta = json.load(response)
        dump(folder / f'live-summary-{attempt}.json', meta)
        query = {key: meta[key] for key in ('camera_id', 'generation')}
        query.update(frame=meta['image_frame'], parent_id=meta['parent_id'], latest=1)
        try:
            with opener.open(base + '/camera/detection/frame.jpg?' + urlencode(query), timeout=12) as response:
                raw = response.read(8 * 1024 * 1024 + 1)
                paired = response.headers.get('X-AIStar-Detection')
                packet = json.loads(base64.b64decode(paired)) if paired else meta
            if len(raw) > 8 * 1024 * 1024:
                raise ValueError('Cached image exceeds diagnostic bound')
            (folder / 'live-input.jpg').write_bytes(raw)
            dump(folder / 'live-paired.json', {'paired_response_header': bool(paired), 'metadata': packet})
            return folder / 'live-input.jpg'
        except HTTPError as exc:
            dump(folder / f'live-capture-error-{attempt}.json', {'status': exc.code, 'detail': exc.read(8192).decode('utf-8', 'replace')})
            if exc.code != 404 or attempt == 1:
                raise


def diagnose(path, detector, folder, prefix):
    raw = path.read_bytes()
    image = Image.open(io.BytesIO(raw)).convert('RGB')
    tensor, ratio = prepare_image(image, detector.width, detector.height)
    output = detector.session.run(None, {detector.input_name: tensor})[0]
    prediction = decode_predictions(output, detector.width, detector.height)
    np.save(folder / f'{prefix}-prediction.npy', prediction)
    scores = prediction[:, 4:5] * prediction[:, 5:]
    person_ids = np.argsort(-scores[:, 0])[:20]
    candidates = []
    for index in person_ids:
        cx, cy, width, height = [float(value) / ratio for value in prediction[index, :4]]
        best = int(np.argmax(scores[index]))
        candidates.append({'index': int(index), 'person_score': float(scores[index, 0]),
            'objectness': float(prediction[index, 4]), 'person_class_score': float(prediction[index, 5]),
            'best_class': CLASSES[best], 'best_score': float(scores[index, best]),
            'bbox': [cx-width/2, cy-height/2, cx+width/2, cy+height/2]})
    comparisons = {}
    for threshold in (.35, .2, .1, .05):
        comparisons[str(threshold)] = postprocess(prediction, ratio, image.width, image.height, threshold=threshold)
    preview = image.copy()
    draw = ImageDraw.Draw(preview)
    for item in comparisons['0.35']:
        draw.rectangle(item['bbox'], outline='#2dd4bf', width=max(2, image.width//640))
        draw.text(item['bbox'][:2], f"{item['label']} {item['confidence']:.4f}", fill='yellow')
    preview.thumbnail((1280, 720))
    preview.save(folder / f'{prefix}-default-detections.jpg', quality=95)
    report = {'input': str(path), 'sha256': hashlib.sha256(raw).hexdigest(),
        'image_size': [image.width, image.height], 'input_size': [detector.width, detector.height],
        'content_size': [int(image.width*ratio), int(image.height*ratio)], 'ratio': ratio,
        'model_sha256': detector.sha256, 'thresholds_offline_only': comparisons,
        'top_person_candidates': candidates,
        'limits': ['Saved image/JPEG inference may differ from original raw BGRA inference.',
            'Screenshot already contains UI/box labels; it is not the original detector input.',
            'Lower thresholds here are diagnostics only; production is unchanged.',
            'No Actor truth, sensor creation, RPC or engine control.']}
    dump(folder / f'{prefix}-report.json', report)
    print(json.dumps({'prefix': prefix, 'size': report['image_size'],
        'content': report['content_size'], 'best_person_score': candidates[0]['person_score'],
        'default_detections': comparisons['0.35'],
        'person_counts_by_threshold': {key: sum(item['label']=='person' for item in value) for key, value in comparisons.items()}}, ensure_ascii=False))


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--input', type=Path, required=True)
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--capture-base', help='Existing /engine-api or /api base; GET cache endpoints only')
    args = parser.parse_args()
    args.output.mkdir(parents=True, exist_ok=True)
    live = capture(args.capture_base.rstrip('/'), args.output) if args.capture_base else None
    detector = YoloXDetector(DEFAULT_MODEL)
    diagnose(args.input, detector, args.output, 'screenshot')
    if live:
        diagnose(live, detector, args.output, 'live')
