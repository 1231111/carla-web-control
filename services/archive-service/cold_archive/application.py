"""Coordinate single-writer uploads and immutable, idempotent publication by Run."""
import hashlib
from threading import Lock

from cluster_runtime.raw import decode_packet, validate_manifest
from cluster_runtime.raw_contracts import MAX_SAMPLES, RawPacket, canonical_uuid, encode_json
from cluster_runtime.transport import strict_json
from .infrastructure import ArchiveFiles, indexed, packet_header


RUN_BYTES = 1024**3


class ColdArchive:
    def __init__(self, directory):
        self.files = ArchiveFiles(directory)
        self.reader = self.files.reader
        # Bound the lock table and usage cache independently of historical Run count.
        self._locks = tuple(Lock() for _ in range(32))
        self._usage = {}

    def _lock(self, run_id):
        return self._locks[hash(run_id) % len(self._locks)]

    def put(self, run_id, kind, frame, body):
        canonical_uuid(run_id)
        row, payload = decode_packet(body, kind, frame)
        if not body.startswith(packet_header(row)):
            raise ValueError("Expected the canonical v1 packet header")
        lock = self._lock(run_id)
        with lock:
            if not self.files.contains(run_id, kind, frame):
                if self.files.published(run_id):
                    if indexed(self.reader.manifest(run_id), kind, frame):
                        raise OSError("Missing packet in a published archive")
                    raise FileExistsError("Run already sealed")
                cached = self._usage.get(lock)
                count, used = (cached[1:] if cached and cached[0] == run_id
                               else self.files.recover_usage(run_id, RUN_BYTES))
                if count >= MAX_SAMPLES or used + len(payload) > RUN_BYTES:
                    raise ValueError("Run capacity exceeded")
                packet = RawPacket(kind, frame, row["timestamp"], encode_json(row["metadata"]), payload)
                # An exception may occur after rename. Recover from disk on the next admission.
                self._usage.pop(lock, None)
                self.files.write(run_id, packet, len(body))
                self._usage[lock] = (run_id, count + 1, used + len(payload))
            self.files.verify(run_id, kind, row)
        return {"sha256": row["sha256"]}

    def seal(self, run_id, body):
        canonical_uuid(run_id)
        document = validate_manifest(strict_json(body), run_id)
        if document["status"] not in ("complete", "partial") or encode_json(document) != body:
            raise ValueError("Expected a sealed v1 archive in its original encoding")
        digest = hashlib.sha256(body).hexdigest()
        with self._lock(run_id):
            published = self.files.published(run_id)
            if published and encode_json(self.reader.manifest(run_id)) != body:
                raise FileExistsError("Run already sealed with a different manifest")
            count = 0
            for sensor in document["sensors"]:
                for row in sensor["samples"]:
                    try:
                        self.files.verify(run_id, sensor["kind"], row)
                    except FileNotFoundError as exc:
                        if published:
                            raise OSError("Missing packet in a published archive") from exc
                        raise FileExistsError("Manifest references an absent packet") from exc
                    count += 1
            if count != self.files.packet_count(run_id):
                raise FileExistsError("Manifest omits stored packets")
            if not published:
                self.files.publish(run_id, document, digest, len(body))
        return {"runId": run_id, "manifestSha256": digest, "productionAccepted": False}
