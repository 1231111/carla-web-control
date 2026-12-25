"""Source and default writable locations owned by this platform service."""
from pathlib import Path


SERVICE_DIR = Path(__file__).resolve().parents[2]
_candidate = SERVICE_DIR.parents[3] if len(SERVICE_DIR.parents) > 3 else None
SOURCE_ROOT = (_candidate if _candidate is not None
               and SERVICE_DIR == _candidate / "modules/platform/services/platform-api"
               and (_candidate / "PRODUCT_SPEC.md").is_file()
               and (SERVICE_DIR / "run.sh").is_file() else None)
DATA_SERVICE_DIR = SERVICE_DIR
# Retain the exported name for callers without retaining a second data root.
LEGACY_SERVICE_DIR = SERVICE_DIR
