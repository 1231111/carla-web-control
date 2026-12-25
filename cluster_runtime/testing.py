"""Explicit test-only protocol fixtures shared by independently owned services.

These are fixed compatibility vectors and request builders, never business
implementations or runtime data. This module is deliberately absent from all
production release manifests.
"""
from .braking_contract import CONTRACT_VERSION
from .transport import VERSION


def version_headers(version=VERSION):
    """Return the frozen cluster protocol header used by actual clients."""
    return [(b"x-aw-cluster-version", version.encode("ascii"))]


# The v1 packet starts with a big-endian uint32, then the 180-byte JSON row and raw BGRA.
PIXEL = b"\x00\x7f\x80\xff"
ROW = (b'{"bytes":4,"frame":101,"metadata":{"format":"carla-camera-bgra8","height":1,"width":1},'
       b'"sha256":"89273d2f70b93285bb7ddb4bcee86a5347ca7159352e3cbdd20c23e9d1e507d3","timestamp":9.05}')
PACKET = b"\x00\x00\x00\xb4" + ROW + PIXEL
IDENTITY = (b'"gatewayId":"33333333-3333-4333-8333-333333333333",'
            b'"recordId":"22222222-2222-4222-8222-222222222222",'
            b'"runId":"11111111-1111-4111-8111-111111111111","schemaVersion":"aw-hil.carla-raw-sensors/1",')
SOURCE = b'"source":{"cameraId":35,"egoId":27,"worldId":"10810360700293057947"},"startFrame":100'
PENDING = b'{' + IDENTITY + SOURCE + b'}'
MANIFEST = (b'{"endFrame":101,' + IDENTITY +
            b'"sensors":[{"droppedCount":0,"generation":6,"kind":"camera","missingCount":0,'
            b'"missingFrameRanges":[],"parentId":27,"samples":[' + ROW + b'],"sensorId":35}],' +
            SOURCE + b',"status":"complete"}')



def braking_request(now=100.):
    return {"schemaVersion": CONTRACT_VERSION, "requestId": "request-one", "algorithmVersionId": "algorithm@v2",
        "source": {"engine": "carla", "gatewayId": "gateway", "worldId": "13359419336507122940", "egoId": 34,
            "cameraId": 42, "runRecordId": "run", "inputSource": "native-map-and-actor-ground-truth"},
        "frame": 100, "simulationTime": 5., "observedAt": now, "deadlineAt": now + .05,
        "vehicle": {"speedMps": 2., "positionM": {"x": 1., "y": 2., "z": .2}, "headingDeg": 0.},
        "participants": [{"actorId": 88, "typeId": "walker.pedestrian.0001", "forwardM": 10., "lateralM": 0., "verticalM": 0.}],
        "trafficLightState": None, "candidateControl": {"throttle": .2, "steer": .01, "brake": 0.}, "mandatoryBrake": False, "braking": None}


def braking_configuration(**overrides):
    return {"enabled": True, "minimumDistanceM": 12., "reactionTimeSec": 1.,
        "comfortableDecelMps2": 3., "lateralMarginM": 2., "brakeStrength": .5, **overrides}
