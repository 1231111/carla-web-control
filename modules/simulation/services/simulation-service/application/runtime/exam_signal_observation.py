"""Same-frame native signal-bus observations plus frozen lane geometry.

This is an explicitly selected native traffic-light interface, not camera
perception and never a script-action intent or evaluation ground-truth packet.
"""
from copy import deepcopy

from .exam_frames import FrameUnavailable, enu_vector
from .native_signal_binding import state_name


def observe_bound_signals(plan, world, carla, snapshot):
    frame = snapshot.frame
    if world.get_snapshot().frame != frame:
        raise FrameUnavailable("native signal observation source crossed input frame")
    document = plan["scenario"]["authoringPlan"]["document"]
    lines = document.get("script", {}).get("stopLines", [])
    output = []
    for spec in document["actors"]:
        if spec["kind"] != "traffic-light": continue
        binding = spec.get("nativeBinding")
        if binding is None or binding["worldId"] != str(world.id):
            raise FrameUnavailable("selected native signal interface requires an exact frozen map-actor binding")
        actor = world.get_actor(binding["nativeActorId"])
        if actor is None or actor.is_alive is not True or actor.type_id != spec["blueprintId"]:
            raise FrameUnavailable("frozen native signal interface identity changed")
        observed = state_name(carla, actor.get_state())
        if observed is None:
            raise FrameUnavailable("native signal interface returned an unmapped actual state")
        row = {"id": spec["id"], "state": observed, "position": enu_vector(actor.get_transform().location)}
        associated = [{key: deepcopy(line[key]) for key in ("id", "start", "end", "approachYawDeg")}
                      for line in lines if line["signalActorId"] == spec["id"]]
        if associated: row["stopLines"] = associated
        output.append(row)
    if world.get_snapshot().frame != frame:
        raise FrameUnavailable("native signal observation crossed its confirmed frame")
    return {"frameId": frame, "simTimeSec": snapshot.timestamp.elapsed_seconds,
        "health": "healthy", "coordinate": "world", "unit": "m", "data": output,
        "source": "carla-native-signal-interface-with-frozen-lane-geometry"}
