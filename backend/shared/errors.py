from __future__ import annotations


class AistarError(Exception):
    """平台应用层异常的基类。"""


class TrafficManagerBindError(AistarError):
    """CARLA 无法创建或复用 Traffic Manager 端口时抛出。"""
