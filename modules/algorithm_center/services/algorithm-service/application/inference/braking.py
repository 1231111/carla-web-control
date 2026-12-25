"""Enforce the external plugin's Run binding and validate both sides of inference."""
from cluster_runtime.braking_contract import make_braking_output, validate_braking_input


def infer(payload, policy):
    data = validate_braking_input(payload)
    if not data["algorithmVersionId"] or any(
        data["source"][key] is None for key in ("gatewayId", "worldId", "runRecordId")
    ):
        raise ValueError("An external decision requires a bound native Run")
    brake, reason = policy(data)
    # Re-check the original deadline after the policy has run. The reply
    # always echoes the exact source, request, algorithm version and frame.
    return make_braking_output(data, brake, reason)
