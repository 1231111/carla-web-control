"""Synthetic source fragments test the overlay generator, never the Unreal build."""
import hashlib
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

import sys
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'tools'))
import prepare_chaos_wheels as overlay

ACTOR = """#include <util/ue-header-guard-end.h>
  Super::TickActor(DeltaTime, TickType, ThisTickFunction);
  Super::EndPlay(EndPlayReason);
"""
CALLBACK = """#include "ChaosVehicleManagerAsyncCallback.h"
void FChaosVehicleAsyncInput::Simulate(float DeltaSeconds, float TotalSeconds) const
{
    DoTestPhysics();
}
"""
FRICTION = """#include "ChaosWheeledVehicleMovementComponent.h"
void UChaosWheeledVehicleSimulation::ApplyWheelFrictionForces(float DeltaTime)
{
    if (contact)
        PWheel.Simulate(DeltaTime);
    else
        PWheel.Simulate( DeltaTime );
}
"""


class PrepareTests(unittest.TestCase):
    def setUp(self):
        parent = TemporaryDirectory()
        self.addCleanup(parent.cleanup)
        base = Path(parent.name)
        self.carla = base / "carla"
        self.ue = base / "ue"
        self.out = base / "stage"
        self.version = self.ue / "Engine/Build/Build.version"
        self.version.parent.mkdir(parents=True)
        self.version.write_bytes(b'{"MajorVersion":5,"MinorVersion":8}')
        self.source = self.carla / overlay.ACTOR
        self.source.parent.mkdir(parents=True)
        self.source.write_bytes(ACTOR.replace("\n", "\r\n").encode())
        files = {p: "fixture" for p in overlay.UE_PINS}
        files.update({overlay.ASYNC: CALLBACK, overlay.SIM: FRICTION})
        for key, value in files.items():
            path = self.ue / key
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(value.encode())
        self.pin = {k: hashlib.sha256(v.encode()).hexdigest() for k, v in files.items()}
        for mock in [patch.object(overlay, "_head", return_value=overlay.REVISION),
                     patch.object(overlay, "CARLA_PIN", hashlib.sha256(ACTOR.encode()).hexdigest()),
                     patch.object(overlay, "UE_PINS", self.pin)]:
            mock.start()
            self.addCleanup(mock.stop)

    def test_staged_only_with_both_sources_and_matching_fingerprints(self):
        self.assertEqual(overlay.prepare(self.carla, None, self.out)["status"], "blocked")
        self.assertFalse(self.out.exists())
        self.assertEqual(overlay.prepare(self.carla, self.ue, None)["status"], "source-check-only")
        result = overlay.prepare(self.carla, self.ue, self.out)
        self.assertEqual(result, json.loads((self.out / "manifest.json").read_bytes()))
        self.assertFalse(result["engineBuilt"])
        self.assertFalse(result["physicsVerified"])
        self.assertEqual(len(result["overlaySha256"]), 8)
        for key, digest in result["overlaySha256"].items():
            self.assertEqual(hashlib.sha256((self.out / key).read_bytes()).hexdigest(), digest)
        self.assertIn("AwHil::GameCapture().Tick", (self.out / "carla" / overlay.ACTOR).read_text())
        self.assertIn("AwHil::PhysicsScope AwHilStep", (self.out / "unreal" / overlay.ASYNC).read_text())
        self.assertEqual((self.out / "unreal" / overlay.SIM).read_text().count("::AfterWheel("), 2)
        self.assertEqual(self.source.read_text(), ACTOR)
        self.assertEqual((self.ue / overlay.SIM).read_text(), FRICTION)
        for unsafe in (self.out, self.carla / "overlay", self.ue / "overlay", overlay.SOURCE / "overlay"):
            with self.assertRaises(ValueError):
                overlay.prepare(self.carla, self.ue, unsafe)

    def test_rejects_unknown_source_version_and_tampering(self):
        with patch.object(overlay, "_head", return_value="0"*40), self.assertRaises(ValueError):
            overlay.prepare(self.carla, self.ue, self.out)
        for path in (self.source, self.version, *(self.ue / p for p in self.pin)):
            raw = path.read_bytes()
            path.write_bytes(b"modified")
            with self.subTest(file=path.name), self.assertRaises(ValueError):
                overlay.prepare(self.carla, self.ue, self.out)
            self.assertFalse(self.out.exists())
            path.write_bytes(raw)

    def test_ambiguous_or_missing_hook_fails_closed(self):
        with self.assertRaises(ValueError):
            overlay._actor(ACTOR * 2)
        for text in (CALLBACK * 2, CALLBACK.replace("TotalSeconds", "unknown")):
            with self.assertRaises(ValueError):
                overlay._engine(text, callback=True)
        for text in (FRICTION * 2, FRICTION.replace("DeltaTime", "other", 2),
                     FRICTION.replace("PWheel", "other")):
            with self.assertRaises(ValueError):
                overlay._engine(text, callback=False)
