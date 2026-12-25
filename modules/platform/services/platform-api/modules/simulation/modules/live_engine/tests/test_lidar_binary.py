"""Focused tests for the binary CARLA LiDAR frame path."""
from __future__ import annotations

# The tests belong to this module; process cwd and fixture paths retain their
# original platform location so relocation never selects a different data root.
from pathlib import Path as _ModulePath
import sys as _module_sys
_REPOSITORY_ROOT = next(parent for parent in _ModulePath(__file__).resolve().parents if (parent / 'modules/platform/services/platform-api/run.sh').is_file())
_LEGACY_FILE = str(_REPOSITORY_ROOT / "modules/platform/services/platform-api" / "test_lidar_binary.py")
for _search in (_REPOSITORY_ROOT, _REPOSITORY_ROOT / "modules/platform/services/platform-api"):
    if str(_search) not in _module_sys.path:
        _module_sys.path.insert(0, str(_search))


import asyncio
import struct
import sys
import unittest
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(_LEGACY_FILE).resolve().parent))

from app.carla_adapter import (  # noqa: E402
    CARLAAdapter, LIDAR_BINARY_HEADER, LIDAR_BINARY_MAGIC,
    LIDAR_BINARY_VERSION,
)
from app.lidar_stream import serve_lidar_stream  # noqa: E402


def measurement(raw, frame=10, timestamp=1.25, x=11.25, y=-12.5, z=3.0,
                pitch=-1.5, yaw=47.0, roll=0.75):
    return SimpleNamespace(raw_data=memoryview(raw), frame=frame, timestamp=timestamp,
                           transform=SimpleNamespace(
                               location=SimpleNamespace(x=x, y=y, z=z),
                               rotation=SimpleNamespace(pitch=pitch, yaw=yaw, roll=roll)))


class TestLidarBinary(unittest.TestCase):
    def test_pack_preserves_full_xyzi_and_header(self):
        raw = struct.pack("<8f", 1.0, 2.0, 3.0, .25, -4.0, 5.0, 6.0, .75)
        packet = CARLAAdapter.pack_lidar_binary(raw, 77, 12.5, (10, 11, 12, 13, 14, 15))
        self.assertEqual(len(packet), 48 + len(raw))
        header = LIDAR_BINARY_HEADER.unpack(packet[:48])
        self.assertEqual(header[:4], (LIDAR_BINARY_MAGIC, LIDAR_BINARY_VERSION, 77, 2))
        self.assertEqual(header[4], 12.5)
        self.assertEqual(header[5:], (10.0, 11.0, 12.0, 13.0, 14.0, 15.0))
        self.assertEqual(packet[48:], raw)

    def test_latest_binary_empty_before_first_raw_frame(self):
        self.assertIsNone(CARLAAdapter().latest_lidar_binary())

    def test_callback_keeps_all_original_xyzi_records_and_capture_metadata(self):
        adapter = CARLAAdapter()
        count = 126_842
        records = bytearray()
        for i in range(count):
            records.extend(struct.pack("<4f", i / 10, -i / 20, i / 100, (i % 100) / 100))
        raw = bytes(records)
        data = measurement(raw, frame=4321, timestamp=123.456)
        adapter._on_lidar(data)
        self.assertEqual(adapter._latest_lidar_raw, raw)
        frame, packet = adapter.latest_lidar_binary()
        header = LIDAR_BINARY_HEADER.unpack(packet[:48])
        self.assertEqual(frame, 1)
        self.assertEqual(header[2:4], (1, count))
        self.assertEqual(header[4], 123.456)
        self.assertEqual(header[5:], (11.25, -12.5, 3.0, -1.5, 47.0, 0.75))
        self.assertEqual(packet[48:], raw)
        # The compatibility JSON snapshot remains deliberately downsampled.
        self.assertLessEqual(adapter.latest_lidar()["count"], 4000)
        self.assertEqual(adapter.latest_lidar()["frame"], 4321)
        self.assertEqual(adapter._latest_lidar, [])  # callback creates no point lists

    def test_latest_binary_returns_newest_only_and_frame_is_dedup_key(self):
        adapter = CARLAAdapter()
        raw1 = struct.pack("<4f", 1, 2, 3, .1)
        raw2 = struct.pack("<8f", 4, 5, 6, .2, 7, 8, 9, .3)
        adapter._on_lidar(measurement(raw1))
        first = adapter.latest_lidar_binary()
        self.assertIs(adapter.latest_lidar_binary()[1], first[1])
        adapter._on_lidar(measurement(raw2, frame=12))
        second = adapter.latest_lidar_binary()
        self.assertEqual(first[0], 1)
        self.assertEqual(second[0], 2)
        self.assertEqual(LIDAR_BINARY_HEADER.unpack(second[1][:48])[3], 2)
        self.assertNotEqual(first[1], second[1])

    def test_legacy_rest_decodes_only_on_request_and_keeps_platform_world_axes(self):
        adapter = CARLAAdapter()
        raw = struct.pack("<4f", 2, 3, 1, .5)
        adapter._on_lidar(measurement(raw, x=10, y=20, z=2.4, yaw=90, pitch=0, roll=0))
        self.assertEqual(adapter._latest_lidar, [])
        # Sensor forward +2 goes world south +2; sensor right +3 goes west -3.
        self.assertEqual(adapter.latest_lidar()["points"], [[7.0, -22.0, 1.0, .5]])

    def test_source_reset_invalidates_cache_and_late_callback_without_resetting_sequence(self):
        adapter = CARLAAdapter()
        old_epoch = adapter._lidar_epoch
        data = measurement(struct.pack("<4f", 2, 3, 1, .5))
        adapter._on_lidar(data, old_epoch)
        self.assertEqual(adapter.latest_lidar_binary()[0], 1)
        adapter._clear_lidar_source()
        self.assertIsNone(adapter.latest_lidar_binary())
        adapter._on_lidar(data, old_epoch)
        self.assertIsNone(adapter.latest_lidar_binary())
        adapter._on_lidar(data, adapter._lidar_epoch)
        self.assertEqual(adapter.latest_lidar_binary()[0], 2)

    def test_source_change_during_byte_snapshot_cannot_publish_old_frame(self):
        adapter = CARLAAdapter()
        original_epoch = adapter._lidar_epoch
        class ReplacedDuringCopy:
            def __bytes__(self):
                adapter._clear_lidar_source()
                return struct.pack("<4f", 1, 2, 3, .5)
        data = measurement(b"\0" * 16)
        data.raw_data = ReplacedDuringCopy()
        adapter._on_lidar(data, original_epoch)
        self.assertIsNone(adapter.latest_lidar_binary())

    def test_missing_pose_is_explicit_error_not_a_fabricated_world_origin(self):
        adapter = CARLAAdapter()
        adapter._on_lidar(SimpleNamespace(raw_data=b"\0" * 16, frame=1, timestamp=1.0))
        state = adapter.lidar_stream_snapshot()
        self.assertIsNone(state["latest"])
        self.assertIn("capture-time", state["error"])

    def test_zero_return_frame_is_preserved_and_invalid_format_does_not_publish(self):
        adapter = CARLAAdapter()
        adapter._on_lidar(measurement(b""))
        sequence, packet = adapter.latest_lidar_binary()
        self.assertEqual(sequence, 1)
        self.assertEqual(len(packet), 48)
        self.assertEqual(LIDAR_BINARY_HEADER.unpack(packet)[3], 0)
        adapter._on_lidar(measurement(b"bad"))
        self.assertIs(adapter.latest_lidar_binary()[1], packet)

    def test_invalid_raw_frame_is_rejected(self):
        with self.assertRaises(ValueError):
            CARLAAdapter.pack_lidar_binary(b"bad", 1, 0, (0, 0, 0, 0, 0, 0))


class FakeSocket:
    def __init__(self):
        self.messages = []
        self.binary = []
        self.inbound = asyncio.Queue()
        self.accepted = False
        self.closed = None
        self.receiver_cancelled = False

    async def accept(self):
        self.accepted = True

    async def send_json(self, message):
        self.messages.append(message)

    async def send_bytes(self, packet):
        self.binary.append(packet)

    async def receive_json(self):
        try:
            message = await self.inbound.get()
            if isinstance(message, Exception):
                raise message
            return message
        except asyncio.CancelledError:
            self.receiver_cancelled = True
            raise

    async def close(self, code=1000):
        self.closed = code


class TestLidarWebSocket(unittest.IsolatedAsyncioTestCase):
    async def wait_for(self, condition):
        for _ in range(100):
            if condition():
                return
            await asyncio.sleep(.002)
        self.fail("condition was not reached")

    def state(self):
        return {"available": True, "epoch": 1, "runId": "run-a", "latest": (1, b"frame1"), "error": None}

    async def test_ack_backpressure_sends_only_newest_after_slow_client(self):
        ws = FakeSocket()
        state = self.state()
        task = asyncio.create_task(serve_lidar_stream(ws, lambda: state, ack_timeout=.5, poll_interval=.001))
        try:
            await self.wait_for(lambda: len(ws.binary) == 1)
            self.assertEqual(ws.binary, [b"frame1"])
            state["latest"] = (2, b"frame2")
            await asyncio.sleep(.01)
            state["latest"] = (3, b"frame3")
            await asyncio.sleep(.01)
            self.assertEqual(ws.binary, [b"frame1"])  # no send before ACK
            await ws.inbound.put({"type": "lidar_ack", "sequence": 999})
            await asyncio.sleep(.01)
            self.assertEqual(ws.binary, [b"frame1"])  # wrong ACK cannot release
            await ws.inbound.put({"type": "lidar_ack", "sequence": 1})
            await self.wait_for(lambda: len(ws.binary) == 2)
            self.assertEqual(ws.binary, [b"frame1", b"frame3"])
            await ws.inbound.put({"type": "lidar_ack", "sequence": 3})
            await asyncio.sleep(.01)
            self.assertEqual(len(ws.binary), 2)  # unchanged frame not resent
            state["available"] = False
            await asyncio.wait_for(task, .5)
            self.assertEqual(ws.closed, 1001)
            self.assertTrue(ws.receiver_cancelled)
        finally:
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)

    async def test_source_change_resets_inflight_state_and_old_ack_cannot_release_new_frame(self):
        ws = FakeSocket()
        state = self.state()
        task = asyncio.create_task(serve_lidar_stream(ws, lambda: state, ack_timeout=.5, poll_interval=.001))
        try:
            await self.wait_for(lambda: len(ws.binary) == 1)
            state.update(epoch=2, runId="run-b", latest=(4, b"run-b-frame4"))
            await self.wait_for(lambda: len(ws.binary) == 2)
            self.assertEqual([m["runId"] for m in ws.messages if m["type"] == "lidar_reset"], ["run-a", "run-b"])
            state["latest"] = (5, b"run-b-frame5")
            await ws.inbound.put({"type": "lidar_ack", "sequence": 1})
            await asyncio.sleep(.015)
            self.assertEqual(len(ws.binary), 2)
            await ws.inbound.put({"type": "lidar_ack", "sequence": 4})
            await self.wait_for(lambda: len(ws.binary) == 3)
            self.assertEqual(ws.binary[-1], b"run-b-frame5")
            await ws.inbound.put(ConnectionError("client gone"))
            await asyncio.wait_for(task, .5)
        finally:
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)

    async def test_waiting_missing_pose_and_ack_timeout_are_bounded(self):
        ws = FakeSocket()
        state = self.state()
        state.update(latest=None, error="capture pose missing")
        task = asyncio.create_task(serve_lidar_stream(ws, lambda: state, ack_timeout=.03, poll_interval=.001))
        await self.wait_for(lambda: any(m.get("status") == "error" for m in ws.messages))
        await asyncio.sleep(.01)
        self.assertEqual(len([m for m in ws.messages if m.get("status") == "error"]), 1)
        state.update(error=None, latest=(1, b"frame1"))
        await asyncio.wait_for(task, .5)
        self.assertEqual(ws.closed, 1008)
        self.assertTrue(ws.receiver_cancelled)

    async def test_unavailable_adapter_rejects_before_any_binary(self):
        ws = FakeSocket()
        await serve_lidar_stream(ws, lambda: {"available": False, "latest": (99, b"stale-cached-frame")})
        self.assertTrue(ws.accepted)
        self.assertEqual(ws.closed, 1008)
        self.assertEqual(ws.binary, [])

    async def test_run_only_reset_and_disconnect_with_pending_ack_do_not_resend_old_frame(self):
        ws = FakeSocket()
        state = self.state()
        task = asyncio.create_task(serve_lidar_stream(ws, lambda: state, ack_timeout=.5, poll_interval=.001))
        try:
            await self.wait_for(lambda: len(ws.binary) == 1)
            # Run id change also invalidates old ACK even without an epoch change.
            state.update(runId="run-new", latest=(2, b"new-run"))
            await self.wait_for(lambda: len(ws.binary) == 2)
            self.assertEqual([m["runId"] for m in ws.messages if m["type"] == "lidar_reset"], ["run-a", "run-new"])
            state.update(available=False, latest=(1, b"stale-original-frame"))
            await ws.inbound.put({"type": "lidar_ack", "sequence": 1})
            await asyncio.wait_for(task, .5)
            self.assertEqual(ws.binary, [b"frame1", b"new-run"])
            self.assertEqual(ws.closed, 1001)
        finally:
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)


if __name__ == "__main__":
    unittest.main()
