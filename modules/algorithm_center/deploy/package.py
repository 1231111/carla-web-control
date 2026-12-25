"""Feature-owned independent service command."""
from pathlib import Path
import sys
ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT))
from deploy.module_services import run

if __name__ == "__main__":
    raise SystemExit(run('algorithm_center', 'package'))
