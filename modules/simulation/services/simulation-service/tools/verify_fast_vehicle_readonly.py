"""Observe production fast vehicle collection against an existing world.

This is a read-only component probe, not the production API's deployed load
test. It AST-loads the actual collector so it cannot start bootstrap workers,
subscribe to sensor Actors, create/destroy Actors, tick or change settings.
"""
from __future__ import annotations

import argparse
import ast
import json
import math
from pathlib import Path
import statistics
import sys
import time
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from infrastructure.carla.realtime_snapshot_cache import LatestSnapshotCache
from infrastructure.carla.connection_health import ConnectionHealth


def distribution(values):
    values = sorted(values)
    return {'count': len(values), 'median_ms': statistics.median(values) if values else None,
            'p95_ms': values[max(0, math.ceil(len(values)*.95)-1)] if values else None,
            'max_ms': values[-1] if values else None}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--manifest', type=Path, required=True)
    parser.add_argument('--duration', type=float, default=60)
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args()
    manifest = json.loads(args.manifest.read_text(encoding='utf-8-sig'))
    # Use the installed engine API; no application or sensor listener import.
    import carla
    client = carla.Client('127.0.0.1', 2000)
    client.set_timeout(3)
    world = client.get_world()
    if world.id != manifest['world_id']:
        raise ValueError('Current world differs from explicit existing session')
    ego = world.get_actor(manifest['ego']['id'])
    if ego is None or ego.type_id != manifest['ego']['type_id']:
        raise ValueError('Current ego differs from explicit existing session')
    monitor = ConnectionHealth()
    monitor.observe_rpc(True, world_id=world.id)
    state = SimpleNamespace(world=world, ego=ego, runtime_cache={'rpc_port_open': True}, last_error=None)
    def health(runtime, frame=None, *, include_sensors=False, expected_world=None):
        if frame is not None:
            monitor.observe_frame(frame.frame, world_id=world.id)
        return monitor.snapshot(transport_open=True, world_id=world.id, session_present=True)
    ns = {'state': state, 'Any': object, 'math': math,
          'connection_health_snapshot': health,
          'log_backend_exception': lambda tag, error: None}
    wanted = {'actor_snapshot', 'truth_actor_snapshot', 'truth_frame_metadata', 'fast_vehicle_snapshot'}
    source = Path(__file__).resolve().parents[5] / "modules/simulation/services/simulation-service/bootstrap.py"
    tree = ast.parse(source.read_text(encoding='utf-8-sig'))
    nodes = [node for node in tree.body if isinstance(node, ast.FunctionDef) and node.name in wanted]
    exec(compile(ast.Module(body=nodes, type_ignores=[]), str(source), 'exec'), ns)
    cache = LatestSnapshotCache(ns['fast_vehicle_snapshot'], interval=.05, deduplicate_frame=True)
    samples, errors = [], []
    started, last_probe = time.monotonic(), -math.inf
    cache.start()
    try:
        while time.monotonic() - started < args.duration:
            now = time.monotonic()
            if now - last_probe >= 5:
                last_probe = now
                try:
                    if client.get_world().id != world.id:
                        raise ValueError('World changed during read-only verification')
                    monitor.observe_rpc(True, world_id=world.id)
                except Exception as exc:
                    monitor.observe_rpc(False, error=str(exc)); errors.append(str(exc))
            value = cache.read_vehicle()
            samples.append({'elapsed_s': time.monotonic()-started, 'world_id': value.get('world_id'),
                'ego_id': (value.get('ego') or {}).get('id'), 'frame_id': value.get('frame_id'),
                'speed_kmh': (value.get('ego') or {}).get('speed_kmh'),
                'control_source': (value.get('ego') or {}).get('control_source'),
                'freshness': value.get('status_freshness')})
            time.sleep(.1)
    finally:
        cache.stop()
    measured = [item for item in samples if item['frame_id'] is not None]
    ages = [item['freshness']['age_ms'] for item in measured]
    collections = [item['freshness']['collection_ms'] for item in measured]
    summary = {'mode': 'production fast collector, isolated read-only client; not deployed API load acceptance',
        'duration_s': time.monotonic()-started, 'world_id': str(world.id), 'ego_id': ego.id,
        'actual_observed_frames': len({item['frame_id'] for item in measured}),
        'read_samples': len(samples), 'age': distribution(ages), 'collection': distribution(collections),
        'control_observed': any(item['control_source']=='carla_vehicle_control' for item in measured),
        'source_mismatch': any(item['world_id'] != str(world.id) or item['ego_id'] != ego.id for item in measured),
        'errors': errors, 'diagnostics': cache.diagnostics()}
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps({'summary': summary, 'samples': samples}, indent=2), encoding='utf-8')
    print(json.dumps(summary))
    if not measured or summary['source_mismatch'] or errors or summary['age']['p95_ms'] >= 500:
        raise SystemExit(1)


if __name__ == '__main__':
    main()
