"""Offline diagnostics on a CC BY 4.0 ReV-StED excerpt and deliberately broken copies."""
import contextlib
import io
import unittest
from unittest.mock import patch

from scripts import public_signal_check as check


class PublicSignalTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.data = check.SAMPLE.read_bytes().replace(b"\r\n", b"\n")

    def test_attributed_signal_facts_are_not_target_qualification(self):
        report = check.analyze(self.data)
        self.assertFalse(report["productionAccepted"])
        self.assertEqual(report["time"]["samples"], 601)
        self.assertEqual(report["time"]["sampleRateHz"], 50)
        self.assertEqual(report["obd"]["positivePressureSamples"], 445)
        self.assertAlmostEqual(report["obd"]["brakePressureAsPublishedKPaMinMax"][1], 8.818182)
        self.assertEqual(report["obd"]["wheelSpeedsKphMinMax"]["VelFL_obd"], [17.25, 51.8])
        channels = report["channelDifferences"]
        self.assertAlmostEqual(channels["insMinusCorrevitCogSideslipDeg"]["rmse"], .268924727)
        self.assertAlmostEqual(channels["insMinusCorrevitCogSideslipDeg"]["bias"], -.050409281)
        self.assertAlmostEqual(channels["obdMinusHorizontalImuYawDegPerS"]["rmse"], .78952059)
        for diff in report["formulaChecks"].values():
            self.assertEqual(diff["maxAbs"], 0.0)

    def test_exact_result_and_windows_checkout(self):
        self.assertEqual(check.analyze(self.data), check.analyze(self.data.replace(b"\n", b"\r\n")))
        with contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(check.main(["--check"]), 0)

    def test_detached_or_forged_samples(self):
        header, first, second, rest = self.data.split(b"\n", 3)
        for invalid in (
            header.replace(b"SW_pos_obd", b"Yawrate_obd"),
            self.data.replace(b",0.0,", b",nan,", 1),
            self.data.replace(b",0.0,", b",inf,", 1),
            self.data.replace(b",0.0,", b",,", 1),
            self.data.replace(b",0.0,", b",0.0,0.0,", 1),
            self.data.replace(b",0.0,", b",1.0,", 1),
            self.data.rsplit(b"\n", 2)[0],
            b"\n".join((header, first, first, rest)),
            b"\n".join((header, first, rest)),
            b"\n".join((header, second, first, rest)),
        ):
            with self.subTest(prefix=invalid[:35]), self.assertRaises(ValueError):
                check.analyze(invalid)

    def test_cli_rejects_different_source_or_report(self):
        with contextlib.redirect_stderr(io.StringIO()):
            self.assertEqual(check.main(["--source", str(check.SAMPLE)]), 1)
            with patch.object(check, "SOURCE_BYTES", check.SAMPLE.stat().st_size):
                self.assertEqual(check.main(["--source", str(check.SAMPLE)]), 1)
            with patch.object(check, "RESULT", check.SAMPLE):
                self.assertEqual(check.main(["--check"]), 1)

    def test_original_extraction_reorders_columns_without_rewriting_values(self):
        import hashlib
        from pathlib import Path
        from tempfile import TemporaryDirectory

        rows = [line.split(b",") for line in self.data.splitlines()]
        with TemporaryDirectory() as tmp:
            source = Path(tmp) / "synthetic.csv"
            source.write_bytes(b"\r\n".join(b"extra," + b",".join(reversed(row))
                                             for row in rows))
            with patch.multiple(check, SOURCE_BYTES=source.stat().st_size, START=0, STOP=601,
                                SOURCE_SHA256=hashlib.sha256(source.read_bytes()).hexdigest()):
                self.assertEqual(check.extract(source), self.data)


if __name__ == "__main__":
    unittest.main()
