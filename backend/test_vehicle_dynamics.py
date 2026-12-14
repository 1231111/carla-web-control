"""Integration of the isolated runner. All native calls use a synthetic SDK."""
from contextlib import contextmanager, redirect_stderr, redirect_stdout
import csv
from io import StringIO
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace as NS
import unittest
from unittest.mock import patch

from scripts import vehicle_dynamics as cli
from test_dynamics_native import SDK, World


PROFILE = cli.HISTORY.with_name("vehicle-physics-model3-2026-12-14.json")


class TrialRunnerTests(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.folder = Path(temp.name)
        self.config = self.folder / "config.json"
        self.settings = {"repeats": 1, "surface": "wet", "overrides": {"massKg": 1650.}}
        self.config.write_bytes(cli.encoded(self.settings))
        self.frozen = cli.digest(cli.encoded(cli.make_plan(self.settings)))

    def invoke(self, status, *args):
        output, errors = StringIO(), StringIO()
        with redirect_stdout(output), redirect_stderr(errors):
            code = cli.main([str(a) for a in args])
        self.assertEqual(code, status, output.getvalue() + errors.getvalue())
        return json.loads(output.getvalue()) if output.getvalue() else {}

    def run_batch(self, status=2, *extra):
        out = self.folder / "run"
        result = self.invoke(status, "run", "--config", self.config, "--out", out,
                             "--carla-root", self.folder, "--frozen-sha256", self.frozen, *extra)
        if result:
            self.assertFalse(result["productionAccepted"])
            checked = self.invoke(0, "verify", "--dir", out, "--manifest-sha256", result["manifestSha256"])
            self.assertEqual(checked["runId"], result["runId"])
            return json.loads((out / "report.json").read_bytes())

    def test_native_plan_snapshot_and_exclusive_destination(self):
        out = self.folder / "plan"
        args = ("plan", "--out", out, "--profile", PROFILE)
        result = self.invoke(0, *args)
        self.assertEqual(result["count"], 120)
        self.assertEqual(result["frozenSha256"], cli.digest((out / "plan.json").read_bytes()))
        data = json.loads((out / "plan.json").read_bytes())
        self.assertEqual(data["profile"]["massKg"], 1850.)
        self.assertEqual(data["trackSha256"], cli.digest((out / "test-pad.xodr").read_bytes()))
        self.invoke(1, *args)
        with self.assertRaises(ValueError):
            cli.make_plan({"blueprintId": cli.BLUEPRINTS[1]}, data["profile"])

    def test_reject_invalid_settings_or_changed_digest_before_start(self):
        for config in (None, {"random": 1}, {"surface": "unknown"}, {"actuators": {"brake": None}},
                       {"loadCase": " "}, {"speedsKph": 20}, {"blueprintId": "vehicle.other"},
                       {"overrides": {"wheels": [{"position": "FL", "widthM": .2}]}}):
            with self.subTest(config=config), self.assertRaises(ValueError):
                cli.make_plan(config)
        self.config.write_bytes(cli.encoded(dict(self.settings, surface="dry")))
        with patch.object(cli.native, "isolated") as engine:
            self.assertIsNone(self.run_batch(1))
            engine.assert_not_called()
        self.assertFalse((self.folder / "run").exists())

    def test_invalid_measurement_does_not_launch(self):
        with patch.object(cli.native, "isolated") as engine:
            result = self.run_batch(1, "--references", self.config)
            engine.assert_not_called()
        self.assertEqual(result["status"], "fail")
        self.assertEqual(len(result["unattempted"]), 24)

    def test_memory_preflight_is_not_a_failed_dynamics_trial(self):
        with patch.object(cli.native, "isolated", side_effect=cli.native.InsufficientMemory("memory")):
            result = self.run_batch()
        self.assertEqual(result["status"], "blocked")
        self.assertEqual(result["completed"], 0)
        self.assertEqual(len(result["unattempted"]), 24)
        self.assertEqual(result["source"], "preflight")

    @contextmanager
    def synthetic_bench(self, root, port, report):
        engine = NS(pid=7, poll=lambda: None)
        world = World()
        world.get_actors = lambda: NS(filter=lambda _: [])
        world.weather = NS()
        world.get_weather = lambda: world.weather
        world.set_weather = lambda value: setattr(world, "weather", value)
        client = NS(get_world=lambda: world, apply_batch_sync=world.batch)
        report.update(resourceGuard={}, enginePid=engine.pid)
        with patch.object(cli.native.host, "listener_pids", return_value={port: {engine.pid}}):
            yield cli.native.Bench(SDK, client, world, engine, (port,), report)

    def test_all_actions_and_protected_export_with_no_truth(self):
        with patch.object(cli.native, "isolated", self.synthetic_bench):
            result = self.run_batch()
        self.assertEqual(result["completed"], 24)
        self.assertEqual(result["counts"]["status"]["blocked"], 24)
        self.assertEqual(result["unattempted"], [])
        self.assertEqual(result["weatherReadback"]["wetness"], 100)
        self.assertFalse(result["roadPhysicsVerified"])
        out = self.folder / "run"
        with (out / "traces.csv").open(encoding="utf-8-sig", newline="") as f:
            rows = list(csv.DictReader(f))
        self.assertEqual(len(rows), sum(len(c["samples"]) for c in result["cases"]))
        for entry in result["cases"]:
            self.assertEqual(entry, json.loads((out / (entry["case"]["id"] + ".json")).read_bytes()))
            self.assertTrue(entry["physics"]["restoredBaseline"])
            first = entry["samples"][0]
            self.assertEqual(first["confirmedThrottle"], first["appliedThrottle"])
            self.assertFalse(entry["productionAccepted"])
        self.assertIn("车辆动力学试验报告", (out / "report.html").read_text(encoding="utf-8"))

    def test_partial_run_is_retained_and_does_not_resume(self):
        def broken(_, row, plan, ref):
            row.update(eventComplete=True, physics={"applyConfirmed": True, "restoredBaseline": False})
            raise RuntimeError("rollback not confirmed")
        with patch.object(cli.native, "isolated", self.synthetic_bench), patch.object(cli.native.Bench, "run", broken):
            result = self.run_batch(1)
        self.assertEqual(result["status"], "fail")
        self.assertEqual(result["cases"][0]["evaluation"]["status"], "fail")
        self.assertEqual(len(result["unattempted"]), 23)
        self.assertTrue((self.folder / "run/acceleration-20-r1.json").exists())

    def test_resource_abort_precedes_control(self):
        report = {}
        with self.synthetic_bench(None, 27920, report) as rig:
            report["resourceGuard"]["aborted"] = "test"
            with patch.object(rig.client, "apply_batch_sync") as send, self.assertRaises(RuntimeError):
                rig.control(NS(is_alive=True, id=1))
            send.assert_not_called()

    def test_history_is_read_only_and_cannot_pass(self):
        out = self.folder / "history"
        result = self.invoke(2, "history", "--out", out)
        sha = result["manifestSha256"]
        report = json.loads((out / "report.json").read_bytes())
        self.assertEqual(report["source"], "offline")
        self.assertEqual(report["archiveSha256"], cli.digest(cli.HISTORY.read_bytes()))
        self.assertEqual(len(report["cases"]), 4)
        for entry in report["cases"]:
            self.assertEqual(entry["evaluation"]["status"], "blocked")
            self.assertEqual(entry["samples"][0]["tS"], 0.)
            self.assertNotIn("accelMps2", entry["samples"][-1])
        self.invoke(0, "verify", "--dir", out, "--manifest-sha256", sha)
        self.invoke(1, "verify", "--dir", out, "--manifest-sha256", "0"*64)
        (out / "unexpected").touch()
        self.invoke(1, "verify", "--dir", out, "--manifest-sha256", sha)


if __name__ == "__main__":
    unittest.main()
