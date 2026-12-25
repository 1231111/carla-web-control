"""Source compatibility for offline analysis; excluded from releases."""
from importlib import util
from pathlib import Path

_source = Path(__file__).resolve().parents[2] / "domain/perception/yolox.py"
_spec = util.spec_from_file_location("_aw_algorithm_yolox_compat", _source)
_yolox = util.module_from_spec(_spec)
_spec.loader.exec_module(_yolox)
CLASSES, ROAD_CLASSES = _yolox.CLASSES, _yolox.ROAD_CLASSES
prepare_image, decode_predictions = _yolox.prepare_image, _yolox.decode_predictions
postprocess, YoloXDetector = _yolox.postprocess, _yolox.YoloXDetector
