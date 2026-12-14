"""Controller and evidence checks with no running simulator or HTTP service."""
import json
import math
from pathlib import Path
import unittest

from backend.scripts.loop_evidence import motion_evidence, sensor_clock_check, smooth_batch, smooth_control
from backend.scripts.loop_timing import verified_realtime_batch


def frame(index):
    # Forward is +Y. Neither the X acceleration nor the Z component contributes.
    ego = dict(vx=3., vy=4., ax=2., ay=index * .25 - 2., az=3., yaw=90., pitch=0.)
    native = dict(frame=100 + index, simulationTime=15 + .05 * index, ego=ego,
                  control={"throttle": .03 * index})
    return dict(frameId=native["frame"], simTime=.05 * index, recordedFrame=native, ego={"accel": ego["ay"]})


def inputs():
    metric = dict(metricId="control.accel_smoothness", value=5., threshold=5., rule="le",
                  result="passed", dataStatus="complete")
    return (dict(runId="run", recordId="record", frames=[frame(i) for i in range(1, 12)]),
            dict(runId="run", recordId="record", metrics=[metric]))


class EvidenceTests(unittest.TestCase):
    def test_captured_carla_motion_and_separate_timing_verdicts(self):
        path = Path(__file__).resolve().parents[1] / "docs/verification/hil-smoothness-clocks-2026-12-14.json"
        evidence = json.loads(path.read_text(encoding="utf-8"))
        self.assertEqual({case["egoControlFixture"] for case in evidence["runs"]},
                         {"smooth low speed", "speed-gated low speed"})
        for case in evidence["runs"]:
            for name in ("healthy", "staleFrame"):
                with self.subTest(port=case["ports"][0], group=name):
                    run = case[name]
                    raw = [dict(zip(evidence["columns"], row, strict=True)) for row in run["frames"]]
                    loop = dict(run["loop"], stepWallMs=[row["stepWallMs"] for row in raw])
                    batch = dict(run, loop=loop, expectedMaxSteps=loop["maxSteps"])
                    self.assertEqual(verified_realtime_batch(batch, loop["maxSteps"]), run["realTime20Hz"])
                    self.assertEqual(len(raw), loop["completedSteps"])
                    self.assertEqual(raw[0]["brake"], 1.)
                    if name == "staleFrame":
                        self.assertEqual((raw[-1]["throttle"], raw[-1]["brake"]), (0., 1.))
                        self.assertFalse(smooth_batch(batch, loop["maxSteps"]))
                        continue
                    # Reproject the saved native vectors without the management service.
                    initial = run["initialObservation"]["simulationTime"]
                    times = [round(row["simulationTimeSec"] - initial, 9) for row in raw]
                    values = []
                    for row in raw:
                        yaw, pitch = map(math.radians, (row["yawDeg"], row["pitchDeg"]))
                        horizontal = row["ax"] * math.cos(yaw) + row["ay"] * math.sin(yaw)
                        values.append(horizontal * math.cos(pitch) + row["az"] * math.sin(pitch))
                    jerks = [(values[i] - values[i-1]) / (times[i] - times[i-1]) for i in range(1, len(raw))]
                    rms = math.sqrt(math.fsum(j ** 2 for j in jerks) / len(jerks))
                    self.assertAlmostEqual(rms, run["motionEvidence"]["jerkRmsMps3"])
                    self.assertEqual(smooth_batch(batch, loop["maxSteps"]), round(rms, 3) <= 5.)
                    self.assertEqual(case["cliExit"] == 0, run["realTime20Hz"] and round(rms, 3) <= 5.)

    def test_ramp_caps_both_directions_without_slowing_overspeed_brake(self):
        for target, ceiling, brake_at, brake in ((1.5, .55, 1.8, .15), (.65, .42, .9, .12)):
            def control(speed, previous):
                return smooth_control(speed, previous, target=target, ceiling=ceiling, brake_at=brake_at, brake=brake)
            self.assertEqual(control(0., 0.)["throttle"], .085)
            self.assertEqual(control(0., ceiling)["throttle"], ceiling)
            self.assertAlmostEqual(control(target, ceiling)["throttle"], ceiling - .11)
            self.assertEqual(control(brake_at + .001, ceiling), dict(brake=brake, throttle=0., steer=0.))
            for invalid in (float("nan"), float("inf"), True, -1.):
                with self.assertRaises(ValueError):
                    control(invalid, 0.)
                with self.assertRaises(ValueError):
                    control(0., invalid)

    def test_final_unconsumed_sample_and_partial_clocks(self):
        rows = [frame(1), frame(2)]
        start = {"frame": 101, "timestamp": 15.05}
        end = {"frame": 102, "timestamp": 15.10 + 9e-7}
        self.assertTrue(sensor_clock_check([start, end], rows)["lastFrameMatched"])
        self.assertFalse(sensor_clock_check([start], rows, allow_gaps=True)["lastFrameMatched"])
        for bad in ([start], [end, start], [start, start], [start, dict(end, timestamp=15.100002)],
                    [start, dict(end, frame=103)], [start, dict(end, timestamp=float("nan"))]):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                sensor_clock_check(bad, rows)
        with self.assertRaises(ValueError):
            sensor_clock_check([start, dict(end, timestamp=15.11)], rows, allow_gaps=True)
        with self.assertRaises(ValueError):
            sensor_clock_check([], [frame(1), frame(3)], allow_gaps=True)

    def test_native_projection_includes_negative_first_sample_and_ten_differences(self):
        proof = motion_evidence(*inputs())
        self.assertAlmostEqual(proof["maxAbsAccelMps2"], 1.75)
        self.assertAlmostEqual(proof["jerkRmsMps3"], 5.)
        self.assertEqual(proof["intervals"], 10)
        self.assertEqual(proof["meanSpeedMps"], 5.)
        self.assertAlmostEqual(proof["maxThrottleChange"], .03)

    def test_mixed_sources_timing_gaps_and_edited_values_are_rejected(self):
        for change in (lambda r, e: e.update(recordId="other"), lambda r, e: e.update(runId="other"),
                       lambda r, e: e["metrics"][0].update(value=4.99),
                       lambda r, e: e["metrics"].append(e["metrics"][0]),
                       lambda r, e: r["frames"][0]["ego"].update(accel=0.),
                       lambda r, e: r["frames"][1].update(frameId=105),
                       lambda r, e: r["frames"].pop(2),
                       lambda r, e: r["frames"][1].update(simTime=.11),
                       lambda r, e: r["frames"][1]["recordedFrame"].update(simulationTime=15.11),
                       lambda r, e: r["frames"][1]["recordedFrame"]["ego"].update(az=float("nan"))):
            replay, evaluation = inputs()
            change(replay, evaluation)
            with self.subTest(change=change), self.assertRaises(ValueError):
                motion_evidence(replay, evaluation)
