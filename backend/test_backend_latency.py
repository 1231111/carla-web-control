"""No-engine regressions for independent genuine frames and O(1) health."""
from __future__ import annotations

import ast
import asyncio
from copy import deepcopy
from pathlib import Path
import threading
import time
from types import SimpleNamespace as NS
import unittest

from backend.infrastructure.carla.realtime_snapshot_cache import LatestSnapshotCache
from backend.infrastructure.carla.connection_health import ConnectionHealth
from backend.test_lidar_truth_alignment import namespace


def until(predicate, timeout=1):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if predicate():
            return
        time.sleep(.002)
    raise AssertionError('Test observation did not advance')


class BackendLatencyTests(unittest.TestCase):
    def setUp(self):
        self.caches = []
        self.release = threading.Event()

    def tearDown(self):
        self.release.set()
        for cache in self.caches:
            cache.stop(join_timeout=1)

    def cache(self, collect, **options):
        result = LatestSnapshotCache(collect, **options)
        self.caches.append(result)
        return result

    def test_blocked_heavy_collection_does_not_stop_actual_fast_frames(self):
        entered = threading.Event()
        def heavy():
            entered.set(); self.release.wait()
            return {'actors': ['slow world fixture']}
        slow = self.cache(heavy)
        frame = [1]
        fast = self.cache(lambda: {'world_id': 'a', 'frame_id': frame[0], 'ego': {'id': 26},
                                  'connected': True}, interval=.01, deduplicate_frame=True)
        slow.start(); self.assertTrue(entered.wait(1)); fast.start()
        until(lambda: fast.read_vehicle()['frame_id'] == 1)
        for value in range(2, 8):
            frame[0] = value
            until(lambda: fast.read_vehicle()['frame_id'] == value)
        self.assertTrue(slow.read_freshness()['in_flight'])
        self.assertEqual(fast.read_freshness()['sequence'], 7)

    def test_same_frame_and_backward_frame_do_not_renew_capture_or_busy_loop(self):
        clock, frame, calls = [10.], [9], []
        def collect():
            calls.append(1)
            return {'world_id': 'a', 'frame_id': frame[0], 'ego': {'id': 26}, 'connected': True}
        cache = self.cache(collect, interval=.01, monotonic=lambda: clock[0],
                           clock=lambda: clock[0] + 100, deduplicate_frame=True)
        cache.start(); until(lambda: cache.read_freshness()['sequence'] == 1)
        first = cache.read_freshness()
        clock[0] = 14.
        until(lambda: cache.diagnostics()['duplicates'] >= 2)
        frame[0] = 8
        until(lambda: cache.diagnostics()['rejected_frames'] >= 2)
        self.assertEqual(cache.read_freshness()['sequence'], 1)
        self.assertEqual(cache.read_freshness()['updated_at'], first['updated_at'])
        self.assertEqual(cache.read_freshness()['age_ms'], 4000)
        self.assertEqual(cache.read_freshness()['state'], 'stale')
        self.assertLess(len(calls), 40, 'duplicate frames must retain the collector wait')

    def test_world_or_ego_change_accepts_new_source_with_lower_frame(self):
        current = {'world_id': 'a', 'frame_id': 100, 'ego': {'id': 26}, 'connected': True}
        cache = self.cache(lambda: deepcopy(current), interval=.01, deduplicate_frame=True)
        cache.start(); until(lambda: cache.read_freshness()['sequence'] == 1)
        current.update(world_id='b', frame_id=1)
        until(lambda: cache.read_vehicle()['world_id'] == 'b')
        current.update(ego={'id': 99}, frame_id=0)
        until(lambda: (cache.read_vehicle()['ego'] or {}).get('id') == 99)
        self.assertEqual(cache.read_vehicle()['frame_id'], 0)

    def test_health_and_revision_do_not_copy_payload_or_call_sensor_overlay(self):
        class Heavy:
            def __deepcopy__(self, memo):
                raise AssertionError('Health copied world data')
        cache = self.cache(lambda: {}, read_telemetry=lambda: self.fail('Health invoked sensors'))
        cache._snapshot = {'actors': Heavy(), 'platform': Heavy()}
        for _ in range(50):
            self.assertEqual(cache.read_freshness()['state'], 'stopped')
            self.assertEqual(len(cache.revision()), 5)

    def test_slow_world_reader_copy_does_not_hold_publication_lock(self):
        entered = threading.Event()
        class Heavy:
            def __deepcopy__(_self, memo):
                entered.set(); self.release.wait()
                return 'copied'
        cache = self.cache(lambda: {})
        cache._snapshot = {'actors': Heavy()}
        reader = threading.Thread(target=cache.read, daemon=True)
        reader.start(); self.assertTrue(entered.wait(1))
        self.assertTrue(cache._lock.acquire(timeout=.1), 'world deepcopy held cache lock')
        cache._lock.release()
        self.assertEqual(cache.read_freshness()['state'], 'stopped')
        self.release.set(); reader.join(1)

    def test_production_fast_collector_avoids_world_details_and_validates_identity(self):
        ns, ego, _, world, _ = namespace()
        tree = ast.parse((Path(__file__).resolve().parents[1] / "services/simulation-service/bootstrap.py").read_text(encoding='utf-8-sig'))
        node = next(node for node in tree.body if isinstance(node, ast.FunctionDef) and node.name == 'fast_vehicle_snapshot')
        calls = []
        def health(runtime, frame, *, include_sensors, expected_world):
            self.assertIs(expected_world, world)
            calls.append(include_sensors)
            return {'connected': True}
        ns['connection_health_snapshot'] = health
        world.get_actors = lambda: self.fail('Fast collector enumerated Actors')
        ns['platform_snapshot'] = lambda: self.fail('Fast collector read platform')
        ns['runtime_status'] = lambda: self.fail('Fast collector probed processes')
        exec(compile(ast.Module(body=[node], type_ignores=[]), '<fast-fixture>', 'exec'), ns)
        ego_frame = world.frame.find(ego.id)
        ego_frame.transform.get_forward_vector = lambda: NS(x=.6, y=.64, z=.48)
        ego_frame.get_acceleration = lambda: NS(x=-2, y=0, z=.5)
        result = ns['fast_vehicle_snapshot']()
        self.assertEqual(result['frame_id'], 123)
        self.assertEqual(result['ego']['id'], ego.id)
        self.assertAlmostEqual(result['ego']['longitudinal_acceleration_mps2'], -.96)
        self.assertEqual(result['ego']['acceleration_source'], 'carla_actor_snapshot')
        self.assertEqual(result['world_id'], '77')
        self.assertEqual(calls, [False])
        ego_frame.get_acceleration = lambda: NS(x=float('nan'), y=0, z=.5)
        invalid = ns['fast_vehicle_snapshot']()['ego']
        self.assertNotIn('longitudinal_acceleration_mps2', invalid)
        self.assertEqual(invalid['speed_mps'], 1)
        def switched(runtime, frame, **kwargs):
            ns['state'].world = NS(id=88)
            return {'connected': True}
        ns['connection_health_snapshot'] = switched
        with self.assertRaisesRegex(ValueError, 'source changed'):
            ns['fast_vehicle_snapshot']()

    def test_world_switch_cannot_label_old_high_frame_as_new_world_health(self):
        monitor = ConnectionHealth()
        old, new = NS(id=77), NS(id=88)
        state = NS(world=new, runtime_cache={'rpc_port_open': True})
        ns = {'state': state, '_connection_health': monitor}
        tree = ast.parse((Path(__file__).resolve().parents[1] / "services/simulation-service/bootstrap.py").read_text(encoding='utf-8-sig'))
        node = next(node for node in tree.body if isinstance(node, ast.FunctionDef) and node.name == 'connection_health_snapshot')
        exec(compile(ast.Module(body=[node], type_ignores=[]), '<health-source-fixture>', 'exec'), ns)
        monitor.observe_rpc(True, world_id=88)
        with self.assertRaisesRegex(ValueError, 'source changed'):
            ns['connection_health_snapshot'](state.runtime_cache, NS(frame=50000),
                                             include_sensors=False, expected_world=old)
        with self.assertRaisesRegex(ValueError, 'episode'):
            ns['connection_health_snapshot'](state.runtime_cache, NS(id=77, frame=50000),
                                             include_sensors=False, expected_world=new)
        current = ns['connection_health_snapshot'](state.runtime_cache, NS(frame=2),
                                                  include_sensors=False, expected_world=new)
        self.assertEqual(current['frame'], 2)
        self.assertEqual(current['status'], 'healthy')

    def test_rpc_failure_count_and_sequence_are_actual_probes_not_status_reads(self):
        health = ConnectionHealth()
        snapshot = lambda: health.snapshot(transport_open=True, world_id=77, session_present=True)
        health.observe_rpc(True, world_id=77)
        self.assertEqual(snapshot()['rpc_observation_sequence'], 1)
        for expected in range(1, 4):
            health.observe_rpc(False, error='explicit test probe failure')
            for _ in range(20):
                value = snapshot()
                self.assertEqual(value['consecutive_failures'], expected)
                self.assertEqual(value['rpc_observation_sequence'], expected + 1)
                self.assertIs(value['last_rpc_ok'], False)
        self.assertFalse(value['connected'])
        health.observe_rpc(True, world_id=77)
        self.assertEqual(snapshot()['consecutive_failures'], 0)
        self.assertTrue(snapshot()['last_rpc_ok'])
        self.assertEqual(snapshot()['rpc_observation_sequence'], 5)

    def test_fast_packet_rejects_world_change_during_sensor_assembly(self):
        state = NS(world=NS(id=77), ego=NS(id=26), camera=NS(id=32), runtime_cache={})
        ns = {'state': state, 'time': time,
              'connection_health_snapshot': lambda *args, **kwargs: {'connected': True},
              '_camera_detector': NS(snapshot=lambda **kwargs: {}),
              '_fast_vehicle_cache': NS(read_vehicle=lambda: {'world_id': '77', 'ego': {'id': 26}})}
        def changed(*, session_only):
            state.world = NS(id=88)
            return {'sensors': {'camera': {'sensor_id': 32, 'parent_id': 26}}}
        ns['latest_sensor_telemetry_snapshot'] = changed
        ns['camera_view_source'] = lambda: None
        tree = ast.parse((Path(__file__).resolve().parents[1] / "services/simulation-service/bootstrap.py").read_text(encoding='utf-8-sig'))
        node = next(node for node in tree.body if isinstance(node, ast.FunctionDef) and node.name == 'sensor_channel_snapshot')
        exec(compile(ast.Module(body=[node], type_ignores=[]), '<channel-source-fixture>', 'exec'), ns)
        with self.assertRaisesRegex(ValueError, 'source changed'):
            ns['sensor_channel_snapshot']()

    def test_legacy_websocket_reuses_same_bounded_delivery_and_control(self):
        calls = []
        async def delegate(socket):
            calls.append(socket)
        ns = {'WebSocket': object, 'realtime_gateway': NS(websocket_endpoint=delegate)}
        tree = ast.parse((Path(__file__).resolve().parents[1] / "services/simulation-service/bootstrap.py").read_text(encoding='utf-8-sig'))
        node = next(node for node in tree.body if isinstance(node, ast.AsyncFunctionDef) and node.name == 'websocket_endpoint')
        node.decorator_list = []
        exec(compile(ast.Module(body=[node], type_ignores=[]), '<legacy-ws-fixture>', 'exec'), ns)
        socket = object()
        asyncio.run(ns['websocket_endpoint'](socket))
        self.assertEqual(calls, [socket])


if __name__ == '__main__':
    unittest.main()
