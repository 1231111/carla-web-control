"""Compatibility for scripts that put the old backend directory on sys.path."""
from pathlib import Path
import sys

_root = Path(__file__).resolve().parents[2]
__path__ = [str(Path(__file__).resolve().parent), str(_root / "services/simulation-service" / Path(__file__).parent.name)]
if str(_root) not in sys.path:
    sys.path.append(str(_root))
