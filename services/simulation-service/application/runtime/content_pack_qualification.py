"""Owned native qualification before a new asset is allowed into a formal Run.

Uses the existing runtime scheduler and sole WorldClock tick site. This is a
bounded functional probe, not vehicle calibration or proof of collision shape.
"""
from __future__ import annotations

from copy import deepcopy
from hashlib import sha256
import json
import math
import re

from .actor_scheduler import ActorScheduler
from .authoring_transaction import _native_signature
from .execution_kernel import ExecutionError, ExecutionNotApplied
from .simulation_runtime import WorldClock

PROCEDURE = "aw-hil.content-pack-qualification/1"


def _finite(value):
    return type(value) in (float, int) and math.isfinite(value)


def _hash(value):
    return sha256(json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()).hexdigest()


def validate_qualification(payload, owner):
    if (payload.get("procedure") != PROCEDURE or payload.get("kind") not in {
            "vehicle", "pedestrian", "traffic-light", "obstacle"}
            or payload.get("blueprintId") not in owner.get("confirmedBlueprintIds", [])
            or not isinstance(payload.get("sourceSha256"), str)
            or not re.fullmatch(r"[0-9a-f]{64}", payload["sourceSha256"])):
        raise ExecutionNotApplied("invalid_content_qualification", "A precise owned blueprint, source SHA and supported procedure are required", 400)
    pose = payload.get("transform")
    if (type(pose) is not dict or set(pose) != {"x", "y", "z", "pitch", "yaw", "roll"}
            or any(not _finite(value) for value in pose.values())
            or any(abs(pose[key]) > limit for key, limit in (
                ("x", 100000), ("y", 100000), ("z", 10000), ("pitch", 360), ("yaw", 360), ("roll", 360)))):
        raise ExecutionNotApplied("invalid_content_qualification_pose", "An explicit finite native CARLA transform is required", 400)
    expected_prefix = {"vehicle": "vehicle.", "pedestrian": "walker.pedestrian.",
                       "traffic-light": ("traffic.traffic_light", "blueprint."), "obstacle": "static."}[payload["kind"]]
    if not payload["blueprintId"].startswith(expected_prefix):
        raise ExecutionNotApplied("content_qualification_kind_mismatch", "Blueprint namespace does not match the requested actor kind", 422)


def _pose(transform):
    result = {key: getattr(transform.location, key) for key in "xyz"}
    result.update({key: getattr(transform.rotation, key) for key in ("pitch", "yaw", "roll")})
    if not all(_finite(value) for value in result.values()):
        raise ExecutionError("content_qualification_nonfinite", "Native transform has non-finite fields")
    return result


def _clock(snapshot):
    frame, seconds = snapshot.frame, snapshot.timestamp.elapsed_seconds
    if type(frame) is not int or frame < 0 or not _finite(seconds) or seconds < 0:
        raise ExecutionError("content_qualification_clock_invalid", "Native clock is invalid")
    return frame, seconds


class ContentPackQualification:
    def __init__(self, *, world, client, carla, guard, command_id, checkpoint):
        self.world, self.client, self.carla = world, client, carla
        self.guard, self._checkpoint = guard, checkpoint
        self.role = "aw-hil-pack-" + command_id
        self.actor = None
        self.uncertain = False
        self.saved_settings = None
        self.settings_touched = False
        self.clock = WorldClock(world, self._check)
        self.scheduler = ActorScheduler(self._check, carla, client.apply_batch_sync)
        self.evidence = {"schemaVersion": PROCEDURE, "commandId": command_id,
                         "worldId": str(world.id), "ownedActorIds": [], "frames": [],
                         "checks": {}, "cleanupConfirmed": False, "settingsRestored": False,
                         "collisionContactVerified": False, "fullNativeQualificationPassed": False,
                         "productionAccepted": False, "unknownNativeWrite": False}

    def _save(self):
        self.evidence["unknownNativeWrite"] = self.uncertain
        self._checkpoint(deepcopy(self.evidence))

    def _check(self):
        self.guard()
        if self.client.get_world().id != self.world.id:
            raise ExecutionError("content_qualification_world_changed", "Qualification world changed")
        if self.actor is not None:
            actual = self.world.get_actor(self.actor.id)
            if (actual is None or actual.type_id != self.actor.type_id
                    or actual.attributes.get("role_name") != self.role):
                raise ExecutionError("content_qualification_owner_changed", "Owned qualification actor identity changed")

    def _write(self, stage, operation, confirm=lambda result: True):
        self._check()
        if self.uncertain or self.clock.uncertain:
            raise ExecutionError("content_qualification_outcome_unknown", "An unknown native write forbids additional writes")
        self.evidence["stage"] = stage
        self.uncertain = True
        self._save()
        result = operation()
        if not confirm(result):
            raise ExecutionError("content_qualification_unconfirmed", "Native write was not confirmed")
        self.uncertain = False
        self._save()
        return result

    def _tick(self):
        frame, seconds = _clock(self.world.get_snapshot())
        snapshot = self._write("confirmed-frame", lambda: self.clock.advance(frame, seconds))
        if self.actor is not None:
            row = snapshot.find(self.actor.id)
            if row is None:
                raise ExecutionError("content_qualification_actor_missing", "Owned actor was absent from the confirmed frame")
            velocity = row.get_velocity()
            components = [getattr(velocity, key) for key in "xyz"]
            if not all(_finite(value) for value in components):
                raise ExecutionError("content_qualification_nonfinite", "Native actor velocity is non-finite")
            observed = {"frame": snapshot.frame, "simulationTime": snapshot.timestamp.elapsed_seconds,
                        "transform": _pose(row.get_transform()), "speedMps": math.sqrt(sum(value**2 for value in components))}
            self.evidence["frames"].append(observed)
            self._save()
            return observed
        return {"frame": snapshot.frame, "simulationTime": snapshot.timestamp.elapsed_seconds}

    def _control(self, *, vehicle=None, walker=None):
        actor = self.actor
        if vehicle is not None:
            control = self.carla.VehicleControl(**vehicle)
            self._write("vehicle-control", lambda: self.scheduler.dispatch([(actor, control)]))
        else:
            control = self.carla.WalkerControl(direction=self.carla.Vector3D(x=1., y=0., z=0.), speed=walker, jump=False)
            self._write("walker-control", lambda: self.scheduler.dispatch([], [(actor, control, True)]))
        frame = self._tick()
        readback = actor.get_control()
        expected = vehicle if vehicle is not None else {"speed": walker}
        actual = {key: getattr(readback, key) for key in expected}
        if any(not _finite(actual[key]) or abs(actual[key] - value) > 1e-5 for key, value in expected.items()):
            raise ExecutionError("content_qualification_control_mismatch", "Native control readback differs from the requested action")
        frame["control"] = actual
        self.evidence["frames"][-1]["control"] = actual
        self._save()
        return frame

    def _bones(self):
        rows = self.actor.get_bones().bone_transforms
        if not 2 <= len(rows) <= 256:
            raise ExecutionError("content_qualification_skeleton_missing", "A native animated walker skeleton is required")
        result = []
        for row in rows:
            if not isinstance(row.name, str) or not 0 < len(row.name) <= 128:
                raise ExecutionError("content_qualification_skeleton_invalid", "Native bone identity is invalid")
            # Relative bone poses remove world translation from animation proof.
            result.append({"name": row.name, "relative": _pose(row.relative)})
        return sorted(result, key=lambda row: row["name"])

    def _vehicle(self):
        physics = _native_signature(self.actor.get_physics_control())
        if (not _finite(physics.get("mass")) or physics["mass"] <= 0
                or not isinstance(physics.get("wheels"), list) or not 2 <= len(physics["wheels"]) <= 16):
            raise ExecutionError("content_qualification_physics_missing", "Native vehicle mass and wheel physics are required")
        self.evidence["nativePhysics"] = physics
        self.evidence["nativePhysicsSha256"] = _hash(physics)
        stopped = {"throttle": 0., "brake": 1., "steer": 0.}
        for _ in range(5):
            self._control(vehicle=stopped)
        start = self.evidence["frames"][-1]
        for _ in range(20):
            moving = self._control(vehicle={"throttle": .35, "brake": 0., "steer": 0.})
        before_steer = moving
        for _ in range(10):
            steered = self._control(vehicle={"throttle": .2, "brake": 0., "steer": .15})
        for _ in range(20):
            braked = self._control(vehicle=stopped)
        yaw_change = abs((steered["transform"]["yaw"] - before_steer["transform"]["yaw"] + 180) % 360 - 180)
        self.evidence["checks"].update(nativeVehiclePhysics=True,
            propulsion=moving["speedMps"] > max(.05, start["speedMps"] + .02),
            steering=yaw_change > .01,
            braking=braked["speedMps"] <= .1 or braked["speedMps"] < steered["speedMps"] - .05)

    def _pedestrian(self):
        self._control(walker=0.)
        before = self._bones()
        start = self.evidence["frames"][-1]
        hashes = []
        after = before
        for index in range(18):
            moving = self._control(walker=1.)
            if (index + 1) % 6 == 0:
                after = self._bones()
                hashes.append(_hash(after))
        run_start = moving
        for index in range(18):
            running = self._control(walker=3.)
            if (index+1)%6==0:
                hashes.append(_hash(self._bones()))
        for _ in range(5):
            stopped = self._control(walker=0.)
        displacement = math.dist([start["transform"][key] for key in "xy"], [moving["transform"][key] for key in "xy"])
        run_displacement = math.dist([run_start['transform'][key] for key in 'xy'],[running['transform'][key] for key in 'xy'])
        self.evidence.update(nativeBonesBefore=before, nativeBonesAfter=after, boneSampleSha256=hashes,
            nativeWalkerMotion={'standFrame':start['frame'],'walkFrame':moving['frame'],
                'runFrame':running['frame'],'stopFrame':stopped['frame'],
                'walkDisplacementM':displacement,'runDisplacementM':run_displacement,
                'walkSpeedMps':moving['speedMps'],'runSpeedMps':running['speedMps'],'stoppedSpeedMps':stopped['speedMps']})
        self.evidence["checks"].update(nativeSkeleton=True, walkerMovement=displacement > .1,
            walkerStand=start['speedMps']<=.1,walkerWalk=displacement>.1 and moving['speedMps']>.1,
            walkerRun=run_displacement>displacement and running['speedMps']>moving['speedMps']+.1,
            boneAnimation=any(value != _hash(before) for value in hashes), walkerStop=stopped["speedMps"] <= .1)

    def _traffic_light(self):
        if not callable(getattr(self.actor, "set_state", None)) or not callable(getattr(self.actor, "get_state", None)):
            raise ExecutionError("content_qualification_signal_missing", "The asset is not a native controllable traffic light")
        states = []
        for label in ("Red", "Yellow", "Green"):
            expected = getattr(self.carla.TrafficLightState, label)
            # freeze() would change every traffic light in the scene. The probe
            # only addresses its own newly spawned traffic light.
            self._write("traffic-light-state", lambda: self.actor.set_state(expected))
            frame = self._tick()
            actual = self.actor.get_state()
            states.append({"requested": label, "matched": actual == expected, "frame": frame["frame"]})
        self.evidence["nativeSignalStates"] = states
        self.evidence["checks"]["nativeSignalControl"] = all(row["matched"] for row in states)

    def _cleanup(self):
        actor = self.actor
        if self.uncertain or self.clock.uncertain:
            self.evidence["cleanupBlocked"] = "unknown-native-write"
            self._save()
            return
        self._check()
        if actor is not None:
            self._write("destroy-owned-actor", actor.destroy, lambda result: result is True)
            self.actor = None
            absent = []
            for _ in range(2):
                frame = self._tick()
                snapshot = self.world.get_snapshot()
                absent.append({"frame": frame["frame"], "inRegistry": self.world.get_actor(actor.id) is not None,
                               "inSnapshot": snapshot.find(actor.id) is not None})
            self.evidence["cleanupFrames"] = absent
            if any(row["inRegistry"] or row["inSnapshot"] for row in absent):
                raise ExecutionError("content_qualification_cleanup_unconfirmed", "Owned actor remains in native world state")
        if self.settings_touched:
            from .carla_runtime_provider import _settings_equal
            self._write("restore-world-settings", lambda: self.clock.configure(self.saved_settings),
                        lambda _result: _settings_equal(self.saved_settings, self.world.get_settings()))
        self.evidence.update(cleanupConfirmed=True, settingsRestored=True)
        self._save()

    def run(self, payload):
        self.evidence.update(blueprintId=payload["blueprintId"], kind=payload["kind"], sourceSha256=payload["sourceSha256"],
                             mountCommandId=payload["mountCommandId"],
                             requestedTransform=deepcopy(payload["transform"]))
        library = self.world.get_blueprint_library()
        blueprint = library.find(payload["blueprintId"])
        if blueprint is None or blueprint.id != payload["blueprintId"] or not blueprint.has_attribute("role_name"):
            raise ExecutionNotApplied("content_qualification_role_missing", "An exact blueprint with an attributable role_name is required")
        blueprint.set_attribute("role_name", self.role)  # Local blueprint value, no RPC.
        reserved = {actor.id for actor in self.world.get_actors()}
        pose = payload["transform"]
        transform = self.carla.Transform(self.carla.Location(**{key: pose[key] for key in "xyz"}),
                                         self.carla.Rotation(**{key: pose[key] for key in ("pitch", "yaw", "roll")}))
        self.saved_settings = self.world.get_settings()
        configured = self.carla.WorldSettings()
        for key in dir(self.saved_settings):
            if not key.startswith("_") and not callable(getattr(self.saved_settings, key, None)):
                setattr(configured, key, getattr(self.saved_settings, key))
        configured.synchronous_mode, configured.fixed_delta_seconds = True, .05
        from .carla_runtime_provider import _settings_equal
        try:
            self.settings_touched = True
            self._write("configure-world-clock", lambda: self.clock.configure(configured),
                        lambda _result: _settings_equal(configured, self.world.get_settings()))
            actor = self._write("spawn-owned-actor", lambda: self.world.try_spawn_actor(blueprint, transform),
                lambda value: value is None or (type(value.id) is int and value.id > 0 and value.id not in reserved
                    and value.type_id == payload["blueprintId"] and value.attributes.get("role_name") == self.role))
            if actor is None:
                raise ExecutionError("content_qualification_spawn_rejected", "CARLA explicitly refused the requested placement")
            self.actor = actor
            self.evidence["ownedActorIds"] = [actor.id]
            observed = _pose(actor.get_transform())
            position_match = math.dist([pose[key] for key in "xyz"], [observed[key] for key in "xyz"]) <= .02
            yaw_match = abs((pose["yaw"] - observed["yaw"] + 180) % 360 - 180) <= .1
            box = _native_signature(actor.bounding_box)
            extent = box.get("extent", {})
            self.evidence.update(nativeBoundingBox=box, nativeInitialTransform=observed)
            self.evidence["checks"].update(nativeBlueprint=True, nativePlacement=position_match and yaw_match,
                nativeBounds=all(_finite(extent.get(key)) and extent[key] > 0 for key in "xyz"))
            self._save()
            if payload["kind"] == "vehicle":
                self._vehicle()
            elif payload["kind"] == "pedestrian":
                self._pedestrian()
            elif payload["kind"] == "traffic-light":
                self._traffic_light()
            else:
                self._tick()
            self.evidence["functionalChecksPassed"] = all(self.evidence["checks"].values())
            self.evidence["missingEvidence"] = ["independent-collision-contact", "human-engine-asset-approval"]
        except BaseException as exc:
            self.evidence["failureCode"] = getattr(exc, "code", "content_qualification_failed")
            self._save()
            raise
        finally:
            # A known functional failure may be safely cleaned. An unconfirmed
            # RPC retains all custody and settings evidence for reconciliation.
            self._cleanup()
        self.evidence["evidenceSha256"] = _hash(self.evidence)
        self._save()
        return deepcopy(self.evidence)
