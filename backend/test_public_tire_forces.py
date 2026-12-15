"""Read the published single tire record without promoting settings to measurements."""
from contextlib import redirect_stderr, redirect_stdout
from io import StringIO
import json
import math
from pathlib import Path
import struct
from tempfile import TemporaryDirectory
import unittest
import zlib

from scripts import public_tire_forces as tire


class PublicTireTests(unittest.TestCase):
    def test_original_channels_and_clock(self):
        result = tire.audit()
        self.assertEqual(result["samples"], 20604)
        self.assertAlmostEqual(result["timeRaw"]["minStep"], .00625)
        self.assertAlmostEqual(result["timeRaw"]["maxStep"], .00625)
        self.assertIsNone(result["timeRaw"]["confirmedUnit"])
        channels = result["forceChannels"]
        self.assertEqual(channels["WhlLongFrc"]["minRaw"], -2303.865)
        self.assertAlmostEqual(channels["WhlLongFrcFilt"]["minRaw"], -2173.7816506455983)
        self.assertEqual(channels["WhlVertFrc"]["maxRaw"], 5099.83)
        self.assertAlmostEqual(channels["WhlVertFrcFilt"]["meanRaw"], 4919.284871026236)
        self.assertTrue(all(c["confirmedUnit"] is None for c in channels.values()))

    def test_discrepant_names_and_matrix_settings_stay_separate(self):
        result = tire.audit()
        settings = result["matrixSettingsOnly"]
        self.assertEqual(settings["filename"], "P_0_1_2_3_1p5_5000_EVE_1")
        self.assertEqual(result["matName"], "P_0_1_2_3_1p5_5000_EVE2_1")
        self.assertIs(result["nameMatch"], False)
        self.assertEqual(settings["nominalLoadKN"], 5.)
        self.assertEqual(settings["requestedSlipPercent"], [0., 1., 2., 3.])
        self.assertIsNone(result["measuredSlip"])
        self.assertIsNone(result["peakMu"])

    def test_damaged_mat_or_nonfinite_sample_is_rejected(self):
        data = (tire.ROOT / "1.mat").read_bytes()
        payload = zlib.decompress(data[136:])
        for damaged in (data[:85], data[:-1], data + b"x", data[:136] + bytes(len(data) - 136)):
            with self.assertRaises(ValueError):
                tire.parse_mat(damaged)
        for old, new in ((b"WhlVertFrc", b"WhlLongFrc"),
                         (struct.pack("<d", -2303.865), struct.pack("<d", math.nan))):
            altered = zlib.compress(payload.replace(old, new, 1))
            with self.assertRaises(ValueError):
                tire.parse_mat(data[:132] + struct.pack("<I", len(altered)) + altered)

    def test_mismatched_evidence_has_no_report(self):
        with TemporaryDirectory() as tmp:
            for name in tire.HASHES:
                (Path(tmp) / name).write_bytes((tire.ROOT / name).read_bytes())
            (Path(tmp) / "Test_matrix.xlsx").write_bytes(b"modified")
            with redirect_stdout(StringIO()) as out, redirect_stderr(StringIO()) as err:
                self.assertEqual(tire.main(["--dir", tmp]), 1)
            self.assertEqual(out.getvalue(), "")
            self.assertIn("digest mismatch", err.getvalue())

    def test_matches_checked_in_report_without_approval(self):
        with redirect_stdout(StringIO()) as out:
            self.assertEqual(tire.main([]), 2)
        result = json.loads(out.getvalue())
        self.assertEqual(result, json.loads((tire.ROOT / "report.json").read_bytes()))
        self.assertIs(result["productionAccepted"], False)
        self.assertEqual(result["status"], "blocked")
