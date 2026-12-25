"""Storage-only tests. The rows here are fixtures, not simulator evidence."""
from __future__ import annotations

# The tests belong to this module; process cwd and fixture paths retain their
# original platform location so relocation never selects a different data root.
from pathlib import Path as _ModulePath
import sys as _module_sys
_REPOSITORY_ROOT = next(parent for parent in _ModulePath(__file__).resolve().parents if (parent / 'modules/platform/services/platform-api/run.sh').is_file())
_LEGACY_FILE = str(_REPOSITORY_ROOT / "modules/platform/services/platform-api" / "test_carla_wal.py")
for _search in (_REPOSITORY_ROOT, _REPOSITORY_ROOT / "modules/platform/services/platform-api"):
    if str(_search) not in _module_sys.path:
        _module_sys.path.insert(0, str(_search))


import json
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import threading
import unittest
from unittest.mock import patch

from app import carla_wal
from app.carla_wal import FrameWal, MAX_PAYLOAD, read_wal


def row(index):
    return {"commandId": str(index), "recordedFrame": {"frame": 100 + index, "simulationTime": 1 + index / 20}}


class FrameWalTests(unittest.TestCase):
    def setUp(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        self.header = {"start": {"frame": 100, "simulationTime": 1}, "runId": "test", "gateway": {"generation": 3}}

    def create(self, **opts):
        wal = FrameWal(self.root, self.header, **opts)

        def close():
            try:
                wal.close()
            except OSError:
                self.assertTrue(wal.stats()["failed"])
            self.assertFalse(wal._worker.is_alive())
        self.addCleanup(close)
        return wal

    def test_crashed_process_complete_records_survive_before_first_group_commit(self):
        script = """
from app.carla_wal import FrameWal
from pathlib import Path
import os, sys, json
wal = FrameWal(Path(sys.argv[1]), json.loads(sys.argv[2]), sync_interval=60)
for record in json.loads(sys.argv[3]):
    wal.check_ready()
    wal.append(record)
os._exit(7 if wal.stats()["pending"] == 2 else 8)
"""
        rows = [row(1), row(2)]
        proc = subprocess.run([sys.executable, "-c", script, str(self.root),
                               json.dumps(self.header), json.dumps(rows)],
                              cwd=Path(_LEGACY_FILE).resolve().parent, timeout=15)
        self.assertEqual(proc.returncode, 7)
        self.assertEqual(read_wal(self.root, self.header, None), rows)
        with self.assertRaises(FileExistsError):
            FrameWal(self.root, self.header)
        self.assertEqual(read_wal(self.root, self.header, None), rows)

    def test_group_commit_pause_resume_and_idempotent_close(self):
        wal = self.create(sync_interval=60)
        for index in range(1, 5):
            wal.check_ready()
            wal.append(row(index))
        self.assertEqual(wal.stats(), {"accepted": 4, "synced": 0, "pending": 4, "peakPending": 4,
                                      "capacity": 32, "syncBatches": 0, "failed": False})
        seal = wal.seal()
        self.assertEqual(seal["count"], 4)
        self.assertEqual(len(seal["digest"]), 64)
        wal.drain()
        self.assertEqual(wal.stats()["pending"], 0)
        self.assertEqual(wal.stats()["syncBatches"], 1)
        wal.append(row(5))
        wal.close()
        wal.close()
        self.assertEqual(wal.stats()["syncBatches"], 2)
        self.assertEqual(wal.stats()["synced"], 5)
        self.assertEqual(read_wal(self.root, dict(reversed(list(self.header.items()))), wal.seal()),
                         [row(i) for i in range(1, 6)])
        with self.assertRaises(OSError):
            wal.check_ready()
        with self.assertRaises(OSError):
            wal.append(row(6))
        with self.assertRaises(ValueError):
            read_wal(self.root, self.header, seal)

    def test_timer_syncs_single_row_without_waiting_for_batch_or_close(self):
        wal = self.create(sync_interval=.010)
        done = threading.Event()
        sync = os.fsync

        def observe(fd):
            sync(fd)
            done.set()

        with patch.object(carla_wal.os, "fsync", side_effect=observe):
            wal.append(row(1))
            self.assertTrue(done.wait(3))
        wal.close()
        self.assertEqual(wal.stats()["synced"], 1)

    def test_blocked_fsync_does_not_block_producer_or_free_slots_early(self):
        wal = self.create(capacity=3, batch_size=2, sync_interval=60)
        entered, release = threading.Event(), threading.Event()
        sync = os.fsync

        def block(fd):
            entered.set()
            if not release.wait(5):
                raise OSError("test stalled")
            sync(fd)

        with patch.object(carla_wal.os, "fsync", side_effect=block):
            try:
                wal.append(row(1))
                wal.append(row(2))
                self.assertTrue(entered.wait(3))
                wal.check_ready()
                wal.append(row(3))
                self.assertEqual(wal.stats()["pending"], 3)
                self.assertEqual(wal.seal()["count"], 3)
                with self.assertRaisesRegex(OSError, "capacity"):
                    wal.check_ready()
                with self.assertRaisesRegex(OSError, "capacity"):
                    wal.append(row(4))
            finally:
                release.set()
            wal.close()
        self.assertEqual(wal.stats()["peakPending"], 3)
        self.assertEqual(wal.stats()["syncBatches"], 2)
        self.assertFalse(wal.stats()["failed"])

    def test_failed_worker_preserves_one_admitted_receipt_and_blocks_more(self):
        wal = self.create(batch_size=1)
        entered, release = threading.Event(), threading.Event()

        def fail(fd):
            entered.set()
            release.wait(4)
            raise OSError("sync failure")

        with patch.object(carla_wal.os, "fsync", side_effect=fail):
            try:
                wal.append(row(1))
                self.assertTrue(entered.wait(3))
                wal.check_ready()
            finally:
                release.set()
            wal._worker.join(3)
        self.assertFalse(wal._worker.is_alive())
        with self.assertRaisesRegex(OSError, "sync failure"):
            wal.append(row(2))
        self.assertEqual(wal.stats()["accepted"], 2)
        self.assertTrue(wal.stats()["failed"])
        for operation in (wal.check_ready, lambda: wal.append(row(3)), wal.drain, wal.close, wal.close):
            with self.assertRaisesRegex(OSError, "sync failure"):
                operation()
        self.assertEqual(read_wal(self.root, self.header, wal.seal()), [row(1), row(2)])

    def test_timeout_latches_and_stops_worker_when_sync_returns(self):
        wal = self.create(batch_size=1)
        entered, release = threading.Event(), threading.Event()

        def block(fd):
            entered.set()
            release.wait(4)

        with patch.object(carla_wal.os, "fsync", side_effect=block):
            try:
                wal.append(row(1))
                self.assertTrue(entered.wait(3))
                for operation in (wal.drain, wal.close):
                    with self.assertRaisesRegex(OSError, "timed out"):
                        operation(timeout=.010)
            finally:
                release.set()
            with self.assertRaisesRegex(OSError, "timed out"):
                wal.close()
        self.assertFalse(wal._worker.is_alive())
        self.assertTrue(wal.stats()["failed"])

    def test_short_write_latches_and_unsealed_recovery_leaves_torn_tail(self):
        wal = self.create()
        wal.append(row(1))
        write = os.write
        with patch.object(carla_wal.os, "write", side_effect=lambda fd, line: write(fd, line[:32])):
            with self.assertRaisesRegex(OSError, "short write"):
                wal.append(row(2))
        with self.assertRaises(OSError):
            wal.check_ready()
        with self.assertRaises(OSError):
            wal.close()
        before = wal.path.read_bytes()
        self.assertEqual(wal.stats()["accepted"], 1)
        with self.assertLogs("app.carla_wal", level="WARNING"):
            self.assertEqual(read_wal(self.root, self.header, None), [row(1)])
        self.assertEqual(wal.path.read_bytes(), before)
        with self.assertRaises(ValueError):
            read_wal(self.root, self.header, wal.seal())

    def test_corruption_sequence_wrong_manifest_and_seal_block_recovery(self):
        wal = self.create()
        wal.append(row(1))
        wal.append(row(2))
        wal.close()
        seal = wal.seal()
        for invalid in ({"count": 1, "digest": seal["digest"]}, {"count": 2., "digest": seal["digest"]},
                        {**seal, "extra": 1}, {"count": 2, "digest": "0" * 64}):
            with self.assertRaises(ValueError):
                read_wal(self.root, self.header, invalid)
        with self.assertRaises(ValueError):
            read_wal(self.root, {**self.header, "gateway": {"generation": 4}}, seal)
        header, first, second = wal.path.read_bytes().splitlines(keepends=True)
        for lines in (b"", header[:-1], header + second, header + first + first,
                      header + first.replace(b'"seq":1', b'"seq":true') + second,
                      header + first.replace(b"1.05", b"1.06") + second,
                      header + b"corrupt\n" + second, header + b"x" * (MAX_PAYLOAD + 200)):
            wal.path.write_bytes(lines)
            for check in (seal, None):
                with self.assertRaises(ValueError):
                    read_wal(self.root, self.header, check)

    def test_command_reuse_rejected_and_latched(self):
        wal = self.create()
        wal.append(row(1))
        with self.assertRaises(ValueError):
            wal.append({**row(2), "commandId": "1"})
        self.assertTrue(wal.stats()["failed"])
        with self.assertRaises(OSError):
            wal.check_ready()

    def test_bounds_and_native_clock(self):
        for index, invalid in enumerate((row(2), {**row(1), "extra": "x" * MAX_PAYLOAD},
                                         {**row(1), "recordedFrame": {"frame": 101, "simulationTime": 1}},
                                         {**row(1), "recordedFrame": {"frame": 101, "simulationTime": float("nan")}})):
            directory = self.root / str(index)
            directory.mkdir()
            wal = FrameWal(directory, self.header)
            try:
                with self.assertRaises(ValueError):
                    wal.append(invalid)
                self.assertEqual(wal.stats()["accepted"], 0)
            finally:
                with self.assertRaises(OSError):
                    wal.close()
        wal = self.create()
        item = row(1)
        item["extra"] = ""
        size = len(json.dumps(item, separators=(",", ":")).encode())
        item["extra"] = "x" * (MAX_PAYLOAD - size)
        wal.append(item)
        wal.close()
        self.assertEqual(read_wal(self.root, self.header, wal.seal()), [item])

    def test_missing_directory_and_failed_start_do_not_leave_open_descriptors(self):
        with self.assertRaises(FileNotFoundError):
            FrameWal(self.root / "missing", self.header)
        with patch.object(threading.Thread, "start", side_effect=RuntimeError("unavailable")):
            with self.assertRaisesRegex(OSError, "unavailable"):
                FrameWal(self.root, self.header)
        # On Windows, unlink also verifies there are no leaked open handles.
        (self.root / "frames.wal").unlink()

    def test_count_limit_applies_to_append_and_unsealed_recovery(self):
        wal = self.create()
        wal.append(row(1))
        wal.append(row(2))
        with patch.object(carla_wal, "MAX_WAL_ROWS", 2):
            with self.assertRaisesRegex(OSError, "capacity"):
                wal.check_ready()
            with self.assertRaisesRegex(OSError, "capacity"):
                wal.append(row(3))
        wal.close()
        with patch.object(carla_wal, "MAX_WAL_ROWS", 1):
            with self.assertRaisesRegex(ValueError, "size limit"):
                read_wal(self.root, self.header, None)


if __name__ == "__main__":
    unittest.main()
