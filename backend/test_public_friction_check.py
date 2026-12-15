"""Offline checks for the published surface observations, separate from CARLA trials."""
from contextlib import redirect_stderr, redirect_stdout
from io import StringIO
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from scripts import public_friction_check as friction


class PublicFrictionTests(unittest.TestCase):
    def test_reproduces_report_and_never_grants_acceptance(self):
        stream = StringIO()
        with redirect_stdout(stream):
            self.assertEqual(friction.main([]), 2)
        report = json.loads(stream.getvalue())
        self.assertEqual(report, json.loads((friction.ROOT / "report.json").read_bytes()))
        self.assertIs(report["productionAccepted"], False)
        self.assertEqual(report["verifiedPeakPoints"], 0)
        self.assertEqual(report["status"], "blocked")
        self.assertEqual(report["observations"]["maxIds"], ["07P0103", "28P0201"])
        self.assertEqual(report["observations"]["minIds"], ["23P0109", "23P0203"])
        self.assertAlmostEqual(report["observations"]["meanMu"], .5105176336746302)

    def test_site_gaps_are_explicit_and_ptv_does_not_substitute_for_mu(self):
        data = friction.audit()
        self.assertEqual(data["observedSections"], 44)
        self.assertEqual(data["expectedSites"], 900)
        self.assertEqual(data["observations"]["count"], 879)
        self.assertEqual(data["bySection"]["35"], {"count": 0})
        self.assertEqual(data["bySection"]["21"]["count"], 19)
        self.assertEqual(data["missingIds"], ["21P0209"] + [
            f"35P{side:02}{i:02}" for side in (1, 2) for i in range(1, 11)])
        self.assertEqual(sum(s["count"] for s in data["bySection"].values()), 879)

    def test_exact_decimal_bands_are_descriptive(self):
        bands = friction.audit()["descriptiveBands"]
        expected = {"0.1": (8, 33), "0.3": (16, 140), "0.5": (23, 181),
                    "0.7": (23, 219), "0.8": (5, 63), "0.9": (0, 0)}
        self.assertEqual({k: (v["equal"], v["withinInclusive005"]) for k, v in bands.items()}, expected)

    def test_malformed_coordinates_and_measurements_are_rejected(self):
        for raw in (b"", b"01P0101;0.2\n01P0101;0.3", b"46P0101;1", b"01P0302;0.4",
                    b"01P0211;0.3", b"01P0101;NaN", b"01P0101;-1", b"01P0101;1;3",
                    b"01P0101;Inf", b"01P0101;", b"01P0101,0.3", b"01P0101;\xff"):
            with self.subTest(raw=raw), self.assertRaises(ValueError):
                friction.parse_points(raw)

    def test_missing_or_edited_original_blocks_before_reporting(self):
        with TemporaryDirectory() as tmp:
            folder = Path(tmp)
            with redirect_stderr(StringIO()), redirect_stdout(StringIO()) as out:
                self.assertEqual(friction.main(["--dir", tmp]), 1)
                self.assertEqual(out.getvalue(), "")
            for name in friction.HASHES:
                (folder / name).write_bytes((friction.ROOT / name).read_bytes())
            for name in friction.HASHES:
                original = (folder / name).read_bytes()
                (folder / name).write_bytes(original.replace(b"01P0101", b"01P0102", 1))
                with self.subTest(file=name), self.assertRaisesRegex(ValueError, "digest mismatch"):
                    friction.audit(folder)
                (folder / name).write_bytes(original)
