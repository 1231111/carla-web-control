from __future__ import annotations

from domain.simulation_entity.models import (
    EgoVehicleSpawnSpec,
    ScenarioEntityPlacementSpec,
    ScenarioEntityType,
)
from domain.task.models import RoadTestScenarioSpec


class TaskAppService:
    """测试任务和场景规划应用服务。

    第一阶段仍由接口层调用 CARLA 生成实体，但“要生成什么场景”已经用领域对象表达，
    不再只靠一组没有业务含义的布尔值和数字传来传去。
    """

    def build_standard_road_test_spec(
        self,
        ego_filter: str = "vehicle.tesla.model3",
        pedestrians: bool = True,
        obstacles: bool = True,
        signs: bool = True,
        npc_vehicles: int = 1,
        autopilot: bool = False,
    ) -> RoadTestScenarioSpec:
        placements: list[ScenarioEntityPlacementSpec] = []
        if pedestrians:
            placements.append(
                ScenarioEntityPlacementSpec(
                    entity_type=ScenarioEntityType.PEDESTRIAN,
                    blueprint_filter="walker.pedestrian.0007",
                    distance_ahead=35,
                    lateral_offset=3.2,
                    z_offset=0.1,
                    label="前方35m行人",
                )
            )
        if obstacles:
            placements.extend(
                [
                    ScenarioEntityPlacementSpec(
                        entity_type=ScenarioEntityType.OBSTACLE,
                        blueprint_filter="static.prop.constructioncone",
                        distance_ahead=55,
                        lateral_offset=-0.8,
                        z_offset=0.1,
                        label="前方55m锥桶",
                    ),
                    ScenarioEntityPlacementSpec(
                        entity_type=ScenarioEntityType.OBSTACLE,
                        blueprint_filter="static.prop.streetbarrier",
                        distance_ahead=55,
                        lateral_offset=0.8,
                        z_offset=0.1,
                        label="前方55m障碍物",
                    ),
                ]
            )
        if signs:
            placements.append(
                ScenarioEntityPlacementSpec(
                    entity_type=ScenarioEntityType.TRAFFIC_SIGN,
                    blueprint_filter="static.prop.trafficwarning",
                    distance_ahead=80,
                    lateral_offset=4.2,
                    z_offset=0.1,
                    label="前方80m交通标志",
                )
            )
        for index in range(npc_vehicles):
            distance = 70 + index * 18
            placements.append(
                ScenarioEntityPlacementSpec(
                    entity_type=ScenarioEntityType.NPC_VEHICLE,
                    blueprint_filter="vehicle.audi.a2",
                    distance_ahead=distance,
                    lateral_offset=0.0,
                    z_offset=0.3,
                    label=f"前方{distance}m NPC车辆",
                )
            )

        return RoadTestScenarioSpec(
            ego_vehicle_spawn=EgoVehicleSpawnSpec(blueprint_filter=ego_filter),
            placements=tuple(placements),
            autopilot=autopilot,
        )
