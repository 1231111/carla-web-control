"""Platform process source and service-owned default data locations."""
from pathlib import Path
import sys

# Only this package's own process source is admitted, including when tests load
# the API package under an explicit alias alongside another service's `app`.
MODULE_ROOT = Path(__file__).resolve().parent.parent
if str(MODULE_ROOT) not in sys.path:
    sys.path.insert(0, str(MODULE_ROOT))
from modules._shared.locations import SERVICE_DIR, SOURCE_ROOT, LEGACY_SERVICE_DIR, DATA_SERVICE_DIR
