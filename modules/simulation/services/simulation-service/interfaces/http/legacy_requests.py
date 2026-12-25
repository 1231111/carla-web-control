"""Legacy HTTP request models (extracted verbatim from bootstrap).

bootstrap re-exports these names; route handlers and tests keep using the
same classes. No behavior change.
"""
from __future__ import annotations

from pydantic import BaseModel, Field

from interfaces.http import task_controller


class LegacyManualEgoVehicleControlRequest(BaseModel):
    throttle: float = Field(0.0, ge=0.0, le=1.0)
    steer: float = Field(0.0, ge=-1.0, le=1.0)
    brake: float = Field(0.0, ge=0.0, le=1.0)
    reverse: bool = False
    hand_brake: bool = False


class LegacySetWeatherRequest(BaseModel):
    preset: str = "ClearNoon"


class LegacySpawnEgoVehicleRequest(task_controller.SpawnEgoVehicleRequest):
    pass


class LegacyCreateRoadTestScenarioRequest(BaseModel):
    ego_filter: task_controller.EgoBlueprint = "vehicle.tesla.model3"
    autopilot: bool = False
    pedestrians: bool = True
    obstacles: bool = True
    signs: bool = True
    npc_vehicles: int = Field(1, ge=0, le=4)


class LegacyLoadMapRequest(BaseModel):
    town: str = "Town10HD_Opt"


class LegacyBsmInjectionRequest(BaseModel):
    target: str = "VUT-01"
    timestamp: float | None = None
    x: float = 0.0
    y: float = 0.0
    speed: float = 0.0
    heading: float = 0.0


class LegacyAiEndpointRequest(BaseModel):
    name: str = "Default AI Endpoint"
    mode: str = "online"
    protocol: str = "REST"
    endpoint: str = "http://127.0.0.1:9000/infer"
    enabled: bool = True


class LegacyConfigureSensorRequest(BaseModel):
    sensor_type: str = "camera"
    enabled: bool = True
    noise: float = 0.0
    dropout: float = 0.0
    fault: str = "none"


class LegacyCreateTestTaskRequest(BaseModel):
    name: str = "Untitled test"
    scenario: str = "Town10HD_Opt"
    batch_count: int = Field(1, ge=1, le=500)
    description: str = ""


class LegacySaveScenarioTemplateRequest(BaseModel):
    name: str = "Scenario"
    map_name: str = "Town10HD_Opt"
    weather: str = "ClearNoon"
    vehicles: int = 4
    notes: str = ""


class LegacyConfigureUserRequest(BaseModel):
    username: str = "tester"
    role: str = "tester"


class LegacyConfigureVideoStreamRequest(BaseModel):
    preset: str = "balanced"


class ScenarioEntityPlacementRequest(BaseModel):
    """可视化场景编辑器传来的单类实体生成参数。"""

    entity_type: str = "pedestrian"
    blueprint_filter: str = ""
    label: str = ""
    distance_ahead: float = Field(35.0, ge=-50.0, le=300.0)
    lateral_offset: float = Field(0.0, ge=-20.0, le=20.0)
    z_offset: float = Field(0.2, ge=-2.0, le=10.0)
    yaw_offset: float = Field(0.0, ge=-360.0, le=360.0)
    count: int = Field(1, ge=1, le=20)
    spacing: float = Field(8.0, ge=0.0, le=50.0)
    behavior: str = "static"
    speed: float = Field(0.0, ge=0.0, le=80.0)


class ParameterizedScenarioRequest(BaseModel):
    """页面参数化生成道路测试场景的请求。"""

    name: str = "参数化道路测试场景"
    map_name: str = ""
    weather: str = "ClearNoon"
    friction: float = Field(0.8, ge=0.1, le=0.9)
    ego_filter: task_controller.EgoBlueprint = "vehicle.tesla.model3"
    autopilot: bool = False
    entities: list[ScenarioEntityPlacementRequest] = Field(default_factory=list)


class AiClosedLoopRequest(BaseModel):
    """AI 闭环运行配置。当前先支持 REST 推理接口。"""

    endpoint: str = "http://127.0.0.1:9000/infer"
    protocol: str = "REST"
    hz: float = Field(5.0, ge=1.0, le=20.0)
    enabled: bool = True

