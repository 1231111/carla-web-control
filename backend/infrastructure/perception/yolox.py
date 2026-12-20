"""Source compatibility for legacy offline analysis scripts. Excluded from S1 releases."""
if not __package__:
    from pathlib import Path
    import sys
    sys.path.insert(0, str(Path(__file__).resolve().parents[3]))
from importlib import import_module

_yolox = import_module("services.algorithm-service.domain.perception.yolox")
CLASSES, ROAD_CLASSES = _yolox.CLASSES, _yolox.ROAD_CLASSES
prepare_image, decode_predictions = _yolox.prepare_image, _yolox.decode_predictions
postprocess, YoloXDetector = _yolox.postprocess, _yolox.YoloXDetector
