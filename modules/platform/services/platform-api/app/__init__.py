"""Platform process source and service-owned default data locations."""
from pathlib import Path
import sys

# Only this package's own process source is admitted, including when tests load
# the API package under an explicit alias alongside another service's `app`.
MODULE_ROOT = Path(__file__).resolve().parent.parent
if str(MODULE_ROOT) not in sys.path:
    sys.path.insert(0, str(MODULE_ROOT))
from modules._shared.locations import SERVICE_DIR, SOURCE_ROOT, LEGACY_SERVICE_DIR, DATA_SERVICE_DIR

# Uvicorn loads ``app.main:app`` directly, bypassing the top-level ``main.py``
# bootstrap. Prefer the release's bundled contracts; admit the shared source
# root only when locations has verified this exact checkout layout.
if not (SERVICE_DIR / "cluster_runtime").is_dir() and SOURCE_ROOT is not None:
    if (SOURCE_ROOT / "cluster_runtime").is_dir() and str(SOURCE_ROOT) not in sys.path:
        sys.path.insert(0, str(SOURCE_ROOT))
