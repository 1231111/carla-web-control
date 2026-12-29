"""Package with the original platform host, without starting a process."""
from pathlib import Path
import sys

SERVICE = next(parent for parent in Path(__file__).resolve().parents
               if (parent / "app/main.py").is_file() and (parent / "modules/_shared").is_dir())
if str(SERVICE) not in sys.path:
    sys.path.insert(0, str(SERVICE))
from modules._shared.deployment import package

if __name__ == "__main__":
    raise SystemExit(package(__file__))
