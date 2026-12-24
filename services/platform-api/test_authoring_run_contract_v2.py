"""Published platform snapshot compatibility checks for authoring-plan/2."""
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
    assert SCRIPT_TEMPLATES == ("overtaking", "red-light-stop")
    assert "signal-state" in SCRIPT_ACTIONS
    with pytest.raises(ValueError):
        validate_authoring_plan({"schemaVersion": V1_SCHEMA, "productionAccepted": False})
