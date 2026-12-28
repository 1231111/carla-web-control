"""Published platform snapshot compatibility checks for authoring-plan/2."""

# The tests belong to this module; process cwd and fixture paths retain their
# original platform location so relocation never selects a different data root.
from pathlib import Path as _ModulePath
import sys as _module_sys
_REPOSITORY_ROOT = next(parent for parent in _ModulePath(__file__).resolve().parents if (parent / 'modules/platform/services/platform-api/run.sh').is_file())
_LEGACY_FILE = str(_REPOSITORY_ROOT / "modules/platform/services/platform-api" / "test_authoring_run_contract_v2.py")
for _search in (_REPOSITORY_ROOT, _REPOSITORY_ROOT / "modules/platform/services/platform-api"):
    if str(_search) not in _module_sys.path:
        _module_sys.path.insert(0, str(_search))

import pytest

from app.authoring_run_contract_v1 import ENGINE_PLAN_SCHEMA as V1_SCHEMA
from app.authoring_run_contract_v2 import (
    ENGINE_PLAN_SCHEMA,
    SCENE_SCRIPT_SCHEMA,
    SCRIPT_ACTIONS,
    SCRIPT_TEMPLATES,
    validate_authoring_plan,
)


def test_published_v2_keeps_v1_boundary_and_explicit_script_domain():
    assert V1_SCHEMA == "aw-hil.authoring-plan/1"
    assert ENGINE_PLAN_SCHEMA == "aw-hil.authoring-plan/2"
    assert SCENE_SCRIPT_SCHEMA == "aw-hil.scene-script/1"
    assert SCRIPT_TEMPLATES == ("overtaking", "red-light-stop", "pedestrian-crossing", "cut-in", "custom")
    assert "signal-state" in SCRIPT_ACTIONS
    with pytest.raises(ValueError):
        validate_authoring_plan({"schemaVersion": V1_SCHEMA, "productionAccepted": False})
