"""Adapt shared braking contract failures to the gateway's pre-write rejection."""
from functools import wraps

from cluster_runtime import braking_contract as contract
from cluster_runtime.braking_contract import (
    BRAKING_LIMITS, CLUSTER_BRAKING_PATH, CONTRACT_VERSION, INPUT_FIELDS, MAX_PARTICIPANTS,
    MAX_REPLY_BYTES, MAX_REQUEST_BYTES, OUTPUT_FIELDS, SOURCE_FIELDS,
)

from .execution_kernel import ExecutionNotApplied


def _gateway_check(validate):
    @wraps(validate)
    def checked(*args, **kwargs):
        try:
            return validate(*args, **kwargs)
        except contract.BrakingContractError as exc:
            raise ExecutionNotApplied(exc.code, str(exc)) from exc
    return checked


braking_configuration = _gateway_check(contract.braking_configuration)
validate_braking_input = _gateway_check(contract.validate_braking_input)
validate_braking_output = _gateway_check(contract.validate_braking_output)
make_braking_output = _gateway_check(contract.make_braking_output)
