"""Local v1 packet storage. The reader only opens published manifests."""
from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
import shutil
from tempfile import NamedTemporaryFile

from .raw_contracts import (
    MAX_MANIFEST_BYTES, MAX_SAMPLE_BYTES, PACKET_HEADER_MAX, PACKET_LENGTH,
    RAW_SENSOR_KINDS, RAW_SENSOR_SCHEMA, RawPacket, canonical_uuid, encode_json, valid_frame,
)


def _sync_directory(directory):
    if os.name != "nt":
        fd = os.open(directory, os.O_RDONLY)
        try:
            os.fsync(fd)
        finally:
            os.close(fd)


def _write(path, *parts):
    temp_path = None
    try:
        with NamedTemporaryFile(dir=path.parent, prefix=".pending-", delete=False) as stream:
            temp_path = Path(stream.name)
            for part in parts:
                stream.write(part)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temp_path, path)
        temp_path = None
        _sync_directory(path.parent)
    finally:
        if temp_path is not None:
            temp_path.unlink(missing_ok=True)


def _read_json(path, limit):
    with path.open("rb") as stream:
        data = stream.read(limit + 1)
    if len(data) > limit:
        raise ValueError("Archive JSON exceeds size limit")
    return json.loads(data)


def _packet_path(directory, kind, frame):
    if kind not in RAW_SENSOR_KINDS or not valid_frame(frame):
        raise ValueError("Invalid raw sensor kind or frame")
    return directory / f"{kind}-{frame:016d}.packet"


class RawArchiveReader:
    """Read immutable evidence without starting or retaining a live recorder."""

    def __init__(self, directory):
        self.directory = Path(directory)

    def manifest(self, run_id):
        document = _read_json(self.directory / canonical_uuid(run_id) / "manifest.json", MAX_MANIFEST_BYTES)
        if (not isinstance(document, dict) or document.get("runId") != run_id
                or document.get("schemaVersion") != RAW_SENSOR_SCHEMA):
            raise ValueError("Raw sensor manifest does not match the Run")
        return document

    def read_sample(self, run_id, kind, frame):
        if kind not in RAW_SENSOR_KINDS or not valid_frame(frame):
            raise ValueError("Invalid raw sensor kind or frame")
        manifest = self.manifest(run_id)
        sensor = next((row for row in manifest["sensors"] if row["kind"] == kind), None)
        sample = next((row for row in sensor["samples"] if row["frame"] == frame), None) if sensor else None
        if sample is None:
            raise FileNotFoundError("Raw sensor frame is unavailable")
        size = sample.get("bytes")
        if type(size) is not int or not 0 <= size <= MAX_SAMPLE_BYTES:
            raise ValueError("Invalid recorded payload size")
        with _packet_path(self.directory / run_id, kind, frame).open("rb") as stream:
            prefix = stream.read(PACKET_LENGTH.size)
            if len(prefix) != PACKET_LENGTH.size:
                raise ValueError("Truncated raw sensor file")
            length = PACKET_LENGTH.unpack(prefix)[0]
            if not 0 < length <= PACKET_HEADER_MAX or json.loads(stream.read(length)) != sample:
                raise ValueError("Raw sensor metadata failed integrity verification")
            data = stream.read(size + 1)
        if len(data) != size or hashlib.sha256(data).hexdigest() != sample.get("sha256"):
            raise ValueError("Raw sensor payload failed integrity verification")
        return sample, data


class LocalRawArchiveStorage:
    """A single run directory owns the pending marker, packets and final index."""

    def __init__(self, directory):
        self.directory = Path(directory)
        self.reader = RawArchiveReader(self.directory)

    def exists(self, run_id):
        return (self.directory / canonical_uuid(run_id)).exists()

    @staticmethod
    def require_space(directory, reserved, disk_reserve_bytes):
        if shutil.disk_usage(directory).free - reserved <= disk_reserve_bytes:
            raise OSError("Raw sensor archive disk reserve reached")

    def begin(self, binding, start_frame, disk_reserve_bytes):
        directory = self.directory / canonical_uuid(binding["runId"])
        self.directory.mkdir(parents=True, exist_ok=True)
        directory.mkdir()  # Exclusive creation also rejects racing or interrupted writers.
        self.require_space(directory, 0, disk_reserve_bytes)
        _write(directory / "pending.json", encode_json({
            "schemaVersion": RAW_SENSOR_SCHEMA, **binding, "startFrame": start_frame,
        }))
        return directory

    @staticmethod
    def write_packet(directory: Path, packet: RawPacket) -> dict:
        row = {"frame": packet.frame, "timestamp": packet.timestamp, "bytes": len(packet.data),
               "sha256": hashlib.sha256(packet.data).hexdigest(), "metadata": json.loads(packet.metadata)}
        encoded = encode_json(row)
        _write(_packet_path(directory, packet.kind, packet.frame),
               PACKET_LENGTH.pack(len(encoded)), encoded, packet.data)
        return row

    @staticmethod
    def discard_packet(directory, kind, frame):
        _packet_path(directory, kind, frame).unlink(missing_ok=True)

    @staticmethod
    def stage_manifest(directory, document):
        # The candidate is never readable through RawArchiveReader.
        _write(directory / ".manifest.json", encode_json(document))

    @staticmethod
    def publish_manifest(directory):
        os.replace(directory / ".manifest.json", directory / "manifest.json")
        _sync_directory(directory)
