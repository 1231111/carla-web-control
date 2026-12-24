"""Published simulation snapshot compatibility checks for authoring-plan/2."""
import pytest

from application.runtime.authoring_run_contract_v1 import ENGINE_PLAN_SCHEMA as V1_SCHEMA
from application.runtime.authoring_run_contract_v2 import (
    ENGINE_PLAN_SCHEMA,
    SCRIPT_AUTHORING_SUPPORT,
    SCRIPT_SEGMENTED_AUTHORING_SUPPORT,
    validate_authoring_plan,
)


def test_runtime_snapshot_has_distinct_v2_support_versions():
    assert V1_SCHEMA == "aw-hil.authoring-plan/1"
    assert ENGINE_PLAN_SCHEMA == "aw-hil.authoring-plan/2"
    assert SCRIPT_AUTHORING_SUPPORT["version"] == 3
    assert SCRIPT_SEGMENTED_AUTHORING_SUPPORT["version"] == 4
    assert SCRIPT_AUTHORING_SUPPORT["dynamicSignals"] is True
    with pytest.raises(ValueError):
        validate_authoring_plan({"schemaVersion": V1_SCHEMA, "productionAccepted": False})
