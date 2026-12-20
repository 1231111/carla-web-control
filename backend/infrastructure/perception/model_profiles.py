"""Source compatibility for legacy offline analysis scripts. Excluded from S1 releases."""
if not __package__:
    from pathlib import Path
    import sys
    sys.path.insert(0, str(Path(__file__).resolve().parents[3]))
from cluster_runtime.camera_profiles import (
    MODEL_PROFILES, ModelProfile, get_model_profile, validate_intra_op_threads,
)
