"""Derived body-frame velocity diagnostics, isolated from archived frame evidence."""

# Tests and fixtures use their owning module; subprocesses retain the platform
# source root so deployment checks do not select a different data root.
from pathlib import Path as _ModulePath
import sys as _module_sys
_REPOSITORY_ROOT = next(parent for parent in _ModulePath(__file__).resolve().parents if (parent / 'modules/platform/services/platform-api/run.sh').is_file())
_PLATFORM_ROOT = _REPOSITORY_ROOT / "modules/platform/services/platform-api"
for _search in (_REPOSITORY_ROOT, _REPOSITORY_ROOT / "modules/platform/services/platform-api"):
    if str(_search) not in _module_sys.path:
        _module_sys.path.insert(0, str(_search))

from copy import deepcopy
import json
import math
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from app import main
from app.carla_run_archive import CarlaRunArchive, body_velocity_angle
from app.data_center import build_export
from app.evaluation import summarize_body_velocity
from app.replay_store import JsonFileReplayStore
from modules.data_storage.modules.replay.tests.test_carla_run_archive import run_fixture, step_receipt


class BodyVelocityTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.record, self.start = run_fixture()
        self.clock = {"frame": 101, "simulationTime": 500.05}
        self.frame = step_receipt(self.record)["result"]["recordedFrame"]

    def observe(self, **motion):
        row = deepcopy(self.frame)
        row["ego"].update(motion)
        return body_velocity_angle(row, self.clock, 27)

    def test_carla_right_positive_signed_angles_and_reverse(self):
        # Heading east (+X), then +Y. Rightward motion flips its world-X sign.
        for yaw, vx, vy in ((0, 10, 2), (90, -2, 10), (-90, 2, -10), (180, -10, -2)):
            sample = self.observe(yaw=yaw, vx=vx, vy=vy)
            self.assertEqual(sample["status"], "forward")
            self.assertAlmostEqual(sample["angleDeg"], math.degrees(math.atan2(2., 10.)))
            self.assertAlmostEqual(sample["longitudinalMps"], 10)
            self.assertAlmostEqual(sample["lateralMps"], 2)
            self.assertIsNone(sample["centerOfMassSideslipDeg"])
            self.assertEqual(sample["centerOfMassMissingReason"], "actor-velocity-reference-unverified")
        self.assertLess(self.observe(yaw=0, vx=10, vy=-1)["angleDeg"], 0)
        self.assertEqual(self.observe(vy=-3)["status"], "reverse")
        self.assertEqual(self.observe(vy=-3)["angleDeg"], 180.)
        self.assertLess(self.observe(yaw=0, vx=-5, vy=-1)["angleDeg"], -90)

    def test_pitch_roll_and_vertical_motion_use_full_rotation_matrix(self):
        # CARLA pitch=30, roll=90, yaw=0 gives world axes
        # X=(sqrt(3)/2,0,1/2), Y=(1/2,0,-sqrt(3)/2), Z=(0,1,0).
        sample = self.observe(pitch=30., roll=90., yaw=0, vx=5 * math.sqrt(3) + 1, vy=20, vz=5 - math.sqrt(3))
        self.assertAlmostEqual(sample["longitudinalMps"], 10.)
        self.assertAlmostEqual(sample["lateralMps"], 2.)
        self.assertAlmostEqual(sample["angleDeg"], math.degrees(math.atan2(2., 10.)))

    def test_no_zero_substitution_for_stop_low_speed_missing_invalid_or_stale(self):
        for status, sample in (
            ("stationary", self.observe(vy=0)),
            ("low-longitudinal", self.observe(vy=.99, vx=1)),
            ("low-longitudinal", self.observe(vy=-.9)),
            ("invalid", self.observe(vz=math.nan)),
            ("invalid", self.observe(roll=True)),
            ("invalid", self.observe(actorId=28)),
            ("invalid", body_velocity_angle(self.frame, {**self.clock, "frame": 102}, 27)),
            ("invalid", body_velocity_angle(self.frame, {**self.clock, "simulationTime": 100.}, 27)),
            ("missing", body_velocity_angle(None, self.clock, 27)),
            ("missing", body_velocity_angle({**self.frame, "ego": None}, self.clock, 27)),
        ):
            self.assertEqual(sample["status"], status)
            self.assertIsNone(sample["angleDeg"])
            self.assertIsNone(sample["centerOfMassSideslipDeg"])
            json.dumps(sample, allow_nan=False)
        self.assertEqual(self.observe(vy=1.)["angleDeg"], 0.)

    async def test_confirmed_step_never_inherits_a_previous_motion_value(self):
        manager = main.EngineManager()
        record = {**self.record, "gatewayExecution": {}}
        receipt = step_receipt(record)
        before = deepcopy(receipt)
        await manager._apply_gateway_confirmation(record, {"action": "advance", "receipt": receipt})
        self.assertEqual(record["bodyVelocityAngle"]["status"], "forward")
        self.assertEqual(receipt, before)
        await manager._apply_gateway_confirmation(record, {"action": "step", "receipt": {
            "result": {"frame": 102, "simulationTime": 500.10}}})
        self.assertEqual(record["bodyVelocityAngle"]["status"], "missing")
        self.assertEqual(record["bodyVelocityAngle"]["frame"], 102)
        self.assertIsNone(record["bodyVelocityAngle"]["angleDeg"])

    async def test_replay_derived_page_preserves_frame_digest_and_reports_forward_only(self):
        with TemporaryDirectory() as folder:
            store = JsonFileReplayStore(folder)
            archive = CarlaRunArchive(store, self.record, self.start)
            for i, motion in enumerate(((10, 0), (10, 10), (-10, 0), (0, 0), (.5, 0), None), 1):
                receipt = step_receipt(self.record, 100 + i, 500 + .05 * i)
                raw = receipt["result"]["recordedFrame"]
                if motion:
                    raw["ego"].update(yaw=0, vx=motion[0], vy=motion[1])
                else:
                    raw["ego"] = None
                archive.append(receipt)
            replay = archive.finish("fixture stop", "2026-12-15T00:00:00Z")
            run_id = self.record["runId"]
            saved = store._path(run_id).read_bytes()
            for _ in range(2):
                with patch.object(main, "replay_store", JsonFileReplayStore(folder)):
                    page = (await main.get_replay(run_id, 1, 3))["data"]
                    self.assertEqual(page["frames"], replay["frames"][1:4])
                    self.assertEqual([s["frame"] for s in page["bodyVelocityAngles"]], [102, 103, 104])
                    self.assertEqual([s["status"] for s in page["bodyVelocityAngles"]], ["forward", "reverse", "stationary"])
            with (patch.object(main, "replay_store", store), patch.object(main, "evaluations", {}),
                  patch.object(main, "_eval_persist")):
                result = await main._execute_evaluation(run_id, "fixture")
            summary = result["bodyVelocityAngle"]
            self.assertEqual(summary["status"], "partial")
            self.assertEqual(summary["peakAbsDeg"], 45)
            self.assertEqual(summary["peakFrame"], 102)
            self.assertAlmostEqual(summary["rmsDeg"], 45 / math.sqrt(2))
            self.assertEqual(summary["forwardFrames"], 2)
            self.assertEqual(summary["missingFrames"], 1)
            self.assertEqual(summary["lowLongitudinalFrames"], 1)
            self.assertEqual(summary["reverseFrames"], 1)
            self.assertEqual(summary["stationaryFrames"], 1)
            self.assertNotEqual(result["verdict"], "passed")
            self.assertIsNone(summary["centerOfMassSideslipDeg"])
            ctx = {"evaluations": {result["id"]: result}}
            payload = json.loads(build_export({"runId": run_id}, "json", ctx, "test")[2])
            self.assertEqual(payload["runs"][0]["evaluations"][0]["bodyVelocityAngle"], summary)
            pdf = build_export({"runId": run_id}, "pdf", ctx, "test")[2]
            self.assertIn(b"Peak abs: 45.0000 deg at frame 102", pdf)
            self.assertIn(b"CG sideslip unavailable", pdf)
            self.assertEqual(store._path(run_id).read_bytes(), saved)
            self.assertNotIn(b"bodyVelocityAngle", saved)
            self.assertIsNone(summarize_body_velocity(replay, "other")["peakAbsDeg"])
            replay["frames"][1]["recordedFrame"]["simulationTime"] += .01
            self.assertEqual(summarize_body_velocity(replay, run_id)["invalidFrames"], 1)
            replay["frames"][1] = replay["frames"][0]
            duplicate = summarize_body_velocity(replay, run_id)
            self.assertIsNone(duplicate["peakAbsDeg"])
            self.assertEqual(duplicate["status"], "unavailable")
