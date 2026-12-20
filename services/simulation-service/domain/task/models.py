from __future__ import annotations

from dataclasses import dataclass, field

from domain.simulation_entity.models import EgoVehicleSpawnSpec, ScenarioEntityPlacementSpec


@dataclass(frozen=True)
class RoadTestScenarioSpec:
    """CARLA 标准道路测试场景的业务规格。

    接口层只传递一个场景规格，避免在多层函数之间传递一堆零散参数。
    """

    ego_vehicle_spawn: EgoVehicleSpawnSpec = field(default_factory=EgoVehicleSpawnSpec)
    placements: tuple[ScenarioEntityPlacementSpec, ...] = ()
    autopilot: bool = False


@dataclass(frozen=True)
class TestTask:
    """测试任务的基础信息。"""

    name: str
    scenario: str
    batch_count: int = 1
    description: str = ""
