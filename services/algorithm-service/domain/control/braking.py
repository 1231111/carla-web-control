"""Select the strongest applicable brake request for a validated input."""
from cluster_runtime.braking_policy import participant_hazard, signal_requires_stop


def brake_request(data):
    light = data["trafficLightState"]
    if data["mandatoryBrake"] or (light is not None and signal_requires_stop(light)):
        return 1., "mandatory-safety"
    hazard = participant_hazard(data["participants"], data["vehicle"]["speedMps"], data["braking"])
    if hazard is None:
        return 0., "no-local-hazard"
    if hazard["policy"] == "mandatory-safety":
        return 1., "mandatory-safety"
    return data["braking"]["brakeStrength"], hazard["policy"]
