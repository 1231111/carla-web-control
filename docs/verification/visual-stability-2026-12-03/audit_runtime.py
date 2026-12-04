"""Read-only GET/WS observation; imports no application or CARLA modules."""
from __future__ import annotations

import asyncio
from datetime import datetime, timezone
import json
from pathlib import Path
import statistics
import time
import urllib.request

from websockets.asyncio.client import connect


ROOT = Path(__file__).resolve().parent
DURATION = 20


def compact(data):
    health = data.get('connection_health') or {}
    telemetry = data.get('sensor_telemetry') or {}
    ego = data.get('ego') or {}
    return {'connected': data.get('connected'), 'frame_id': data.get('frame_id'),
            'ego_id': ego.get('id'), 'speed_kmh': ego.get('speed_kmh'),
            'yaw': (ego.get('rotation') or {}).get('yaw'),
            'status_freshness': data.get('status_freshness'),
            'connection_health': {k: health.get(k) for k in
                ('status', 'connected', 'rpc_age_ms', 'frame', 'frame_age_ms', 'frame_progressing',
                 'observation_age_ms', 'observation_state', 'consecutive_failures', 'last_error')},
            'sensors': {k: {f: v.get(f) for f in ('status', 'frame', 'age_ms', 'measured_hz')}
                        for k, v in telemetry.get('sensors', {}).items() if isinstance(v, dict)}}


def read_get(path):
    started = time.monotonic()
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    try:
        with opener.open('http://127.0.0.1:8001' + path, timeout=8) as response:
            data = json.loads(response.read())
        return {'path': path, 'elapsed_s': round(time.monotonic() - START, 4),
                'duration_ms': round((time.monotonic() - started) * 1000, 2), 'data': compact(data)}
    except Exception as exc:
        return {'path': path, 'elapsed_s': round(time.monotonic() - START, 4), 'error': str(exc)}


async def get_samples(output):
    for _ in range(5):
        output.extend(await asyncio.gather(asyncio.to_thread(read_get, '/api/status'),
                                           asyncio.to_thread(read_get, '/health')))
        await asyncio.sleep(3)


async def ws_samples(output):
    async with connect('ws://127.0.0.1:8001/ws', max_size=16 * 1024 * 1024,
                       compression=None, ping_interval=None, open_timeout=8) as ws:
        while time.monotonic() - START < DURATION:
            remaining = DURATION - (time.monotonic() - START)
            try:
                raw = await asyncio.wait_for(ws.recv(), max(.01, remaining))
            except asyncio.TimeoutError:
                break
            message = json.loads(raw)
            item = {'elapsed_s': round(time.monotonic() - START, 4), 'type': message.get('type'),
                    'server_time': message.get('time')}
            if item['type'] in ('state', 'hello'):
                item['status'] = compact(message.get('status') or {})
            elif item['type'] == 'sensor_telemetry':
                item['session'] = message.get('sensor_session')
                item['vehicle'] = compact(message.get('vehicle_status') or {})
                item['callback'] = compact(message)
            output.append(item)


def spread(values):
    if not values:
        return None
    values = sorted(values)
    return {'count': len(values), 'min': round(values[0], 2),
            'median': round(statistics.median(values), 2),
            'p95': round(values[min(len(values)-1, int(.95 * (len(values)-1)))], 2),
            'max': round(values[-1], 2)}


async def main():
    gets, messages = [], []
    result = {'source': 'Genuine current GET/WS observations; no application imports, writes to API or CARLA RPC',
              'started_at': datetime.now(timezone.utc).isoformat(), 'duration_s': DURATION,
              'gets': gets, 'messages': messages}
    await asyncio.gather(get_samples(gets), ws_samples(messages))
    fast = [m for m in messages if m['type'] == 'sensor_telemetry']
    states = [m for m in messages if m['type'] in ('state', 'hello')]
    held_world = held_fast = None
    badges = []
    for message in messages:
        if 'status' in message:
            held_world = message
        if 'vehicle' in message:
            held_fast = message
        if held_world and held_fast:
            now = message['elapsed_s']
            world_f = held_world['status'].get('status_freshness') or {}
            fast_f = held_fast['vehicle'].get('status_freshness') or {}
            old_age = world_f.get('age_ms')
            fast_age = fast_f.get('age_ms')
            if isinstance(old_age, (int,float)) and isinstance(fast_age, (int,float)):
                old_age += (now - held_world['elapsed_s']) * 1000
                fast_age += (now - held_fast['elapsed_s']) * 1000
                badges.append({'elapsed_s': now, 'held_world_age_ms': round(old_age, 1),
                               'fast_vehicle_age_ms': round(fast_age, 1),
                               'world_sequence': world_f.get('sequence'), 'fast_sequence': fast_f.get('sequence'),
                               'world_label_stale': world_f.get('state') != 'live' or old_age >= 3000,
                               'fast_stale': fast_f.get('state') != 'live' or fast_age >= 3000})
    result['timeline'] = badges
    summary = {'started_at': result['started_at'], 'duration_s': DURATION,
               'http_duration_ms': {p: spread([x['duration_ms'] for x in gets if x['path']==p and 'duration_ms' in x])
                                    for p in ('/api/status','/health')},
               'http_errors': [x for x in gets if 'error' in x],
               'fast_messages': len(fast), 'world_messages': len(states),
               'fast_interval_ms': spread([(b['elapsed_s']-a['elapsed_s'])*1000 for a,b in zip(fast,fast[1:])]),
               'fast_vehicle_age_ms': spread([(m['vehicle'].get('status_freshness') or {}).get('age_ms')
                                              for m in fast if isinstance((m['vehicle'].get('status_freshness') or {}).get('age_ms'), (int,float))]),
               'fast_sequences': sorted(set((m['vehicle'].get('status_freshness') or {}).get('sequence') for m in fast)),
               'world_frames': [m['status']['frame_id'] for m in states],
               'held_world_stale_samples': sum(x['world_label_stale'] for x in badges),
               'false_old_world_stale_samples': sum(x['world_label_stale'] and not x['fast_stale'] for x in badges),
               'genuine_fast_stale_samples': sum(x['fast_stale'] for x in badges),
               'last_fast': fast[-1] if fast else None}
    result['summary'] = summary
    ROOT.mkdir(parents=True, exist_ok=True)
    (ROOT/'live-observation.json').write_text(json.dumps(result, ensure_ascii=False, indent=2)+'\n',encoding='utf-8')
    (ROOT/'live-observation-summary.json').write_text(json.dumps(summary, ensure_ascii=False, indent=2)+'\n',encoding='utf-8')
    print(json.dumps(summary, ensure_ascii=False))


START = time.monotonic()
if __name__ == '__main__':
    asyncio.run(main())
