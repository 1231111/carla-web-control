from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class SimulationMap:
    """面向测试人员展示的地图，不暴露 CARLA 内部路径。"""

    name: str
    display_name: str | None = None


@dataclass(frozen=True)
class ScenarioSpawnPoint:
    """车辆、行人、障碍物等场景实体可复用的生成锚点。"""

    x: float
    y: float
    z: float
    yaw: float = 0.0
