"""Shared PID braking policy for native map/Actor observations, without engine access."""


def signal_requires_stop(state):
    # Called only when the vehicle is at a light. Missing state is unsafe there.
    return state is None or state.rsplit(".", 1)[-1].lower() in {"red", "yellow", "unknown", "off"}


def participant_hazard(participants, speed, braking):
    braking_range = max(6., speed * speed / 6. + 3.)
    early = braking if braking and braking["enabled"] else None
    early_range = (max(early["minimumDistanceM"], speed * early["reactionTimeSec"]
        + speed * speed / (2. * early["comfortableDecelMps2"])) if early else 0.)
    safety_hazards, early_hazards = [], []
    for actor in participants:
        forward, lateral = actor["forwardM"], actor["lateralM"]
        if abs(actor["verticalM"]) > 3.:
            continue
        if -.5 <= forward <= braking_range and abs(lateral) <= 2.:
            hazards, policy, threshold = safety_hazards, "mandatory-safety", braking_range
        elif early and -.5 <= forward <= early_range and abs(lateral) <= early["lateralMarginM"]:
            hazards, policy, threshold = early_hazards, "configured-early", early_range
        else:
            continue
        hazards.append({"kind": "native-participant", "actorId": actor["actorId"], "typeId": actor["typeId"],
            "forwardM": forward, "lateralM": lateral, "policy": policy, "thresholdM": threshold})
    # Actor iteration order cannot allow a mild early command to hide a mandatory stop.
    return min(safety_hazards or early_hazards, key=lambda item: item["forwardM"], default=None)
