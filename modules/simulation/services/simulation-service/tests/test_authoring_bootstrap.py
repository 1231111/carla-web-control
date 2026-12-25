"""Import the real gateway wiring in disposable processes with CARLA forbidden.

The installed SDK supplies value types only. All world/Actor handles below are
explicit local substitutes; these checks are not native execution evidence.
"""
import os
from pathlib import Path
import subprocess
import sys
from textwrap import dedent


PRELUDE = """
from types import SimpleNamespace as NS
from unittest.mock import Mock, patch
import carla

client_blocker = patch.object(carla, "Client", side_effect=AssertionError("CARLA connection forbidden"))
client_calls = client_blocker.start()
network_blocker = patch("socket.create_connection", side_effect=AssertionError("Network connection forbidden"))
network_calls = network_blocker.start()
import bootstrap as b

class Handle:
    def __init__(self, number, model, parent=None, attributes=None):
        self.id, self.type_id, self.parent = number, model, parent
        self.attributes = attributes or {}
        self.is_alive = True
        self.bounding_box = carla.BoundingBox(carla.Location(z=.75), carla.Vector3D(2., 1., .75))
    def __getattr__(self, name):
        raise AssertionError("Unexpected native handle access: " + name)

world = Handle(991, "world")
ego = Handle(7, "vehicle.tesla.model3")
mount = carla.Transform(carla.Location(x=-5., z=2.8), carla.Rotation(pitch=-14.))
camera = Handle(17, "sensor.camera.rgb", ego, {
    "image_size_x": "960", "image_size_y": "540", "fov": "86", "sensor_tick": "0.05"})
lidar = Handle(18, "sensor.lidar.ray_cast", ego, {
    "range": "80", "channels": "32", "rotation_frequency": "10", "points_per_second": "10000"})
radar = Handle(19, "sensor.other.radar", ego, {"range": "100", "sensor_tick": "0.1"})
collision = Handle(20, "sensor.other.collision", ego)
# Explicit pre-existing idle connection cache, not a live connection assertion.
b.state.runtime_cache = {"rpc_port_open": True}
b.state.phase = "摄像机流已就绪"
"""


def probe(tmp_path, body):
    env = {key: value for key, value in os.environ.items()
           if not key.startswith(("AISTAR_", "CARLA_", "AW_HIL_", "AW_CLOUD_"))}
    env.update(AISTAR_DATA_DIR=str(tmp_path), CARLA_ROOT=str(tmp_path),
               AISTAR_SESSION_CHECKPOINT_FILE=str(tmp_path / "session-resume.json"),
               AISTAR_AUTO_START_CARLA="0", AISTAR_AUTO_CONNECT_CARLA="0")
    code = PRELUDE + dedent(body) + "\nassert client_calls.call_count == network_calls.call_count == 0\n"
    result = subprocess.run([sys.executable, "-B", "-E", "-X", "utf8", "-c", code],
        cwd=Path(__file__).resolve().parents[1], env=env, timeout=30,
        capture_output=True, encoding="utf-8", errors="replace")
    assert result.returncode == 0, result.stdout + result.stderr


def test_pinned_requirements_import_real_bootstrap_and_new_backend_wiring(tmp_path):
    probe(tmp_path, """
        from PIL import Image
        from application.runtime.authoring_backend import AuthoringBackend
        from main import app
        assert isinstance(b.authoring_backend, AuthoringBackend)
        assert b.carla_runtime_provider._authoring_backend is b.authoring_backend
        assert b.engine_execution_service._capture_preparation_source == b.authoring_backend.capture_preparation_source
        assert b.engine_execution_service._read_preparation_session == b.authoring_backend.read_preparation_source
        assert b.authoring_runtime_handles()["client"] is None
        assert b.engine_session_service.snapshot()["connected"] is False
        assert Image.new("RGB", (1, 1)).size == (1, 1)
        assert "/api/engine/execution/status" in app.openapi()["paths"]
    """)
    assert (tmp_path / "platform_state.json").is_file()


def test_every_authoring_adoption_stage_is_local_and_retains_only_current_handles(tmp_path):
    probe(tmp_path, """
        b.state.world = Handle(990, "old-world")
        b.state.actors = [Handle(101, "old-actor")]
        b.adopt_authoring_handles("streams-retired", b.state.world, None, {}, None)
        assert [actor.id for actor in b.state.actors] == [101]
        b.adopt_authoring_handles("world-loaded", world, None, {}, None)
        assert b.state.world is world and b.state.ego is None and b.state.actors == []
        b.adopt_authoring_handles("ego-created", world, ego, {}, None)
        b.adopt_authoring_handles("sensors-created", world, ego, {"camera": camera, "lidar": lidar}, collision)
        handles = b.authoring_runtime_handles()
        assert handles["world"] is world and handles["ego"] is ego and handles["camera"] is camera
        assert handles["sensors"] == {"camera": camera, "lidar": lidar}
        assert handles["collisionSensor"] is collision
        assert {actor.id for actor in b.state.actors} == {7, 17, 18, 20}
        b.adopt_authoring_handles("actors-cleaned", world, None, {}, None)
        assert b.state.world is world and b.state.ego is None
        assert b.state.camera is None and b.state.collision_sensor is None and b.state.actors == []
    """)


def test_registered_generation_matches_real_engine_session_after_sensors_created(tmp_path):
    probe(tmp_path, """
        b.state.sensors = {kind: {"enabled": True} for kind in ("camera", "lidar", "radar")}
        b.adopt_authoring_handles("world-loaded", world, None, {}, None)
        b.adopt_authoring_handles("ego-created", world, ego, {}, None)
        registrations = {kind: b.register_authoring_sensor(kind, actor, ego, mount)
                         for kind, actor in (("camera", camera), ("lidar", lidar), ("radar", radar), ("collision", collision))}
        b.adopt_authoring_handles("sensors-created", world, ego,
                                 {"camera": camera, "lidar": lidar, "radar": radar}, collision)
        identity = b.authoring_local_identity()
        assert identity["source"] == {"worldId": "991", "egoId": 7, "cameraId": 17}
        for kind, sensor in (("camera", camera), ("lidar", lidar), ("radar", radar)):
            row = next(row for row in identity["sensors"] if row["kind"] == kind)
            assert row["sensorId"] == sensor.id and row["parentId"] == ego.id
            assert row["generation"] == registrations[kind]["generation"], (identity, registrations)
        assert b.camera_view_source()[0] == "991"
        assert b.camera_view_source()[1][:3] == (17, 7, registrations["camera"]["generation"])
        assert b.collision_source()[:5] == (id(world), id(ego), id(collision), 991, 7)
    """)


def test_callbacks_capture_exact_registered_sources_and_late_camera_frames_are_rejected(tmp_path):
    probe(tmp_path, """
        b.state.sensors = {kind: {"enabled": True} for kind in ("camera", "lidar", "radar")}
        b.adopt_authoring_handles("world-loaded", world, None, {}, None)
        b.adopt_authoring_handles("ego-created", world, ego, {}, None)
        registrations = {kind: b.register_authoring_sensor(kind, actor, ego, mount)
                         for kind, actor in (("camera", camera), ("lidar", lidar), ("radar", radar), ("collision", collision))}
        b.adopt_authoring_handles("sensors-created", world, ego,
                                 {"camera": camera, "lidar": lidar, "radar": radar}, collision)
        image = object()
        old_camera_source = b.camera_view_source()[1]
        lidar_source = b.state.lidar_source
        collision_source = b.collision_source()
        with patch.object(b, "camera_callback") as cam, patch.object(b, "lidar_callback") as lid, \\
             patch.object(b, "sensor_telemetry_callback") as rad, patch.object(b, "ego_collision_callback") as hit:
            for registration in registrations.values():
                registration["callback"](image)
            cam.assert_called_once_with(image, old_camera_source)
            lid.assert_called_once_with(image, *lidar_source,
                telemetry_source=(lidar.id, ego.id, registrations["lidar"]["generation"], True))
            rad.assert_called_once_with("radar", image,
                (radar.id, ego.id, registrations["radar"]["generation"], True))
            hit.assert_called_once_with(image, collision_source)
        b.register_authoring_sensor("camera", camera, ego, mount)
        assert not b.telemetry_source_matches("camera", old_camera_source)
        encoder, detector = Mock(), Mock()
        with patch.object(b, "_live_video_encoder", encoder), patch.object(b, "_camera_detector", detector):
            registrations["camera"]["callback"](image)
        encoder.submit_image.assert_not_called()
        detector.submit_image.assert_not_called()
    """)


def test_camera_rigid_exclusion_uses_registered_new_camera_before_listener_starts(tmp_path):
    probe(tmp_path, """
        b.adopt_authoring_handles("world-loaded", world, None, {}, None)
        b.adopt_authoring_handles("ego-created", world, ego, {}, None)
        registration = b.register_authoring_sensor("camera", camera, ego, mount)
        b.adopt_authoring_handles("sensors-created", world, ego, {"camera": camera}, collision)
        source = b.camera_view_source()[1]
        geometry = b._camera_ego_exclusions[tuple(source)]
        assert geometry["status"] == "ready", geometry
        assert geometry["world_id"] == "991"
        assert source[2] == registration["generation"]
    """)
