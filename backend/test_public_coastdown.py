"""Real-archive regression and failure tests. No live CARLA connection."""
from copy import deepcopy
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

from scripts import public_coastdown as audit
from scripts import neutral_coast_bench as native


class PublicCoastdownTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.probe, cls.model, cls.road = audit.archived()

    def test_archived_outcomes_and_exclusions(self):
        result = audit.compare(self.probe, self.model, self.road)
        self.assertEqual(result, json.loads((audit.HERE / "results.json").read_bytes()))
        self.assertFalse(result["productionAccepted"])
        self.assertFalse(result["independentVehicleComparison"])
        self.assertFalse(result["confirmedWheelForces"])
        self.assertEqual(len(result["recuperation"]), 8)
        self.assertTrue(all(r["hydraulicPressureKPa"] is None and not r["qualifiedAsBrakeInput"]
                            for r in result["recuperation"].values()))
        self.assertEqual([w["speedKph"] for w in result["windows"]], [20, 40, 60])
        for w in result["windows"]:
            baseline, *corrected = w["observations"]
            self.assertEqual(len(corrected), 3)
            self.assertLess(baseline["versusStreetPct"], -50)
            for row in corrected:
                self.assertLess(abs(row["versusStreetPct"]), abs(baseline["versusStreetPct"]))
                self.assertLess(abs(row["versusDynoPct"]), abs(baseline["versusDynoPct"]))

    def test_fit_reads_only_street_and_probe(self):
        with patch.object(audit, "source", wraps=audit.source) as read:
            self.assertEqual(audit.encoded(audit.fit(self.probe)), self.model)
        read.assert_called_once_with(audit.STREET)

    def test_historical_fit_preserves_source_software_instead_of_running_version(self):
        old = json.loads(self.probe)["plan"]["software"]
        self.assertNotEqual(old, native.software())
        self.assertEqual(audit.fit(self.probe)["software"], old)
        with self.assertRaisesRegex(RuntimeError, "digest"):
            audit.fit(self.probe + b" ")
        with self.assertRaisesRegex(RuntimeError, "digest"):
            audit.compare(self.probe, self.model, self.road + b" ")

    def test_rehashed_historical_batch_or_model_is_not_a_trust_anchor(self):
        for phase, raw in (("probe", self.probe), ("road", self.road)):
            for field in ("bench", "runner", "track", None):
                candidate = json.loads(raw)
                if field:
                    candidate["plan"]["software"][field] = "0" * 64
                    candidate["frozenSha256"] = audit.digest(audit.encoded(candidate["plan"]))
                else:
                    candidate["runId"] += "altered"
                with self.subTest(phase=phase, field=field), self.assertRaises(RuntimeError):
                    audit.validate(candidate, phase, candidate["plan"]["model"])
        with TemporaryDirectory() as tmp:
            path = Path(tmp) / "model.json"
            for changed in (self.model + b" ", audit.encoded(dict(json.loads(self.model), fitIntervals=1))):
                path.write_bytes(changed)
                with self.assertRaisesRegex(RuntimeError, "identity"):
                    native.read_model(path, audit.digest(changed))

    def test_historical_road_cannot_be_relabelled_as_current(self):
        road = json.loads(self.road)
        road["plan"]["software"] = native.software()
        road["frozenSha256"] = audit.digest(audit.encoded(road["plan"]))
        with self.assertRaises(RuntimeError):
            audit.validate(road, "road", json.loads(self.model))

    def test_batch_limit_applies_before_parsing_untrusted_bytes(self):
        with self.assertRaisesRegex(RuntimeError, "size"):
            audit.fit(b" " * (native.MAX_BATCH_BYTES + 1))

    def test_frozen_archive_index_and_historical_model_checks_are_linked(self):
        with TemporaryDirectory() as tmp:
            folder = Path(tmp)
            (folder / "index.json").write_bytes(b"{}")
            with patch.object(native, "ARCHIVE", folder):
                with self.assertRaisesRegex(RuntimeError, "index"):
                    audit.archived()
                with self.assertRaisesRegex(RuntimeError, "index"):
                    native.read_model(audit.HERE / "native/model.json", audit.digest(self.model))

    def test_historical_model_is_auditable_but_never_admitted_to_native_bench(self):
        with TemporaryDirectory() as tmp:
            path, out = Path(tmp) / "model.json", Path(tmp) / "out"
            path.write_bytes(self.model)
            args = ["neutral_coast_bench", "road", "--carla-root", tmp, "--out", str(out),
                    "--model", str(path), "--model-sha256", audit.digest(self.model)]
            with patch("sys.argv", args), patch.object(native.native, "isolated") as isolate:
                with self.assertRaisesRegex(RuntimeError, "current software"):
                    native.main()
                self.assertFalse(out.exists())
                isolate.assert_not_called()

    def test_current_software_model_still_requires_exact_freeze(self):
        # Synthetic metadata only. No native execution or new test evidence.
        model = dict(json.loads(self.model), software=native.software(),
                     probeSha256=audit.digest(b"current-probe-fixture"))
        with TemporaryDirectory() as tmp:
            path = Path(tmp) / "current.json"
            path.write_bytes(audit.encoded(model))
            self.assertEqual(native.read_model(path, audit.digest(path.read_bytes())), model)
            with self.assertRaisesRegex(RuntimeError, "digest"):
                native.read_model(path, audit.digest(self.model))

    def test_tampered_csv_and_index_rejected(self):
        with TemporaryDirectory() as tmp:
            folder = Path(tmp)
            index = folder / "sources.json"
            index.write_bytes((audit.HERE / "tum/sources.json").read_bytes())
            (folder / audit.STREET).write_bytes(audit.source(audit.STREET) + b"\n")
            with self.assertRaisesRegex(RuntimeError, "digest"):
                audit.source(audit.STREET, folder)
            index.write_bytes(b"{}")
            with self.assertRaisesRegex(RuntimeError, "index"):
                audit.source(audit.STREET, folder)

    def test_clock_duplicate_gap_and_nonfinite_are_rejected(self):
        for pair in ("00:00.000,40", "00:00.105,39", "00:00.100,NaN", "00:00.100,-1"):
            with self.subTest(pair=pair), self.assertRaises(RuntimeError):
                audit.parse_coast(("Time_s,Speed_vehicle_kph\n00:00.000,40\n" + pair + "\n").encode())

    def test_first_crossing_preserves_recrossings_no_extrapolation(self):
        series = [(0, 21), (1, 20), (2, 21), (3, 19), (4, 16)]
        result = audit.window(series, 20)
        self.assertEqual(result["start"], {"firstS": 1., "lastS": 2.5, "downwardCrossings": 2})
        self.assertEqual(result["seconds"], 3.)
        with self.assertRaisesRegex(RuntimeError, "missing"):
            audit.window(series, 40)
        with self.assertRaisesRegex(RuntimeError, "ambiguous"):
            audit.window(series + [(5, 22), (6, 19)], 20)

    def test_reject_actor_gear_clock_force_and_rollback_mismatch(self):
        model = json.loads(self.model)
        data = json.loads(self.road)
        for path, change in (
            (("actorId",), -1), (("powertrain", "drag_area"), 1),
            (("shift", -1, "gear"), 1), (("brakeEffectRestore", -1), 0.),
            (("samples", 3, "confirmedFrame"), 0), (("samples", 2, "gear"), 1),
            (("samples", 2, "throttle"), .01), (("samples", 2, "forceRequestN"), 0.),
            (("samples", 2, "simulationS"), 2.), (("parkConfirmed",), False),
            (("destroyConfirmed",), False),
        ):
            with self.subTest(path=path):
                row = deepcopy(data["trials"][0])
                entry = row
                for key in path[:-1]:
                    entry = entry[key]
                entry[path[-1]] = change
                with self.assertRaises(RuntimeError):
                    audit.validate(dict(data, trials=[row, *data["trials"][1:]]), "road", model)

    def test_envelope_limits_and_polarity(self):
        model = json.loads(self.model)
        self.assertGreater(native.force_request("road", 5., model), 0.)
        self.assertLess(native.force_request("road", 16., model), 0.)
        for v in (4., 19., float("nan")):
            with self.assertRaises(RuntimeError):
                native.force_request("road", v, model)
        for request in (-210., 210., -190., float("nan")):
            with self.assertRaises(RuntimeError):
                native.force_request("road", 5., dict(model, extraForceN=[request, 0, 0]))

    def test_model_must_be_frozen_before_native_run(self):
        with TemporaryDirectory() as tmp:
            file = Path(tmp) / "model.json"
            file.write_bytes(self.model)
            self.assertEqual(native.read_model(file, audit.digest(self.model)), json.loads(self.model))
            with self.assertRaisesRegex(RuntimeError, "digest"):
                native.read_model(file, "0" * 64)
            invalid = audit.encoded(dict(json.loads(self.model), blueprint="vehicle.nissan.patrol"))
            file.write_bytes(invalid)
            with self.assertRaisesRegex(RuntimeError, "identity"):
                native.read_model(file, audit.digest(invalid))

    def test_engine_brake_restores_even_on_second_stage_failure(self):
        original = SimpleNamespace(brake_effect=.05)
        actor = Mock()
        actor.get_physics_control.side_effect = [original, deepcopy(original), SimpleNamespace(brake_effect=0.),
                                                 SimpleNamespace(brake_effect=0.), original, original]
        bench = Mock()
        bench.control.return_value = {"speedMps": 0.}
        row = {"case": {"mode": "road"}}
        with self.assertRaisesRegex(RuntimeError, "interrupted"), native.engine_brake(bench, actor, row):
            raise RuntimeError("interrupted")
        self.assertEqual(actor.apply_physics_control.call_count, 2)
        self.assertEqual(row["brakeEffectReadback"], [0., 0.])
        self.assertEqual(row["brakeEffectRestore"], [.05, .05])
        self.assertEqual(actor.apply_physics_control.call_args.args, (original,))

    def test_singular_curve_is_rejected(self):
        with self.assertRaisesRegex(RuntimeError, "singular"):
            audit.polynomial([(5, .14)] * 10)
