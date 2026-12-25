"""Bounded latest-only LiDAR WebSocket transport, independent of run-state WS.

Binary v1 is little endian ``<4Id6f`` followed by unmodified CARLA float32
XYZI records. Its 48-byte header is magic, version, sequence, count,
capturedAt (simulation seconds), sensor world pose x/y/z/pitch/yaw/roll
(CARLA left-handed coordinates; angles in degrees).

A connection owns one receiver task and no point/frame queue. At most one
binary frame is in flight: the receiver must acknowledge
``{"type":"lidar_ack","sequence":N}`` before another newest frame is read.
"""
from __future__ import annotations

import asyncio
from collections.abc import Callable
from contextlib import suppress


async def serve_lidar_stream(ws, snapshot: Callable[[], dict], *,
                             ack_timeout: float = 5.0,
                             poll_interval: float = 0.005):
    await ws.accept()
    first = snapshot()
    if not first.get("available"):
        await ws.send_json({"type": "lidar_status", "status": "unavailable",
                            "reason": "CARLA adapter is not connected"})
        await ws.close(code=1008)
        return

    disconnected = asyncio.Event()
    acknowledged = asyncio.Event()
    expected_sequence: int | None = None

    async def receive_ack():
        try:
            while True:
                message = await ws.receive_json()
                sequence = message.get("sequence") if isinstance(message, dict) else None
                if (isinstance(message, dict) and message.get("type") == "lidar_ack"
                        and isinstance(sequence, int) and not isinstance(sequence, bool)
                        and sequence == expected_sequence):
                    acknowledged.set()
        except asyncio.CancelledError:
            raise
        except Exception:
            disconnected.set()

    receiver = asyncio.create_task(receive_ack())
    epoch = object()
    last_sequence = -1
    last_status = None
    try:
        while not disconnected.is_set():
            state = snapshot()
            if not state.get("available"):
                await ws.send_json({"type": "lidar_status", "status": "disconnected"})
                await ws.close(code=1001)
                return
            source = (state.get("epoch"), state.get("runId"))
            if source != epoch:
                epoch = source
                last_sequence = -1
                expected_sequence = None
                acknowledged.clear()
                last_status = None
                await ws.send_json({"type": "lidar_reset", "epoch": state.get("epoch"),
                                    "runId": state.get("runId")})
            latest = state.get("latest")
            if latest is None:
                status = ("error", state["error"]) if state.get("error") else ("waiting", None)
                if status != last_status:
                    payload = {"type": "lidar_status", "status": status[0]}
                    if status[1]:
                        payload["reason"] = status[1]
                    await ws.send_json(payload)
                    last_status = status
                await asyncio.sleep(poll_interval)
                continue
            sequence, packet = latest
            if sequence <= last_sequence:
                await asyncio.sleep(poll_interval)
                continue
            last_status = None
            expected_sequence = sequence
            acknowledged.clear()
            await asyncio.wait_for(ws.send_bytes(packet), timeout=ack_timeout)
            deadline = asyncio.get_running_loop().time() + ack_timeout
            while not acknowledged.is_set() and not disconnected.is_set():
                current = snapshot()
                if (current.get("epoch"), current.get("runId")) != source or not current.get("available"):
                    break  # reset/disconnect before reusing an old in-flight frame
                remaining = deadline - asyncio.get_running_loop().time()
                if remaining <= 0:
                    await ws.close(code=1008)
                    return
                try:
                    await asyncio.wait_for(acknowledged.wait(), timeout=min(0.05, remaining))
                except asyncio.TimeoutError:
                    continue
            last_sequence = sequence
    except asyncio.CancelledError:
        raise
    except Exception:
        if not disconnected.is_set():
            with suppress(Exception):
                await ws.close(code=1011)
    finally:
        receiver.cancel()
        with suppress(asyncio.CancelledError, Exception):
            await receiver
