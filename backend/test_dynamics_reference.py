"""Synthetic local measurements exercise the evidence loader without CARLA."""
from copy import deepcopy
import hashlib
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from scripts import dynamics_reference as loader


FROZEN = "abcde012" * 8
VEHICLE = {"blueprintId": "vehicle.test.fixture", "loadCase": "test", "surface": "dry"}


def _case(i, kind="coast"):
    return {"id": f"{kind}.{i}", "repeat": i, "maneuver": kind, "direction": 1}


def _measurement(case):
    i = case["repeat"]
    day = "2026-01-01" if i <= 2 else "2026-01-02"
    record = {**VEHICLE, "schemaVersion": loader.MEASUREMENT, "caseId": case["id"], "repeat": i,
              "split": "calibration" if i <= 2 else "holdout", "captureId": f"fixture-{i}",
              "date": day, "roadSegmentId": f"segment-{day}", "triggerUtc": f"{day}T10:00:0{i}Z",
              "uncertainty": {"speedRmseMps": .01}, "samples": [], "commands": []}
    for n in range(21):
        t = n * .01
        record["samples"].append(dict(
            tS=t, speedMps=20/3.6 - t, accelMps2=-1., distanceM=(20/3.6 - t/2)*t,
            yawRateDegS=i * .0001, sideslipDeg=None, roadWheelDeg=None, brakePressureKPa=None,
            lateralAccelMps2=0., wheelSpeeds=[1., 1., 1., 1.]))
        record["commands"].append(dict(tS=t, throttle=0., brake=0., steer=0.))
    return record


class DynamicsReferenceTests(unittest.TestCase):
    def setUp(self):
        work = tempfile.TemporaryDirectory()
        self.addCleanup(work.cleanup)
        self.path = Path(work.name) / "manifest.json"
        self.plan = [_case(i) for i in range(1, 6)]

    def write(self, *items):
        manifest = {**VEHICLE, "schemaVersion": loader.MANIFEST, "frozenSha256": FROZEN, "records": []}
        for i, item in enumerate(items):
            filename = f"测量-{i}.json"
            raw = json.dumps(item).encode()
            (self.path.parent / filename).write_bytes(raw)
            manifest["records"].append({"caseId": item["caseId"], "file": filename,
                                        "sha256": hashlib.sha256(raw).hexdigest()})
        self.path.write_bytes(json.dumps(manifest).encode())
        return manifest

    def read(self, **options):
        fields = dict(path=self.path, cases=self.plan, blueprint=VEHICLE["blueprintId"],
                      load_case=VEHICLE["loadCase"], surface=VEHICLE["surface"], frozen_sha256=FROZEN)
        return loader.load_references(**{**fields, **options})

    def test_evidence_binding_and_projection(self):
        records = [_measurement(case) for case in self.plan]
        manifest = self.write(*records)
        results = self.read()
        self.assertEqual(len(results), 5)
        self.assertEqual(results["coast.2"]["split"], "calibration")
        self.assertEqual(results["coast.3"]["split"], "holdout")
        self.assertEqual(results["coast.4"]["sha256"], manifest["records"][3]["sha256"])
        self.assertEqual(results["coast.1"]["manifestSha256"], hashlib.sha256(self.path.read_bytes()).hexdigest())
        self.assertNotIn("wheelSpeeds", results["coast.1"]["samples"][0])
        self.assertIsNone(results["coast.1"]["samples"][0]["roadWheelDeg"])
        self.write(records[2])
        self.assertEqual(set(self.read()), {"coast.3"})

    def test_file_bytes_and_frozen_binding(self):
        manifest = self.write(_measurement(self.plan[0]))
        for changes in ({"surface": "wet"}, {"load_case": "unknown"}, {"blueprint": "other"},
                        {"frozen_sha256": "c"*64}, {"cases": self.plan[1:]}, {"cases": self.plan*2}):
            with self.subTest(changes=changes), self.assertRaises(ValueError):
                self.read(**changes)
        source = self.path.parent / manifest["records"][0]["file"]
        source.write_bytes(source.read_bytes() + b"\n")
        with self.assertRaisesRegex(ValueError, "SHA-256"):
            self.read()

    def test_forbids_relabeling_or_reusing_traces(self):
        calibration = _measurement(self.plan[0])
        holdout = _measurement(self.plan[2])
        for fields in (
                dict(roadSegmentId=calibration["roadSegmentId"].upper()),
                dict(date=calibration["date"], triggerUtc=calibration["date"] + "T14:00:00Z"),
                dict(captureId=calibration["captureId"].upper()),
                dict(split="calibration"), dict(repeat=True), dict(repeat=1),
                dict(caseId=calibration["caseId"]), dict(surface="wet"),
                dict(triggerUtc=holdout["triggerUtc"].rstrip("Z")),
                dict(date="2026-01-04"), dict(triggerUtc="2026-02-30T14:00:00Z")):
            self.write(calibration, {**holdout, **fields})
            with self.subTest(fields=fields), self.assertRaises(ValueError):
                self.read()
        holdout["samples"] = deepcopy(calibration["samples"])
        holdout["samples"][0].update(wheelSpeeds=[], distanceM=0)
        self.write(calibration, holdout)
        with self.assertRaisesRegex(ValueError, "duplicate trajectory"):
            self.read()

    def test_rejects_unsafe_path_forged_schema_and_size(self):
        record = _measurement(self.plan[0])
        for filename in (r"C:\test.json", "../other.json", "/test.json", "other.json:thing.json", "test.txt"):
            manifest = self.write(record)
            manifest["records"][0].update(file=filename)
            self.path.write_bytes(json.dumps(manifest).encode())
            with self.subTest(name=filename), self.assertRaises(ValueError):
                self.read()
        self.write(dict(record, productionAccepted=True))
        with self.assertRaises(ValueError):
            self.read()
        self.write(record)
        with patch.object(loader, "_MAX_TOTAL", 1), self.assertRaises(ValueError):
            self.read()
        self.path.write_bytes(b'{"file":"original","file":"override"}')
        with self.assertRaisesRegex(ValueError, "duplicate JSON key"):
            self.read()

    def test_requires_normalized_commands_and_aligned_clock(self):
        for index, change in (
                ("samples", {"tS": .01}), ("samples", {"speedMps": False}),
                ("samples", {"speedMps": -1}), ("samples", {"sideslipDeg": 181}),
                ("commands", {"steer": -1.5}), ("commands", {"tS": False}),
                ("commands", {"steer": float("nan")}), ("commands", {"throttle": 1.01}),
                ("commands", {"brake": .01}), ("commands", {"brake": "0"}),
                ("commands", {"roadWheelDeg": 10.})):
            record = _measurement(self.plan[0])
            record[index][0].update(change)
            self.write(record)
            with self.subTest(change=change), self.assertRaises(ValueError):
                self.read()
        record = _measurement(self.plan[0])
        for key in ("commands", "samples"):
            record[key].pop(5)
        self.write(record)
        with self.assertRaisesRegex(ValueError, "100 Hz"):
            self.read()

    def test_lateral_return_window_must_match_the_frozen_trigger(self):
        case = dict(_case(1, "step"), releaseS=2.)
        item = _measurement(case)
        item["commands"][0]["steer"] = .5
        self.write(item)
        with self.assertRaisesRegex(ValueError, "incomplete return"):
            self.read(cases=[case])
        item["samples"] = [dict(item["samples"][0], tS=i/100) for i in range(401)]
        item["commands"] = [dict(item["commands"][0], tS=i/100, steer=.1 if i < 200 else 0.)
                            for i in range(401)]
        self.write(item)
        self.assertIn(case["id"], self.read(cases=[case]))
        for index, reason in ((30, "reversed"), (205, "not released")):
            invalid = deepcopy(item)
            invalid["commands"][index]["steer"] = -.2
            self.write(invalid)
            with self.assertRaisesRegex(ValueError, reason):
                self.read(cases=[case])

    def test_uncertainty_and_request_semantics(self):
        for value in ({"speedRmseMps": -1.}, {"yawRateRmseDegS": True}, {"other": .1}, []):
            self.write(dict(_measurement(self.plan[0]), uncertainty=value))
            with self.assertRaises(ValueError):
                self.read()
        for kind in ("acceleration", "emergency", "step", "slalom", "steady"):
            case = _case(1, kind)
            record = _measurement(case)
            self.write(record)
            with self.subTest(kind=kind), self.assertRaises(ValueError):
                self.read(cases=[case])
            command = "brake" if kind == "emergency" else "throttle" if kind == "acceleration" else "steer"
            record["commands"][0][command] = .5
            if kind == "slalom":
                record["commands"][5]["steer"] = -.5
            self.write(record)
            self.assertEqual(len(self.read(cases=[case])), 1)
