from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class VideoStreamProfile:
    """Web 座舱请求的相机视频流配置。"""

    preset: str
    width: int
    height: int
    fps: int
    quality: int
    fov: int


@dataclass(frozen=True)
class SensorProfile:
    """运行外设配置，例如相机、激光雷达、GNSS 或 IMU。"""

    sensor_type: str
    enabled: bool
    noise: float = 0.0
    dropout: float = 0.0
    fault: str = "none"
