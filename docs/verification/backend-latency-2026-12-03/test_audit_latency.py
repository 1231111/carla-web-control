"""Offline acceptance-probe tests; never access the network or an engine."""
import copy
import importlib.util
from pathlib import Path
import unittest

spec = importlib.util.spec_from_file_location("audit_latency", Path(__file__).with_name("audit_latency.py"))
probe = importlib.util.module_from_spec(spec)
spec.loader.exec_module(probe)


def fixture():
    config = {"required_sensors": ["lidar"], "min_fast_messages": 1,
        "gates": {"health_p95_ms": 100, "vehicle_age_p95_ms": 500, "fast_interval_p95_ms": 350},
        "expected_world": "test-world", "expected_ego": 26}
    result = {"config": config, "clients": {key: {"errors": []} for key in ("fast_a", "fast_b", "slow")},
        "http": [{"path": path, "ok": True, "duration_ms": 10} for path in ("/health", "/api/status") for _ in range(2)], "messages": []}
    for name in ("fast_a", "fast_b", "slow"):
        for index in range(2):
            result["messages"].extend([
                {"client": name, "type": "state", "elapsed_s": index*.25, "phase": "single_fast", "bytes": 100,
                 "status": {"current_map": "TestMap", "frame_id": index}},
                {"client": name, "type": "sensor_telemetry", "elapsed_s": index*.25, "phase": "single_fast", "bytes": 100,
                 "session": {"world_id": "test-world", "ego_id": 26, "camera_id": 32},
                 "vehicle": {"ego_id": 26, "frame_id": index, "status_freshness": {"age_ms": 10}},
                 "callback": {"sensors": {"lidar": {"source": "carla", "sensor_id": 28, "parent_id": 26,
                     "generation": 1, "frame": index, "has_values": True, "config": {"rotation_hz": 10}}}}}])
    return result


class AcceptanceProbeTests(unittest.TestCase):
    def test_valid_contract_passes_and_percentiles_are_nearest_rank(self):
        self.assertTrue(probe.summarize(fixture())["passed"])
        self.assertEqual(probe.spread([1, 2, 3, 100])["p95"], 100)
        self.assertEqual(probe.spread([])["count"], 0)
        self.assertIsNone(probe.spread([])["p95"])

    def test_no_messages_is_failure_instead_of_vacuous_green(self):
        result = fixture(); result["messages"] = []
        summary = probe.summarize(result)
        self.assertFalse(summary["passed"])
        self.assertTrue(any(not gate["passed"] for gate in summary["gates"] if gate["name"].endswith("_p95_ms")))

    def test_only_repeated_frames_or_empty_values_fail_measurement_progress(self):
        for missing in ("repeat", "empty"):
            result = fixture()
            for row in result["messages"]:
                if row["type"] == "sensor_telemetry":
                    sensor = row["callback"]["sensors"]["lidar"]
                    sensor["frame"] = 0
                    sensor["has_values"] = missing != "empty"
            self.assertFalse(probe.summarize(result)["passed"])

    def test_wrong_source_parent_session_and_configuration_changes_fail(self):
        original = fixture()
        for change in ("parent", "source", "session", "config"):
            result = copy.deepcopy(original)
            row = next(row for row in result["messages"] if row["client"] == "fast_a" and row["type"] == "sensor_telemetry")
            sensor = row["callback"]["sensors"]["lidar"]
            if change == "parent": sensor["parent_id"] = 99
            elif change == "source": sensor["source"] = "synthetic"
            elif change == "session": row["session"]["world_id"] = "other"
            else: sensor["config"]["rotation_hz"] = 5
            self.assertFalse(probe.summarize(result)["passed"], change)

    def test_real_latency_threshold_failure_is_not_hidden_by_good_identity(self):
        result = fixture()
        for row in result["messages"]:
            if row["type"] == "sensor_telemetry": row["vehicle"]["status_freshness"]["age_ms"] = 3000
        summary = probe.summarize(result)
        self.assertFalse(summary["passed"])
        self.assertFalse(next(gate for gate in summary["gates"] if gate["name"] == "vehicle_age_p95_ms")["passed"])

    def test_compaction_never_retains_cloud_image_or_actor_arrays(self):
        source = {"ego": {"id": 26}, "actors": [dict(raw_data="unused")]*100,
                  "sensor_telemetry": {"sensors": {"lidar": {"values": {"points": [[1, 2, 3]]*100}, "config": {"rotation_hz": 10}}}}}
        compact = probe.compact_status(source)
        self.assertNotIn("actors", compact)
        self.assertNotIn("values", compact["sensors"]["lidar"])
        self.assertEqual(source["sensor_telemetry"]["sensors"]["lidar"]["values"]["points"][0], [1, 2, 3])


if __name__ == "__main__":
    unittest.main()
