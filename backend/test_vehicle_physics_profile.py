"""Isolated fixtures for the read-only CLI, never used as vehicle evidence."""
import asyncio
import contextlib
from copy import deepcopy
import io
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace as NS
import unittest
from unittest.mock import AsyncMock, Mock, patch

from scripts import vehicle_physics_profile as cli


def rig():
    session = dict(engine="carla", connected=True, gatewayId="00000000-0000-4000-a000-000000000001",
                   source=dict(worldId="123", egoId=2, cameraId=3),
                   clock=dict(frame=26, ageMs=4, simulationTime=2.5))
    tail = deepcopy(session)
    gateway = NS(observe=AsyncMock(side_effect=[dict(session=session), dict(session=tail)]))
    wheels = [NS(wheel_index=i, location=NS(x=3. if i < 2 else 0., y=-.8 if i % 2 == 0 else .8, z=.3),
                 wheel_radius=32, wheel_width=20, friction_force_multiplier=2.,
                 max_brake_torque=1800, max_hand_brake_torque=1500, max_steer_angle=30 if i < 2 else 0,
                 affected_by_steering=i < 2, affected_by_brake=True, affected_by_handbrake=i >= 2,
                 abs_enabled=True, traction_control_enabled=False) for i in range(4)]
    physics = NS(mass=1400., center_of_mass=NS(x=0., y=0., z=.1), wheels=wheels)
    second = deepcopy(physics)
    actor = NS(id=2, type_id="vehicle.test.sedan", get_physics_control=Mock(side_effect=[physics, second]))
    speed = NS(x=0., y=0., z=0.)
    snapshots = [NS(frame=f, find=lambda i: NS(get_velocity=lambda: speed) if i == 2 else None)
                 for f in (27, 28)]
    settings = NS(synchronous_mode=False)
    world = NS(id=123, get_actor=lambda i: actor if i == 2 else None, get_settings=lambda: settings,
               get_snapshot=Mock(side_effect=snapshots))
    client = NS(get_client_version=lambda: "1.0", get_server_version=lambda: "1.0", get_world=lambda: world)
    return NS(**locals())


def collect(test):
    return asyncio.run(cli.capture(test.client, test.gateway))


class CaptureTests(unittest.TestCase):
    def test_getters_only_and_unit_conversion(self):
        test = rig()
        profile = collect(test)
        self.assertEqual(test.actor.get_physics_control.call_count, 2)
        self.assertEqual(test.gateway.observe.await_count, 2)
        self.assertEqual(profile["wheelbaseM"], 3.)
        self.assertEqual(profile["source"]["frameStart"], 27)
        self.assertEqual(profile["source"]["frameEnd"], 28)
        self.assertIsNone(profile["centerOfMassM"])
        self.assertEqual(profile["wheels"][0]["radiusM"], .32)
        self.assertEqual(profile["wheels"][0]["widthM"], .20)
        self.assertEqual(cli.resource_package(profile)["resource"]["config"]["model"], "carla-vehicle")

    def test_no_evidence_on_source_or_control_change(self):
        for change in [
            lambda r: setattr(r.client, "get_client_version", lambda: "0.9.16"),
            lambda r: setattr(r.client, "get_server_version", lambda: "0.9.16"),
            lambda r: r.tail.update(connected=False),
            lambda r: r.tail.update(gatewayId="changed"),
            lambda r: r.session["source"].update(worldId="124"),
            lambda r: r.tail["source"].update(egoId=3),
            lambda r: r.tail["clock"].update(frame=25),
            lambda r: r.session["clock"].update(ageMs=1001),
            lambda r: r.tail["clock"].update(simulationTime=None),
            lambda r: setattr(r.settings, "synchronous_mode", True),
            lambda r: setattr(r.speed, "x", .02),
            lambda r: setattr(r.snapshots[1], "frame", 21),
            lambda r: setattr(r.second, "mass", 1500.),
            lambda r: setattr(r.second.wheels[0], "wheel_index", 1),
            lambda r: setattr(r.second.wheels[0], "max_brake_torque", 1500),
            lambda r: setattr(r.second.wheels[0].location, "x", 3.01),
            lambda r: r.second.wheels.pop(),
            lambda r: [setattr(w.location, "x", 0) for w in r.wheels],
        ]:
            test = rig()
            change(test)
            with self.subTest(case=change.__code__.co_firstlineno), self.assertRaises(ValueError):
                collect(test)

    def test_missing_sdk_fields_or_wrong_package_fail_without_output(self):
        with TemporaryDirectory() as tmp, contextlib.redirect_stderr(io.StringIO()):
            output = Path(tmp) / "capture.json"
            args = ["capture", "--out", str(output)]
            with patch.object(cli.metadata, "version", return_value="0.9.16"):
                self.assertEqual(cli.main(args), 1)
            test = rig()
            del test.wheels[0].affected_by_steering
            with patch.object(cli, "_live", side_effect=lambda _: collect(test)):
                self.assertEqual(cli.main(args), 1)
            self.assertFalse(output.exists())

    def test_reference_binds_document_and_rejects_overwrite(self):
        with TemporaryDirectory() as tmp, contextlib.redirect_stderr(io.StringIO()), contextlib.redirect_stdout(io.StringIO()):
            doc, raw, output = [Path(tmp) / name for name in ("test.txt", "input.json", "output.json")]
            profile = collect(rig())
            del profile["sha256"]
            profile.update(centerOfMassSettingM=None, centerOfMassM=dict(x=1.5, y=0, z=.5),
                           source=dict(kind="reference", blueprintId="vehicle.test.sedan", documentId="test",
                                       vehicleVersion="test", loadCase="test", frontAxleLoadKg=700, rearAxleLoadKg=700,
                                       tireSpec="test", tirePressureKPa=225, tireTemperatureC=20, escEnabled=True,
                                       driveCalibrationId="test", brakeSystem="test", steeringSystem="test"))
            for wheel in profile["wheels"]:
                wheel.update(wheelIndex=None, centerWorldM=None, frictionMultiplier=None)
            raw.write_text(json.dumps(profile), encoding="utf-8")
            doc.write_bytes(b"test only")
            args = ["reference", str(raw), "--document", str(doc), "--out", str(output)]
            self.assertEqual(cli.main(args), 0)
            original = output.read_bytes()
            self.assertEqual(cli.main(args), 1)
            self.assertEqual(output.read_bytes(), original)
            check = ["verify", str(output), "--document", str(doc)]
            self.assertEqual(cli.main(check), 0)
            signed = cli.verify(output)
            doc.write_bytes(b"modified")
            self.assertEqual(cli.main(check), 1)
            profile["source"]["documentSha256"] = signed["source"]["documentSha256"]
            raw.write_text(json.dumps(profile), encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "sha256"):
                cli.reference(raw, doc)
            raw.write_text('{"source": {}, "source": {}}', encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "duplicate"):
                cli.reference(raw, doc)
