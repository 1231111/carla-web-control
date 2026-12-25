"""Official YOLOX ONNX inference. This module is imported only by workers/CLI.

The Megvii release model uses BGR float32 0..255, top-left 114 letterbox,
CHW. No scene Actors, semantic labels, or object distances are inputs.
"""
from __future__ import annotations

import hashlib
import math
from functools import lru_cache
from pathlib import Path
import time

import numpy as np
from PIL import Image


CLASSES = ('person', 'bicycle', 'car', 'motorcycle', 'airplane', 'bus', 'train', 'truck', 'boat',
    'traffic light', 'fire hydrant', 'stop sign', 'parking meter', 'bench', 'bird', 'cat', 'dog',
    'horse', 'sheep', 'cow', 'elephant', 'bear', 'zebra', 'giraffe', 'backpack', 'umbrella', 'handbag',
    'tie', 'suitcase', 'frisbee', 'skis', 'snowboard', 'sports ball', 'kite', 'baseball bat',
    'baseball glove', 'skateboard', 'surfboard', 'tennis racket', 'bottle', 'wine glass', 'cup',
    'fork', 'knife', 'spoon', 'bowl', 'banana', 'apple', 'sandwich', 'orange', 'broccoli', 'carrot',
    'hot dog', 'pizza', 'donut', 'cake', 'chair', 'couch', 'potted plant', 'bed', 'dining table',
    'toilet', 'tv', 'laptop', 'mouse', 'remote', 'keyboard', 'cell phone', 'microwave', 'oven',
    'toaster', 'sink', 'refrigerator', 'book', 'clock', 'vase', 'scissors', 'teddy bear',
    'hair drier', 'toothbrush')

# Filter actual top-class predictions; an unsupported best class must not be
# relabelled to its second-best road class or to a made-up generic obstacle.
ROAD_CLASSES = {
    'person': ('pedestrian', '行人'),
    'bicycle': ('two_wheeler', '自行车'),
    'car': ('vehicle', '汽车'),
    'motorcycle': ('two_wheeler', '摩托车'),
    'bus': ('vehicle', '公交车'),
    'truck': ('vehicle', '卡车'),
    'traffic light': ('traffic_light', '交通灯'),
    'stop sign': ('traffic_sign', '停车标志'),
}
ROAD_CLASS_IDS = frozenset(CLASSES.index(label) for label in ROAD_CLASSES)


def prepare_image(image, width, height):
    if image.mode != 'RGB':
        image = image.convert('RGB')
    ratio = min(width / image.width, height / image.height)
    resized = image.resize((max(1, int(image.width * ratio)), max(1, int(image.height * ratio))), Image.Resampling.BILINEAR)
    # PIL reads RGB; the official Megvii model expects BGR, as its OpenCV demo.
    tensor = np.full((1, 3, height, width), 114, dtype=np.float32)
    tensor[0, :, :resized.height, :resized.width] = np.asarray(resized)[:, :, ::-1].transpose(2, 0, 1)
    return tensor, ratio


@lru_cache(maxsize=4)
def _stride_geometry(input_width, input_height):
    grids, strides = [], []
    for stride in (8, 16, 32):
        y, x = np.meshgrid(np.arange(input_height // stride), np.arange(input_width // stride), indexing='ij')
        grids.append(np.stack((x, y), axis=-1).reshape(-1, 2))
        strides.append(np.full((x.size, 1), stride, dtype=np.float32))
    return np.concatenate(grids), np.concatenate(strides)


def decode_predictions(output, input_width, input_height):
    prediction = np.asarray(output, dtype=np.float32)
    if prediction.ndim != 3 or prediction.shape[0] != 1 or prediction.shape[-1] != 85:
        raise ValueError(f'Unsupported YOLOX output shape {prediction.shape}')
    prediction = prediction[0].copy()
    grid, stride = _stride_geometry(input_width, input_height)
    if len(grid) != len(prediction):
        raise ValueError('Model prediction count does not match input stride geometry')
    prediction[:, :2] = (prediction[:, :2] + grid) * stride
    prediction[:, 2:4] = np.exp(np.clip(prediction[:, 2:4], -20, 20)) * stride
    return prediction


def postprocess(prediction, ratio, image_width, image_height, *, threshold=.35, nms_threshold=.45, limit=100):
    if not math.isfinite(ratio) or ratio <= 0:
        raise ValueError('Invalid letterbox ratio')
    scores = prediction[:, 4:5] * prediction[:, 5:]
    class_ids = np.argmax(scores, axis=1)
    confidences = np.max(scores, axis=1)
    selected = np.flatnonzero(np.isfinite(prediction).all(axis=1) & (confidences >= threshold) & (confidences <= 1)
                             & np.isin(class_ids, tuple(ROAD_CLASS_IDS)))
    selected = selected[np.argsort(-confidences[selected], kind='stable')[:1000]]
    if not selected.size:
        return []
    class_ids, confidences = class_ids[selected], confidences[selected]
    boxes = prediction[selected, :4]
    boxes[:, :2] -= boxes[:, 2:4] / 2
    boxes[:, 2:4] += boxes[:, :2]
    boxes /= ratio
    boxes[:, [0, 2]] = np.clip(boxes[:, [0, 2]], 0, image_width)
    boxes[:, [1, 3]] = np.clip(boxes[:, [1, 3]], 0, image_height)
    detections, kept = [], []
    for index, box in enumerate(boxes):
        if box[2] <= box[0] or box[3] <= box[1]:
            continue
        suppressed = False
        for old_index in kept:
            if class_ids[index] != class_ids[old_index]:
                continue
            other = boxes[old_index]
            intersection = max(0., min(box[2], other[2]) - max(box[0], other[0])) * max(0., min(box[3], other[3]) - max(box[1], other[1]))
            area = (box[2] - box[0]) * (box[3] - box[1]) + (other[2] - other[0]) * (other[3] - other[1]) - intersection
            if area > 0 and intersection / area > nms_threshold:
                suppressed = True
                break
        if suppressed:
            continue
        kept.append(index)
        class_id = int(class_ids[index])
        label = CLASSES[class_id]
        category, display_label = ROAD_CLASSES[label]
        detections.append({'class_id': class_id, 'label': label,
            'category': category, 'display_label': display_label,
            'confidence': round(float(confidences[index]), 6),
            'bbox': [round(float(v), 2) for v in box], 'distance_m': None})
        if len(detections) >= limit:
            break
    return detections


class YoloXDetector:
    def __init__(self, model_path, *, threshold=.35, nms_threshold=.45, expected_size=None, expected_sha256=None, intra_op_threads=1):
        import onnxruntime as ort
        self.model_path = Path(model_path)
        self.sha256 = hashlib.sha256(self.model_path.read_bytes()).hexdigest()
        if expected_sha256 is not None and self.sha256 != expected_sha256:
            raise ValueError('Detector model SHA-256 mismatch')
        if isinstance(threshold, bool) or not math.isfinite(threshold) or not 0 < threshold <= 1:
            raise ValueError('Confidence threshold must be a finite value in (0, 1]')
        if isinstance(nms_threshold, bool) or not math.isfinite(nms_threshold) or not 0 < nms_threshold <= 1:
            raise ValueError('NMS threshold must be a finite value in (0, 1]')
        if not isinstance(intra_op_threads, int) or isinstance(intra_op_threads, bool) or not 1 <= intra_op_threads <= 4:
            raise ValueError('Camera inference threads must be an integer from 1 to 4')
        options = ort.SessionOptions()
        options.intra_op_num_threads = intra_op_threads
        options.inter_op_num_threads = 1
        options.execution_mode = ort.ExecutionMode.ORT_SEQUENTIAL
        # The dedicated worker waits between frames. Let its ORT threads sleep
        # instead of taking CPU time from CARLA and the other sensor workers.
        options.add_session_config_entry('session.intra_op.allow_spinning', '0')
        options.add_session_config_entry('session.inter_op.allow_spinning', '0')
        self.session = ort.InferenceSession(str(self.model_path), sess_options=options, providers=['CPUExecutionProvider'])
        model_input = self.session.get_inputs()[0]
        if (len(model_input.shape) != 4 or model_input.shape[:2] != [1, 3]
                or model_input.type != 'tensor(float)' or any(
                    not isinstance(value, int) or isinstance(value, bool) or value <= 0 or value % 32
                    for value in model_input.shape[2:])):
            raise ValueError(f'Unsupported model input shape {model_input.shape}')
        self.height, self.width = int(model_input.shape[2]), int(model_input.shape[3])
        if expected_size is not None and (self.width, self.height) != expected_size:
            raise ValueError('Detector model input size differs from selected profile')
        count = sum((self.width // stride) * (self.height // stride) for stride in (8, 16, 32))
        outputs = self.session.get_outputs()
        if len(outputs) != 1 or outputs[0].shape != [1, count, 85] or outputs[0].type != 'tensor(float)':
            raise ValueError('Unsupported model output geometry; expected raw YOLOX COCO predictions')
        self.provider = self.session.get_providers()[0]
        if self.provider != 'CPUExecutionProvider':
            raise ValueError('CPU detector selected an unexpected execution provider')
        self.nms_threshold = nms_threshold
        self.intra_op_threads = intra_op_threads
        self.input_name, self.threshold = model_input.name, threshold

    def infer(self, image):
        started = time.perf_counter()
        tensor, ratio = prepare_image(image, self.width, self.height)
        output = self.session.run(None, {self.input_name: tensor})[0]
        prediction = decode_predictions(output, self.width, self.height)
        detections = postprocess(prediction, ratio, image.width, image.height,
            threshold=self.threshold, nms_threshold=self.nms_threshold)
        return detections, round((time.perf_counter() - started) * 1000, 2)
