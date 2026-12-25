"""Package this process's data catalog/replay code with the platform host."""
from pathlib import Path
import sys

ROOT = next(p for p in Path(__file__).resolve().parents
            if (p / "app/main.py").is_file() and (p / "modules/_shared").is_dir())
sys.path.insert(0, str(ROOT))
from modules._shared.deployment import package


if __name__ == "__main__":
    raise SystemExit(package(__file__))
