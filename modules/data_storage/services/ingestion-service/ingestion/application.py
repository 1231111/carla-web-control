"""One process-local grant controls a single Run and its publication decision."""
from __future__ import annotations

from copy import deepcopy
from dataclasses import dataclass, field
import hashlib
import json
from pathlib import Path
import secrets
from threading import Condition
import time

from cluster_runtime.raw import validate_manifest
from cluster_runtime.raw_contracts import (
    MAX_MANIFEST_BYTES, MAX_SAMPLES, PACKET_HEADER_MAX, PACKET_LENGTH,
    RAW_SENSOR_KINDS, RawPacket, canonical_uuid, encode_json, valid_frame, valid_seconds,
)
from .domain import check_manifest, encoded, metadata_for, reserve_bytes, validate_binding
from .infrastructure import IngestionFiles


_RUN_BYTES = 1024**3
_IDLE_SECONDS = 300


@dataclass
class _Run:
    directory: Path
    binding: dict
    start: int
    sensors: dict
    reserve: int
    grant: str = field(default_factory=lambda: secrets.token_urlsafe(32), repr=False)
    touched: float = field(default_factory=time.monotonic)
    # Keep only receipts. A discarded or uncertain key remains consumed.
    receipts: dict = field(default_factory=dict)
    inflight: set = field(default_factory=set)
    total_bytes: int = 0
    fault: bool = False
    staged: str | None = None
    staged_at: float | None = None


class ArchiveIngest:
    """One active Run. Only independent packet writes may overlap on disk."""

    def __init__(self, directory, *, disk_reserve_bytes=256 * 1024**2):
        self._storage = IngestionFiles(directory)
        self.reader = self._storage.reader
        self._reserve = reserve_bytes(disk_reserve_bytes)
        self._condition = Condition()
        self._active = None
        self._last_seal = None
        self._writing = self._reserved = 0

    def exists(self, run_id):
        return self._storage.exists(run_id)

    def _expire(self):
        run = self._active
        if run and time.monotonic() - run.touched >= _IDLE_SECONDS:
            self._active = None  # The exclusive directory remains quarantined.
            self._condition.notify_all()

    def _authorize(self, run_id, grant):
        canonical_uuid(run_id)
        self._expire()
        run = self._active
        if not run or run_id != run.binding["runId"]:
            raise FileNotFoundError("No active archive grant for this Run")
        if type(grant) is not str or not grant.isascii() or not secrets.compare_digest(grant, run.grant):
            raise PermissionError("Invalid archive grant")
        run.touched = time.monotonic()
        return run

    def begin(self, binding, start_frame, sensors, disk_reserve_bytes):
        kinds = validate_binding(binding, start_frame, sensors)
        binding = deepcopy(binding)
        reserve = max(self._reserve, reserve_bytes(disk_reserve_bytes))
        with self._condition:
            self._expire()
            if self._active:
                raise FileExistsError("Another archive is active")
            directory = self._storage.begin(binding, start_frame, reserve)
            self._active = _Run(directory, binding, start_frame, kinds, reserve)
            return self._active.grant

    def write_packet(self, run_id, grant, packet: RawPacket) -> dict:
        with self._condition:
            run = self._authorize(run_id, grant)
            metadata = metadata_for(packet)
            key = packet.kind, packet.frame
            if packet.kind not in run.sensors or packet.frame <= run.start:
                raise ValueError("Packet outside bound stream")
            if key in run.inflight:
                if not self._condition.wait_for(lambda: key not in run.inflight or self._active is not run,
                                                timeout=_IDLE_SECONDS):
                    raise TimeoutError("Packet write still pending")
                self._authorize(run_id, grant)
            if run.staged:
                raise FileExistsError("Manifest already staged")
            size = len(packet.data)
            if key in run.receipts:
                row = run.receipts[key]
                if (row is None or row["bytes"] != size or encode_json(row["timestamp"]) != encode_json(packet.timestamp)
                        or encode_json(row["metadata"]) != encode_json(metadata)
                        or row["sha256"] != hashlib.sha256(packet.data).hexdigest()):
                    raise FileExistsError("Conflicting or discarded packet")
                return deepcopy(row)
            if len(run.receipts) >= MAX_SAMPLES or run.total_bytes + size > _RUN_BYTES:
                raise ValueError("Run capacity exceeded")
            if self._writing >= len(RAW_SENSOR_KINDS):
                raise OSError("Archive writers busy")
            reservation = size + PACKET_HEADER_MAX + PACKET_LENGTH.size
            run.inflight.add(key)
            run.receipts[key] = None
            run.total_bytes += size
            self._writing += 1
            self._reserved += reservation
            reserved = self._reserved
        receipt = None
        try:
            self._storage.require_space(run.directory, reserved, run.reserve)
            receipt = self._storage.write_packet(run.directory, packet)
        finally:
            with self._condition:
                self._writing -= 1
                self._reserved -= reservation
                run.inflight.remove(key)
                run.receipts[key] = receipt
                if receipt is None:
                    run.fault = True
                self._condition.notify_all()
                if receipt is not None:
                    self._authorize(run_id, grant)
        return deepcopy(receipt)

    def discard_packet(self, run_id, grant, kind, frame):
        with self._condition:
            run = self._authorize(run_id, grant)
            if kind not in RAW_SENSOR_KINDS or kind not in run.sensors or not valid_frame(frame):
                raise ValueError("Invalid packet key")
            key = kind, frame
            if run.staged or key in run.inflight:
                raise FileExistsError("Archive or packet is busy")
            if key not in run.receipts:
                raise FileNotFoundError("Packet not found")
            if run.receipts[key] is not None:
                run.receipts[key] = None
                self._storage.discard_packet(run.directory, kind, frame)

    def stage_manifest(self, run_id, grant, document) -> str:
        with self._condition:
            run = self._authorize(run_id, grant)
            if run.inflight:
                raise FileExistsError("Packets still pending")
            body = encoded(document, MAX_MANIFEST_BYTES)
            digest = hashlib.sha256(body).hexdigest()
            if run.staged:
                if run.staged != digest:
                    raise FileExistsError("Manifest already staged")
                return digest
            frozen = validate_manifest(json.loads(body), run_id)
            check_manifest(run, frozen)
            self._storage.require_space(run.directory, len(body) + self._reserved, run.reserve)
            self._storage.stage_verified(run.directory, frozen, digest)
            run.staged = digest
            run.staged_at = time.monotonic()
            return digest

    def publish_manifest(self, run_id, grant, digest, deadline_at: float, stage_budget=30.):
        with self._condition:
            run = self._authorize(run_id, grant)
            if (not valid_seconds(deadline_at) or type(digest) is not str
                    or not valid_seconds(stage_budget) or stage_budget > 30.):
                raise ValueError("Invalid publish request")
            if not run.staged or run.staged != digest:
                raise ValueError("No matching staged manifest")
            # Never grant another attempt after an expired or uncertain publish.
            self._active = None
            # The gateway computes its remaining budget AFTER receiving our
            # stage reply. Starting it here at stage time is conservative even
            # when the two wall clocks disagree.
            if time.time() >= deadline_at or time.monotonic() - run.staged_at >= stage_budget:
                raise TimeoutError("Archive publication deadline expired")
            self._storage.publish_manifest(run.directory)
            self._last_seal = (run_id, grant, digest, time.monotonic())

    def confirm_receipt(self, run_id, grant, digest):
        """Only the notified gateway can release the latest seal for copying."""
        with self._condition:
            last = self._last_seal
            if (not last or last[0] != canonical_uuid(run_id) or not grant.isascii()
                    or not secrets.compare_digest(grant, last[1]) or digest != last[2]
                    or time.monotonic() - last[3] > _IDLE_SECONDS):
                raise PermissionError("No matching gateway seal receipt")
            self._storage.confirm_receipt(run_id, digest)
            self._last_seal = None
            return {"runId": run_id, "manifestSha256": digest}

    def receipt(self, run_id):
        return self._storage.receipt(run_id)

    def abandon(self, run_id, grant):
        with self._condition:
            self._authorize(run_id, grant)
            self._active = None
            self._condition.notify_all()
