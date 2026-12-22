"""One scene compiler, action scheduler and clock for every CARLA Run.

The caller owns a MutationGate ticket. The controller has no tick capability.
Native writes are rechecked against the live operation guard, including during
preparation and recovery. No exception after an unconfirmed tick permits retry.
"""
from __future__ import annotations

from dataclasses import dataclass
import hashlib
import json
import math

from .actor_scheduler import ActorScheduler
from .execution_kernel import ExecutionError
from .hil_controller import HilController
from .scene_preparation import compile_existing_scene
from .run_traffic import RunTraffic, validate_plan


def _hash(value):
    wire = json.dumps(value, allow_nan=False, sort_keys=True, separators=(",", ":")).encode()
    return hashlib.sha256(wire).hexdigest()


@dataclass(frozen=True)
class ScenePlan:
    """Serialized inputs detach the executor from mutable task and HTTP dictionaries."""
    mode: str
    run_id: str
    roles: tuple[str, ...]
    map_hash: str | None
    source: bytes

    @property
    def traffic(self):
        return json.loads(self.source)["trafficPlan"]

    @property
    def snapshot(self):
        return json.loads(self.source)["snapshot"]

    def verify_world(self, profile, binding=None):
        # The two historical formats carry different kinds of evidence. A map-only
        # snapshot cannot be upgraded to weather or sensor coverage by conversion.
        snapshot = self.snapshot
        if self.mode == "multi-vut":
            if not all(snapshot.get(k) == profile[k] for k in ("gatewayId", "map", "worldId", "scenarioVersionId")):
                raise ValueError("Native source differs from preflight")
            return
        return compile_existing_scene(snapshot, profile, binding)


_ROLES = {"single-ai": ("ego",), "multi-vut": ("V1", "V2", "V3", "V4"), "hil": ("ego",)}


def compile_scene(mode, run_id, road, traffic=None, traffic_hash=None, *, snapshot=None,
                  hil=None, signal_map_hash=None):
    if mode not in _ROLES or not isinstance(run_id, str) or not run_id:
        raise ValueError("Invalid controller or Run identity")
    if mode == "hil":
        if not isinstance(hil, HilController) or not hil.admits(run_id, signal_map_hash):
            raise ValueError("No verified isolated controller, signal map or safety interlock")
    elif hil is not None or signal_map_hash is not None:
        raise ValueError("An ECU cannot override another controller")
    source = road.get("opendriveSha256") if isinstance(road, dict) else None
    if snapshot is not None:
        if type(snapshot) is not dict or snapshot.get("map") != road:
            raise ValueError("Map differs from the frozen scene")
        if mode == "multi-vut":
            config = snapshot["executionConfig"]
            if (snapshot["mode"] != mode or config["mode"] != mode or config.get("trafficPlan") != traffic
                    or len(config["cloudControl"]["blueprints"]) != len(_ROLES[mode])):
                raise ValueError("VUT configuration differs from the frozen scene")
    if traffic is not None:
        validate_plan(traffic)
        if (not isinstance(source, str) or len(source) != 64 or any(c not in "0123456789abcdef" for c in source)
                or traffic_hash != _hash(traffic)):
            raise ValueError("Unconfirmed map or traffic binding")
    elif traffic_hash is not None:
        raise ValueError("Missing bound traffic plan")
    inputs = {"snapshot": snapshot, "trafficPlan": traffic, "signalMapHash": signal_map_hash}
    return ScenePlan(mode, run_id, _ROLES[mode], source,
                     json.dumps(inputs, allow_nan=False, sort_keys=True, separators=(",", ":")).encode())


class WorldClock:
    """The sole native tick site. One admission per observed frame, including recovery."""
    def __init__(self, world, guard):
        self.world, self.guard = world, guard
        self.uncertain = False
        self.last = None

    def advance(self, frame, seconds):
        if (type(frame) is not int or not 0 <= frame < 2**53 - 1
                or type(seconds) not in (int, float) or not 0 <= seconds < 2**53):
            raise ExecutionError("invalid_clock", "Cannot advance without a valid input frame and simulation time")
        if self.uncertain or self.last is not None and self.last != (frame, seconds):
            raise ExecutionError("foreign_tick", "Previous write unknown or another owner advanced this world")
        self.guard()
        self.uncertain = True
        advanced = self.world.tick()
        snap = self.world.get_snapshot()
        now = snap.timestamp.elapsed_seconds
        if (type(advanced) is not int or type(snap.frame) is not int or advanced != snap.frame
                or advanced != frame + 1 or type(now) not in (int, float) or not math.isfinite(now)
                or abs(now - seconds - .05) > 1e-6):
            raise ExecutionError("invalid_tick_confirmation", "Native tick did not confirm exactly one .05-second step")
        self.last = snap.frame, now
        self.uncertain = False
        return snap

    def configure(self, settings):
        self.guard()
        self.world.apply_settings(settings)


class SimulationRuntime:
    def __init__(self, scene, world, guard, *, carla=None, apply_batch=None, hil=None):
        if scene.mode == "hil":
            if not isinstance(hil, HilController) or not hil.admits(scene.run_id, json.loads(scene.source)["signalMapHash"]):
                raise ValueError("Isolated controller admission failed")
        elif hil is not None:
            raise ValueError("Unexpected controller")
        self._hil = hil
        self.scene, self.world, self.guard = scene, world, guard
        self.clock = WorldClock(world, self.check)
        self.scheduler = ActorScheduler(self.check, carla, apply_batch)
        self.traffic = None
        self.authoring = None
        self.step = 0

    def check(self):
        self.guard()

    def prepare_actors(self, egos, tick):
        if self.traffic or len(egos) != len(self.scene.roles):
            raise ValueError("Controller group differs from the compiled scene")
        if self.scene.traffic is None:
            return {}
        self.check()
        self.traffic = RunTraffic(self.scene.traffic, self.world, egos[0], self.scheduler.carla, self.scene.run_id,
                                  guard=self.check, scheduler=self.scheduler, owned_vuts=egos[1:])
        return {"trafficPreparation": self.traffic.prepare(tick)}

    def dispatch(self, vehicles, *, observation=None):
        # A HIL port receives plain measurements. Only this runtime can bind
        # the returned action to the actor. No physical port is enabled by HTTP.
        if len(vehicles) != len(self.scene.roles) and not (self.scene.mode == "single-ai" and not vehicles):
            raise ValueError("Incomplete controller action group")
        if self._hil is not None:
            actor, override = vehicles[0]
            if override is not None:
                raise ValueError("HIL action override denied")
            self.check()
            action = self._hil.action(observation)
            vehicles = [(actor, self.scheduler.carla.VehicleControl(**action))]
            if self._hil.status()["locked"]:
                self.scheduler.dispatch([(actor, self.scheduler.carla.VehicleControl(throttle=0., brake=1., steer=0.))])
                if self.traffic:
                    self.traffic.emergency_brake()
                raise ExecutionError("hil_locked", "Controller failed, stop submitted without advancing")
        elif observation is not None:
            raise ValueError("Unexpected ECU input")
        actions = (self.authoring.actions(self.world.get_snapshot(), self.step + 1) if self.authoring else
                   self.traffic.before_step(self.step + 1, defer=True) if self.traffic else ())
        self.scheduler.dispatch(vehicles, actions)

    def observe(self, snap):
        self.step += 1
        if self.authoring is not None:
            return {"authoringFrame": self.authoring.observe(snap)}
        return {"trafficFrame": self.traffic.observe(snap, self.step)} if self.traffic else {}

    def cleanup(self, tick):
        if self._hil is not None:
            self._hil.close()
        if self.traffic is None:
            return {}
        return {"trafficCleanup": self.traffic.close(tick)}
