"""V1 storage, disk reservations and recovery for one L1 private directory."""
from contextlib import contextmanager
import hashlib
import os
from pathlib import Path
from threading import Lock

from cluster_runtime.packet_files import LocalRawArchiveStorage, RawArchiveReader
from cluster_runtime.raw import validate_manifest, validate_row
from cluster_runtime.raw_contracts import (
    MAX_MANIFEST_BYTES, MAX_SAMPLES, PACKET_HEADER_MAX, PACKET_LENGTH, canonical_uuid, encode_json,
)
from cluster_runtime.transport import strict_json


DISK_RESERVE = 256 * 1024**2


def _read(path, limit):
    with path.open("rb") as stream:
        body = stream.read(limit + 1)
    if len(body) > limit:
        raise ValueError("Oversized cold archive file")
    return body


def packet_header(row):
    encoded = encode_json(row)
    return PACKET_LENGTH.pack(len(encoded)) + encoded


def _verify_object(path, row):
    """Recheck the stored bytes without accumulating a whole Run in memory."""
    header = packet_header(row)
    with path.open("rb") as stream:
        if (os.fstat(stream.fileno()).st_size != len(header) + row["bytes"]
                or stream.read(len(header)) != header
                or hashlib.file_digest(stream, "sha256").hexdigest() != row["sha256"]):
            raise FileExistsError("Stored packet differs from the submitted evidence")


def _recover_usage(directory, max_bytes):
    """Rebuild native byte counts from durable v1 packet headers after restart."""
    count = used = 0
    if directory.exists():
        for path in directory.iterdir():
            if path.suffix != ".packet":
                continue
            with path.open("rb") as stream:
                prefix = stream.read(PACKET_LENGTH.size)
                if len(prefix) != PACKET_LENGTH.size:
                    raise OSError("Truncated staged packet")
                length, = PACKET_LENGTH.unpack(prefix)
                if not 0 < length <= PACKET_HEADER_MAX:
                    raise OSError("Invalid staged packet header")
                raw = stream.read(length)
                kind, _, frame = path.stem.partition("-")
                row = validate_row(strict_json(raw), kind, int(frame))
                if (path.name != f'{kind}-{row["frame"]:016d}.packet' or encode_json(row) != raw
                        or os.fstat(stream.fileno()).st_size != len(prefix) + length + row["bytes"]):
                    raise OSError("Invalid staged packet size or identity")
                count += 1
                used += row["bytes"]
                if count > MAX_SAMPLES or used > max_bytes:
                    raise OSError("Staged archive already exceeds capacity")
    return count, used


def indexed(document, kind, frame):
    return any(row["frame"] == frame for sensor in document["sensors"]
               if sensor["kind"] == kind for row in sensor["samples"])


class _PublishedReader(RawArchiveReader):
    def manifest(self, run_id):
        directory = self.directory / canonical_uuid(run_id)
        body = _read(directory / "manifest.json", MAX_MANIFEST_BYTES)
        try:
            expected = _read(directory / "manifest.sha256", 64)
        except FileNotFoundError as exc:
            raise OSError("Missing digest for a published manifest") from exc
        if hashlib.sha256(body).hexdigest().encode("ascii") != expected:
            raise ValueError("Cold archive manifest digest mismatch")
        return validate_manifest(strict_json(body), run_id)

    def read_sample(self, run_id, kind, frame):
        try:
            return super().read_sample(run_id, kind, frame)
        except FileNotFoundError as exc:
            if indexed(self.manifest(run_id), kind, frame):
                raise OSError("Missing packet in a published archive") from exc
            raise


class ArchiveFiles:
    """The owner lock is held for the lifetime of the standalone server."""

    def __init__(self, directory):
        self.root = Path(directory).resolve()
        self.root.mkdir(parents=True, exist_ok=True)
        self.reader = _PublishedReader(self.root)
        self._space_lock = Lock()
        self.reserved = 0

    @contextmanager
    def _reserve(self, size):
        # Concurrent Runs share this disk. Include other writes still in flight.
        with self._space_lock:
            LocalRawArchiveStorage.require_space(self.root, self.reserved + size, DISK_RESERVE)
            self.reserved += size
        try:
            yield
        finally:
            with self._space_lock:
                self.reserved -= size

    def _packet(self, run_id, kind, frame):
        return self.root / run_id / f"{kind}-{frame:016d}.packet"

    def contains(self, run_id, kind, frame):
        return self._packet(run_id, kind, frame).is_file()

    def published(self, run_id):
        return (self.root / run_id / "manifest.json").is_file()

    def packet_count(self, run_id):
        directory = self.root / run_id
        if not directory.exists():
            return 0
        return sum(1 for path in directory.iterdir() if path.suffix == ".packet")

    def recover_usage(self, run_id, max_bytes):
        return _recover_usage(self.root / run_id, max_bytes)

    def verify(self, run_id, kind, row):
        _verify_object(self._packet(run_id, kind, row["frame"]), row)

    def write(self, run_id, packet, size):
        directory = self.root / run_id
        with self._reserve(size):
            directory.mkdir(exist_ok=True)
            LocalRawArchiveStorage.write_packet(directory, packet)

    def publish(self, run_id, document, digest, size):
        directory = self.root / run_id
        with self._reserve(size + len(digest)):
            directory.mkdir(exist_ok=True)
            # A crash before publication can only leave an unreadable candidate.
            with (directory / "manifest.sha256").open("wb") as stream:
                stream.write(digest.encode("ascii"))
                stream.flush()
                os.fsync(stream.fileno())
            LocalRawArchiveStorage.stage_manifest(directory, document)
            LocalRawArchiveStorage.publish_manifest(directory)
