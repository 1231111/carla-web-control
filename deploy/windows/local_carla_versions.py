"""Compatibility for the local Windows launcher, outside the platform release."""

import sys as _sys
from pathlib import Path as _Path
_ROOT = _Path(__file__).resolve().parents[2]
_sys.path.extend([str(_ROOT / 'modules/simulation/services/simulation-service'), str(_ROOT / 'modules/simulation/services/simulation-service/tests'), str(_ROOT / 'modules/simulation/services/simulation-service/tools')])
import os
from pathlib import Path

from shared.config import discover_carla_installations, selected_carla_version


def installed_versions():
    state = Path(os.environ["LOCALAPPDATA"]) / "AI-STAR/runtime"
    return discover_carla_installations(), selected_carla_version(state), state
