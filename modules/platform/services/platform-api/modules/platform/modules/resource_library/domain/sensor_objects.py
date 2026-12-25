"""Offline publication of native packets bound to an already verified Run."""
import hashlib
import math

from modules.platform.modules.tasks.api.ports import run_repository as _port_tasks_run_repository
_encode = _port_tasks_run_repository._encode
_require = _port_tasks_run_repository._require

_FORMATS = {"camera": "carla-camera-bgra8", "lidar": "carla-lidar-xyzi-f32le",
            "radar": "carla-radar-velocity-azimuth-altitude-depth-f32le"}


def verify_manifest(document, expected, frames):
    clocks = {r["frame"]: r["simulationTime"] for r in frames}
    summary = {**document, "sensors": []}
    entries = {}
    for sensor in document["sensors"]:
        kind, samples = sensor["kind"], sensor["samples"]
        _require(kind in _FORMATS and type(samples) is list and len(entries) + len(samples) <= 3600,
                 "unexpected sensor kind or sample count")
        summary["sensors"].append({k: v for k, v in sensor.items() if k not in ("samples", "missingFrameRanges")}
                                  | {"sampleCount": len(samples)})
        prior = expected["startFrame"]
        gaps = []
        for sample in samples:
            frame, timestamp, size = sample["frame"], sample["timestamp"], sample["bytes"]
            meta = sample["metadata"]
            _require(type(frame) is int and prior < frame <= expected["endFrame"] and frame in clocks
                     and type(timestamp) in (int, float) and math.isfinite(timestamp)
                     and abs(timestamp - clocks[frame]) <= 1e-6, "unbound sensor frame or timestamp")
            _require(set(sample) == {"frame", "timestamp", "metadata", "bytes", "sha256"}
                     and type(size) is int and 0 <= size <= 32 * 1024 * 1024
                     and meta["format"] == _FORMATS[kind] and len(_encode(meta)) <= 2048, "invalid native format")
            if kind == "camera":
                _require(all(type(meta[k]) is int and meta[k] > 0 for k in ("width", "height"))
                         and size == 4 * meta["width"] * meta["height"], "invalid BGRA8 size")
            else:
                _require(size % 16 == 0, "incomplete float32 sensor tuple")
            if prior + 1 < frame:
                gaps.append([prior + 1, frame - 1])
            entries[kind, frame] = sample
            prior = frame
        if prior < expected["endFrame"]:
            gaps.append([prior + 1, expected["endFrame"]])
        missing = sensor["missingCount"]
        _require(sensor["missingFrameRanges"] == (None if missing is None else gaps)
                 and (missing is None or missing == sum(end - start + 1 for start, end in gaps)),
                 "sensor gap accounting drift")
    _require(_encode(summary) == _encode(expected), "sensor manifest differs from frozen Run receipt")
    return entries


def prepare_import(reader, expected, frames, objects):
    run_id = expected["runId"]
    try:
        document = reader.manifest(run_id)
        entries = verify_manifest(document, expected, frames)
        rows = []
        for (kind, frame), sample in entries.items():
            info, payload = reader.read_sample(run_id, kind, frame)
            _require(_encode(info) == _encode(sample) and type(payload) is bytes and len(payload) == sample["bytes"]
                     and hashlib.sha256(payload).hexdigest() == sample["sha256"], "raw sensor packet drift")
            rows.append((kind, frame, objects.put_bytes(payload)))
        _require(_encode(reader.manifest(run_id)) == _encode(document), "sensor manifest changed during import")
        return document, rows
    except (KeyError, IndexError, TypeError, AttributeError, OverflowError, FileNotFoundError) as exc:
        raise ValueError("Incomplete or malformed raw sensor archive") from exc
