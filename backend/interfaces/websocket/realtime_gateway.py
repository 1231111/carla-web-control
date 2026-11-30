from __future__ import annotations

import asyncio
import time
from dataclasses import dataclass
from typing import Callable

from fastapi import APIRouter, WebSocket, WebSocketDisconnect


router = APIRouter(tags=["实时通道"])


@dataclass
class RealtimeGatewayDependencies:
    """WebSocket 实时通道依赖。"""

    realtime_status_snapshot: Callable[[], dict]
    apply_vehicle_control_payload: Callable[[dict], dict]
    set_last_error: Callable[[str | None], None]


realtime_gateway_dependencies: RealtimeGatewayDependencies | None = None


def configure_dependencies(value: RealtimeGatewayDependencies):
    """由启动入口注入实时通道依赖。"""

    global realtime_gateway_dependencies
    realtime_gateway_dependencies = value


def require_realtime_gateway_dependencies() -> RealtimeGatewayDependencies:
    if realtime_gateway_dependencies is None:
        raise RuntimeError("实时通道依赖未初始化")
    return realtime_gateway_dependencies


async def send_realtime_status_to_websocket(websocket: WebSocket, stop_event: asyncio.Event):
    gateway_dependencies = require_realtime_gateway_dependencies()
    while not stop_event.is_set():
        await websocket.send_json({
            "type": "state",
            "time": time.time(),
            "status": gateway_dependencies.realtime_status_snapshot(),
        })
        await asyncio.sleep(2.0)


async def receive_realtime_command_from_websocket(websocket: WebSocket, stop_event: asyncio.Event):
    gateway_dependencies = require_realtime_gateway_dependencies()
    while not stop_event.is_set():
        try:
            # 加超时：客户端若只是接收状态、长时间不发消息，receive_json
            # 会永久阻塞；用 wait_for 周期检查 stop_event，避免任务泄漏。
            message = await asyncio.wait_for(websocket.receive_json(), timeout=10.0)
        except asyncio.TimeoutError:
            continue
        except (WebSocketDisconnect, RuntimeError):
            break
        message_type = message.get("type")
        if message_type == "control":
            result = gateway_dependencies.apply_vehicle_control_payload(message.get("payload") or {})
            await websocket.send_json({"type": "control_ack", "ok": result.get("ok", False), "result": result})
        elif message_type == "ping":
            await websocket.send_json({"type": "pong", "time": time.time()})
        else:
            await websocket.send_json({"type": "error", "error": f"未知 WebSocket 消息类型：{message_type}"})


@router.websocket("/ws")
async def websocket_endpoint(websocket: WebSocket):
    gateway_dependencies = require_realtime_gateway_dependencies()
    await websocket.accept()
    stop_event = asyncio.Event()
    await websocket.send_json({"type": "hello", "time": time.time(), "status": gateway_dependencies.realtime_status_snapshot()})
    sender = asyncio.create_task(send_realtime_status_to_websocket(websocket, stop_event))
    receiver = asyncio.create_task(receive_realtime_command_from_websocket(websocket, stop_event))
    done, pending = await asyncio.wait({sender, receiver}, return_when=asyncio.FIRST_COMPLETED)
    stop_event.set()
    for task in pending:
        task.cancel()
    for task in done:
        try:
            task.result()
        except (WebSocketDisconnect, RuntimeError, asyncio.CancelledError):
            pass
        except Exception as exc:
            gateway_dependencies.set_last_error(f"WebSocket error: {exc}")
    # 兜底：确保 pending 任务被取消并回收，避免异常路径下任务悬挂。
    for task in pending:
        try:
            task.result()
        except (WebSocketDisconnect, RuntimeError, asyncio.CancelledError, Exception):
            pass
