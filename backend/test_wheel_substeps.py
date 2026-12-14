"""Synthetic fixtures only. These checks never drive a vehicle or certify road grip."""
import contextlib
import hashlib
import io
import json
from pathlib import Path
import struct
import tempfile
import unittest
from unittest.mock import patch

from scripts import verify_wheel_substeps as checks


def _f32(value):
    return struct.unpack("<f", struct.pack("<f", value))[0]


def _capture(count=2, start=30., delta=.01):
    steps = []
    for seq in range(count):
        wheels = [dict(index=idx, contact=True, materialPath="/Game/Tests/Dry.Dry",
                       pointCm=[seq, idx, 0], fxRaw=-345., loadRaw=2300., surfaceFriction=.8,
                       omegaRadS=3., radiusCm=30., groundSpeedCmS=100., slipRatio=-.1)
                  for idx in range(4)]
        steps.append(dict(sequence=seq, startS=_f32(start + seq*delta), dtS=_f32(delta), wheels=wheels))
    return dict(schemaVersion=checks.SCHEMA, captureId="ab"*16, worldId=str(2**63+33),
                actorId=1, stepCount=count, steps=steps)


class WheelSubstepsTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.path = Path(folder.name) / "wheels.json"

    def run_cli(self, data, code, count=2):
        payload = data if isinstance(data, bytes) else json.dumps(data).encode()
        self.path.write_bytes(payload)
        stdout, stderr = io.StringIO(), io.StringIO()
        args = [str(self.path), "--capture-id", "ab"*16, "--world-id", str(2**63+33),
                "--actor-id", "1", "--steps", str(count)]
        with contextlib.redirect_stdout(stdout), contextlib.redirect_stderr(stderr):
            self.assertEqual(checks.main(args), code, stderr.getvalue())
        if code == 1:
            self.assertFalse(stdout.getvalue())
            self.assertTrue(stderr.getvalue())
            return
        self.assertFalse(stderr.getvalue())
        report = json.loads(stdout.getvalue())
        self.assertFalse(report["physicsVerified"])
        self.assertFalse(report["forceUnitsVerified"])
        self.assertEqual(report["sha256"], hashlib.sha256(payload).hexdigest())
        return report

    def test_complete_float32_trace_and_reverse_slip(self):
        data = _capture(100, start=4000.)
        data["steps"][0]["wheels"][1].update(groundSpeedCmS=-100., omegaRadS=-3., slipRatio=.1)
        report = self.run_cli(data, 0, count=100)
        self.assertEqual(report["status"], "complete")
        self.assertEqual(report["startS"], 4000.)
        self.assertAlmostEqual(report["endExclusiveS"], 4001., places=3)
        self.assertEqual(report["wheelSamples"]["complete"], 400)
        self.assertEqual(report["wheelSamples"]["validSlip"], 400)

    def test_marks_low_speed_no_contact_and_absent_evidence(self):
        data = _capture()
        a, b, c, d = data["steps"][0]["wheels"]
        a.update(contact=False, materialPath=None, pointCm=None, slipRatio=None)
        b.update(groundSpeedCmS=0, omegaRadS=0, slipRatio=None)
        c.update(materialPath=None, pointCm=None, loadRaw=0.)
        d.update(slipRatio=None)
        report = self.run_cli(data, 2)
        self.assertEqual(report["status"], "incomplete")
        self.assertEqual(report["wheelSamples"], dict(contact=7, airborne=1, missingMaterial=1,
                         missingPoint=1, nonpositiveLoad=1, lowSpeed=1, missingSlip=1,
                         validSlip=5, complete=4))

    def test_rejects_identity_type_and_count_substitutions(self):
        for field in (dict(schemaVersion="other"), dict(captureId="ab"*15), dict(worldId=2**63+33),
                      dict(worldId="23"), dict(actorId=2), dict(actorId=True), dict(actorId=1.),
                      dict(stepCount=2.), dict(stepCount=1), dict(steps=[]), dict(unknown=True)):
            with self.subTest(field=field):
                self.run_cli({**_capture(), **field}, 1)
        for count in (1, 4097):
            self.run_cli(_capture(), 1, count=count)
        with contextlib.redirect_stderr(io.StringIO()):
            self.assertEqual(checks.main([str(self.path)]), 1)

    def test_step_integrity_and_indistinguishable_clock(self):
        for update in (dict(sequence=True), dict(sequence=0), dict(sequence=2), dict(startS=30.02),
                       dict(startS=30.), dict(dtS=0.), dict(dtS=False), dict(other=1), dict(wheels=[])):
            data = _capture()
            data["steps"][1].update(update)
            with self.subTest(update=update):
                self.run_cli(data, 1)
        self.run_cli(_capture(start=100000.), 1)
        # One clock tick of drift per step is imperceptible locally. The
        # cumulative feasible interval must still reject the skewed series.
        data = _capture(100, start=4000.)
        for i, step in enumerate(data["steps"]):
            step["startS"] += i * 1e-5
        self.run_cli(data, 1, count=100)

    def test_rejects_wheel_mismatch_nonfinite_and_false_slip(self):
        for update in (dict(index=1), dict(index=False), dict(contact=1), dict(contact=False),
                       dict(pointCm=[0, 0, False]), dict(materialPath="Dry"), dict(omegaRadS="3"),
                       dict(radiusCm=0), dict(slipRatio=True), dict(slipRatio=.1), dict(surfaceFriction=-1),
                       dict(groundSpeedCmS=99), dict(fxRaw=float("nan")), dict(loadRaw=float("inf")),
                       dict(measuredMu=.8)):
            data = _capture()
            data["steps"][0]["wheels"][0].update(update)
            with self.subTest(update=update):
                self.run_cli(data, 1)
        data = _capture()
        del data["steps"][0]["wheels"][0]["fxRaw"]
        self.run_cli(data, 1)

    def test_duplicate_keys_truncation_and_size_bound(self):
        payload = json.dumps(_capture()).encode()
        self.run_cli(payload.replace(b'"index": 0', b'"index": 0,"index": 0', 1), 1)
        self.run_cli(payload[:-1], 1)
        self.run_cli(b"\xff", 1)
        with patch.object(checks, "MAX_BYTES", len(payload)-1):
            self.run_cli(payload, 1)
