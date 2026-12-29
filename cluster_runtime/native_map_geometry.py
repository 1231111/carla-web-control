# Published aw-hil.native-map-preview/1. DO NOT EDIT; use tools/publish-contract.py.
"""Bounded SDK lane preview; it grants no authoring or execution authority."""
from hashlib import sha256
import json
import math
import re

CONTRACT = 'aw-hil.native-map-preview/1'
MAX_POINTS = 100_000
MAX_RECEIPT_BYTES = 16 * 1024 * 1024
FIELDS = {'contractVersion', 'sourceSha256', 'worldId', 'mapName', 'opendriveSha256',
          'coordinateSystem', 'sampleDistanceM', 'lanes', 'engineVerified', 'productionAccepted'}
LANE_FIELDS = {'roadId', 'sectionId', 'laneId', 'laneType', 'marking', 'leftEdge', 'rightEdge', 'centerline'}
SHA = re.compile(r'^[0-9a-f]{64}$')


def source_hash(value):
    return sha256(json.dumps(value, sort_keys=True, separators=(',', ':'),
                             ensure_ascii=False, allow_nan=False).encode()).hexdigest()


def validate_map_geometry(value):
    if (type(value) is not dict or set(value) != FIELDS or value.get('contractVersion') != CONTRACT
            or value.get('engineVerified') is not False or value.get('productionAccepted') is not False
            or type(value.get('worldId')) is not str or not re.fullmatch(r'\d{1,20}', value['worldId'])
            or type(value.get('mapName')) is not str or not 0 < len(value['mapName']) <= 512
            or any(type(value.get(key)) is not str or not SHA.fullmatch(value[key])
                   for key in ('sourceSha256', 'opendriveSha256'))
            or value.get('coordinateSystem') != 'ENU' or type(value.get('sampleDistanceM')) not in (int, float)
            or value['sampleDistanceM'] != 2 or type(value.get('lanes')) is not list
            or not 0 < len(value['lanes']) <= 10_000):
        raise ValueError('Native map readback identity or contract is invalid')
    total, identities = 0, set()
    for lane in value['lanes']:
        if (type(lane) is not dict or set(lane) != LANE_FIELDS or type(lane.get('roadId')) is not str
                or not re.fullmatch(r'-?\d{1,12}', lane['roadId'])
                or type(lane.get('sectionId')) is not int or not 0 <= lane['sectionId'] < 2**31
                or type(lane.get('laneId')) is not int or not -2**31 <= lane['laneId'] < 2**31
                or type(lane.get('laneType')) is not str or not re.fullmatch(r'[A-Za-z][A-Za-z0-9_]{0,63}', lane['laneType'])):
            raise ValueError('Native lane identity or type is invalid')
        identity = (lane['roadId'], lane['sectionId'], lane['laneId'])
        if identity in identities: raise ValueError('Duplicate native lane identity')
        identities.add(identity)
        count = len(lane['centerline']) if type(lane.get('centerline')) is list else 0
        total += count
        if not count or total > MAX_POINTS: raise ValueError('Native lane sampling exceeds its point budget')
        for key in ('leftEdge', 'rightEdge', 'centerline'):
            points = lane[key]
            if (type(points) is not list or len(points) != count or any(type(point) is not list or len(point) != 3
                    or any(type(n) not in (int, float) or not math.isfinite(n) or abs(n) > 1_000_000 for n in point)
                    for point in points)):
                raise ValueError('Native lane coordinate samples are invalid')
        marking = lane['marking']
        if (type(marking) is not dict or set(marking) != {'left', 'right'} or any(type(marking[k]) is not list
                or len(marking[k]) != count or any(type(t) is not str or not 0 < len(t) <= 64 for t in marking[k])
                for k in ('left', 'right'))):
            raise ValueError('Native lane marking samples are invalid')
    if len(json.dumps(value, ensure_ascii=False, allow_nan=False).encode()) > MAX_RECEIPT_BYTES:
        raise ValueError('Native map readback exceeds its response budget')
    return value
