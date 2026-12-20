"""Compatibility for the local Windows launcher, outside the platform release."""
import os
from pathlib import Path

from backend.shared.config import discover_carla_installations, selected_carla_version


def installed_versions():
    state = Path(os.environ["LOCALAPPDATA"]) / "AI-STAR/runtime"
    return discover_carla_installations(), selected_carla_version(state), state
