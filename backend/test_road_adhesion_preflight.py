"""Offline geometry and missing-evidence checks. No engine or tire writes."""
import asyncio
import contextlib
import hashlib
import io
import json
from pathlib import Path
import tempfile
from types import SimpleNamespace as NS
import unittest
from unittest.mock import AsyncMock, patch

from scripts import road_adhesion_preflight as preflight
from test_vehicle_physics_profile import rig


def fixture():
    return dict(schemaVersion="aw-hil.road-adhesion-plan/1",
                mapName="fixture", openDriveSha256=hashlib.sha256(b"lane").hexdigest(),
                roadId=12, sectionId=0, laneId=-1, startM=1., splitM=5., endM=10.,
                testSide="lower-s", dryMu=.8, wetMu=.5)


def waypoint(station, *, road=12, lane=-1, junction=False):
    return NS(road_id=road, section_id=0, lane_id=lane, is_junction=junction,
              s=station, lane_type="Driving", get_lane=lambda: NS(s_start=0., length=12.))


def road_rig():
    r = rig()
    r.actor.get_physics_control.side_effect = [r.physics, r.second, r.second]
    r.world.get_snapshot.side_effect = [*r.snapshots, r.snapshots[-1]]
    r.gateway.observe = AsyncMock(side_effect=[dict(session=s) for s in (r.session, r.tail, r.tail)])
    r.road_map = NS(name="fixture", to_opendrive=lambda: "lane",
                    get_waypoint_xodr=lambda road, lane, s: waypoint(s, road=road, lane=lane),
                    get_waypoint=lambda loc, snap: None if snap else waypoint(7. - loc.x))
    r.world.get_map = lambda: r.road_map
    r.world.get_blueprint_library = lambda: NS(filter=lambda pattern: [pattern])
    r.sdk = NS(Location=NS, WheelTelemetryData=NS(lat_slip=0., long_slip=0., omega=0.))
    return r


class RoadPreflightTests(unittest.TestCase):
    def test_boundaries_reverse_and_adjacent_control_is_unchanged(self):
        for side, left, right in (("lower-s", "test", "control"), ("higher-s", "control", "test")):
            plan = preflight.LaneTrial.model_validate({**fixture(), "testSide": side})
            self.assertEqual([plan.segment(waypoint(s)) for s in (.9, 1., 4.99, 5., 9., 10.)],
                             ["outside", left, left, right, right, "outside"])
            for wp in [None, waypoint(2., lane=1), waypoint(2., road=43), waypoint(2., junction=True)]:
                self.assertEqual(plan.segment(wp), "outside")
            for segment in ("outside", "control"):
                self.assertEqual(plan.targets(segment), {"dry": None, "wet": None})

    def test_scope_and_map_guards(self):
        road_map = road_rig().road_map
        for fields in [dict(openDriveSha256="a"*64), dict(mapName="other"), dict(sectionId=1),
                       dict(laneId=0), dict(splitM=1.), dict(endM=14.), dict(wetMu=.8),
                       dict(dryMu=float("nan")), dict(roadId=True), dict(frictionMultiplier=1)]:
            with self.subTest(fields=fields), self.assertRaises(ValueError):
                preflight.LaneTrial.model_validate({**fixture(), **fields}).check_map(road_map)
        road_map.get_waypoint_xodr = lambda road, lane, s: waypoint(s, junction=True)
        with self.assertRaises(ValueError):
            preflight.LaneTrial.model_validate(fixture()).check_map(road_map)

    def test_boundary_straddle_is_blocked_even_with_trigger_present(self):
        r = road_rig()
        with tempfile.TemporaryDirectory() as directory, contextlib.redirect_stdout(io.StringIO()):
            plan = Path(directory) / "plan.json"
            target = Path(directory) / "observation.json"
            plan.write_text(json.dumps(fixture()), encoding="utf-8")
            with patch.object(preflight.vehicle, "connect_local", return_value=(r.client, r.gateway, r.sdk)):
                code = preflight.main([str(plan), "--out", str(target)])
            self.assertEqual(code, 2)
            observation = json.loads(target.read_bytes())
        self.assertEqual(observation["status"], "blocked")
        self.assertTrue(observation["sdk"]["frictionTriggerBlueprintPresent"])
        self.assertFalse(observation["applied"])
        self.assertFalse(observation["physicsVerified"])
        for i, wheel in enumerate(observation["wheelCenterProjections"]):
            self.assertEqual(wheel["segment"], "test" if i < 2 else "control")
            self.assertEqual(wheel["requestedMu"]["wet"], .5 if i < 2 else None)
            self.assertEqual(wheel["requestedMu"]["dry"], .8 if i < 2 else None)
            for field in ("contactMaterial", "longitudinalForceN", "normalForceN", "measuredMu"):
                self.assertIsNone(wheel[field])

    def test_no_snapping_or_source_substitution(self):
        for offroad in (True, False):
            r = road_rig()
            if offroad:
                r.road_map.get_waypoint = lambda loc, snap: waypoint(3.) if snap else None
            else:
                r.gateway.observe.side_effect = [dict(session=s) for s in (
                    r.session, r.tail, {**r.tail, "gatewayId": "different"})]
            with self.subTest(offroad=offroad), self.assertRaises(ValueError):
                asyncio.run(preflight.probe(preflight.LaneTrial.model_validate(fixture()), r.client, r.gateway, r.sdk))
