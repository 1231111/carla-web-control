from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum


class ScenarioEntityType(StrEnum):
    """测试场景里可以布置的实体类型。"""

    EGO_VEHICLE = "ego_vehicle"
    NPC_VEHICLE = "npc_vehicle"
    PEDESTRIAN = "pedestrian"
    OBSTACLE = "obstacle"
    TRAFFIC_LIGHT = "traffic_light"
    TRAFFIC_SIGN = "traffic_sign"


@dataclass(frozen=True)
class EgoVehicleSpawnSpec:
    """生成被测车辆时需要的业务参数。"""

    blueprint_filter: str = "vehicle.tesla.model3"
    role_name: str = "hero"


@dataclass(frozen=True)
class ScenarioEntityPlacementSpec:
    """相对被测车辆或道路点位布置场景实体的意图。"""

    entity_type: ScenarioEntityType
    blueprint_filter: str
    distance_ahead: float
    lateral_offset: float = 0.0
    z_offset: float = 0.2
    label: str = ""


@dataclass(frozen=True)
class ManualEgoVehicleControlCommand:
    """对被测车辆下发的手动驾驶控制指令。"""

    throttle: float
    steer: float
    brake: float
    reverse: bool = False
    hand_brake: bool = False
