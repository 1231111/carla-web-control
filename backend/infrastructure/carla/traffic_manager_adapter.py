from __future__ import annotations

import logging
import socket
from dataclasses import dataclass
from threading import Lock
from typing import Any

from shared.config import CarlaSettings
from shared.errors import TrafficManagerBindError


logger = logging.getLogger("aistar.backend.traffic_manager")


@dataclass
class TrafficManagerHandle:
    """CARLA 成功绑定 Traffic Manager 端口后返回的基础设施句柄。"""

    manager: Any
    port: int


class CarlaTrafficManagerAdapter:
    """CARLA Traffic Manager 适配器。

    领域层和应用层不直接调用 `client.get_trafficmanager`。端口选择、复用和
    bind error 打印都收口到这里，排查端口占用时可以只看这一类。
    """

    def __init__(self, settings: CarlaSettings):
        self.settings = settings
        self._handle: TrafficManagerHandle | None = None
        self._lock = Lock()

    @property
    def handle(self) -> TrafficManagerHandle | None:
        return self._handle

    def reset(self):
        """CARLA 重启或断开连接后清理缓存句柄。"""

        with self._lock:
            self._handle = None

    def get_or_create(self, client: Any, port_span: int = 20) -> TrafficManagerHandle:
        with self._lock:
            if self._handle is None:
                self._handle = self._bind_full_physics_manager(client, port_span)
            return self._handle

    def _bind_full_physics_manager(self, client: Any, port_span: int) -> TrafficManagerHandle:
        last_error: Exception | None = None
        start_port = self.settings.traffic_manager_port
        for port in range(start_port, start_port + port_span):
            if port in {8000, 8001} or not 1 <= port <= 65535:
                continue
            if self._is_port_open(port):
                logger.info("Traffic Manager 端口 %s 已被占用，尝试下一个端口", port)
                continue
            try:
                manager = client.get_trafficmanager(port)
            except Exception as exc:
                last_error = exc
                logger.exception("Traffic Manager 绑定端口 %s 失败", port)
                continue
            try:
                manager.set_hybrid_physics_mode(False)
            except Exception as exc:
                raise TrafficManagerBindError(
                    f"Traffic Manager on port {port} could not disable hybrid physics: {exc}"
                ) from exc
            logger.info("Traffic Manager 已绑定端口 %s，已关闭混合物理模式", port)
            return TrafficManagerHandle(manager=manager, port=port)

        raise TrafficManagerBindError(
            f"Traffic Manager ports {start_port}-{start_port + port_span - 1} are unavailable: {last_error}"
        )

    def _is_port_open(self, port: int, timeout: float = 0.15) -> bool:
        try:
            with socket.create_connection((self.settings.host, port), timeout=timeout):
                return True
        except OSError:
            return False
