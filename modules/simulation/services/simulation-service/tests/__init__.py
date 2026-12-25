"""Simulation-service regression suite (migrated from the retired backend host).

Run from the repository root:
    python -m unittest discover -t modules/simulation/services/simulation-service -s modules/simulation/services/simulation-service/tests
"""
import sys
from pathlib import Path

_SERVICE = Path(__file__).resolve().parents[1]
for _path in (_SERVICE, _SERVICE / "tests", _SERVICE / "tools", _SERVICE.parents[3]):
    if str(_path) not in sys.path:
        sys.path.insert(0, str(_path))
