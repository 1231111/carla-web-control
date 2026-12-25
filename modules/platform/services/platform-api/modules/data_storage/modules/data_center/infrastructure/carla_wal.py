"""Single-producer CARLA receipt WAL with bounded, asynchronous group commits.

An accepted record has reached the OS file cache. Only the synced prefix is
covered by a successful fsync. The producer never waits on the worker's lock
during fsync. Power-loss recovery of the unsynced suffix is not guaranteed.
"""
from __future__ import annotations

from collections import deque
import hashlib
import json
import logging
import os
from pathlib import Path
import threading
from time import monotonic

logger = logging.getLogger("app.carla_wal")

WAL_FILE = "frames.wal"
MAX_WAL_ROWS = 3600
MAX_PAYLOAD = 65536
_MAX_LINE = MAX_PAYLOAD + 128  # sequence, digest, JSON wrapper, LF
_WAIT_SECONDS = 5.0


def _canonical(value):
    return json.dumps(value, ensure_ascii=False, allow_nan=False,
                      sort_keys=True, separators=(",", ":")).encode("utf-8")


def _binding(header):
    start = header.get("start") if isinstance(header, dict) else None
    if (not isinstance(start, dict) or type(start.get("frame")) is not int
            or not 0 <= start["frame"] < 2**53):
        raise ValueError("CARLA WAL requires a valid start frame")
    stamp = start.get("simulationTime")
    if type(stamp) not in (int, float) or not 0 <= stamp < 2**53:
        raise ValueError("CARLA WAL requires a valid start time")
    payload = _canonical(header)
    if len(payload) > MAX_PAYLOAD:
        raise ValueError("CARLA WAL manifest exceeds the storage limit")
    digest = hashlib.sha256(payload).hexdigest()
    return start["frame"], stamp, digest, _canonical({"format": "aw-hil.carla-wal/1", "manifest": digest}) + b"\n"


def _encode(row, seq, previous, expected_frame, previous_time, commands):
    command = row.get("commandId") if isinstance(row, dict) else None
    if type(command) is not str or not command or command in commands:
        raise ValueError("CARLA WAL requires a unique command ID")
    measurement = row.get("recordedFrame")
    if (not isinstance(measurement, dict) or type(measurement.get("frame")) is not int
            or measurement["frame"] != expected_frame or expected_frame >= 2**53):
        raise ValueError("CARLA WAL frame sequence is not contiguous")
    stamp = measurement.get("simulationTime")
    if type(stamp) not in (int, float) or not previous_time < stamp < 2**53:
        raise ValueError("CARLA WAL simulation time must advance")
    payload = _canonical(row)
    if len(payload) > MAX_PAYLOAD:
        raise ValueError("CARLA WAL row exceeds the storage limit")
    sequence = str(seq).encode("ascii")
    digest = hashlib.sha256(bytes.fromhex(previous) + sequence + b":" + payload).hexdigest()
    line = b'{"seq":' + sequence + b',"digest":"' + digest.encode("ascii") + b'","row":' + payload + b'}\n'
    return line, digest, stamp, command


def _write_once(fd, line):
    if os.write(fd, line) != len(line):
        raise OSError("CARLA WAL short write")


def _seconds(value):
    if type(value) not in (int, float) or not 0 < value <= threading.TIMEOUT_MAX:
        raise ValueError("CARLA WAL requires a finite positive timeout")
    return float(value)


class FrameWal:
    """Exclusive per-Run log. check_ready precedes dispatch of each command."""

    def __init__(self, directory: Path, header: dict, *, capacity=32, batch_size=8, sync_interval=.100):
        if any(type(n) is not int or not 1 <= n <= MAX_WAL_ROWS for n in (capacity, batch_size)):
            raise ValueError("Invalid CARLA WAL capacity or batch size")
        self._start, self._stamp, self._digest, binding = _binding(header)
        self.path = directory / WAL_FILE
        self._capacity = capacity
        self._batch_size = min(batch_size, capacity)
        self._interval = _seconds(sync_interval)
        self._condition = threading.Condition()
        self._accepted = self._synced = self._peak = self._batches = self._force = 0
        self._pending = deque()  # timestamps, including any batch currently syncing
        self._commands = set()
        self._closing = False
        self._failure = None
        self._admitted = False
        # Keep append and sync on separate descriptors (also separate CRT
        # locks on Windows). The worker owns its descriptor until it exits.
        flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_BINARY", 0)
        self._fd = os.open(self.path, flags, 0o600)
        sync_fd = None
        try:
            _write_once(self._fd, binding)
            os.fsync(self._fd)
            sync_fd = os.dup(self._fd)
            self._worker = threading.Thread(target=self._sync_worker, args=(sync_fd,),
                                            name="carla-wal-sync", daemon=True)
            self._worker.start()
        except BaseException as exc:
            os.close(self._fd)
            if sync_fd is not None:
                os.close(sync_fd)
            if isinstance(exc, RuntimeError):
                raise OSError("CARLA WAL sync worker unavailable") from exc
            raise

    def _fail(self, exc):
        self._failure = self._failure or str(exc) or type(exc).__name__
        self._condition.notify_all()

    def _check_failure(self):
        if self._failure:
            raise OSError(f"CARLA WAL failed: {self._failure}")

    def _check_room(self):
        if self._closing:
            raise OSError("CARLA WAL is closed")
        if self._accepted >= MAX_WAL_ROWS or len(self._pending) >= self._capacity:
            raise OSError("CARLA WAL capacity exhausted")

    def check_ready(self):
        with self._condition:
            self._check_failure()
            self._check_room()
            self._admitted = True

    def append(self, row: dict):
        with self._condition:
            # A sync failure during an already dispatched advance must not
            # discard that final receipt. Never admit another command.
            if not self._admitted:
                self._check_failure()
            self._admitted = False
            self._check_room()
            seq = self._accepted + 1
            try:
                line, digest, stamp, command = _encode(row, seq, self._digest, self._start + seq,
                                                       self._stamp, self._commands)
                _write_once(self._fd, line)
            except (OSError, TypeError, ValueError) as exc:
                self._fail(exc)
                raise
            self._accepted = seq
            self._digest, self._stamp = digest, stamp
            self._commands.add(command)
            self._pending.append(monotonic())
            self._peak = max(self._peak, len(self._pending))
            self._condition.notify_all()
            self._check_failure()

    def stats(self):
        with self._condition:
            return {"accepted": self._accepted, "synced": self._synced, "pending": len(self._pending),
                    "peakPending": self._peak, "capacity": self._capacity, "syncBatches": self._batches,
                    "failed": self._failure is not None}

    def seal(self):
        with self._condition:
            return {"count": self._accepted, "digest": self._digest}

    def drain(self, timeout=_WAIT_SECONDS):
        timeout = _seconds(timeout)
        with self._condition:
            self._force = self._accepted
            self._condition.notify_all()
            if not self._condition.wait_for(lambda: self._failure or self._synced >= self._force, timeout):
                self._fail("drain timed out")
            self._check_failure()

    def close(self, timeout=_WAIT_SECONDS):
        timeout = _seconds(timeout)
        with self._condition:
            if not self._closing:
                self._closing = True
                try:
                    os.close(self._fd)
                except OSError as exc:
                    self._fail(exc)
                self._condition.notify_all()
        self._worker.join(timeout)
        with self._condition:
            if self._worker.is_alive():
                self._fail("sync worker timed out")
            self._check_failure()

    def _sync_worker(self, fd):
        try:
            while True:
                with self._condition:
                    while not self._failure:
                        if self._pending:
                            remaining = self._pending[0] + self._interval - monotonic()
                            if (self._closing or self._force > self._synced
                                    or len(self._pending) >= self._batch_size or remaining <= 0):
                                break
                            self._condition.wait(remaining)
                        elif self._closing:
                            return
                        else:
                            self._condition.wait()
                    if self._failure:
                        return
                    target = self._accepted
                os.fsync(fd)
                with self._condition:
                    for _ in range(target - self._synced):
                        self._pending.popleft()
                    self._synced = target
                    self._batches += 1
                    self._condition.notify_all()
        except Exception as exc:
            with self._condition:
                self._fail(exc)
        finally:
            try:
                os.close(fd)
            except OSError as exc:
                with self._condition:
                    self._fail(exc)


def read_wal(directory: Path, header: dict, seal: dict | None) -> list[dict]:
    """Validate the chain. An unsealed torn tail stays on disk for diagnosis."""
    start, stamp, digest, binding = _binding(header)
    path = directory / WAL_FILE
    rows, commands = [], set()
    with path.open("rb") as source:
        if source.readline(len(binding) + 1) != binding:
            raise ValueError("CARLA WAL manifest binding differs")
        while line := source.readline(_MAX_LINE + 1):
            if len(line) > _MAX_LINE or len(rows) >= MAX_WAL_ROWS:
                raise ValueError("CARLA WAL size limit exceeded")
            if not line.endswith(b"\n"):
                if seal is not None:
                    raise ValueError("Incomplete CARLA WAL record before seal")
                logger.warning("Incomplete final CARLA WAL record in %s, retaining verified prefix", path)
                break
            try:
                record = json.loads(line)
            except (RecursionError, UnicodeError, json.JSONDecodeError) as exc:
                raise ValueError("Corrupt CARLA WAL record") from exc
            seq = len(rows) + 1
            row = record.get("row") if isinstance(record, dict) else None
            expected, digest, stamp, command = _encode(row, seq, digest, start + seq, stamp, commands)
            if expected != line:
                raise ValueError("CARLA WAL sequence or digest differs")
            commands.add(command)
            rows.append(row)
    if seal is not None and (not isinstance(seal, dict) or type(seal.get("count")) is not int
                             or seal != {"count": len(rows), "digest": digest}):
        raise ValueError("CARLA WAL seal does not match")
    return rows
