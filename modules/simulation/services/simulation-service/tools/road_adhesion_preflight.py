"""Read-only, wheel-by-wheel OpenDRIVE plan check for the CARLA 1.0 HIL bench.

Exit 1: invalid plan or observation. Exit 2: physically unverified.
This diagnostic never authorizes a Run, modifies a road or sets tire multipliers.
"""
from __future__ import annotations

import argparse
import asyncio
import hashlib
import json
import math
from pathlib import Path
import sys
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

if __package__:
    from . import vehicle_physics_profile as vehicle
else:
    import vehicle_physics_profile as vehicle


class LaneTrial(BaseModel):
    """Station increases with OpenDRIVE s, independently of travel direction."""
    model_config = ConfigDict(extra="forbid", strict=True, allow_inf_nan=False)
    schemaVersion: Literal["aw-hil.road-adhesion-plan/1"]
    mapName: str = Field(min_length=1, max_length=256)
    openDriveSha256: str = Field(pattern=r"^[a-f0-9]{64}$")
    roadId: int = Field(ge=0, lt=2**32)
    sectionId: int = Field(ge=0, lt=2**32)
    laneId: int = Field(ge=-(2**31), lt=2**31)
    startM: float = Field(ge=0)
    splitM: float = Field(gt=0)
    endM: float = Field(gt=0)
    testSide: Literal["lower-s", "higher-s"]
    dryMu: float = Field(ge=.75, le=.85)
    wetMu: float = Field(ge=.45, le=.55)

    def matches(self, waypoint):
        return (waypoint is not None and not waypoint.is_junction and str(waypoint.lane_type) == "Driving"
                and (waypoint.road_id, waypoint.section_id, waypoint.lane_id)
                == (self.roadId, self.sectionId, self.laneId))

    def check_map(self, road_map):
        if (self.mapName != road_map.name
                or hashlib.sha256(road_map.to_opendrive().encode()).hexdigest() != self.openDriveSha256):
            raise ValueError("plan does not match the active map and OpenDRIVE SHA-256")
        if not self.laneId or not self.startM < self.splitM < self.endM:
            raise ValueError("expected two nonempty adjacent half-open lane segments")
        for s in (self.startM, self.splitM, (self.splitM + self.endM) / 2):
            wp = road_map.get_waypoint_xodr(self.roadId, self.laneId, s)
            if not self.matches(wp) or not math.isclose(wp.s, s, abs_tol=1e-5, rel_tol=0):
                raise ValueError("station outside the selected non-junction driving lane")
            lane = wp.get_lane()
            if not lane.s_start <= self.startM < self.endM <= lane.s_start + lane.length:
                raise ValueError("segments must lie inside the same lane section")

    def segment(self, wp):
        if not self.matches(wp) or not self.startM <= wp.s < self.endM:
            return "outside"
        is_test = (wp.s < self.splitM) == (self.testSide == "lower-s")
        return "test" if is_test else "control"

    def targets(self, segment):
        # Null means no change requested, including for the adjacent control.
        return {mode: value if segment == "test" else None
                for mode, value in (("dry", self.dryMu), ("wet", self.wetMu))}


def _projection(plan, wheel, waypoint):
    if waypoint is None or not math.isfinite(waypoint.s):
        raise ValueError("no driving-lane projection at a wheel center")
    segment = plan.segment(waypoint)
    return {"position": wheel["position"], "roadId": waypoint.road_id,
            "sectionId": waypoint.section_id, "laneId": waypoint.lane_id, "sM": waypoint.s,
            "segment": segment, "requestedMu": plan.targets(segment),
            "contactMaterial": None, "longitudinalForceN": None, "normalForceN": None,
            "measuredMu": None}


async def probe(plan, client, gateway, sdk):
    profile = await vehicle.capture(client, gateway)
    source = profile["source"]
    world = client.get_world()
    if str(world.id) != source["worldId"]:
        raise ValueError("world changed before road lookup")
    road_map = world.get_map()
    plan.check_map(road_map)
    projections = []
    for wheel in profile["wheels"]:
        location = sdk.Location(**wheel["centerWorldM"])
        # Never snap an off-lane wheel to a nearby lane.
        waypoint = road_map.get_waypoint(location, False)
        projections.append(_projection(plan, wheel, waypoint))
    trigger = bool(list(world.get_blueprint_library().filter("static.trigger.friction")))
    telemetry = sorted(k for k in dir(sdk.WheelTelemetryData) if not k.startswith("_"))
    final = (await gateway.observe())["session"]
    vehicle._check_session(final)
    current = client.get_world()
    actor = current.get_actor(source["actorId"])
    if (final["gatewayId"] != source["gatewayId"] or final["source"]["worldId"] != source["worldId"]
            or final["source"]["egoId"] != source["actorId"] or str(current.id) != source["worldId"]
            or actor is None or actor.type_id != source["blueprintId"]
            or current.get_settings().synchronous_mode or vehicle._snapshot(current, actor) < source["frameEnd"]):
        raise ValueError("world, ego or clock changed during road lookup")
    vehicle._check_static(profile, vehicle._physics(actor))
    return {
        "schemaVersion": "aw-hil.road-adhesion-preflight/1",
        "status": "blocked", "applied": False, "physicsVerified": False,
        "plan": plan.model_dump(), "vehicleProfile": profile,
        "wheelCenterProjections": projections,
        "sdk": {"frictionTriggerBlueprintPresent": trigger, "wheelTelemetryFields": telemetry},
        "missingEvidence": [
            "segment_material_application_and_restoration",
            "per_wheel_material_and_contact",
            "synchronized_longitudinal_and_normal_forces",
            "independent_friction_measurement_and_adjacent_control",
        ],
    }


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("plan", type=Path)
    parser.add_argument("--out", required=True, type=Path)
    parser.add_argument("--carla-port", type=int, default=2000)
    parser.add_argument("--gateway-port", type=int, default=8001)
    args = parser.parse_args(argv)
    try:
        plan = LaneTrial.model_validate(vehicle._read(args.plan))
        client, gateway, sdk = vehicle.connect_local(args)
        report = asyncio.run(probe(plan, client, gateway, sdk))
        body = json.dumps(report, indent=2, allow_nan=False)
        with args.out.open("x", encoding="utf-8") as output:
            output.write(body + "\n")
        print(json.dumps({k: report[k] for k in ("status", "sdk", "missingEvidence")}))
        return 2
    except (OSError, RuntimeError, ValueError, TypeError, AttributeError, KeyError, OverflowError,
            ImportError, vehicle.EngineGatewayError) as exc:
        print(f"road adhesion: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
