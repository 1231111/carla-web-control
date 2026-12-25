"""Pinned image-detector artifacts; importing this module never loads ONNX."""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from types import MappingProxyType


@dataclass(frozen=True)
class ModelProfile:
    key: str
    name: str
    filename: str
    sha256: str
    size_bytes: int
    width: int
    height: int
    threshold: float = .35
    nms_threshold: float = .45

    @property
    def path(self):
        root = Path(__file__).resolve().parents[1]
        # The legacy local runner uses the same pinned I1 artifacts in a checkout.
        if (root / 'deploy/cluster/package_service.py').is_file():
            root = root / 'modules/algorithm_center/services/algorithm-service'
        return root / 'domain/perception/models' / self.filename

    @property
    def url(self):
        return 'https://github.com/Megvii-BaseDetection/YOLOX/releases/download/0.1.1rc0/' + self.filename

    @property
    def prediction_count(self):
        return sum((self.width // stride) * (self.height // stride) for stride in (8, 16, 32))

    def metadata(self, *, intra_op_threads=1):
        validate_intra_op_threads(intra_op_threads)
        return {'model': self.name, 'model_id': self.key, 'model_sha256': self.sha256,
            'input_width': self.width, 'input_height': self.height,
            'output_shape': [1, self.prediction_count, 85], 'output_format': 'yolox_raw',
            'preprocessing': 'bgr_float32_0_255_topleft_letterbox_114',
            'provider': 'CPUExecutionProvider', 'confidence_threshold': self.threshold,
            'nms_threshold': self.nms_threshold, 'intra_op_threads': intra_op_threads}


MODEL_PROFILES = MappingProxyType({
    'yolox_nano': ModelProfile('yolox_nano', 'YOLOX Nano COCO', 'yolox_nano.onnx',
        'c789161ed43c8269fcd4e67c67eeeb4e80c622da2eb296a20bc6007bd18a0b7d',
        3_659_407, 416, 416),
    'yolox_s': ModelProfile('yolox_s', 'YOLOX-S COCO', 'yolox_s.onnx',
        'c5c2d13e59ae883e6af3b45daea64af4833a4951c92d116ec270d9ddbe998063',
        35_858_002, 640, 640),
})


def get_model_profile(key):
    if not isinstance(key, str) or key not in MODEL_PROFILES:
        raise ValueError('Unsupported camera model; choose yolox_s or yolox_nano')
    return MODEL_PROFILES[key]


def validate_intra_op_threads(value):
    if not isinstance(value, int) or isinstance(value, bool) or not 1 <= value <= 4:
        raise ValueError('Camera inference threads must be an integer from 1 to 4')
    return value
