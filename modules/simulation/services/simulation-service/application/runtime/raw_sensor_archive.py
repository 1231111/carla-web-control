"""Bounded raw sensor admission and Run finalization for one CARLA world."""
from __future__ import annotations

from collections import deque
from dataclasses import dataclass, field
import logging
import shutil  # Retain the legacy disk_usage fault-injection point.
from threading import Condition, Thread
import time
from typing import Generic

from .raw_archive_contracts import (
    Handle, MAX_MANIFEST_BYTES, MAX_METADATA_BYTES, MAX_SAMPLE_BYTES, MAX_SAMPLES,
    PACKET_HEADER_MAX, PACKET_LENGTH, RAW_SENSOR_KINDS, RAW_SENSOR_SCHEMA,
    BoundArchiveStorage, RawArchiveStorage, RawPacket, canonical_uuid, encode_json, valid_frame, valid_seconds,
)
from .sensor_algorithm import SENSOR_CLOCK_TOLERANCE_SEC


_FRAME_ONLY = object()
_LOG = logging.getLogger(__name__)
_QUEUE_BYTES = 96 * 1024 * 1024
_RUN_BYTES = 1024**3
_QUEUE_PACKETS = 48
_DISK_RESERVE_BYTES = 256 * 1024**2
_TAIL_TIMEOUT = .25


@dataclass
class _Sensor:
    identity: tuple
    every_frame: bool
    samples: dict = field(default_factory=dict)
    admitted: set = field(default_factory=set)
    dropped: int = 0


@dataclass
class _Run:
    binding: dict
    start: int
    end: int
    sensors: dict
    confirmed_times: dict[int, float] = field(default_factory=dict)
    pending: deque = field(default_factory=deque)
    pending_bytes: int = 0
    pending_count: int = 0
    total_bytes: int = 0
    total_count: int = 0
    writing_bytes: int = 0
    peak_packets: int = 0
    peak_bytes: int = 0
    longest_write_ns: int = 0
    first_fault: dict | None = None
    closing: bool = False
    sealed: bool = False
    failed: bool = False
    timed_out: bool = False
    deadline: float | None = None
    reported: dict | None = None


class RawSensorRecorder(Generic[Handle]):
    """Own admission and publication decisions, without owning files or serving reads."""

    def __init__(self, storage: RawArchiveStorage[Handle] | BoundArchiveStorage[Handle], *, max_queue_bytes=_QUEUE_BYTES,
                 max_run_bytes=_RUN_BYTES, max_queue_packets=_QUEUE_PACKETS, max_samples=MAX_SAMPLES,
                 disk_reserve_bytes=_DISK_RESERVE_BYTES, tail_timeout=_TAIL_TIMEOUT):
        if any(type(n) is not int or n <= 0 for n in (max_queue_bytes, max_run_bytes,
                                                      max_queue_packets, max_samples)):
            raise ValueError("Archive limits must be positive integers")
        if not 0 < max_samples <= MAX_SAMPLES:
            raise ValueError("Sample limit exceeds the manifest bound")
        if type(disk_reserve_bytes) is not int or disk_reserve_bytes < 0 or not valid_seconds(tail_timeout):
            raise ValueError("Invalid archive disk reserve or callback timeout")
        self._storage = storage
        self._remote = storage if isinstance(storage, BoundArchiveStorage) else None
        self._binding = False
        self._max_queue_bytes = max_queue_bytes
        self._max_run_bytes = max_run_bytes
        self._max_queue_packets = max_queue_packets
        self._max_samples = max_samples
        self._disk_reserve = disk_reserve_bytes
        self._tail_timeout = tail_timeout
        self._condition = Condition()
        self._run = None
        self._shutdown = False

    @property
    def active(self):
        run = self._run
        return run is not None and not (run.sealed or run.failed)

    @staticmethod
    def _fault(run, code, kind=None, frame=None):
        # Caller holds the condition. Do not log or wait for I/O on a callback.
        if run.first_fault is None:
            run.first_fault = {"code": code, "kind": kind, "frame": frame,
                               "pendingPackets": run.pending_count, "pendingBytes": run.pending_bytes}
        return run.first_fault["code"]

    def advance_error(self, run_id):
        """Nonblocking storage health check for the bound producer, not a write receipt."""
        with self._condition:
            run = self._run
            if run is None or run.binding["runId"] != run_id or run.closing or run.sealed:
                return "raw_sensor_archive_unavailable"
            if run.first_fault:
                return run.first_fault["code"]
            if run.failed:
                return "raw_sensor_archive_unavailable"
            if run.pending_count >= self._max_queue_packets or run.pending_bytes >= self._max_queue_bytes:
                return self._fault(run, "raw_sensor_archive_overloaded", frame=run.end)
            return None

    def begin(self, binding, start_frame, *, step_seconds=None, sensor_ticks=None):
        run_id = canonical_uuid(binding["runId"])
        record_id = canonical_uuid(binding["runRecordId"])
        gateway_id = canonical_uuid(binding["gatewayId"])
        if not valid_frame(start_frame):
            raise ValueError("Invalid initial CARLA frame")
        source = dict(binding["source"])
        world = source["worldId"]
        if type(world) is not str or not world.isascii() or not world.isdecimal() or not valid_frame(source["egoId"]):
            raise ValueError("Expected a native CARLA world and ego identity")
        ticks = sensor_ticks or {}
        sensors = {}
        for row in binding["sensors"]:
            kind = row["kind"]
            if kind not in RAW_SENSOR_KINDS or row["sensorId"] is None:
                continue
            ids = row["sensorId"], row["parentId"], row["generation"]
            if (kind in sensors or not all(valid_frame(value) for value in ids)
                    or ids[1] != source["egoId"] or kind == "camera" and ids[0] != source["cameraId"]):
                raise ValueError("Raw sensor does not match the bound vehicle or generation")
            try:
                tick = float(ticks[kind])
            except (KeyError, TypeError, ValueError, OverflowError):
                tick = None
            every_frame = (valid_seconds(step_seconds) and step_seconds > 0 and
                           valid_seconds(tick) and tick <= step_seconds + 1e-12)
            sensors[kind] = _Sensor((world, *ids), every_frame)
        run = _Run({"runId": run_id, "recordId": record_id, "gatewayId": gateway_id,
                    "source": source}, start_frame, start_frame, sensors)
        with self._condition:
            if self._shutdown or self._run is not None or self._binding:
                return False
            self._binding = True
        handle = None
        started = False
        try:
            if self._remote is not None:
                sources = [{"kind": kind, "sensorId": s.identity[1], "parentId": s.identity[2],
                            "generation": s.identity[3], "everyFrame": s.every_frame}
                           for kind, s in sensors.items()]
                try:
                    handle = self._remote.bind_run(run.binding, start_frame, self._disk_reserve, sources)
                except FileExistsError:
                    return False
            elif self._storage.exists(run_id):
                return False
            with self._condition:
                if self._shutdown:
                    return False
                self._run = run
                try:
                    Thread(target=self._write_run, args=(run, handle),
                           name="carla-raw-archive", daemon=True).start()
                    started = True
                except RuntimeError:
                    self._run = None
                    raise
            return True
        finally:
            with self._condition:
                self._binding = False
            if not started and handle is not None:
                self._abandon(handle, run_id)

    def ingest(self, kind, identity, frame, timestamp, payload, metadata):
        if not self.active or not valid_frame(frame):
            return False
        with self._condition:
            run = self._run
            if run is None or run.sealed or run.failed:
                return False
            sensor = run.sensors.get(kind)
            if (sensor is None or sensor.identity != identity or frame <= run.start or
                    frame > run.end + (not run.closing) or frame in sensor.admitted):
                return False
            error = "raw_sensor_archive_invalid_sample"
            try:
                raw = memoryview(payload)
                size = raw.nbytes
                encoded = encode_json(metadata) if isinstance(metadata, dict) else b""
                if not valid_seconds(timestamp) or not 0 < len(encoded) <= MAX_METADATA_BYTES:
                    raise ValueError("Invalid native sensor metadata")
                if (not 0 <= size <= MAX_SAMPLE_BYTES or kind == "camera" and size == 0
                        or size % (4 if kind == "camera" else 16)):
                    raise ValueError("Invalid native payload size")
                if kind == "camera" and ("width" in metadata or "height" in metadata):
                    width, height = metadata.get("width"), metadata.get("height")
                    if (type(width) is not int or type(height) is not int or width <= 0 or height <= 0
                            or size != width * height * 4):
                        raise ValueError("Native camera payload does not match its dimensions")
                if run.total_bytes + size > self._max_run_bytes or run.total_count >= self._max_samples:
                    error = "raw_sensor_archive_capacity"
                    raise ValueError("Native archive Run capacity exceeded")
                if run.pending_count >= self._max_queue_packets or run.pending_bytes + size > self._max_queue_bytes:
                    error = "raw_sensor_archive_overloaded"
                    raise ValueError("Native archive queue capacity exceeded")
                data = payload if isinstance(payload, bytes) else raw.tobytes()
            except (TypeError, ValueError, BufferError, OverflowError, RecursionError):
                self._fault(run, error, kind, frame)
                sensor.dropped += 1
                self._condition.notify_all()
                return False
            sensor.admitted.add(frame)
            run.pending.append(RawPacket(kind, frame, float(timestamp), encoded, data))
            run.pending_count += 1
            run.pending_bytes += size
            run.peak_bytes = max(run.peak_bytes, run.pending_bytes)
            run.peak_packets = max(run.peak_packets, run.pending_count)
            run.total_count += 1
            run.total_bytes += size
            self._condition.notify_all()
            return True

    def confirm(self, frame, *, simulation_time=_FRAME_ONLY):
        """Bind native clocks without waiting for sensor callbacks or storage."""
        with self._condition:
            run = self._run
            if run is None or run.sealed or run.closing:
                return
            # Standalone frame-only recorders remain supported. A Run may
            # never switch modes or silently lose its clock at a later step.
            timed = simulation_time is not _FRAME_ONLY
            if (not valid_frame(frame) or frame != run.end + 1
                    or run.end != run.start and timed != bool(run.confirmed_times)
                    or timed and (not valid_seconds(simulation_time) or len(run.confirmed_times) >= MAX_SAMPLES
                                  or run.confirmed_times and simulation_time <= run.confirmed_times[run.end])):
                run.failed = True
            else:
                if timed:
                    run.confirmed_times[frame] = simulation_time
                run.end = frame
            self._condition.notify_all()

    def finish(self, *, timeout=2.0):
        if not valid_seconds(timeout):
            raise ValueError("Archive finish timeout must be nonnegative")
        deadline = time.monotonic() + timeout
        with self._condition:
            run = self._run
            if run is None:
                return None
            run.closing = True
            run.deadline = deadline if run.deadline is None else min(run.deadline, deadline)
            end_of_tail = min(deadline, time.monotonic() + self._tail_timeout)
            while not run.sealed and not run.failed and self._awaiting_tail(run):
                remaining = end_of_tail - time.monotonic()
                if remaining <= 0:
                    break
                self._condition.wait(remaining)
            run.sealed = True
            self._condition.notify_all()
            while run.reported is None:
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    run.timed_out = True
                    run.failed = True
                    self._fault(run, "raw_sensor_archive_finish_timeout", frame=run.end)
                    return self._summary(self._manifest(run, readable=False))
                self._condition.wait(remaining)
            return run.reported

    def abort(self):
        with self._condition:
            run = self._run
            if run is not None:
                run.failed = run.closing = run.sealed = True
                if run.deadline is None:
                    run.deadline = time.monotonic() + 2.
                self._condition.notify_all()

    def shutdown(self):
        with self._condition:
            self._shutdown = True
        self.abort()

    def _awaiting_tail(self, run):
        if run.end == run.start:
            return False
        # Slow streams have no known phase. Wait only for a missing first sample.
        return any((run.end not in sensor.admitted if sensor.every_frame else not sensor.admitted)
                   for sensor in run.sensors.values())

    def _drain_packets(self, handle, run):
        while True:
            with self._condition:
                while not run.pending and not run.sealed:
                    self._condition.wait()
                if not run.pending:
                    return
                packet = run.pending.popleft()
                # Each (kind, frame) is admitted once. Count in-flight writes
                # against both queue limits until fsync and atomic rename finish.
                skip = run.sealed and packet.frame > run.end
                size = len(packet.data)
                reservation = size + PACKET_HEADER_MAX + PACKET_LENGTH.size
                run.writing_bytes += reservation
                reserved = run.writing_bytes
            started = time.perf_counter_ns()
            try:
                if not skip:
                    self._storage.require_space(handle, reserved, self._disk_reserve)
                    self._write_packet(handle, run, packet)
            except Exception:
                # A dead writer must never leave a successful manifest behind.
                with self._condition:
                    run.failed = True
                    run.sensors[packet.kind].dropped += 1
                    self._fault(run, "raw_sensor_archive_write_failed", packet.kind, packet.frame)
                _LOG.warning("Could not persist CARLA raw %s frame %s for %s", packet.kind,
                             packet.frame, run.binding["runId"], exc_info=True)
            finally:
                elapsed = time.perf_counter_ns() - started
                del packet
                with self._condition:
                    run.writing_bytes -= reservation
                    run.pending_count -= 1
                    run.pending_bytes -= size
                    run.longest_write_ns = max(run.longest_write_ns, elapsed)
                    if run.failed or not run.pending_count:
                        self._condition.notify_all()

    def _abandon(self, handle, run_id):
        try:
            self._remote.abandon(handle)
        except OSError:
            _LOG.warning("Archive release unconfirmed for %s", run_id)

    def _drain_worker(self, handle, run):
        try:
            self._drain_packets(handle, run)
        finally:
            if self._remote is not None:
                self._remote.release_worker()

    def _write_run(self, run, handle):
        readable = False
        try:
            if self._remote is None:
                handle = self._storage.begin(run.binding, run.start, self._disk_reserve)
            # At most one writer per bound raw source, including this thread.
            # No executor backlog. Only the coordinator can publish the index.
            workers = []
            try:
                for index in range(1, len(run.sensors)):
                    worker = Thread(target=self._drain_worker, args=(handle, run),
                                    name=f"carla-raw-packet-{index}", daemon=True)
                    worker.start()
                    workers.append(worker)
                self._drain_packets(handle, run)
            except Exception:
                with self._condition:
                    run.failed = True
                    self._fault(run, "raw_sensor_archive_write_failed")
                    self._condition.notify_all()
                raise
            finally:
                for worker in workers:
                    worker.join()
            self._discard_unconfirmed(handle, run)
            with self._condition:
                document = self._manifest(run)
            readable = self._publish(handle, run, document)
        except Exception:
            with self._condition:
                run.failed = True
                self._fault(run, "raw_sensor_archive_write_failed")
                # Keep reporting failures through the same Run. A disk failure
                # before the first sample must not look like a disabled recorder.
                while not run.sealed:
                    self._condition.wait()
            _LOG.warning("Could not finalize CARLA raw archive %s", run.binding["runId"], exc_info=True)
        finally:
            with self._condition:
                if self._remote is not None and run.deadline is not None and time.monotonic() >= run.deadline:
                    run.failed = run.timed_out = True
                    self._fault(run, "raw_sensor_archive_finish_timeout", frame=run.end)
                    readable = False
                if run.reported is None:
                    run.reported = self._summary(self._manifest(run, readable=readable))
                if self._run is run:
                    self._run = None
                self._condition.notify_all()
            if self._remote is not None:
                try:
                    if not readable:
                        self._abandon(handle, run.binding["runId"])
                    elif not run.failed:
                        # A lost seal response must never authorize a cold copy.
                        self._remote.confirm_receipt(handle)
                except OSError:
                    _LOG.warning("Replication eligibility unconfirmed for %s", run.binding["runId"])
                finally:
                    self._remote.release_worker()
            _LOG.log(logging.WARNING if run.first_fault else logging.INFO,
                     "CARLA_RAW_ARCHIVE %s", encode_json({"runId": run.binding["runId"],
                         "recordId": run.binding["recordId"], "peakPackets": run.peak_packets,
                         "peakBytes": run.peak_bytes, "packetLimit": self._max_queue_packets,
                         "byteLimit": self._max_queue_bytes, "maxWriteMs": round(run.longest_write_ns / 1e6, 3),
                         "status": run.reported["status"], "firstFault": run.first_fault,
                         "timedOut": run.timed_out}).decode("ascii"))

    def _write_packet(self, handle, run, packet):
        row = self._storage.write_packet(handle, packet)
        with self._condition:
            run.sensors[packet.kind].samples[packet.frame] = row

    def _discard_unconfirmed(self, handle, run):
        # The writer has drained all callbacks, including delayed final frames.
        # Compare against each actual tick, never an extrapolated start + N*dt.
        for kind, sensor in run.sensors.items():
            for frame, row in list(sensor.samples.items()):
                if frame <= run.end and (not run.confirmed_times or
                        abs(row["timestamp"] - run.confirmed_times[frame]) <= SENSOR_CLOCK_TOLERANCE_SEC):
                    continue
                # Exclude from both public lookups and coverage even if the
                # underlying quarantined file cannot be removed.
                with self._condition:
                    if frame <= run.end:
                        sensor.dropped += 1
                    del sensor.samples[frame]
                try:
                    self._storage.discard_packet(handle, kind, frame)
                except OSError:
                    _LOG.warning("Unconfirmed CARLA raw %s frame %s remains quarantined",
                                 kind, frame, exc_info=True)

    def _publish(self, handle, run, document):
        # A stop timing out while disk flushing must not acquire a public manifest.
        self._storage.stage_manifest(handle, document)
        with self._condition:
            if run.timed_out or run.failed and document["status"] != "failed":
                return False
            if self._remote is None:
                self._storage.publish_manifest(handle)
                return True
            deadline = run.deadline
        self._remote.publish_before(handle, deadline)
        return True

    def _manifest(self, run, *, readable=True):
        sensors = []
        expected = run.end - run.start
        for kind, sensor in sorted(run.sensors.items()):
            samples = [row for frame, row in sorted(sensor.samples.items()) if frame <= run.end] if readable else []
            gaps = None
            if sensor.every_frame:
                gaps, previous = [], run.start
                for frame in [row["frame"] for row in samples] + [run.end + 1]:
                    if frame > previous + 1:
                        gaps.append([previous + 1, frame - 1])
                    previous = frame
            _, sensor_id, parent_id, generation = sensor.identity
            sensors.append({"kind": kind, "sensorId": sensor_id, "parentId": parent_id,
                            "generation": generation, "samples": samples,
                            "droppedCount": sensor.dropped,
                            "missingCount": expected - len(samples) if sensor.every_frame else None,
                            "missingFrameRanges": gaps})
        complete = bool(expected and sensors and all(
            sensor["missingCount"] == 0 and sensor["droppedCount"] == 0 for sensor in sensors))
        status = "failed" if run.failed else "complete" if complete else "partial"
        return {"schemaVersion": RAW_SENSOR_SCHEMA, **run.binding, "startFrame": run.start,
                "endFrame": run.end, "status": status, "sensors": sensors}

    @staticmethod
    def _summary(document):
        return {**document, "sensors": [
            {key: value for key, value in sensor.items() if key not in {"samples", "missingFrameRanges"}}
            | {"sampleCount": len(sensor["samples"])}
            for sensor in document["sensors"]]}


class RawSensorArchive(RawSensorRecorder):
    """Compatibility entry point for tools using the original directory-based API."""

    def __init__(self, directory, *, max_queue_bytes=_QUEUE_BYTES, max_run_bytes=_RUN_BYTES,
                 max_queue_packets=_QUEUE_PACKETS, max_samples=MAX_SAMPLES,
                 disk_reserve_bytes=_DISK_RESERVE_BYTES, tail_timeout=_TAIL_TIMEOUT):
        if __package__ == "application.runtime":
            from infrastructure.raw_archive_storage import LocalRawArchiveStorage
        else:
            from ...infrastructure.raw_archive_storage import LocalRawArchiveStorage

        storage = LocalRawArchiveStorage(directory)
        super().__init__(storage, max_queue_bytes=max_queue_bytes, max_run_bytes=max_run_bytes,
                         max_queue_packets=max_queue_packets, max_samples=max_samples,
                         disk_reserve_bytes=disk_reserve_bytes, tail_timeout=tail_timeout)
        self.directory = storage.directory
        self.reader = storage.reader

    def manifest(self, run_id):
        return self.reader.manifest(run_id)

    def read_sample(self, run_id, kind, frame):
        return self.reader.read_sample(run_id, kind, frame)
