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
