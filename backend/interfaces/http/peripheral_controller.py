from __future__ import annotations

import asyncio
from dataclasses import dataclass
from typing import Callable

from fastapi import APIRouter
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field, model_validator


router = APIRouter(prefix="/api", tags=["运行外设"])


class ConfigureVideoStreamRequest(BaseModel):
    preset: str = "balanced"


class ConfigureSensorRequest(BaseModel):
    sensor_type: str = "camera"
    enabled: bool = True
    noise: float = 0.0
    dropout: float = 0.0
    fault: str = "none"
    fps: int | None = Field(default=None, strict=True, ge=1, le=100)

    @model_validator(mode="after")
    def validate_radar_rate(self):
        if self.fps is not None and self.sensor_type != "radar":
            raise ValueError("fps is supported here for the native radar only")
        return self


@dataclass
class PeripheralControllerDependencies:
    """运行外设控制器依赖。

    运行外设域负责视频流、相机和传感器配置。
    """

    configure_stream: Callable[[str], dict]
    configure_sensor: Callable[[dict], dict]
    ensure_camera_operation: Callable[[], None]
    get_last_frame: Callable[[], bytes | None]
    get_h264_chunk: Callable[[int], bytes | None] | None = None
    subscribe_video: Callable[[str], int] | None = None
    unsubscribe_video: Callable[[int], None] | None = None


peripheral_controller_dependencies: PeripheralControllerDependencies | None = None


class VideoStreamingResponse(StreamingResponse):
    async def __call__(self, scope, receive, send):
        try:
            await super().__call__(scope, receive, send)
        finally:
            # A disconnect may cancel send() while the generator is suspended
            # at yield. Close explicitly rather than wait for async-generator GC.
            await self.body_iterator.aclose()


def configure_dependencies(value: PeripheralControllerDependencies):
    """由启动入口注入运行外设依赖。"""

    global peripheral_controller_dependencies
    peripheral_controller_dependencies = value


def require_peripheral_controller_dependencies() -> PeripheralControllerDependencies:
    if peripheral_controller_dependencies is None:
        raise RuntimeError("运行外设控制器依赖未初始化")
    return peripheral_controller_dependencies


@router.post("/stream")
def configure_video_stream(command: ConfigureVideoStreamRequest):
    return require_peripheral_controller_dependencies().configure_stream(command.preset)


@router.post("/sensor")
def configure_sensor(command: ConfigureSensorRequest):
    return require_peripheral_controller_dependencies().configure_sensor(command.model_dump(exclude_none=True))


@router.get("/camera.mjpg")
def camera_stream():
    controller_dependencies = require_peripheral_controller_dependencies()
    controller_dependencies.ensure_camera_operation()

    async def stream():
        boundary = b"--frame\r\nContent-Type: image/jpeg\r\n\r\n"
        last_frame = None
        subscription = controller_dependencies.subscribe_video('mjpg') if controller_dependencies.subscribe_video else None
        try:
            while True:
                frame = controller_dependencies.get_last_frame()
                if frame and frame is not last_frame:
                    last_frame = frame
                    yield boundary + frame + b"\r\n"
                else:
                    await asyncio.sleep(0.04)
        finally:
            if subscription is not None:
                controller_dependencies.unsubscribe_video(subscription)

    return VideoStreamingResponse(stream(), media_type="multipart/x-mixed-replace; boundary=frame")


@router.get("/camera.h264")
def camera_h264_stream():
    """H.264 硬编码视频流（MPEG-TS 封装），供浏览器 MSE 硬解播放。

    相比 /camera.mjpg（逐帧 JPEG），H.264 帧间压缩带宽降低一个数量级，
    浏览器用硬件解码，高清也流畅。编码器后端自动探测 QSV/NVENC/AMF，
    需要 PyAV；无 PyAV 时本接口无数据，前端会降级到 MJPEG。
    """
    controller_dependencies = require_peripheral_controller_dependencies()
    controller_dependencies.ensure_camera_operation()

    async def stream():
        subscription = controller_dependencies.subscribe_video('h264') if controller_dependencies.subscribe_video else None
        try:
            while True:
                reader = controller_dependencies.get_h264_chunk
                chunk = reader(subscription) if reader and subscription is not None else None
                if chunk:
                    yield chunk
                else:
                    await asyncio.sleep(0.02)
        finally:
            if subscription is not None:
                controller_dependencies.unsubscribe_video(subscription)

    return VideoStreamingResponse(
        stream(),
        media_type="video/mp2t",
        headers={"Cache-Control": "no-cache"},
    )
