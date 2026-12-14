"""Synthetic local files for the external simulation audit. No live service."""
from contextlib import redirect_stderr, redirect_stdout
from copy import deepcopy
from io import StringIO
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from scripts import dynamics_capture as capture, dynamics_reference as original
from scripts import vehicle_dynamics as bench


class CaptureTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.folder = Path(tmp.name)
        self.path = self.folder / "batch.json"
        self.settings = {"maneuvers": ["acceleration"], "speedsKph": [20], "repeats": 3}
        self.plan = bench.make_plan(self.settings)
        self.frozen = bench.digest(bench.encoded(self.plan))
        binding = {k: self.plan[k] for k in original._BINDING}
        manifest = dict(**binding, schemaVersion=original.MANIFEST, frozenSha256=self.frozen, records=[])
        self.doc = dict(**binding, schemaVersion=capture.CAPTURE, frozenSha256=self.frozen,
                        source="external-simulation", batchId="ab"*16, worldId=str(2**64-1), records=[])
        # Omit r2 deliberately to exercise ordered subsets and holdout pairing.
        for case in self.plan["cases"][::2]:
            n = case["repeat"]
            day = f"2026-01-0{n}"
            ref = dict(**binding, schemaVersion=original.MEASUREMENT, caseId=case["id"], repeat=n,
                       split=case["split"], captureId=f"toy-{n}", date=day, roadSegmentId=f"road-{n}",
                       triggerUtc=day + "T00:00:00Z", uncertainty={"speedRmseMps": .01, "accelRmseMps2": .01},
                       samples=[], commands=[])
            samples = []
            first = n * 100
            for i in range(101):
                t = i / 100
                value = dict(tS=t, speedMps=t * 5.6, accelMps2=5.6, distanceM=2.8*t*t,
                             yawRateDegS=n * .001, lateralAccelMps2=0., brakePressureKPa=None,
                             roadWheelDeg=None, sideslipDeg=None)
                command = dict(tS=t, throttle=.2 + .1*t, brake=0., steer=0.)
                ref["samples"].append(value)
                ref["commands"].append(command)
                if i % 5 == 0:
                    frame = first + i//5
                    row = dict(value, frame=frame, simulationS=frame/20, accelMps2=5.61)
                    if i < 100:
                        row.update(requestedThrottle=command["throttle"], requestedBrake=0.,
                                   requestedSteer=0., commandConfirmedFrame=frame+1)
                    samples.append(row)
            name = case["id"] + ".json"
            sha = bench.write(self.folder / name, bench.encoded(ref))
            manifest["records"].append(dict(caseId=case["id"], file=name, sha256=sha))
            self.doc["records"].append(dict(caseId=case["id"], referenceSha256=sha, actorId=n,
                                            triggerFrame=first, samples=samples))
        path = self.folder / "manifest.json"
        bench.write(path, bench.encoded(manifest))
        self.refs = original.load_references(path, self.plan["cases"], binding["blueprintId"],
                                             binding["loadCase"], binding["surface"], self.frozen)

    def load(self, doc=None, *, raw=None, **options):
        raw = raw if raw is not None else bench.encoded(self.doc if doc is None else doc)
        self.path.write_bytes(raw)
        args = dict(path=self.path, sha256=bench.digest(raw), plan=self.plan, frozen=self.frozen, refs=self.refs)
        return capture.load_capture(**{**args, **options})

    def test_ordered_subset_pairs_are_auditable_and_never_signed(self):
        entries = self.load()
        self.assertEqual([e["case"] for e in entries], self.plan["cases"][::2])
        for entry in entries:
            self.assertEqual(entry["captureSha256"], bench.digest(self.path.read_bytes()))
            self.assertEqual(entry["worldId"], str(2**64-1))
            self.assertTrue(entry["eventComplete"])
            self.assertEqual(entry["samples"][1]["sourceCommandTimeS"], .05)
            self.assertNotIn("sourceCommandTimeS", entry["samples"][-1])
            self.assertIsNone(entry["samples"][0]["roadWheelDeg"])
            bench.finish_case(entry, self.refs[entry["case"]["id"]])
            self.assertAlmostEqual(entry["evaluation"]["metrics"]["accelRmseMps2"]["value"], .01)
            self.assertEqual(entry["evaluation"]["status"], "blocked")
            self.assertFalse(entry["productionAccepted"])
            self.assertIn("外部台架", entry["reasons"][0])

    def test_compare_cli_reports_missing_ids_and_detects_file_tampering(self):
        config = self.folder / "settings.json"
        bench.write(config, bench.encoded(self.settings))
        sha = bench.write(self.path, bench.encoded(self.doc))
        args = ["compare", "--config", str(config), "--frozen-sha256", self.frozen,
                "--capture", str(self.path), "--capture-sha256", sha,
                "--references", str(self.folder / "manifest.json")]
        out = self.folder / "result"
        stdout = StringIO()
        with redirect_stdout(stdout), patch.object(bench.native, "isolated") as live:
            self.assertEqual(bench.main([*args, "--out", str(out)]), 2)
            live.assert_not_called()
        summary = json.loads(stdout.getvalue())
        report = json.loads((out / "report.json").read_bytes())
        self.assertFalse(report["productionAccepted"])
        self.assertEqual(report["status"], "blocked")
        self.assertEqual(report["completed"], 2)
        self.assertEqual(report["unattempted"], [self.plan["cases"][1]["id"]])
        self.assertEqual(report["counts"]["numericStatus"]["pass"], 2)
        self.assertEqual(report["counts"]["status"]["blocked"], 2)
        for row in report["cases"]:
            self.assertEqual(row["evaluation"]["numericStatus"], "pass")
            self.assertEqual(row["evaluation"]["status"], "blocked")
            self.assertEqual(row["captureSha256"], sha)
        verify = ["verify", "--dir", str(out), "--manifest-sha256", summary["manifestSha256"]]
        with redirect_stdout(StringIO()), redirect_stderr(StringIO()):
            self.assertEqual(bench.main(verify), 0)
            (out / "traces.csv").write_bytes(b"altered")
            self.assertEqual(bench.main(verify), 1)
            self.path.write_bytes(self.path.read_bytes() + b"\n")
            invalid = self.folder / "rejected"
            self.assertEqual(bench.main([*args, "--out", str(invalid)]), 1)
        rejected = json.loads((invalid / "report.json").read_bytes())
        self.assertEqual(rejected["status"], "fail")
        self.assertIn("SHA-256", rejected["error"])
        self.assertEqual(rejected["cases"], [])
        self.assertFalse(rejected["productionAccepted"])

    def test_file_hash_size_and_strict_json(self):
        for sha in (None, "Z"*64, "0"*64):
            with self.subTest(sha=sha), self.assertRaises(ValueError):
                self.load(sha256=sha)
        for raw in (b'{"x":0,"x":1}', b'{"x":NaN}', b'{"x":1e999}', b''):
            with self.subTest(raw=raw), self.assertRaises(ValueError):
                self.load(raw=raw)
        with patch.object(capture, "_MAX", 1), self.assertRaises(ValueError):
            self.load()

    def test_binding_and_declared_source(self):
        for key, value in (("batchId", "x"*32), ("worldId", "00"), ("worldId", 42),
                           ("worldId", str(2**64)), ("source", "carla-native"), ("productionAccepted", True),
                           ("frozenSha256", "a"*64), ("loadCase", "other"), ("surface", "wet"),
                           ("blueprintId", "unknown"), ("schemaVersion", original.MEASUREMENT)):
            with self.subTest(key=key, value=value), self.assertRaises(ValueError):
                self.load({**self.doc, key: value})
        with self.assertRaisesRegex(ValueError, "frozen plan"):
            self.load(plan=dict(self.plan, profile={}))
        with self.assertRaisesRegex(ValueError, "unpaired"):
            self.load(refs={})
        for key, value in (("caseId", "other"), ("split", "calibration"), ("surface", "wet"),
                           ("manifestSha256", "c"*64), ("frozenSha256", "d"*64)):
            refs = deepcopy(self.refs)
            refs[self.doc["records"][-1]["caseId"]][key] = value
            with self.subTest(key=key), self.assertRaises(ValueError):
                self.load(refs=refs)

    def test_no_record_reuse_or_mixing(self):
        records = self.doc["records"]
        for rows in ([], records[::-1], [records[0]]*2):
            with self.assertRaises(ValueError):
                self.load(dict(self.doc, records=rows))
        for key, value in (("actorId", 1), ("actorId", True), ("actorId", 2**32), ("caseId", "absent"),
                           ("triggerFrame", False), ("referenceSha256", records[0]["referenceSha256"])):
            with self.subTest(key=key), self.assertRaises(ValueError):
                self.load(dict(self.doc, records=[records[0], {**records[-1], key: value}]))
        doc = deepcopy(self.doc)
        for row in doc["records"][-1]["samples"]:
            row["yawRateDegS"] = .001
        with self.assertRaisesRegex(ValueError, "duplicate simulation"):
            self.load(doc)
        doc = deepcopy(self.doc)
        for row in doc["records"][0]["samples"]:
            row["accelMps2"] = 5.6
        with self.assertRaisesRegex(ValueError, "copy of the reference"):
            self.load(doc)

    def test_time_distance_and_channel_guards(self):
        for key, value in (("frame", 104), ("simulationS", 5.09), ("tS", .051), ("accelMps2", True),
                           ("brakePressureKPa", -1), ("distanceM", 4.), ("yawRateDegS", None),
                           ("speedMps", -1), ("sideslipDeg", 181), ("roadWheelDeg", -199),
                           ("modelPressureKPa", 2), ("originSlipDeg", 1), ("commandConfirmedFrame", 101),
                           ("requestedBrake", False), ("requestedThrottle", .2), ("requestedThrottle", .206)):
            doc = deepcopy(self.doc)
            doc["records"][0]["samples"][1][key] = value
            with self.subTest(key=key), self.assertRaises(ValueError):
                self.load(doc)
        doc = deepcopy(self.doc)
        for row in doc["records"][-1]["samples"]:
            row["simulationS"] -= 1.
        with self.assertRaisesRegex(ValueError, "world clock"):
            self.load(doc)

    def test_complete_event_required_with_no_padding(self):
        for index, speed in ((0, .2), (19, 5.7), (20, 5.4)):
            doc = deepcopy(self.doc)
            doc["records"][0]["samples"][index]["speedMps"] = speed
            with self.subTest(index=index), self.assertRaises(ValueError):
                self.load(doc)
        for index in (1, 20):
            doc = deepcopy(self.doc)
            doc["records"][0]["samples"].pop(index)
            with self.subTest(index=index), self.assertRaises(ValueError):
                self.load(doc)

    def test_only_most_recent_past_request_is_allowed(self):
        refs = deepcopy(self.refs)
        ref = refs[self.doc["records"][0]["caseId"]]
        commands = ref["commands"]
        commands.insert(5, dict(commands[4], tS=.049, throttle=.33))
        commands[6]["tS"] = .051
        ref["samples"].insert(5, dict(ref["samples"][4], tS=.049))
        ref["samples"][6]["tS"] = .051
        with self.assertRaisesRegex(ValueError, "latest measured"):
            self.load(refs=refs)
        self.doc["records"][0]["samples"][1]["requestedThrottle"] = .33
        self.assertEqual(self.load(refs=refs)[0]["samples"][1]["sourceCommandTimeS"], .049)
        commands.pop()
        ref["samples"].pop()
        with self.assertRaisesRegex(ValueError, "coverage"):
            self.load(refs=refs)
