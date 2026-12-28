"""Confirmed-frame SceneScript evidence. Intent receipts never prove execution."""
from __future__ import annotations

import math

from .execution_kernel import ExecutionError
from .native_lane_change import lane_ref

SCHEMA = "aw-hil.scene-script-frame/2"


class SceneScriptEvidence:
    def __init__(self, script, specs, *, world, carla, guard, run_id):
        self.script, self.specs = script, specs
        self.world, self.carla, self.guard, self.run_id = world, carla, guard, run_id
        self.previous = None
        self.previous_frame = None
        self.red_before = {}
        self.stopped = set()
        self.violations = set()
        self.overtaking = {}
        self.last_overtake_speed = {}
        self.overtaking_observations = []

    def event(self, event_id, actor_id, kind, frame, seconds, *, state="observed", **extra):
        return {"runId": self.run_id, "eventId": event_id, "actorId": actor_id,
                "state": state, "frame": frame, "simulationTimeS": seconds, "kind": kind, **extra}

    def prime(self, snapshot, states, actors):
        """Establish the actual pre-Run interval boundary, never a synthetic frame."""
        seconds = snapshot.timestamp.elapsed_seconds
        signals = {row["actorId"]: row for row in self._signals(snapshot, actors, snapshot.frame, seconds)}
        self.previous = {aid:dict(value) for aid,value in states.items()}
        self.previous_frame = snapshot.frame
        for rule in self.script["evaluations"]:
            if rule.get("stopLineId"):
                line = next(line for line in self.script["stopLines"] if line["id"] == rule["stopLineId"])
                signal = signals.get(line["signalActorId"])
                self.red_before[(rule["actorId"],rule["stopLineId"])] = signal["state"] if signal and signal["healthy"] else "unknown"

    def _signals(self, snapshot, actors, frame, seconds):
        rows = []
        for aid, spec in self.specs.items():
            if spec["kind"] != "traffic-light":
                continue
            self.guard()
            actor = actors[aid]
            getter = getattr(actor, "get_state", None)
            healthy = callable(getter) and self.world.get_snapshot().frame == frame
            state = "unknown"
            if healthy:
                raw = getter()
                enum = getattr(self.carla, "TrafficLightState", None)
                state = next((name.lower() for name in ("Red", "Yellow", "Green", "Off")
                              if getattr(enum, name, None) == raw), "unknown")
                healthy = state != "unknown" and self.world.get_snapshot().frame == frame
            rows.append({"actorId": aid, "nativeActorId": actor.id, "state": state,
                "frameId": frame, "simTimeSec": seconds, "observer": "carla-traffic-light",
                "source": str(self.world.id), "healthy": healthy})
        return rows

    @staticmethod
    def _distance(line, state, actor):
        # Frozen stop lines use ENU; native y/yaw are CARLA left-handed.
        yaw = math.radians(line["approachYawDeg"])
        mid = {key: (line["start"][key] + line["end"][key]) * .5 for key in "xy"}
        heading = math.radians(-state["yawDeg"])
        box = actor.bounding_box
        offset_x = box.location.x*math.cos(heading) + box.location.y*math.sin(heading)
        offset_y = box.location.x*math.sin(heading) - box.location.y*math.cos(heading)
        box_heading = heading - math.radians(getattr(box.rotation,"yaw",0.))
        support = (box.extent.x*abs(math.cos(box_heading-yaw))
                   + box.extent.y*abs(math.sin(box_heading-yaw)))
        return ((state["x"]+offset_x-mid["x"])*math.cos(yaw)
                + (-state["y"]+offset_y-mid["y"])*math.sin(yaw) + support)

    @staticmethod
    def _in_line_span(line, state):
        start, end = line["start"], line["end"]
        dx, dy = end["x"] - start["x"], end["y"] - start["y"]
        projection = ((state["x"] - start["x"]) * dx + (-state["y"] - start["y"]) * dy) / (dx*dx + dy*dy)
        return 0. <= projection <= 1.

    def _red_lights(self, states, actors, signals, frame, seconds, events):
        lines = {line["id"]: line for line in self.script["stopLines"]}
        signal_map = {row["actorId"]: row for row in signals}
        refs = {(rule["actorId"], rule["stopLineId"])
                for rule in self.script["evaluations"] if rule.get("stopLineId")}
        rows = []
        for aid, line_id in sorted(refs):
            line, current = lines[line_id], states[aid]
            signal = signal_map.get(line["signalActorId"])
            distance = self._distance(line, current, actors[aid])
            prior = self.previous.get(aid) if self.previous else None
            continuous = prior is not None and self.previous_frame == frame - 1
            healthy = bool(signal and signal["healthy"] and continuous)
            # An interval is red only if the signal was confirmed red at both
            # boundaries; an unknown transition never proves a zero violation.
            red_interval = self.red_before.get((aid, line_id)) == "red" and signal and signal["state"] == "red"
            crossed = bool(continuous and self._distance(line, prior, actors[aid]) < 0 <= distance
                           and self._in_line_span(line, current))
            violated = bool(healthy and red_interval and crossed)
            row = {"actorId": aid, "nativeActorId": actors[aid].id, "stopLineId": line_id,
                "signalActorId": line["signalActorId"], "nativeSignalActorId": signal["nativeActorId"] if signal else None,
                "state": signal["state"] if signal else "unknown", "signedDistanceM": distance,
                "violated": violated, "frameId": frame, "simTimeSec": seconds,
                "observer": "carla-stop-line-observation", "source": str(self.world.id),
                "continuous": continuous, "healthy": healthy,
                "reason": None if healthy else "consecutive-native-position-or-signal-missing"}
            # A red->unknown/green transition exactly on a crossing cannot be
            # classified by endpoint samples; mark it incomplete, never no-red.
            if crossed and not red_interval and (self.red_before.get((aid,line_id)) == "red"
                                                or signal and signal["state"] == "red"):
                row.update(healthy=False, reason="signal-transition-during-crossing")
            rows.append(row)
            for rule in self.script["evaluations"]:
                if rule["actorId"] != aid or rule.get("stopLineId") != line_id:
                    continue
                if violated and rule["metric"] == "red-light-violations" and rule["id"] not in self.violations:
                    self.violations.add(rule["id"])
                    events.append(self.event(rule["id"], aid, "red-light-violation", frame, seconds,
                                             stopLineId=line_id, distanceM=distance))
                if (healthy and signal["state"] == "red" and distance < 0 and current["speedMps"] <= .1
                        and self._in_line_span(line,current) and rule["metric"] == "stop-before-line"
                        and rule["id"] not in self.stopped):
                    self.stopped.add(rule["id"])
                    events.append(self.event(rule["id"], aid, "stop-before-line", frame, seconds,
                                             stopLineId=line_id, distanceM=-distance))
            self.red_before[(aid, line_id)] = signal["state"] if signal else "unknown"
        return rows

    def _overtaking(self, states, actors, frame, seconds, elapsed, events):
        self.overtaking_observations = []
        for rule in self.script["evaluations"]:
            if rule["metric"] != "overtaking-time":
                continue
            if rule["overtaking"].get("returnToOriginLane") is True:
                self._roundtrip_overtaking(rule, states, actors, frame, seconds, elapsed, events)
                continue
            aid, target_id, goal = rule["actorId"], rule["targetId"], rule["overtaking"]
            current, target = states[aid], states[target_id]
            yaw = math.radians(target["yawDeg"])
            longitudinal = ((current["x"] - target["x"]) * math.cos(yaw)
                            + (current["y"] - target["y"]) * math.sin(yaw))
            gap = math.hypot(current["x"]-target["x"], current["y"]-target["y"])
            self.guard()
            wp = self.world.get_map().get_waypoint(self.carla.Location(**{k:current[k] for k in "xyz"}),project_to_road=False)
            lane = lane_ref(wp) if wp is not None else None
            state = self.overtaking.get(rule["id"])
            previous_speed = self.last_overtake_speed.get(rule["id"])
            acceleration = (current["speedMps"] - previous_speed[1]) / (seconds-previous_speed[0]) if previous_speed and seconds>previous_speed[0] else None
            self.last_overtake_speed[rule["id"]] = (seconds,current["speedMps"])
            if state is None and longitudinal < 0 and gap <= goal["triggerDistanceM"]:
                self.overtaking[rule["id"]] = {"time": seconds, "originLane": lane, "laneChanged": False, "invalid": False}
                events.append(self.event(rule["id"],aid,"overtaking-start",frame,seconds,targetId=target_id))
                state = self.overtaking[rule["id"]]
            if state is None or state.get("completed"):
                continue
            if acceleration is not None and acceleration > goal["maxAccelerationMps2"] + 1e-6:
                state["invalid"] = True
            if lane == goal["targetLane"] and state["originLane"] != lane:
                if elapsed < goal["earliestLaneChangeS"]:
                    state["invalid"] = True
                state["laneChanged"] = True
            length = sum(float(actors[key].bounding_box.extent.x) for key in (aid,target_id))
            if (state["laneChanged"] and not state["invalid"] and lane == goal["targetLane"]
                    and longitudinal - length >= goal["completionGapM"]):
                state["completed"] = True
                events.append(self.event(rule["id"],aid,"overtaking-complete",frame,seconds,
                    targetId=target_id,durationS=seconds-state["time"],distanceM=longitudinal-length))

    def _roundtrip_overtaking(self, rule, states, actors, frame, seconds, elapsed, events):
        """Observe the candidate's motion only; never produce a control/route."""
        aid, target_id, goal = rule["actorId"], rule["targetId"], rule["overtaking"]
        current, target = states[aid], states[target_id]
        self.guard()
        waypoint = self.world.get_map().get_waypoint(
            self.carla.Location(**{key: current[key] for key in "xyz"}), project_to_road=False)
        lane = lane_ref(waypoint) if waypoint is not None else None
        track = self.overtaking.get(rule["id"])
        prior = self.last_overtake_speed.get(rule["id"])
        acceleration = (current["speedMps"] - prior[1]) / (seconds-prior[0]) if prior and seconds > prior[0] else None
        self.last_overtake_speed[rule["id"]] = (seconds, current["speedMps"])
        heading = math.radians(target["yawDeg"])
        longitudinal = ((current["x"]-target["x"])*math.cos(heading)
                        + (current["y"]-target["y"])*math.sin(heading))
        gap = math.hypot(current["x"]-target["x"], current["y"]-target["y"])
        length = sum(float(actors[key].bounding_box.extent.x) for key in (aid, target_id))
        net_gap = longitudinal - length
        if track is None and lane is not None and lane != goal["targetLane"] and longitudinal < 0 and gap <= goal["triggerDistanceM"]:
            track = {"time": seconds, "frame": frame, "originLane": lane, "originX": current["x"],
                     "originY": current["y"], "originYaw": math.radians(current["yawDeg"]), "phase": "approaching",
                     "targetStable": 0, "returnStable": 0, "laneChangeStarted": False,
                     "lastFrame": frame-1, "coverageComplete": True}
            self.overtaking[rule["id"]] = track
            events.append(self.event(f"{rule['id']}:start:{frame}", aid, "overtaking-start", frame, seconds,
                ruleId=rule["id"], targetId=target_id, originLane=lane, targetLane=goal["targetLane"],
                proof="native-overtaking-roundtrip/1"))
        if track is None:
            self.overtaking_observations.append({"ruleId": rule["id"], "actorId": aid, "targetId": target_id,
                "nativeActorId": actors[aid].id, "nativeTargetActorId": actors[target_id].id,
                "runId": self.run_id, "source": str(self.world.id), "simTimeSec": seconds,
                "observer": "native-overtaking-roundtrip/1", "frameId": frame,
                "phase": "waiting-trigger", "lane": lane, "healthy": lane is not None})
            return
        continuous = track["lastFrame"] == frame-1
        healthy = lane is not None and continuous
        centred = False
        if waypoint is not None:
            native_pose = waypoint.transform
            lane_yaw = math.radians(native_pose.rotation.yaw)
            offset = abs((current["x"]-native_pose.location.x)*-math.sin(lane_yaw)
                         + (current["y"]-native_pose.location.y)*math.cos(lane_yaw))
            half_body = float(actors[aid].bounding_box.extent.y)
            centred = offset <= max(0., float(waypoint.lane_width)*.5-half_body)
        if not healthy:
            track["coverageComplete"] = False
        track["lastFrame"] = frame
        lateral = ((current["x"]-track["originX"])*-math.sin(track["originYaw"])
                   + (current["y"]-track["originY"])*math.cos(track["originYaw"]))
        def record(kind, **extra):
            events.append(self.event(f"{rule['id']}:{kind}:{frame}", aid, kind, frame, seconds,
                ruleId=rule["id"], targetId=target_id, durationS=seconds-track["time"],
                lateralDisplacementM=lateral, netGapM=net_gap, lane=lane,
                proof="native-overtaking-roundtrip/1", **extra))
        terminal = track["phase"] in {"completed", "aborted", "abandoned", "invalid"}
        if not terminal and healthy:
            if not track["laneChangeStarted"] and (abs(lateral) > .1 or lane != track["originLane"]):
                track["laneChangeStarted"] = True
                track["changeStartFrame"] = frame
                record("overtaking-lane-change-start")
                if elapsed < goal["earliestLaneChangeS"]:
                    track["phase"] = "invalid"
                    record("overtaking-invalid", reason="lane-change-before-frozen-earliest-time")
            if acceleration is not None and acceleration > goal["maxAccelerationMps2"] + 1e-6 and track["phase"] != "invalid":
                track["phase"] = "invalid"
                record("overtaking-invalid", reason="frozen-acceleration-limit-exceeded")
            if track["phase"] not in {"invalid", "aborted", "abandoned"}:
                track["targetStable"] = track["targetStable"]+1 if lane == goal["targetLane"] and centred else 0
                if track["targetStable"] >= 3 and track["phase"] == "approaching":
                    track["phase"] = "passing"
                    track["changeEndFrame"] = frame
                    record("overtaking-lane-change-complete", startFrameId=track.get("changeStartFrame"), stableFrames=3)
                if track["phase"] == "passing" and net_gap >= goal["completionGapM"]:
                    track["phase"] = "returning"
                    track["passFrame"] = frame
                    record("overtaking-passed-target")
                if track["phase"] == "returning":
                    track["returnStable"] = track["returnStable"]+1 if lane == track["originLane"] and centred and net_gap >= goal["completionGapM"] else 0
                    if track["returnStable"] == 1:
                        track["returnStartFrame"] = frame
                        record("overtaking-return-start")
                    if track["returnStable"] >= 3 and track["coverageComplete"]:
                        track["phase"] = "completed"
                        record("overtaking-complete", returnCompleted=True, stableFrames=3,
                               startFrameId=track["frame"], laneChangeStartFrameId=track.get("changeStartFrame"),
                               laneChangeEndFrameId=track.get("changeEndFrame"), passFrameId=track.get("passFrame"))
                elif track["laneChangeStarted"] and lane == track["originLane"] and abs(lateral) <= .1:
                    track["phase"] = "aborted"
                    record("overtaking-aborted", reason="returned-to-origin-before-passing")
                if seconds-track["time"] >= rule["threshold"] and track["phase"] != "completed":
                    track["phase"] = "aborted" if track["laneChangeStarted"] else "abandoned"
                    record("overtaking-"+track["phase"], reason="frozen-completion-deadline")
        self.overtaking_observations.append({"ruleId": rule["id"], "actorId": aid, "targetId": target_id,
            "nativeActorId": actors[aid].id, "nativeTargetActorId": actors[target_id].id,
            "frameId": frame, "phase": track["phase"], "lane": lane, "originLane": track["originLane"],
            "targetLane": goal["targetLane"], "lateralDisplacementM": lateral, "longitudinalDistanceM": longitudinal,
            "combinedHalfLengthM": length, "netGapM": net_gap, "centred": centred,
            "targetStableFrames": track["targetStable"], "returnStableFrames": track["returnStable"],
            "startFrameId": track["frame"], "returnStartFrameId": track.get("returnStartFrame"),
            "laneChangeStartFrameId": track.get("changeStartFrame"),
            "laneChangeEndFrameId": track.get("changeEndFrame"), "passFrameId": track.get("passFrame"),
            "healthy": healthy and track["coverageComplete"], "source": str(self.world.id),
            "observer": "native-overtaking-roundtrip/1", "runId": self.run_id, "simTimeSec": seconds})

    def frame(self, snapshot, states, actors, *, input_frame, seconds, elapsed, step, native_readback, events):
        frame = snapshot.frame
        self.guard()
        if self.world.get_snapshot().frame != frame:
            raise ExecutionError("authoring_evidence_foreign_tick", "证据读取期间原生帧发生变化")
        signals = self._signals(snapshot, actors, frame, seconds)
        red = self._red_lights(states, actors, signals, frame, seconds, events)
        self._overtaking(states, actors, frame, seconds, elapsed, events)
        if self.world.get_snapshot().frame != frame:
            raise ExecutionError("authoring_evidence_foreign_tick", "证据读取期间原生帧发生变化")
        ego = next(aid for aid,spec in self.specs.items() if spec["role"] == "ego")
        result = {"schemaVersion": SCHEMA, "runId": self.run_id, "frameId": frame,
            "simTimeSec": seconds, "inputFrameId": input_frame, "step": step,
            "eventReceipts": events, "nativeReadback": native_readback,
            "coverage": {"collision": {"status": "unavailable", "runId": self.run_id,
                "frameId": frame, "simTimeSec": seconds, "observer": "carla-collision-sensor",
                "sensorId": None, "actorId": ego, "nativeActorId": actors[ego].id,
                "source": str(self.world.id), "continuous": False, "droppedCount": 0,
                "reason": "native-collision-frame-watermark-unavailable"},
                "trafficLights": signals, "redLights": red}}
        self.previous = {aid:dict(value) for aid,value in states.items()}
        self.previous_frame = frame
        if self.overtaking_observations:
            result["coverage"]["overtaking"] = self.overtaking_observations
        return result
