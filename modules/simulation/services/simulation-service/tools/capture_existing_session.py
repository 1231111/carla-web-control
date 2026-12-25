"""Read an exact running session for an explicit, scene-preserving API handoff.

Only GET requests and CARLA getters run here. This does not claim Actors,
subscribe, create, destroy, tick, change settings, or stop either process.
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path
import sys
import urllib.request

import carla


def capture(*, api_origin, host, port, collision_id=None):
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    with opener.open(api_origin.rstrip('/') + '/api/status', timeout=10) as response:
        status = json.load(response)
    ego = status.get('ego')
    if status.get('connected') is not True or not ego:
        raise ValueError('Handoff requires an existing connected ego session')
    client = carla.Client(host, port)
    client.set_timeout(8)
    world = client.get_world()
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
    from infrastructure.carla.existing_session import actor_record, resolve_existing_session

    def record(actor_id):
        return actor_record(world.get_actor(actor_id))

    summary = (status.get('sensor_telemetry') or {}).get('sensors') or {}
    configs = {row['sensor_type']: row for row in (status.get('platform') or {}).get('sensors', [])}
    camera_id = summary.get('camera', {}).get('sensor_id')
    if not isinstance(camera_id, int):
        raise ValueError('No measured camera source is available for this handoff')
    sensors = {}
    for kind, config in configs.items():
        if kind == 'camera' or not config.get('enabled'):
            continue
        sensor_id = summary.get(kind, {}).get('sensor_id')
        if not isinstance(sensor_id, int):
            raise ValueError(f'Enabled sensor {kind} has no measured Actor identity')
        sensors[kind] = record(sensor_id)
    stream = status.get('stream') or {}
    manifest = {'version': 1, 'world_id': world.id, 'ego': record(ego['id']),
                'camera': record(camera_id), 'sensors': sensors,
                'collision': record(collision_id) if collision_id is not None else None,
                'sensor_configs': configs,
                'stream_config': {key: stream[key] for key in ('preset', 'width', 'height', 'fps', 'quality', 'fov')}}
    safety = status.get('safety') or {}
    if safety.get('emergency_stop') is True:
        manifest['safety_stop'] = {'reason': safety.get('reason'), 'actor_id': safety.get('actor_id')}
    if client.get_world().id != manifest['world_id']:
        raise ValueError('World changed during handoff capture')
    resolve_existing_session(world, manifest, sensor_configs=configs, stream_config=manifest['stream_config'])
    return manifest


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--api-origin', default='http://127.0.0.1:8001')
    parser.add_argument('--host', default='127.0.0.1')
    parser.add_argument('--port', type=int, default=2000)
    parser.add_argument('--collision-id', type=int)
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args()
    manifest = capture(api_origin=args.api_origin, host=args.host, port=args.port, collision_id=args.collision_id)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(manifest, indent=2, ensure_ascii=False) + '\n', encoding='utf-8')
    print(json.dumps({'world_id': manifest['world_id'], 'ego_id': manifest['ego']['id'],
                      'camera_id': manifest['camera']['id'],
                      'sensor_ids': {key: value['id'] for key, value in manifest['sensors'].items()},
                      'collision_id': (manifest['collision'] or {}).get('id'), 'output': str(args.output)}, ensure_ascii=False))


if __name__ == '__main__':
    main()
