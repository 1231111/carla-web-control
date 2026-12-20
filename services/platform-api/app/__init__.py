"""AW-HIL platform API package."""
from pathlib import Path


SERVICE_DIR = Path(__file__).resolve().parent.parent
# Only the development checkout includes the legacy run script. An extracted
# service never searches its host's parent directories for launchers or plugins.
SOURCE_ROOT = (SERVICE_DIR.parent.parent
               if SERVICE_DIR.name == "platform-api" and SERVICE_DIR.parent.name == "services"
               and (SERVICE_DIR / "run.sh").is_file() else None)
