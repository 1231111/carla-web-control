import unittest

from ego_readiness import check_sensors


def sample(*, frame=10, radar_detections=0, lidar_points=123):
    source = {"worldId": "world-1", "egoId": 7, "cameraId": 30}
    session = {"engine": "carla", "connected": True, "source": source, "sensors": []}
    rows = {}
    for kind, sensor_id, values in (
        ("camera", 30, {"width": 1280, "height": 720}),
        ("lidar", 31, {"point_count": lidar_points}),
        ("radar", 32, {"detection_count": radar_detections}),
        ("gnss", 33, {"latitude_deg": 1., "longitude_deg": 2., "altitude_m": 3.}),
        ("imu", 34, {"compass_rad": 0., "accelerometer_mps2": {"x": 0., "y": 0., "z": 9.8},
                      "gyroscope_radps": {"x": 0., "y": 0., "z": 0.}}),
    ):
        rows[kind] = {"status": "live", "source": "carla", "sensor_id": sensor_id,
                      "parent_id": 7, "generation": 1, "frame": frame, "age_ms": 8., "values": values}
        session["sensors"].append({"kind": kind, "sensorId": sensor_id, "parentId": 7,
                                   "generation": 1, "frame": frame, "ageMs": 7., "status": "live"})
    session["sensors"].append({"kind": "ultrasonic", "status": "not_connected"})
    status = {"connected": True, "ego": {"id": 7}, "sensor_telemetry": {"sensors": rows},
              "platform": {"sensors": [{"sensor_type": k, "enabled": True} for k in rows]}}
    return session, status


def receipt(session):
    sensors = {row["kind"]: {"id": row["sensorId"], "parentId": row["parentId"]}
               for row in session["sensors"] if row["kind"] != "ultrasonic"}
    sensors["collision"] = {"id": 41, "parentId": 7}
    return sensors


class EgoReadinessTests(unittest.TestCase):
    def test_accepts_source_bound_live_streams_and_empty_radar(self):
        session, status = sample()
        report, reason = check_sensors(session, status, expected=receipt(session))
        self.assertIsNone(reason)
        self.assertEqual(report["sensors"]["lidar"]["pointCount"], 123)
        self.assertEqual(report["sensors"]["radar"]["detectionCount"], 0)

    def test_requires_lidar_returns_but_not_radar_targets(self):
        session, status = sample(lidar_points=0)
        report, reason = check_sensors(session, status)
        self.assertIsNone(report)
        self.assertEqual(reason, "lidar_measurement_invalid")
        session, status = sample()
        status["sensor_telemetry"]["sensors"]["lidar"]["values"]["displayed_point_count"] = 0
        self.assertEqual(check_sensors(session, status)[1], "lidar_measurement_invalid")

    def test_disabled_sensor_is_not_required_unless_expected(self):
        session, status = sample()
        expected = receipt(session)
        session["sensors"][2] = {"kind": "radar", "status": "disabled"}
        status["sensor_telemetry"]["sensors"]["radar"] = {"status": "disabled"}
        self.assertEqual(check_sensors(session, status)[1], "radar_not_live")
        status["platform"]["sensors"][2]["enabled"] = False
        self.assertEqual(check_sensors(session, status, expected=expected)[1], "radar_not_live")
        del expected["radar"]
        report, reason = check_sensors(session, status, expected=expected)
        self.assertIsNone(reason)
        self.assertNotIn("radar", report["sensors"])

    def test_waiting_or_missing_sensors_cannot_pass_as_disabled(self):
        for state in ("waiting", "not_connected", "fault", "delayed", "stale"):
            with self.subTest(state=state):
                session, status = sample()
                status["sensor_telemetry"]["sensors"]["radar"] = {"status": state}
                self.assertEqual(check_sensors(session, status)[1], "radar_not_live")
        session, status = sample()
        expected = receipt(session)
        del status["sensor_telemetry"]["sensors"]["radar"]
        self.assertEqual(check_sensors(session, status)[1], "radar_missing")
        self.assertEqual(check_sensors(session, status, expected=expected)[1], "radar_missing")

    def test_incomplete_or_conflicting_session_rejected(self):
        session, status = sample()
        expected = receipt(session)
        del session["sensors"][1]
        self.assertEqual(check_sensors(session, status, expected=expected)[1], "lidar_session_missing")
        for field in ("sensorId", "parentId", "generation"):
            with self.subTest(field=field):
                session, status = sample()
                session["sensors"][1][field] += 1
                self.assertEqual(check_sensors(session, status)[1], "lidar_session_mismatch")

    def test_receipt_must_match_both_sources(self):
        session, status = sample()
        for field in ("id", "parentId"):
            with self.subTest(field=field):
                expected = receipt(session)
                expected["lidar"][field] += 1
                self.assertEqual(check_sensors(session, status, expected=expected)[1], "lidar_receipt_mismatch")
        for malformed in ([], {}, {"lidar": "sensor.lidar.ray_cast"}, {"camera": {}}, {"camera": "sensor.camera.rgb"}):
            self.assertIsNone(check_sensors(session, status, expected=malformed)[0])

    def test_previous_report_requires_a_new_frame(self):
        session, status = sample(frame=10)
        previous, reason = check_sensors(session, status)
        self.assertIsNone(reason)
        report, reason = check_sensors(session, status, previous)
        self.assertIsNone(report)
        self.assertEqual(reason, "camera_frame_not_advanced")
        _, status = sample(frame=11)
        self.assertEqual(check_sensors(session, status, previous)[1], "camera_frame_not_advanced")
        session, _ = sample(frame=12)
        report, reason = check_sensors(session, status, previous)
        self.assertIsNone(reason)
        self.assertEqual(report["sensors"]["imu"]["frame"], 11)
        self.assertEqual(report["sensors"]["imu"]["sessionFrame"], 12)

    def test_disconnected_or_swapped_source_cannot_continue(self):
        session, status = sample()
        previous, _ = check_sensors(session, status)
        session["connected"] = False
        self.assertEqual(check_sensors(session, status)[1], "ego_session_not_connected")
        session, status = sample(frame=11)
        session["gatewayId"] = "restarted"
        self.assertEqual(check_sensors(session, status, previous)[1], "sensor_source_changed")
        session, status = sample(frame=11)
        session["source"]["worldId"] = "world-2"
        self.assertEqual(check_sensors(session, status, previous)[1], "sensor_source_changed")
        session, status = sample(frame=11)
        status["sensor_telemetry"]["sensors"]["imu"]["generation"] = session["sensors"][4]["generation"] = 2
        self.assertEqual(check_sensors(session, status, previous)[1], "imu_source_changed")

    def test_invalid_frames_or_measurements_block_the_gate(self):
        for bad in ({"frame": None}, {"age_ms": -1}, {"source": "demo"}, {"generation": False},
                    {"values": {"detection_count": -1}}, {"values": {"detection_count": float("nan")}}):
            session, status = sample()
            status["sensor_telemetry"]["sensors"]["radar"].update(bad)
            self.assertIsNone(check_sensors(session, status)[0])
        session, status = sample()
        status["sensor_telemetry"]["sensors"]["radar"]["timing"] = {"delayed_after_ms": 500}
        session["sensors"][2]["ageMs"] = 500
        self.assertEqual(check_sensors(session, status)[1], "radar_not_live")


if __name__ == "__main__":
    unittest.main()
