"""A single CARLA 1.0 mass change, scoped to an already owned native actor.

The provider owns the mutation ticket, world settings and phase. Only the
provider advances a braked preparation frame. A settings readback leaves
vehicle calibration and road-force validation outstanding.
"""
from __future__ import annotations

import math
import re

from .execution_kernel import ExecutionError, ExecutionNotApplied
from .native_scene import NATIVE_SCHEMA, _hash


_MODELS = {"tesla-model3": "vehicle.tesla.model3", "nissan-patrol": "vehicle.nissan.patrol"}


def _matches(observed, expected):
    # CARLA stores mass as a single-precision scalar.
    return (type(observed) in (int, float) and 0 < observed < 2**53
            and math.isclose(observed, expected, rel_tol=1e-6))


def prepare_mass(binding, payload, ego):
    if "dynamicsResourceHash" not in binding and "dynamicsResource" not in payload:
        return None
    row = payload.get("dynamicsResource")
    snapshot = payload["snapshot"]
    try:
        config = row["value"]
        target = config["nativePhysics"]
        blueprint = _MODELS[config["model"]]
        mass = target["massKg"]
        source = target["source"]
        if (payload.get("dynamicsPreparation") != "owned-braked-frames/v1"
                or set(row) != {"kind", "id", "version", "sha256", "value"} or row["kind"] != "vehicle"
                or type(row["id"]) is not str or not row["id"].strip() or len(row["id"]) > 128
                or type(row["version"]) is not int or row["version"] < 1
                or type(binding["dynamicsResourceHash"]) is not str or _hash(row) != binding["dynamicsResourceHash"]
                or _hash(config) != row["sha256"] or set(config) != {"model", "nativePhysics"}
                or set(target) != {"schemaVersion", "blueprintId", "massKg", "source"}
                or target["schemaVersion"] != "aw-hil.native-mass/1"
                or type(mass) not in (int, float) or not 0 < mass <= 10000
                or type(source) is not str or not source.strip() or not re.fullmatch(r"[^\x00-\x1f\x7f]{1,160}", source)
                or snapshot["schemaVersion"] != NATIVE_SCHEMA or not snapshot["map"]["opendriveSha256"]
                or target["blueprintId"] != blueprint or snapshot["ego"]["typeId"] != blueprint
                or ego.type_id != blueprint or not callable(getattr(ego, "apply_physics_control", None))):
            raise ValueError
        return NativeMass(row, snapshot["ego"]["physics"]["massKg"], mass, blueprint)
    except (KeyError, AttributeError, TypeError, ValueError) as exc:
        raise ExecutionNotApplied("invalid_dynamics_resource", "A matching native mass resource and actor are required") from exc


class NativeMass:
    def __init__(self, row, before, target, blueprint):
        self.before, self.target, self.blueprint = before, target, blueprint
        self.resource = {"resourceId": row["id"], "resourceVersion": row["version"],
                         "resourceSha256": row["sha256"], "blueprintId": blueprint}
        self.drift = self.attempted = False
        self.original = None
        self.frames = []

    def _receipt(self, state, observed):
        return {**self.resource, "beforeMassKg": self.before, "targetMassKg": self.target,
                "readbackMassKg": observed, "state": state, "driftDetected": self.drift,
                "preparationFrames": list(self.frames)}

    def _confirm(self, ego, expected, guard, advance):
        # Each dedicated frame is explicitly requested by the resource
        # preparation policy. No business frame is confirmed here.
        consecutive = 0
        for _ in range(4):
            if self.attempted:
                frame, sim = advance()
            observed = ego.get_physics_control().mass
            if self.attempted:
                self.frames.append({"frame": frame, "simulationTime": sim, "readbackMassKg": observed})
            consecutive = consecutive + 1 if _matches(observed, expected) else 0
            if consecutive == 2:
                guard()
                return observed
        raise ExecutionError("dynamics_readback_failed", "Two consistent mass readings were not available")

    def apply(self, ego, guard, advance):
        self.original = ego.get_physics_control()
        candidate = ego.get_physics_control()
        if (candidate is self.original or not _matches(self.original.mass, self.before)
                or not _matches(candidate.mass, self.before)):
            raise ExecutionError("dynamics_baseline_changed", "Native mass differs from the captured baseline")
        self.before = self.original.mass
        candidate.mass = self.target
        if not _matches(candidate.mass, self.target) or not _matches(self.original.mass, self.before):
            raise ExecutionError("dynamics_encoding_failed", "A separate native control could not encode mass")
        guard()
        self.attempted = True
        ego.apply_physics_control(candidate)
        return self._receipt("applied", self._confirm(ego, self.target, guard, advance))

    def verify(self, ego):
        # A failed readback also latches the failure. Only stop may restore.
        try:
            if self.drift or ego.type_id != self.blueprint or not _matches(ego.get_physics_control().mass, self.target):
                raise ValueError
        except Exception as error:
            self.drift = True
            raise ExecutionNotApplied("dynamics_drift", "Vehicle mass drift or unavailable readback. Stop the Run") from error

    def restore(self, ego, guard, advance, *, rollback=False):
        if not rollback:
            self.frames.clear()
            try:
                self.verify(ego)
            except ExecutionNotApplied:
                pass  # Drift must not prevent a guarded restore.
        if self.attempted:
            guard()
            if ego.type_id != self.blueprint or not _matches(self.original.mass, self.before):
                raise ExecutionError("dynamics_restore_unconfirmed", "Native actor or original settings changed")
            ego.apply_physics_control(self.original)
        observed = self._confirm(ego, self.before, guard, advance)
        return self._receipt("rolled-back" if rollback else "restored", observed)
