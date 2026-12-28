"""Additive authored goal; omitted old fields must preserve frozen bytes."""
import pytest
from pydantic import ValidationError
from app.schemas import OvertakingGoal


def goal():
    return {"triggerDistanceM":25.,"earliestLaneChangeS":2.,"targetLane":{"roadId":"7","laneId":-2},
            "maxAccelerationMps2":3.,"completionGapM":8.}


def test_legacy_goal_omits_new_optional_field_and_new_goal_preserves_explicit_requirement():
    assert OvertakingGoal.model_validate(goal()).model_dump(mode="json")==goal()
    expanded={**goal(),"returnToOriginLane":True}
    assert OvertakingGoal.model_validate(expanded).model_dump(mode="json")==expanded
    for invalid in (1,"true",[],{}):
        with pytest.raises(ValidationError):
            OvertakingGoal.model_validate({**goal(),"returnToOriginLane":invalid})
