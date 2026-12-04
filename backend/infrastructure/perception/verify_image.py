"""Run actual YOLOX model on a saved image or a single existing MJPEG frame.

Never creates a CARLA sensor or reads Actor truth. MJPEG has no measurement
frame metadata, so this CLI does not invent a CARLA frame number.
"""
from __future__ import annotations

import argparse
from datetime import datetime, timezone
import hashlib
import io
import json
from pathlib import Path
import urllib.request

from PIL import Image, ImageDraw

from model_profiles import get_model_profile
from yolox import YoloXDetector


def read_mjpeg(url):
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    data = bytearray()
    with opener.open(url, timeout=12) as response:
        while len(data) < 16 * 1024 * 1024:
            chunk = response.read(8192)
            if not chunk:
                break
            data.extend(chunk)
            start = data.find(b'\xff\xd8')
            end = data.find(b'\xff\xd9', max(start, 0))
            if start >= 0 and end > start:
                return bytes(data[start:end + 2])
    raise RuntimeError('No complete JPEG frame received from existing camera stream')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    source = parser.add_mutually_exclusive_group(required=True)
    source.add_argument('--input', type=Path)
    source.add_argument('--camera-url')
    parser.add_argument('--output', type=Path, default=Path('docs/models/camera-detection-verification'))
    parser.add_argument('--model', choices=('yolox_nano', 'yolox_s'), default='yolox_nano')
    parser.add_argument('--threads', type=int, choices=(1, 2, 3, 4), default=1)
    args = parser.parse_args()
    raw = args.input.read_bytes() if args.input else read_mjpeg(args.camera_url)
    image = Image.open(io.BytesIO(raw)).convert('RGB')
    profile = get_model_profile(args.model)
    detector = YoloXDetector(profile.path, threshold=profile.threshold, nms_threshold=profile.nms_threshold,
        expected_sha256=profile.sha256, expected_size=(profile.width, profile.height), intra_op_threads=args.threads)
    detections, latency = detector.infer(image)
    args.output.mkdir(parents=True, exist_ok=True)
    image.save(args.output / 'input.jpg', quality=95)
    preview = image.copy()
    draw = ImageDraw.Draw(preview)
    for item in detections:
        draw.rectangle(item['bbox'], outline='#2dd4bf', width=max(2, image.width // 640))
        draw.text(item['bbox'][:2], f"{item['label']} {item['confidence']:.3f}", fill='yellow')
    preview.thumbnail((1280, 720), Image.Resampling.BILINEAR)
    draw = ImageDraw.Draw(preview)
    draw.rectangle((0, 0, preview.width, 24), fill='black')
    draw.text((5, 5), 'Actual YOLOX inference; image-only; not ground truth or synchronized live video', fill='white')
    preview.save(args.output / 'detections.jpg', quality=90)
    report = {'timestamp': datetime.now(timezone.utc).isoformat(),
        'input_source': str(args.input) if args.input else args.camera_url,
        'input_sha256': hashlib.sha256(raw).hexdigest(),
        'source_note': 'Saved test image' if args.input else 'Single real existing CARLA RGB MJPEG image; transport does not expose exact CARLA frame ID',
        **profile.metadata(intra_op_threads=args.threads),
        'provider': 'CPUExecutionProvider', 'input_size': [detector.width, detector.height],
        'image_width': image.width, 'image_height': image.height, 'inference_ms': latency,
        'detections': detections,
        'limits': ['No Actor truth used', 'No distance estimated', 'No accuracy validation from this single frame',
                   'Preprocessing scales model input only; camera/video resolution is unchanged']}
    (args.output / 'inference.json').write_text(json.dumps(report, indent=2, ensure_ascii=False) + '\n', encoding='utf-8')
    print(json.dumps(report, ensure_ascii=False))


if __name__ == '__main__':
    main()
