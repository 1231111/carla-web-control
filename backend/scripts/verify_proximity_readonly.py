"""Collect one exact existing vehicle's geometric proximity scan.

This script only gets the existing world/Actor/snapshot and queries rays.
It does not create or subscribe sensors, tick, change settings, control the
vehicle, stop services, or load a map. Results are a geometric approximation.
"""
from __future__ import annotations

import argparse
from datetime import datetime, timezone
import json
from pathlib import Path
import sys
import time

import carla

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from infrastructure.carla.proximity_sensor import BoundedRayPool, DEFAULT_CONFIG, MODEL, QUERY_REFERENCE, SOURCE, scan_proximity


def capture(host, port, ego_id, *, parallel_workers=6):
    client = carla.Client(host, port)
    client.set_timeout(5)
    world = client.get_world()
    vehicle = world.get_actor(ego_id)
    if vehicle is None or not vehicle.is_alive or not vehicle.type_id.startswith('vehicle.'):
        raise ValueError('The explicit existing ego Actor must be a live vehicle')
    started = time.perf_counter()
    with BoundedRayPool(parallel_workers) as pool:
        result = scan_proximity(world, vehicle, config={"parallel_workers": parallel_workers}, executor=pool)
    elapsed_ms = round((time.perf_counter() - started) * 1000, 2)
    if client.get_world().id != world.id:
        raise RuntimeError('World changed during the read-only scan')
    return {'date': datetime.now(timezone.utc).isoformat(),
            'mode': 'one scan, real CARLA collision geometry, read-only; no sensor Actor was created',
            'source': SOURCE, 'model': MODEL, 'world_id': world.id, 'ego_id': vehicle.id,
            'query_reference': QUERY_REFERENCE,
            'parallel_workers': parallel_workers,
            'config': {**DEFAULT_CONFIG, 'parallel_workers': parallel_workers}, 'elapsed_ms': elapsed_ms,
            'maximum_scan_hz_from_this_sample': round(1000 / elapsed_ms, 3) if elapsed_ms > 0 else None,
            'measurement': result,
            'limitations': ['One scan is not a steady-state frequency or performance guarantee.',
                'Ray queries use scan-start vehicle pose; moving objects may change during the scan, and parallel tasks are not a synchronized tick.',
                'This is collision-geometry range approximation, not ultrasonic acoustic propagation.',
                'No hit is explicitly clear within range and never a synthetic distance of zero.']}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--host', default='127.0.0.1')
    parser.add_argument('--port', type=int, default=2000)
    parser.add_argument('--ego-id', required=True, type=int)
    parser.add_argument('--output', type=Path)
    parser.add_argument('--parallel-workers', default=6, type=int)
    parser.add_argument('--compare-parallel', action='store_true', help='One serial and one six-worker read-only scan of the same explicit ego')
    args = parser.parse_args()
    if args.compare_parallel:
        sequential = capture(args.host, args.port, args.ego_id, parallel_workers=1)
        parallel = capture(args.host, args.port, args.ego_id, parallel_workers=6)
        if (sequential['world_id'], sequential['ego_id']) != (parallel['world_id'], parallel['ego_id']):
            raise RuntimeError('World or explicit ego changed between comparison scans')
        report = {'mode': 'two read-only real CARLA scans; one sequential and one bounded six-worker scan',
                  'sequential': sequential, 'parallel': parallel,
                  'same_readings': sequential['measurement']['values']['readings'] == parallel['measurement']['values']['readings'],
                  'duration_ratio': round(sequential['elapsed_ms'] / parallel['elapsed_ms'], 3),
                  'limitations': ['Only one scan per method, not steady-state Hz or equal-background-load benchmarking.',
                                  'No load_world, spawn, sensor listen, settings, tick or driving commands were executed.']}
    else:
        report = capture(args.host, args.port, args.ego_id, parallel_workers=args.parallel_workers)
    if args.output:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(json.dumps(report, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
    print(json.dumps(report, ensure_ascii=False, indent=2))


if __name__ == '__main__':
    main()
