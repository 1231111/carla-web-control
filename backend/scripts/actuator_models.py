"""Historical offline dynamics tools use the simulation service's actuator model."""
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from backend.application.runtime import actuator_models as _model

sys.modules[__name__] = _model
