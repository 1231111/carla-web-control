from __future__ import annotations

from dataclasses import dataclass


@dataclass
class RuntimeSession:
    """应用层跟踪的当前仿真运行会话状态。"""

    connected: bool = False
    current_map: str | None = None
    last_error: str | None = None


@dataclass
class TrafficManagerState:
    """Traffic Manager 生命周期属于运行域，不属于 HTTP 接口层。"""

    enabled: bool = False
    port: int | None = None
    last_error: str | None = None
