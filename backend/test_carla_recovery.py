"""Connection fault and explicit handoff tests; never import live bootstrap."""
from __future__ import annotations

import ast
from copy import deepcopy
import json
from pathlib import Path
import queue
import tempfile
import threading
from types import SimpleNamespace as NS
import unittest
from unittest.mock import Mock

from backend.application.runtime.carla_runtime_provider import sensor_listener_state
from backend.application.runtime.execution_kernel import ExecutionError
from backend.application.runtime.opendrive_loads import replace_generated_world
from backend.infrastructure.carla.connection_health import ConnectionHealth
from backend.infrastructure.carla.existing_session import resolve_existing_session
from backend.test_connection_preservation import namespace
from backend.test_opendrive_loads import MAP, SHA


def stream_presets():
    path = (Path(__file__).resolve().parents[1] / "services/simulation-service/bootstrap.py")
    tree = ast.parse(path.read_text(encoding="utf-8-sig"))
    node = next(n for n in tree.body if isinstance(n, ast.AnnAssign)
                and isinstance(n.target, ast.Name) and n.target.id == "STREAM_PRESETS")
    return ast.literal_eval(node.value)


def load(names, ns):
    path = (Path(__file__).resolve().parents[1] / "services/simulation-service/bootstrap.py")
    tree = ast.parse(path.read_text(encoding="utf-8-sig"))
    nodes = [n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name in names]
    for node in nodes:
        node.decorator_list = []
    exec(compile(ast.Module(body=nodes, type_ignores=[]), str(path), "exec"), ns)
    return ns


class OpenDriveListenerHandoffTests(unittest.TestCase):
    """Use the actual bootstrap handoff, without native clients or worker startup."""

    def setUp(self):
        self.events = []
        settings = lambda: NS(synchronous_mode=False)
        self.old = NS(id=10, get_settings=settings, get_actor=lambda actor_id: self.actors.get(actor_id))
        self.new = NS(id=11, get_settings=settings, get_map=lambda: NS(name="pad", to_opendrive=MAP.decode))
        self.client = NS(get_world=Mock(return_value=self.old), generate_opendrive_world=Mock(side_effect=self.generate))
        self.anchor = NS(id=26, type_id="sensor.other.gnss", is_alive=True, is_listening=False,
                         stop=Mock(), destroy=Mock())
        self.actors = {26: self.anchor}
        self.camera = self.sensor(27, "sensor.camera.rgb", self.anchor)
        self.state = NS(world=self.old, client=self.client, connection_lock=threading.Lock(),
                        camera=self.camera, camera_anchor=self.anchor, ego=None, collision_sensor=None,
                        actors=[self.anchor, self.camera], sensor_actors={}, autopilot_enabled=False,
                        ai_loop={"enabled": False}, connected_at=1.)
        self.expected = {"gatewayId": "gateway", "source": {"worldId": "10", "cameraId": 27, "egoId": None},
                         "sensors": [{"kind": "camera", "sensorId": None, "parentId": None, "generation": None}]}
        self.ns = load({"generate_opendrive_operation", "_owned_opendrive_streams", "sensor_blueprint_id"},
                       dict(state=self.state, keyboard_control=NS(active=False), mutation_gate=Mock(),
                            sensor_listener_state=sensor_listener_state,
                            engine_session_service=NS(gateway_id="gateway"), ExecutionError=ExecutionError,
                            set_phase=Mock(), replace_generated_world=replace_generated_world,
                            discard_previous_world_session=Mock(side_effect=lambda: self.events.append("discard")),
                            _connection_health=Mock(), time=NS(time=lambda: 2.), spawn_camera=Mock(return_value=True)))

    def sensor(self, actor_id, model, parent):
        def stop():
            self.events.append(("stop", actor_id))
            actor.is_listening = False
        actor = NS(id=actor_id, type_id=model, is_alive=True, is_listening=True, parent=parent,
                   stop=Mock(side_effect=stop), destroy=Mock())
        self.actors[actor_id] = actor
        return actor

    def generate(self, _text):
        self.events.append("generate")
        self.client.get_world.return_value = self.new
        return self.new

    def load_map(self):
        return self.ns["generate_opendrive_operation"](self.expected, MAP.decode(), SHA, "unused")

    def test_spectator_camera_stops_before_replacement_not_anchor_or_foreign_listener(self):
        other = self.sensor(41, "sensor.camera.rgb", self.anchor)
        self.assertEqual(self.load_map()["worldId"], "11")
        self.assertEqual(self.events, [("stop", 27), "generate", "discard"])
        self.ns["spawn_camera"].assert_called_once_with(attached=False)
        other.stop.assert_not_called()
        self.anchor.stop.assert_not_called()
        for actor in self.actors.values():
            actor.destroy.assert_not_called()

    def test_owned_vehicle_streams_only_stop_once_before_generation(self):
        ego = NS(id=31, type_id="vehicle.tesla.model3", is_alive=True)
        self.actors[ego.id] = self.state.ego = self.camera.parent = ego
        self.state.camera_anchor = None
        radar = self.sensor(32, "sensor.other.radar", ego)
        collision = self.sensor(33, "sensor.other.collision", ego)
        self.state.actors = [ego, self.camera, radar, collision]
        self.state.collision_sensor = collision
        self.state.sensor_actors = {"radar": radar}
        self.expected["source"]["egoId"] = ego.id
        self.expected["sensors"] = [dict(kind=k, sensorId=i, parentId=ego.id, generation=3)
                                    for k, i in (("camera", 27), ("radar", 32))]
        self.load_map()
        self.assertCountEqual(self.events[:-2], [("stop", i) for i in (27, 32, 33)])
        self.assertEqual(self.events[-2:], ["generate", "discard"])
        for sensor in (self.camera, radar, collision):
            sensor.stop.assert_called_once_with()
            sensor.destroy.assert_not_called()

    def test_unregistered_proxy_with_same_id_cannot_stop_or_generate(self):
        self.state.camera = self.sensor(self.camera.id, self.camera.type_id, self.anchor)
        with self.assertRaises(ExecutionError):
            self.load_map()
        self.assertEqual(self.events, [])
        self.client.generate_opendrive_world.assert_not_called()

    def test_native_parent_change_rejects_before_stop(self):
        self.actors[27] = NS(id=27, type_id=self.camera.type_id, parent=NS(id=999), is_alive=True)
        with self.assertRaises(ExecutionError):
            self.load_map()
        self.assertEqual(self.events, [])

    def test_stalled_listener_quarantines_old_handles_without_generation(self):
        self.camera.stop.side_effect = None
        self.assertIsNone(self.load_map())
        self.camera.stop.assert_called_once_with()
        self.client.generate_opendrive_world.assert_not_called()
        self.assertIsNone(self.state.world)
        self.assertTrue(self.state.resume_failed)
        self.ns["spawn_camera"].assert_not_called()

    def test_unknown_subscription_state_rejects_without_writing(self):
        self.camera.is_listening = None
        with self.assertRaises(ExecutionError):
            self.load_map()
        self.assertEqual(self.events, [])
        self.client.generate_opendrive_world.assert_not_called()

    def test_carla_method_listener_read_before_and_after_stop(self):
        status = Mock(side_effect=[True, False])
        self.camera.is_listening = status
        self.camera.stop.side_effect = lambda: self.events.append(("stop", 27))
        self.assertEqual(self.load_map()["worldId"], "11")
        self.assertEqual(status.call_count, 2)
        self.assertEqual(self.events, [("stop", 27), "generate", "discard"])

    def test_carla_method_already_unsubscribed_does_not_stop(self):
        self.camera.is_listening = Mock(return_value=False)
        self.assertEqual(self.load_map()["worldId"], "11")
        self.camera.stop.assert_not_called()

    def test_carla_method_missing_readback_after_stop_quarantines(self):
        self.camera.is_listening = Mock(side_effect=[True, RuntimeError("readback unavailable")])
        self.camera.stop.side_effect = None
        self.assertIsNone(self.load_map())
        self.camera.stop.assert_called_once_with()
        self.client.generate_opendrive_world.assert_not_called()
        self.assertTrue(self.state.resume_failed)

    def test_carla_method_integer_zero_is_not_unsubscribe_confirmation(self):
        self.camera.is_listening = Mock(side_effect=[True, 0])
        self.camera.stop.side_effect = None
        self.assertIsNone(self.load_map())
        self.client.generate_opendrive_world.assert_not_called()
        self.assertTrue(self.state.resume_failed)

    def test_late_sync_takeover_fences_before_unsubscribe(self):
        self.old.get_settings = Mock(side_effect=[NS(synchronous_mode=False), NS(synchronous_mode=True)])
        with self.assertRaises(ExecutionError):
            self.load_map()
        self.assertEqual(self.events, [])
        self.client.generate_opendrive_world.assert_not_called()

    def test_sync_takeover_during_retirement_blocks_generation(self):
        def takeover():
            self.camera.is_listening = False
            self.old.get_settings = lambda: NS(synchronous_mode=True)
        self.camera.stop.side_effect = takeover
        self.assertIsNone(self.load_map())
        self.camera.stop.assert_called_once_with()
        self.client.generate_opendrive_world.assert_not_called()
        self.assertTrue(self.state.resume_failed)

    def test_generation_timeout_never_stops_a_reused_sensor_id_again(self):
        self.client.generate_opendrive_world.side_effect = TimeoutError
        self.assertIsNone(self.load_map())
        self.assertEqual(self.events, [("stop", 27), "discard"])
        self.camera.destroy.assert_not_called()
        self.assertIsNone(self.state.client)
        self.ns["spawn_camera"].assert_not_called()


class HealthTests(unittest.TestCase):
    def setUp(self):
        self.now = 1.0
        self.health = ConnectionHealth(clock=lambda: self.now)

    def snapshot(self, **options):
        return self.health.snapshot(transport_open=True, session_present=True, world_id=9, **options)

    def test_open_port_alone_is_never_healthy(self):
        item = self.snapshot()
        self.assertFalse(item["connected"])
        self.assertEqual(item["status"], "waiting")
        self.assertFalse(item["frame_progressing"])

    def test_one_or_two_failures_do_not_admit_reconnect(self):
        self.health.observe_rpc(True, world_id=9)
        self.health.observe_frame(10, world_id=9)
        for _ in range(2):
            self.health.observe_rpc(False, error="slow RPC")
            self.assertFalse(self.health.begin_reconnect())
            self.assertEqual(self.snapshot()["status"], "degraded")
        self.health.observe_rpc(True, world_id=9)
        self.assertEqual(self.snapshot()["consecutive_failures"], 0)

    def test_single_inflight_and_cooldown_bound_reconnects(self):
        for _ in range(3):
            self.health.observe_rpc(False)
        self.assertTrue(self.health.begin_reconnect())
        self.assertFalse(self.health.begin_reconnect())
        self.assertFalse(self.snapshot()["connected"])
        self.health.finish_reconnect()
        self.assertFalse(self.health.begin_reconnect())
        self.now += 15
        self.assertTrue(self.health.begin_reconnect())

    def test_rpc_freshness_and_world_identity_are_independent_of_port(self):
        self.health.observe_rpc(True, world_id=8)
        self.assertFalse(self.snapshot()["connected"])
        self.health.observe_rpc(True, world_id=9)
        self.assertTrue(self.snapshot()["connected"])
        self.now += 30
        self.assertFalse(self.snapshot()["connected"])

    def test_stalled_world_frames_do_not_trigger_reconnect_or_invent_progress(self):
        self.health.observe_rpc(True, world_id=9)
        self.health.observe_frame(10, world_id=9)
        self.now += 8
        self.health.observe_frame(10, world_id=9)
        item = self.snapshot(sensor_statuses={"camera": "stale", "lidar": "live"})
        self.assertEqual(item["status"], "stalled")
        self.assertEqual(item["sensors"], {"camera": "stale", "lidar": "live"})
        self.assertFalse(self.health.begin_reconnect())
        self.health.observe_frame(11, world_id=9)
        self.assertEqual(self.snapshot()["status"], "healthy")

    def test_older_frame_cannot_refresh_world_progress(self):
        self.health.observe_rpc(True, world_id=9)
        self.health.observe_frame(10, world_id=9)
        self.now += 8
        self.health.observe_frame(9, world_id=9)
        self.assertEqual(self.snapshot()["frame"], 10)
        self.assertEqual(self.snapshot()["status"], "stalled")


def manifest_fixture():
    cfg = {"camera": {"enabled": True}, "lidar": {"enabled": True},
           "gnss": {"enabled": True}, "radar": {"enabled": False}}
    stream = {"preset": "balanced", "width": 1280, "height": 720, "fps": 20, "quality": 74, "fov": 86}
    ego = NS(id=26, type_id="vehicle.tesla.model3", is_alive=True, attributes={}, destroy=Mock(), listen=Mock())
    attributes = {"image_size_x": "1280", "image_size_y": "720", "fov": "86", "sensor_tick": "0.05"}
    camera = NS(id=30, type_id="sensor.camera.rgb", is_alive=True, parent=ego, attributes=attributes, destroy=Mock(), listen=Mock())
    lidar = NS(id=31, type_id="sensor.lidar.ray_cast", is_alive=True, parent=ego, attributes={"range": "80"}, destroy=Mock(), listen=Mock())
    gnss = NS(id=29, type_id="sensor.other.gnss", is_alive=True, parent=ego, attributes={}, destroy=Mock(), listen=Mock())
    actors = {a.id: a for a in (ego, camera, lidar, gnss)}
    world = NS(id=9, get_actor=Mock(side_effect=lambda actor_id: actors.get(actor_id)),
               get_map=Mock(return_value=NS(name="/Game/Carla/Maps/Town10HD_Opt")),
               spawn_actor=Mock(side_effect=AssertionError("resume must not spawn")))
    manifest = {"version": 1, "world_id": 9,
        "ego": {"id": 26, "type_id": ego.type_id},
        "camera": {"id": 30, "type_id": camera.type_id, "parent_id": 26, "attributes": dict(attributes)},
        "sensors": {"lidar": {"id": 31, "type_id": lidar.type_id, "parent_id": 26, "attributes": {"range": "80"}},
                    "gnss": {"id": 29, "type_id": gnss.type_id, "parent_id": 26}},
        "collision": None, "stream_config": deepcopy(stream), "sensor_configs": deepcopy(cfg)}
    return world, actors, manifest, cfg, stream


class ManifestTests(unittest.TestCase):
    def test_exact_manifest_resolves_without_engine_mutation(self):
        world, actors, manifest, cfg, stream = manifest_fixture()
        result = resolve_existing_session(world, manifest, sensor_configs=cfg, stream_config=stream)
        self.assertIs(result["ego"], actors[26])
        self.assertIs(result["camera"], actors[30])
        self.assertIs(result["sensors"]["lidar"], actors[31])
        world.spawn_actor.assert_not_called()
        for actor in actors.values():
            actor.destroy.assert_not_called(); actor.listen.assert_not_called()

    def test_720p30_handoff_uses_native_tick_without_changing_ego(self):
        world, actors, manifest, cfg, _ = manifest_fixture()
        stream = stream_presets()["720p30"]
        manifest["stream_config"] = stream
        for attributes in (manifest["camera"]["attributes"], actors[30].attributes):
            attributes["sensor_tick"] = "0.033333"
        result = resolve_existing_session(world, manifest, sensor_configs=cfg, stream_config=stream)
        self.assertIs(result["camera"], actors[30])
        self.assertIs(result["ego"], actors[26])
        world.spawn_actor.assert_not_called()
        actors[30].attributes["sensor_tick"] = manifest["camera"]["attributes"]["sensor_tick"] = "0.05"
        with self.assertRaisesRegex(ValueError, "sensor_tick"):
            resolve_existing_session(world, manifest, sensor_configs=cfg, stream_config=stream)

    def test_wrong_world_type_parent_alive_and_duplicate_are_rejected(self):
        for defect in ("world", "type", "parent", "dead", "duplicate"):
            world, actors, manifest, cfg, stream = manifest_fixture()
            if defect == "world": manifest["world_id"] = 10
            elif defect == "type": manifest["camera"]["type_id"] = "sensor.other.gnss"
            elif defect == "parent": actors[31].parent = NS(id=999)
            elif defect == "dead": actors[30].is_alive = False
            else: manifest["sensors"]["gnss"]["id"] = 31
            with self.subTest(defect=defect), self.assertRaises(ValueError):
                resolve_existing_session(world, manifest, sensor_configs=cfg, stream_config=stream)
            world.spawn_actor.assert_not_called()
            for actor in actors.values(): actor.listen.assert_not_called()

    def test_actual_attributes_and_all_enabled_sensor_configs_must_match(self):
        for defect in ("attributes", "resolution", "config", "missing", "disabled"):
            world, actors, manifest, cfg, stream = manifest_fixture()
            if defect == "attributes": actors[31].attributes["range"] = "120"
            elif defect == "resolution": actors[30].attributes["image_size_x"] = "1920"
            elif defect == "config": manifest["sensor_configs"]["camera"]["enabled"] = False
            elif defect == "missing": del manifest["sensors"]["gnss"]
            else: manifest["sensors"]["radar"] = manifest["sensors"]["gnss"]
            with self.subTest(defect=defect), self.assertRaises(ValueError):
                resolve_existing_session(world, manifest, sensor_configs=cfg, stream_config=stream)


class StreamPresetTests(unittest.TestCase):
    def setUp(self):
        self.presets = stream_presets()
        self.balanced, self.requested = self.presets["balanced"], self.presets["720p30"]
        self.ego, self.old_camera, self.new_camera = NS(id=15), NS(id=19), NS(id=22, listen=Mock())
        self.blueprint = NS(set_attribute=Mock())
        self.world = NS(id=9, spawn_actor=Mock(return_value=self.new_camera),
                        get_blueprint_library=lambda: NS(find=lambda *_: self.blueprint))
        self.state = NS(world=self.world, ego=self.ego, camera=self.old_camera,
                        sensors={}, actors=[self.old_camera], stream_config=dict(self.balanced), users=[])
        self.pending = []

        def submit(name, detail, callback):
            self.pending.append(callback)
            return {"ok": True, "accepted": True, "operation": {"id": "fixture-op", "name": name}}

        self.ns = load({"configure_stream_value", "apply_stream_config", "spawn_camera", "load_persistent_state"}, {
            "state": self.state, "STREAM_PRESETS": self.presets, "DEFAULT_STREAM_PRESET": "balanced", "json": json,
            "time": NS(time=lambda: 12.), "ensure_world": lambda: self.world, "carla": NS(Transform=tuple),
            "ego_follow_camera_transform": lambda: "mount", "cleanup_camera": Mock(side_effect=self.cleanup),
            "cleanup_actor": Mock(), "submit_carla_operation": submit, "record_event": Mock(),
            "register_sensor_telemetry": Mock(return_value=(22, 15, 2, True)),
            "_camera_geometry": Mock(), "_sensor_telemetry": Mock(), "initialize_camera_encoder": Mock(),
            "set_phase": Mock(), "checkpoint_session": Mock(), "camera_callback": Mock(),
        })

    def cleanup(self):
        self.state.camera = self.state.camera_anchor = None

    def test_720p30_applies_after_native_rebuild_and_preserves_image_settings(self):
        self.assertEqual(self.requested, {"preset": "720p30", "width": 1280, "height": 720,
                                         "fps": 30, "quality": 74, "fov": 86})
        queued = self.ns["configure_stream_value"]("720p30")
        self.assertTrue(queued["accepted"])
        self.assertEqual(queued["operation"]["id"], "fixture-op")
        self.assertEqual(self.state.stream_config, self.balanced)
        self.ns["record_event"].assert_not_called()
        self.world.spawn_actor.assert_not_called()
        self.assertEqual(self.pending.pop()(), {"ok": True, "stream": self.requested})
        self.assertEqual(self.state.stream_config, self.requested)
        self.assertIs(self.state.camera, self.new_camera)
        self.assertIs(self.state.ego, self.ego)
        self.world.spawn_actor.assert_called_once_with(self.blueprint, "mount", attach_to=self.ego)
        attributes = dict(call.args for call in self.blueprint.set_attribute.call_args_list)
        self.assertEqual(attributes, {"image_size_x": "1280", "image_size_y": "720", "fov": "86",
                                      "sensor_tick": str(1 / 30)})
        self.ns["record_event"].assert_called_once()
        self.ns["checkpoint_session"].assert_not_called()

    def test_native_spawn_failure_preserves_old_camera_and_prior_stream(self):
        self.world.spawn_actor.side_effect = RuntimeError("fixture rejection")
        self.ns["configure_stream_value"]("720p30")
        result = self.pending.pop()()
        self.assertFalse(result["ok"])
        self.assertTrue(result["camera_restored"])
        self.assertIn("fixture rejection", result["error"])
        self.assertEqual(self.state.stream_config, self.balanced)
        self.assertIs(self.state.camera, self.old_camera)
        self.ns["record_event"].assert_not_called()
        self.ns["cleanup_camera"].assert_not_called()

    def test_listener_failure_rebinds_previous_stream_settings(self):
        self.new_camera.listen.side_effect = RuntimeError("fixture listener failure")
        fallback = NS(id=23, listen=Mock())
        self.world.spawn_actor.side_effect = [self.new_camera, fallback]
        self.ns["configure_stream_value"]("720p30")
        result = self.pending.pop()()
        self.assertFalse(result["ok"])
        self.assertTrue(result["camera_restored"])
        self.assertIn("fixture listener failure", result["error"])
        self.assertEqual(self.state.stream_config, self.balanced)
        self.assertIs(self.state.camera, fallback)
        self.blueprint.set_attribute.assert_called_with("sensor_tick", str(1 / 20))
        self.ns["record_event"].assert_not_called()

    def test_only_named_720p30_is_restored_above_24_fps(self):
        with tempfile.TemporaryDirectory() as directory:
            self.ns["DATA_FILE"] = file = Path(directory) / "platform_state.json"
            for stream, expected in (
                (self.requested, self.requested),
                ({**self.requested, "quality": 66}, self.balanced),
                ({**self.balanced, "fps": 30}, self.balanced),
                (self.presets["ultra"], self.presets["ultra"]),
            ):
                with self.subTest(stream=stream):
                    self.state.stream_config = dict(self.balanced)
                    file.write_text(json.dumps({"stream_config": stream}), encoding="utf-8")
                    self.ns["load_persistent_state"]()
                    self.assertEqual(self.state.stream_config, expected)


class BootstrapRecoveryTests(unittest.TestCase):
    def test_health_probe_rejects_replaced_server_before_settings_rpc(self):
        ns, _, world, client, _, _, _ = namespace()
        client.get_server_version.return_value = "0.9.16"
        ns["_connection_health"] = Mock()
        load({"_carla_connection_healthy"}, ns)
        self.assertFalse(ns["_carla_connection_healthy"]())
        world.get_settings.assert_not_called()
        self.assertFalse(ns["_connection_health"].observe_rpc.call_args.args[0])

    def test_explicit_resume_checks_sdk_before_reading_native_world(self):
        ns, state, _, _, fresh, _, _ = namespace(connected=False)
        fresh.get_client_version.return_value = "0.9.16"
        ns.update(json=json, discard_previous_world_session=Mock(), _connection_health=ConnectionHealth())
        load({"resume_existing_session"}, ns)
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "resume.json"
            path.write_text(json.dumps(manifest_fixture()[2]), encoding="utf-8")
            self.assertFalse(ns["resume_existing_session"](path))
        self.assertTrue(state.resume_failed)
        self.assertIn("CARLA SDK", state.last_error)
        fresh.get_world.assert_not_called()

    def test_replaced_world_drops_old_actors_without_destroying_any_id(self):
        ns, state, _, existing, fresh, _, _ = namespace()
        replacement = NS(id=10, get_map=Mock(return_value=NS(name="Town10HD_Opt")))
        existing.get_world.return_value = fresh.get_world.return_value = replacement
        old_ego = state.ego
        old_ego.destroy = Mock(side_effect=AssertionError("old ID must not destroy in new world"))
        old_camera = state.camera
        old_camera.destroy = Mock(side_effect=AssertionError("do not destroy old camera"))
        state.actors = [old_ego, old_camera]
        state.scenario_actors = [old_ego]
        state.h264_packet_queue = queue.Queue()
        state.h264_packet_queue.put(b"old TS packet")
        ns.update(queue=queue)
        load({"discard_previous_world_session"}, ns)
        self.assertTrue(ns["connect"]())
        self.assertIsNone(state.ego)
        self.assertNotEqual(state.camera, old_camera)
        self.assertEqual(state.sensor_actors, {})
        self.assertEqual(state.actors, [])
        self.assertFalse(state.has_frame)
        self.assertTrue(state.h264_packet_queue.empty())
        old_ego.destroy.assert_not_called(); old_camera.destroy.assert_not_called()

    def test_failed_connect_cannot_hide_old_world_identity_on_next_attempt(self):
        ns, state, _, existing, fresh, _, _ = namespace()
        existing.get_world.side_effect = RuntimeError("lost server")
        fresh.get_world.side_effect = RuntimeError("server still loading")
        self.assertFalse(ns["connect"]())
        self.assertEqual(state.session_world_id, 9)
        fresh.get_world.side_effect = None
        fresh.get_world.return_value = NS(id=10, get_map=Mock(return_value=NS(name="Town10HD_Opt")))
        self.assertTrue(ns["connect"]())
        self.assertIsNone(state.ego)

    def test_dead_camera_is_recovered_even_with_non_none_proxy(self):
        ns, state, _, _, _, _, _ = namespace()
        state.camera.is_alive = False
        ns["spawn_camera"] = Mock(return_value=True)
        load({"ensure_camera"}, ns)
        self.assertTrue(ns["ensure_camera"]())
        ns["spawn_camera"].assert_called_once_with(attached=True)

    def test_failed_manifest_resume_blocks_connect_and_no_listener_mutates(self):
        ns, state, _, _, fresh, _, _ = namespace(connected=False)
        world, actors, manifest, cfg, stream = manifest_fixture()
        manifest["world_id"] = 999
        state.sensors, state.stream_config = cfg, stream
        fresh.get_world.return_value = world
        ns.update(json=json, resolve_existing_session=resolve_existing_session,
                  discard_previous_world_session=Mock(), _connection_health=ConnectionHealth(),
                  initialize_camera_encoder=Mock())
        load({"resume_existing_session"}, ns)
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "resume.json"
            path.write_text(json.dumps(manifest), encoding="utf-8")
            self.assertFalse(ns["resume_existing_session"](path))
        self.assertTrue(state.resume_failed)
        self.assertFalse(ns["connect"]())
        ns["initialize_camera_encoder"].assert_not_called()
        for actor in actors.values(): actor.listen.assert_not_called()

    def test_successful_explicit_resume_rebinds_same_ids_without_spawn_or_destroy(self):
        ns, state, _, _, fresh, _, _ = namespace(connected=False)
        world, actors, manifest, cfg, stream = manifest_fixture()
        manifest["safety_stop"] = {"reason": "collision", "actor_id": 77}
        state.sensors, state.stream_config = cfg, stream
        state.lidar_lock = threading.Lock()
        state.lidar_generation = 5
        state.lidar_source = None
        state.phase = "未启动"
        fresh.get_world.return_value = world
        cache = Mock()
        ns.update(json=json, resolve_existing_session=resolve_existing_session,
            discard_previous_world_session=Mock(), _connection_health=ConnectionHealth(),
            _sensor_telemetry=cache, initialize_camera_encoder=Mock(),
            invalidate_lidar_source=Mock(),
            register_sensor_telemetry=Mock(side_effect=lambda kind, actor, parent: (actor.id, parent.id, 1, True)),
            camera_callback=Mock(), lidar_callback=Mock(), sensor_telemetry_callback=Mock(),
            logger=Mock(), ego_collision_callback=Mock())
        load({"resume_existing_session", "listen_to_ego_collisions", "collision_source"}, ns)
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "resume.json"
            path.write_text(json.dumps(manifest), encoding="utf-8")
            self.assertTrue(ns["resume_existing_session"](path))
        self.assertIs(state.ego, actors[26])
        self.assertTrue(state.emergency_stop_active)
        self.assertEqual((state.emergency_stop_reason, state.emergency_stop_actor), ("collision", 77))
        self.assertIs(state.camera, actors[30])
        self.assertIs(state.sensor_actors["lidar"], actors[31])
        self.assertEqual(state.lidar_source, (31, 26, 5))
        self.assertFalse(state.resume_failed)
        self.assertEqual(state.session_world_id, 9)
        for actor in actors.values(): actor.destroy.assert_not_called()
        for actor_id in (30, 31, 29): actors[actor_id].listen.assert_called_once()
        world.spawn_actor.assert_not_called()
        ns["initialize_camera_encoder"].assert_called_once()


    def test_spectator_manifest_resumes_exact_camera_and_anchor_without_ego(self):
        ns, state, _, _, fresh, _, _ = namespace(connected=False)
        world, actors, manifest, cfg, stream = manifest_fixture()
        anchor, camera = actors[29], actors[30]
        anchor.parent, camera.parent = None, anchor
        manifest.update(mode="spectator", ego=None, sensors={},
                        camera_anchor={"id": anchor.id, "type_id": anchor.type_id, "parent_id": None})
        manifest["camera"]["parent_id"] = anchor.id
        state.sensors, state.stream_config = cfg, stream
        fresh.get_world.return_value = world
        ns.update(json=json, resolve_existing_session=resolve_existing_session,
            discard_previous_world_session=Mock(), _connection_health=ConnectionHealth(),
            _sensor_telemetry=Mock(), initialize_camera_encoder=Mock(), invalidate_lidar_source=Mock(),
            register_sensor_telemetry=Mock(return_value=("camera", camera.id, anchor.id)),
            camera_callback=Mock(), logger=Mock())
        load({"resume_existing_session"}, ns)
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "spectator.json"
            path.write_text(json.dumps(manifest), encoding="utf-8")
            self.assertTrue(ns["resume_existing_session"](path))
        self.assertIsNone(state.ego)
        self.assertIs(state.camera_anchor, anchor)
        self.assertIs(state.camera, camera)
        self.assertEqual(state.actors, [anchor, camera])
        ns["register_sensor_telemetry"].assert_called_once_with("camera", camera, anchor, requires_ego=False)
        camera.listen.assert_called_once()
        world.spawn_actor.assert_not_called()


if __name__ == "__main__":
    unittest.main()
