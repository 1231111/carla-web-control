"""Shared v1 raw sensor contracts. No engine, filesystem or transport imports."""
from __future__ import annotations

from dataclasses import dataclass
import json
import math
from struct import Struct
from typing import Protocol, TypeVar, runtime_checkable
import uuid


RAW_SENSOR_KINDS = ("camera", "lidar", "radar")
RAW_SENSOR_SCHEMA = "aw-hil.carla-raw-sensors/1"
MAX_SAMPLE_BYTES = 32 * 1024 * 1024
MAX_SAMPLES = 3600
MAX_METADATA_BYTES = 2048
MAX_MANIFEST_BYTES = MAX_SAMPLES * (MAX_METADATA_BYTES + 512) + 65536
PACKET_LENGTH = Struct("!I")
PACKET_HEADER_MAX = MAX_METADATA_BYTES + 512
_FRAME_MAX = 2**53 - 1


def canonical_uuid(value):
    if type(value) is not str or str(uuid.UUID(value)) != value:
        raise ValueError("Archive identity must be a canonical UUID")
    return value


def valid_frame(value):
    return type(value) is int and 0 <= value <= _FRAME_MAX


def valid_seconds(value):
    return type(value) in (int, float) and 0 <= value <= _FRAME_MAX and math.isfinite(value)


def encode_json(value):
    return json.dumps(value, ensure_ascii=True, allow_nan=False, separators=(",", ":"),
                      sort_keys=True).encode("utf-8")


@dataclass(frozen=True)
class RawPacket:
    kind: str
    frame: int
    timestamp: float
    metadata: bytes
    data: bytes


class RawArchiveReads(Protocol):
    """The download controller needs no access to the recorder or live queue."""

    def manifest(self, run_id: str) -> dict: ...
    def read_sample(self, run_id: str, kind: str, frame: int) -> tuple[dict, bytes]: ...


Handle = TypeVar("Handle")


class PacketWriter(Protocol[Handle]):
    """All packet I/O runs on the writer threads. Handles are storage-private."""
    def require_space(self, handle: Handle, reserved: int, disk_reserve_bytes: int, /) -> None: ...
    def write_packet(self, handle: Handle, packet: RawPacket, /) -> dict: ...
    def discard_packet(self, handle: Handle, kind: str, frame: int, /) -> None: ...
    def stage_manifest(self, handle: Handle, document: dict, /) -> None: ...


class RawArchiveStorage(PacketWriter[Handle], Protocol[Handle]):
    def exists(self, run_id: str) -> bool: ...
    def begin(self, binding: dict, start_frame: int, disk_reserve_bytes: int) -> Handle: ...
    def publish_manifest(self, handle: Handle, /) -> None: ...


@runtime_checkable
class BoundArchiveStorage(PacketWriter[Handle], Protocol[Handle]):
    """A remote owner must acknowledge admission before the gateway arms capture."""
    def bind_run(self, binding: dict, start_frame: int, disk_reserve_bytes: int, sensors: list) -> Handle: ...
    def publish_before(self, handle: Handle, deadline: float, /) -> None: ...
    def abandon(self, handle: Handle, /) -> None: ...
    def confirm_receipt(self, handle: Handle, /) -> None: ...
    def release_worker(self) -> None: ...
