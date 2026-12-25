"""Package the resource_library module through its existing host."""
from pathlib import Path
import sys

_ROOT = next(parent for parent in Path(__file__).resolve().parents if (parent / "app/main.py").is_file() and (parent / "modules/_shared").is_dir())
if str(_ROOT) not in sys.path:
    sys.path.insert(0, str(_ROOT))
from modules._shared.deployment import package

if __name__ == "__main__":
    raise SystemExit(package(__file__))
