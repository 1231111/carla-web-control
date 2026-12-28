# Published aw-hil.scene-document/1 contract. DO NOT EDIT; use tools/publish-contract.py.
"""Versioned authoring contracts. Metres and pose degrees; explicit OpenSCENARIO angles use radians."""
from __future__ import annotations

from datetime import datetime
import math
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, field_validator, model_validator, model_serializer

DOCUMENT_CONTRACT = "aw-hil.scene-document/1"
ROAD_CONTRACT = "aw-hil.road-reference/1"
ASSET_CONTRACT = "aw-hil.actor-asset/1"
AUTHORING_SOURCE = "scene-editor-document/1"

Identifier = Annotated[str, StringConstraints(pattern=r"^[A-Za-z0-9_][A-Za-z0-9_.:-]{0,127}$")]
Text = Annotated[str, StringConstraints(min_length=1, max_length=256, pattern=r"\S")]
Sha256 = Annotated[str, StringConstraints(pattern=r"^[0-9a-f]{64}$")]
Version = Annotated[int, Field(ge=1, le=2**31 - 1)]
Coordinate = Annotated[float, Field(ge=-1_000_000, le=1_000_000)]
Friction = Annotated[float, Field(ge=0.1, le=0.9)]
Fraction = Annotated[float, Field(ge=0, le=1)]
Speed = Annotated[float, Field(ge=0, le=60)]
ActorKind = Literal["vehicle", "pedestrian", "cyclist", "traffic-light", "obstacle", "road-marking"]


class ContractModel(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, allow_inf_nan=False, validate_default=True)


class Coordinates(ContractModel):
    type: Literal["ENU"] = "ENU"
    unit: Literal["m"] = "m"
    yawConvention: Literal["ccw-from-east"] = "ccw-from-east"
    yawUnit: Literal["deg"] = "deg"
    speedUnit: Literal["m/s"] = "m/s"
    timeUnit: Literal["s"] = "s"


class Point(ContractModel):
    x: Coordinate
    y: Coordinate
    z: Coordinate = 0.0


class Pose(Point):
    yawDeg: float = Field(ge=-180, le=180)


class FrictionSegment(ContractModel):
    roadId: Identifier
    startM: float = Field(ge=0, lt=1_000_000)
    endM: float = Field(gt=0, le=1_000_000)
    roadMu: Friction

    @model_validator(mode="after")
    def ordered(self):
        if self.endM <= self.startM:
            raise ValueError("摩擦分段终点须大于起点")
        return self


class RoadParameters(ContractModel):
    template: Literal["straight", "curve", "cross", "t-junction", "roundabout", "merge"]
    lengthM: float | None = Field(default=None, ge=20, le=2000)
    radiusM: float | None = Field(default=None, ge=30, le=1000)
    approachLengthM: float | None = Field(default=None, ge=20, le=500)
    lanesPerDirection: int = Field(ge=1, le=3)
    laneWidthM: float = Field(ge=2.5, le=5)
    shoulderWidthM: float | None = Field(default=None, ge=0, le=10)
    sidewalkWidthM: float | None = Field(default=None, ge=0, le=10)
    marking: Literal["solid", "broken", "none"] | None = None
    signals: list[Pose] = Field(default_factory=list, max_length=256)

    @model_validator(mode="after")
    def dimensions(self):
        if self.template in ("curve", "straight", "merge") and self.lengthM is None:
            raise ValueError("此模板缺少道路长度")
        if self.template in ("curve", "roundabout") and self.radiusM is None:
            raise ValueError("此模板缺少半径")
        if self.template in ("cross", "t-junction", "roundabout") and self.approachLengthM is None:
            raise ValueError("此模板缺少进口长度")
        if self.template == "curve" and self.lengthM > math.pi * self.radiusM:
            raise ValueError("弯路转角超过 180 度")
        return self


class RoadReference(ContractModel):
    schemaVersion: Literal[ROAD_CONTRACT] = ROAD_CONTRACT
    source: Literal["opendrive", "carla-map"]
    mapName: str | None = Field(default=None, min_length=1, max_length=256)
    fileSha256: Sha256 | None = None
    sourceFileId: Sha256 | None = None
    parameters: RoadParameters | None = None
    segments: list[FrictionSegment] = Field(default_factory=list, max_length=4096)
    roadMu: Friction

    @model_validator(mode="after")
    def check_source(self):
        if self.source == "carla-map":
            if not self.mapName or self.fileSha256 or self.sourceFileId or self.parameters:
                raise ValueError("内置地图须指定地图名，不能同时指定外部道路或生成参数")
        elif self.mapName or not self.fileSha256 or self.fileSha256 != self.sourceFileId:
            raise ValueError("外部道路须绑定与源文件编号相同的内容摘要，不能冒用内置地图")
        ends = {}
        for i, segment in enumerate(self.segments):
            if segment.startM < ends.get(segment.roadId, 0):
                raise ValueError(f"第 {i + 1} 个路面摩擦分段重叠或未依里程排序")
            ends[segment.roadId] = segment.endM
        return self

    @property
    def map_id(self):
        return self.mapName if self.source == "carla-map" else f"OpenDRIVE/{self.fileSha256}"


class Trigger(ContractModel):
    type: Literal["distance", "time", "speed"]
    value: float = Field(ge=0, le=1_000_000)
    targetId: Identifier | None = None
    comparison: Literal["at-least", "at-most"]

    @model_validator(mode="after")
    def target(self):
        if (self.type == "distance") != (self.targetId is not None):
            raise ValueError("仅距离触发必须指定参照对象")
        if self.type == "speed" and self.value > 60:
            raise ValueError("触发车速超过 60 米/秒")
        return self


class Behavior(ContractModel):
    action: Literal["follow", "cut-in", "cross", "wrong-way", "run-red-light", "set-speed", "stop"]
    trigger: Trigger
    targetId: Identifier | None = None
    speedMps: Speed | None = None

    @model_validator(mode="after")
    def required_fields(self):
        if self.action == "follow" and not self.targetId:
            raise ValueError("跟车须指定目标车辆")
        if self.action == "set-speed" and self.speedMps is None:
            raise ValueError("变速动作缺少目标速度")
        if self.action == "stop" and self.speedMps not in (None, 0):
            raise ValueError("停车动作的目标速度必须为零")
        return self


class VehicleDynamicsReference(ContractModel):
    resourceId: Identifier
    resourceVersion: Version
    resourceType: Literal["vehicle"] = "vehicle"


class NativeActorBinding(ContractModel):
    schemaVersion: Literal["aw-hil.native-actor-binding/1"]
    nativeActorId: int = Field(strict=True, gt=0)
    worldId: str = Field(pattern=r"^[0-9]+$", max_length=32)
    nativeMapName: str = Field(min_length=1, max_length=256)
    opendriveSha256: Sha256


class Actor(ContractModel):
    id: Identifier
    role: Literal["ego", "traffic", "static"]
    kind: ActorKind
    name: Text
    assetId: Identifier
    assetVersion: Version
    assetDigest: Sha256 | None = None
    evaluationRefs: list[Identifier] | None = Field(default=None, max_length=256)
    blueprintId: Identifier | None = None
    nativeBinding: NativeActorBinding | None = None
    dynamicsProfile: VehicleDynamicsReference | None = None
    pose: Pose
    speedMps: Speed
    route: list[Point] = Field(default_factory=list, max_length=4096)
    behaviors: list[Behavior] = Field(default_factory=list, max_length=256)

    @model_serializer(mode="wrap")
    def omit_absent_dynamics(self, handler):
        value = handler(self)
        if self.dynamicsProfile is None:
            value.pop("dynamicsProfile", None)
        for key in ("assetDigest", "evaluationRefs", "nativeBinding"):
            if getattr(self, key) is None:
                value.pop(key, None)
        return value

    @model_validator(mode="after")
    def role_constraints(self):
        if self.nativeBinding is not None and self.kind != "traffic-light":
            raise ValueError("只有交通灯可显式绑定当前地图的原生对象")
        if self.dynamicsProfile is not None and self.kind != "vehicle":
            raise ValueError("仅车辆可绑定动力学档案")
        if self.role == "ego" and self.kind != "vehicle":
            raise ValueError("主车必须使用车辆资产")
        if (self.role == "static") != (self.kind in ("traffic-light", "obstacle", "road-marking")):
            raise ValueError("静态角色仅用于交通灯、障碍物或路面标线")
        if self.role == "static" and (self.speedMps or self.route or self.behaviors):
            raise ValueError("静态对象不能设置速度、行驶路线或驾驶动作")
        if self.id == "scene" or self.id.startswith("route:"):
            raise ValueError("对象编号与平台保留编号冲突")
        if len(self.route) == 1 or any(a == b for a, b in zip(self.route, self.route[1:])):
            raise ValueError("路线至少需要两个点，相邻点不能重复")
        limit = {"pedestrian": 3, "cyclist": 10}.get(self.kind, 60)
        if self.speedMps > limit or any((b.speedMps or 0) > limit for b in self.behaviors):
            raise ValueError(f"该对象的速度不能超过 {limit} 米/秒")
        return self


class StandardEnvironmentSource(ContractModel):
    kind: Literal["design", "measured"]
    reference: Text
    sourceSha256: Sha256 | None = None


class StandardSun(ContractModel):
    intensityLux: float = Field(ge=0)
    azimuthRad: float = Field(ge=0, le=2 * math.pi)
    elevationRad: float = Field(ge=-math.pi / 2, le=math.pi / 2)


class StandardPrecipitation(ContractModel):
    type: Literal["dry", "rain", "snow"]
    intensity: Fraction

    @model_validator(mode="after")
    def consistency(self):
        if (self.type == "dry") != (self.intensity == 0):
            raise ValueError("无降水强度必须为零，雨雪强度必须大于零")
        return self


class StandardEnvironmentDefinition(ContractModel):
    schemaVersion: Literal["aw-hil.standard-environment-definition/1"]
    dateTime: Annotated[str, StringConstraints(pattern=r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}$")]
    animation: bool
    cloudState: Literal["skyOff", "free", "cloudy", "overcast", "rainy"]
    sun: StandardSun
    fogVisualRangeM: float = Field(gt=0)
    precipitation: StandardPrecipitation
    source: StandardEnvironmentSource

    @model_validator(mode="after")
    def real_calendar(self):
        try:
            datetime.strptime(self.dateTime, "%Y-%m-%dT%H:%M:%S")
        except ValueError as exc:
            raise ValueError("标准环境 dateTime 必须是真实无时区日期时间") from exc
        return self


class OpenScenarioSun(ContractModel):
    azimuthRad: float = Field(ge=0, le=2 * math.pi)
    elevationRad: float = Field(ge=-math.pi / 2, le=math.pi / 2)
    intensity: float = Field(ge=0, description="OpenSCENARIO Sun intensity in lux")


class OpenScenarioEnvironment(ContractModel):
    source: Text
    cloudState: Literal["skyOff", "free", "cloudy", "overcast", "rainy"]
    dateTime: str = Field(max_length=64, pattern=r"^\d{4}-\d{2}-\d{2}T(?:[01]\d|2[0-3]):[0-5]\d:[0-5]\d(?:\.\d+)?$")
    sun: OpenScenarioSun
    fogVisualRangeM: float = Field(gt=0)
    roadFrictionScaleFactor: float = Field(gt=0, description="OpenSCENARIO dimensionless friction scale, not roadMu; source evidence required")

    @field_validator("dateTime")
    @classmethod
    def local_calendar_datetime(cls, value):
        try:
            datetime.fromisoformat(value)
        except ValueError as exc:
            raise ValueError("须为真实日期的 ISO 8601 本地日期时间，不含时区") from exc
        return value


NATIVE_WEATHER_REQUIRED = {"precipitation", "fog_density", "sun_altitude_angle", "sun_azimuth_angle",
                           "wetness", "cloudiness", "wind_intensity"}
NATIVE_WEATHER_FIELDS = NATIVE_WEATHER_REQUIRED | {"precipitation_deposits", "fog_distance", "fog_falloff",
    "scattering_intensity", "mie_scattering_scale", "rayleigh_scattering_scale", "dust_storm"}


class NativeWeather(ContractModel):
    source: Text
    targetCarlaVersion: Literal["1.0", "0.9.16"]
    parameters: dict[str, float]

    @model_validator(mode="after")
    def native_fields(self):
        if not NATIVE_WEATHER_REQUIRED <= self.parameters.keys() or self.parameters.keys() - NATIVE_WEATHER_FIELDS:
            raise ValueError("原生天气必须包含全部基础回读字段，禁止未知参数")
        for key, value in self.parameters.items():
            if not math.isfinite(value):
                raise ValueError(f"原生天气 {key} 必须是有限数")
            low, high = (-90, 90) if key == "sun_altitude_angle" else (0, 360) if key == "sun_azimuth_angle" else (0, 100) if key in {
                "precipitation", "fog_density", "wetness", "cloudiness", "wind_intensity", "precipitation_deposits", "dust_storm"} else (0, 1_000_000)
            if not low <= value <= high:
                raise ValueError(f"原生天气 {key} 超出声明字段范围")
        return self


class Environment(ContractModel):
    weather: Literal["clear", "cloudy", "rain", "snow", "fog", "dust", "night", "dawn", "dusk"]
    timeOfDay: Literal["day", "night", "dawn", "dusk", "morning", "afternoon", "evening"] | None = None
    clockTime: str | None = Field(default=None, pattern=r"^(?:[01]\d|2[0-3]):[0-5]\d$")
    rain: Fraction | None = None
    snow: Fraction | None = None
    fog: Fraction | None = None
    roadState: Literal["dry", "wet", "standing-water", "snow-covered", "icy"] | None = None
    lighting: Literal["day", "dusk", "night"] | None = None
    standardDefinition: StandardEnvironmentDefinition | None = None
    openScenario: OpenScenarioEnvironment | None = None
    nativeWeather: NativeWeather | None = None

    @model_serializer(mode="wrap")
    def omit_absent_catalog(self, handler):
        value = handler(self)
        if self.standardDefinition is None:
            value.pop("standardDefinition", None)
        if self.openScenario is None:
            value.pop("openScenario", None)
        if self.nativeWeather is None:
            value.pop("nativeWeather", None)
        return value

    @model_validator(mode="after")
    def matching_time(self):
        if self.clockTime is not None and self.openScenario is not None and self.clockTime != self.openScenario.dateTime[11:16]:
            raise ValueError("clockTime 须与 OpenSCENARIO dateTime 的时分一致")
        return self

    @model_validator(mode="after")
    def standard_consistency(self):
        standard = self.standardDefinition
        if standard is None: return self
        if self.weather == "dust": raise ValueError("扬尘尚无 XOSC 1.0 标准环境映射")
        if self.clockTime is not None and self.clockTime != standard.dateTime[11:16]:
            raise ValueError("clockTime 与标准环境 dateTime 时分不一致")
        expected_cloud = {"clear": "free", "cloudy": "cloudy", "rain": "rainy"}.get(self.weather)
        if expected_cloud is not None and standard.cloudState != expected_cloud:
            raise ValueError("天气与标准环境云况不一致")
        precip = standard.precipitation
        if self.weather in ("rain", "snow"):
            value = self.rain if self.weather == "rain" else self.snow
            if precip.type != self.weather or value is None or not math.isclose(value, precip.intensity, abs_tol=1e-12):
                raise ValueError("雨雪天气与标准环境降水种类、强度不一致")
        elif precip.type != "dry":
            raise ValueError("非雨雪天气必须声明无降水")
        if self.rain not in (None, 0) and self.weather != "rain" or self.snow not in (None, 0) and self.weather != "snow":
            raise ValueError("简化雨雪比例与天气不一致")
        return self


class Provenance(ContractModel):
    source: Text
    sourceSha256: Sha256 | None = None
    tool: Text | None = None
    toolVersion: Text | None = None


class ScriptLane(ContractModel):
    roadId: Identifier
    laneId: int = Field(ge=-1000, le=1000)

    @model_validator(mode="after")
    def driving_lane(self):
        if self.laneId == 0:
            raise ValueError("目标车道不能为道路参考线 0")
        return self


class StopLine(ContractModel):
    id: Identifier
    name: Text
    signalActorId: Identifier
    start: Point
    end: Point
    approachYawDeg: float = Field(ge=-180, le=180)

    @model_validator(mode="after")
    def geometry(self):
        dx, dy = self.end.x - self.start.x, self.end.y - self.start.y
        length = math.hypot(dx, dy)
        yaw = math.radians(self.approachYawDeg)
        if not .1 <= length <= 100 or abs(self.end.z - self.start.z) > 2:
            raise ValueError("停止线须为 0.1–100 米的非退化路面线段")
        if abs((dx * math.cos(yaw) + dy * math.sin(yaw)) / length) > .1:
            raise ValueError("停止线须与接近行驶方向垂直")
        return self


class ScriptTrigger(ContractModel):
    type: Literal["time", "distance", "distance-to-line", "speed", "after-event"]
    value: float = Field(ge=0, le=1_000_000)
    comparison: Literal["at-least", "at-most"]
    actorId: Identifier | None = None
    targetId: Identifier | None = None
    stopLineId: Identifier | None = None
    eventId: Identifier | None = None

    @model_validator(mode="after")
    def fields(self):
        expected = {"time": set(), "distance": {"actorId", "targetId"},
                    "distance-to-line": {"actorId", "stopLineId"}, "speed": {"actorId"},
                    "after-event": {"eventId"}}[self.type]
        actual = {key for key in ("actorId", "targetId", "stopLineId", "eventId") if getattr(self, key) is not None}
        if actual != expected or self.type == "distance" and self.actorId == self.targetId:
            raise ValueError("剧本触发条件的参照字段不完整、冗余或引用自身")
        if self.type == "speed" and self.value > 60:
            raise ValueError("触发速度超过 60 米/秒")
        if self.type == "after-event" and self.comparison != "at-least":
            raise ValueError("事件依赖只能在前置事件完成指定延迟后触发")
        return self


class ScriptAction(ContractModel):
    type: Literal["set-speed", "follow-route", "change-lane", "signal-state", "hold"]
    speedMps: Speed | None = None
    accelerationMps2: float | None = Field(default=None, gt=0, le=30)
    targetLane: ScriptLane | None = None
    signalState: Literal["red", "yellow", "green"] | None = None

    @model_validator(mode="after")
    def fields(self):
        actual = {key for key in ("speedMps", "accelerationMps2", "targetLane", "signalState") if getattr(self, key) is not None}
        expected = {"set-speed": {"speedMps", "accelerationMps2"},
                    "follow-route": {"speedMps", "accelerationMps2"},
                    "change-lane": {"speedMps", "accelerationMps2", "targetLane"},
                    "signal-state": {"signalState"}, "hold": set()}[self.type]
        if actual != expected:
            raise ValueError("动作参数不完整或包含不适用参数")
        return self


class ScriptEvent(ContractModel):
    id: Identifier
    name: Text
    actorId: Identifier
    trigger: ScriptTrigger
    action: ScriptAction
    durationS: float = Field(gt=0, le=86400)


class OvertakingGoal(ContractModel):
    triggerDistanceM: float = Field(gt=0, le=1000)
    earliestLaneChangeS: float = Field(ge=0, le=86400)
    targetLane: ScriptLane
    maxAccelerationMps2: float = Field(gt=0, le=30)
    completionGapM: float = Field(gt=0, le=100)
    returnToOriginLane: bool | None = Field(default=None, strict=True)

    @model_serializer(mode="wrap")
    def omit_unset_roundtrip(self, handler):
        value = handler(self)
        if self.returnToOriginLane is None:
            value.pop("returnToOriginLane", None)
        return value


class ScriptEvaluation(ContractModel):
    id: Identifier
    metric: Literal["collision-count", "red-light-violations", "stop-before-line", "minimum-gap",
                    "maximum-deceleration", "overtaking-time"]
    actorId: Identifier
    targetId: Identifier | None = None
    stopLineId: Identifier | None = None
    comparison: Literal["at-least", "at-most"]
    threshold: float = Field(ge=0, le=1_000_000)
    required: bool
    overtaking: OvertakingGoal | None = None

    @model_validator(mode="after")
    def fields(self):
        if (self.metric in ("minimum-gap", "overtaking-time")) != (self.targetId is not None):
            raise ValueError("间距或超车判定必须且仅能指定参照参与者")
        if (self.metric in ("red-light-violations", "stop-before-line")) != (self.stopLineId is not None):
            raise ValueError("红灯或停车判定必须且仅能绑定停止线")
        if (self.metric == "overtaking-time") != (self.overtaking is not None):
            raise ValueError("超车判定必须且仅能保存超车目标参数")
        expected = "at-least" if self.metric == "minimum-gap" else "at-most"
        if self.comparison != expected:
            raise ValueError("判定方向与指标不符")
        if self.metric in ("collision-count", "red-light-violations") and self.threshold % 1:
            raise ValueError("计数判定须使用整数阈值")
        return self


class SceneScript(ContractModel):
    schemaVersion: Literal["aw-hil.scene-script/1"]
    template: Literal["overtaking", "red-light-stop", "cut-in", "pedestrian-crossing", "custom"]
    stopLines: list[StopLine] = Field(max_length=256)
    events: list[ScriptEvent] = Field(max_length=1024)
    evaluations: list[ScriptEvaluation] = Field(min_length=1, max_length=256)

    def validate_links(self, actors, duration):
        def unique(rows, label):
            values = {row.id: row for row in rows}
            if len(values) != len(rows):
                raise ValueError(label + "编号重复")
            return values
        lines = unique(self.stopLines, "停止线")
        events = unique(self.events, "事件")
        unique(self.evaluations, "判定规则")
        def actor_ref(aid):
            if aid not in actors:
                raise ValueError("剧本引用不存在的参与者：" + aid)
            return actors[aid]
        for line in self.stopLines:
            if actor_ref(line.signalActorId).kind != "traffic-light":
                raise ValueError("停止线必须绑定真实交通灯参与者")
        for event in self.events:
            owner, trigger, action = actor_ref(event.actorId), event.trigger, event.action
            if owner.role == "ego":
                raise ValueError("主车由被测算法控制，剧本不能给主车写驾驶动作")
            if event.durationS > duration or trigger.type in ("time", "after-event") and trigger.value > duration:
                raise ValueError("事件时长或触发延迟超过场景时长")
            if trigger.type == "time" and trigger.comparison == "at-least" and trigger.value + event.durationS > duration:
                raise ValueError("定时事件结束时间超过场景时长")
            for aid in (trigger.actorId, trigger.targetId):
                if aid is not None: actor_ref(aid)
            if trigger.stopLineId is not None and trigger.stopLineId not in lines:
                raise ValueError("触发条件引用不存在的停止线")
            if trigger.eventId is not None and (trigger.eventId not in events or trigger.eventId == event.id):
                raise ValueError("事件依赖不存在或引用自身")
            if (action.type == "signal-state") != (owner.kind == "traffic-light"):
                raise ValueError("灯态动作只能且必须施加给交通灯")
            if owner.kind == "obstacle" and action.type != "hold":
                raise ValueError("障碍物只能保持静态")
            if action.type == "change-lane" and owner.kind != "vehicle":
                raise ValueError("变道动作仅支持车辆")
            if action.type in ("follow-route", "change-lane") and len(owner.route) < 2:
                raise ValueError("路线动作缺少至少两个已保存路线点")
            limit = {"pedestrian": 3, "cyclist": 10}.get(owner.kind, 60)
            if (action.speedMps or 0) > limit:
                raise ValueError("剧本速度超过参与者类型上限")
        # Each event has at most one predecessor; iterative walks avoid recursion on untrusted input.
        done = set()
        for eid in events:
            chain, current = set(), eid
            while current is not None and current not in done:
                if current in chain: raise ValueError("事件依赖形成循环")
                chain.add(current); current = events[current].trigger.eventId
            done.update(chain)
        refs = {aid: [] for aid in actors}
        for rule in self.evaluations:
            owner = actor_ref(rule.actorId)
            refs[owner.id].append(rule.id)
            if rule.targetId is not None:
                if rule.targetId == owner.id: raise ValueError("判定目标不能引用自身")
                target = actor_ref(rule.targetId); refs[target.id].append(rule.id)
                if rule.metric == "overtaking-time" and (owner.role != "ego" or target.kind != "vehicle"):
                    raise ValueError("超车目标须判定算法主车与参照车辆")
            if rule.stopLineId is not None and rule.stopLineId not in lines:
                raise ValueError("判定引用不存在的停止线")
            if rule.overtaking and rule.overtaking.earliestLaneChangeS > duration:
                raise ValueError("变道最早时间超过场景时长")
        for aid, actor in actors.items():
            if actor.assetDigest is None:
                raise ValueError("剧本参与者必须锁定精确资产原件摘要")
            if actor.evaluationRefs is None or sorted(actor.evaluationRefs) != sorted(refs[aid]):
                raise ValueError("参与者判定引用与剧本判定规则不一致")
            if actor.behaviors:
                raise ValueError("剧本事件为唯一行为源，不能同时保留旧驾驶动作")


class SceneDocument(ContractModel):
    schemaVersion: Literal[DOCUMENT_CONTRACT]
    name: Text
    description: str | None = Field(default=None, max_length=4096)
    coordinateSystem: Coordinates = Field(default_factory=Coordinates)
    road: RoadReference
    actors: list[Actor] = Field(min_length=1, max_length=4096)
    environment: Environment
    durationS: float = Field(gt=0, le=86400)
    provenance: Provenance
    script: SceneScript | None = None

    @model_serializer(mode="wrap")
    def omit_absent_script(self, handler):
        value = handler(self)
        if self.script is None:
            value.pop("script", None)
        return value

    @model_validator(mode="after")
    def linked(self):
        actors = {a.id: a for a in self.actors}
        if len(actors) != len(self.actors):
            raise ValueError("对象编号重复")
        if sum(a.role == "ego" for a in self.actors) != 1:
            raise ValueError("场景必须且只能有一辆主车")
        assets = {}
        for actor in self.actors:
            key = (actor.assetId, actor.assetVersion)
            identity = (actor.kind, actor.blueprintId)
            if assets.setdefault(key, identity) != identity:
                raise ValueError(f"对象 {actor.id} 与相同资产版本的蓝图或种类不一致")
            for index, behavior in enumerate(actor.behaviors):
                field = f"对象 {actor.id} 的第 {index + 1} 个动作"
                trigger = behavior.trigger
                for ref in (behavior.targetId, trigger.targetId):
                    if ref is not None and (ref == actor.id or ref not in actors):
                        raise ValueError(field + "引用了自身或不存在的对象")
                if behavior.action == "follow" and actors[behavior.targetId].kind != "vehicle":
                    raise ValueError(field + "的跟车目标必须是车辆")
                if trigger.type == "time" and trigger.value > self.durationS:
                    raise ValueError(field + "的触发时间超过场景时长")
        if self.script is not None:
            self.script.validate_links(actors, self.durationS)
        return self


class Dimensions(ContractModel):
    lengthM: float = Field(gt=0, le=1000)
    widthM: float = Field(gt=0, le=1000)
    heightM: float = Field(gt=0, le=1000)


class Collision(ContractModel):
    shape: Literal["box", "capsule", "convex-hull", "mesh", "none"]
    dimensions: Dimensions
    center: Point
    meshSha256: Sha256 | None = None

    @model_validator(mode="after")
    def mesh_reference(self):
        if (self.shape in ("mesh", "convex-hull")) != bool(self.meshSha256):
            raise ValueError("网格或凸包碰撞体必须提供对应的网格摘要")
        return self


READ_ONLY_PHYSICS = {"wheelWidthM", "corneringStiffness", "springRate", "suspensionDampingRatio"}
READ_ONLY_REASON = "CARLA 运行时忽略写入，回读仍是蓝图原值"


class PhysicalParameter(ContractModel):
    key: Literal["wheelWidthM", "corneringStiffness", "springRate", "suspensionDampingRatio",
                 "massKg", "tireFrictionMultiplier", "maxBrakeTorqueNm", "wheelbaseM"]
    value: float | None = Field(default=None, ge=0, le=1_000_000_000)
    unit: Text
    source: Text
    effect: Literal["runtime", "read-only", "asset-reload", "unavailable"]
    reason: Text | None = None

    @model_validator(mode="after")
    def supported(self):
        if self.key in READ_ONLY_PHYSICS and self.effect not in ("read-only", "unavailable"):
            raise ValueError("该轮胎或悬架参数只读，" + READ_ONLY_REASON)
        if self.key == "wheelbaseM" and self.effect == "runtime":
            raise ValueError("轴距不能在运行时调整")
        if self.effect in ("read-only", "unavailable") and not self.reason:
            raise ValueError("只读或未接入参数须标明原因")
        if (self.effect == "unavailable") != (self.value is None):
            raise ValueError("仅未接入参数应省略数值")
        if self.value is not None and self.key == "massKg" and not 0 < self.value <= 10000:
            raise ValueError("质量须大于零且不超过 10000 千克")
        return self


class License(ContractModel):
    name: Text
    reference: Text


class AssetSource(ContractModel):
    fileName: Text
    sha256: Sha256
    origin: Text
    tool: Text | None = None
    toolVersion: Text | None = None


STANDARD_VEHICLE_DEFINITION_CONTRACT = "aw-hil.standard-vehicle-definition/1"
StandardVehicleCategory = Literal[
    "bicycle", "bus", "car", "motorbike", "semitrailer", "trailer", "train", "tram", "truck", "van"
]
StandardSourceKind = Literal["design", "measured", "manufacturer", "native-readback", "blender-report"]


class StandardFrame(ContractModel):
    unit: Literal["m"] = "m"
    handedness: Literal["right"] = "right"
    forward: Literal["+X"] = "+X"
    left: Literal["+Y"] = "+Y"
    up: Literal["+Z"] = "+Z"
    origin: Text


class StandardVector(ContractModel):
    x: Coordinate
    y: Coordinate
    z: Coordinate


class StandardRotation(ContractModel):
    x: float = Field(ge=-180, le=180)
    y: float = Field(ge=-180, le=180)
    z: float = Field(ge=-180, le=180)


class StandardModelTransform(ContractModel):
    translationM: StandardVector
    rotationDeg: StandardRotation
    rotationOrder: Literal["XYZ"] = "XYZ"


class StandardBoundingBox(ContractModel):
    center: StandardVector
    dimensions: Dimensions


class StandardAxle(ContractModel):
    positionX: float = Field(ge=-1000, le=1000)
    positionZ: float = Field(ge=-1000, le=1000)
    trackWidth: float = Field(gt=0, le=20)
    wheelDiameter: float = Field(gt=0, le=10)
    maxSteeringRad: float = Field(ge=0, le=math.pi)


class StandardAxles(ContractModel):
    front: StandardAxle
    rear: StandardAxle

    @model_validator(mode="after")
    def ordered(self):
        if self.front.positionX <= self.rear.positionX:
            raise ValueError("标准车辆定义的前轴必须位于后轴前方")
        return self


class StandardPerformance(ContractModel):
    maxSpeedMps: float = Field(gt=0, le=1000)
    maxAccelerationMps2: float = Field(gt=0, le=100)
    maxDecelerationMps2: float = Field(gt=0, le=100)


class StandardSource(ContractModel):
    kind: StandardSourceKind
    reference: Text
    sourceSha256: Sha256 | None = None


class StandardSources(ContractModel):
    coordinates: StandardSource
    boundingBox: StandardSource
    axles: StandardSource
    performance: StandardSource


class StandardVehicleDefinition(ContractModel):
    schemaVersion: Literal[STANDARD_VEHICLE_DEFINITION_CONTRACT]
    modelSha256: Sha256
    vehicleCategory: StandardVehicleCategory
    referenceFrame: StandardFrame
    modelToVehicle: StandardModelTransform
    boundingBox: StandardBoundingBox
    axles: StandardAxles
    performance: StandardPerformance
    sources: StandardSources


class OpenScenarioPerformance(ContractModel):
    maxSpeedMps: float = Field(gt=0)
    maxAccelerationMps2: float = Field(gt=0)
    maxDecelerationMps2: float = Field(gt=0)


class OpenScenarioAxle(ContractModel):
    """OpenSCENARIO axle geometry in metres; maxSteering is in radians."""
    maxSteering: float = Field(ge=0, le=math.pi / 2)
    wheelDiameter: float = Field(gt=0)
    trackWidth: float = Field(gt=0)
    positionX: float
    positionZ: float


class OpenScenarioVehicle(ContractModel):
    source: Text
    performance: OpenScenarioPerformance
    frontAxle: OpenScenarioAxle
    rearAxle: OpenScenarioAxle


class ActorAsset(ContractModel):
    schemaVersion: Literal[ASSET_CONTRACT]
    assetId: Identifier
    version: Version
    kind: ActorKind
    blueprintId: Identifier | None = None
    name: Annotated[str, StringConstraints(min_length=1, max_length=128, pattern=r"[\p{Han}]")]
    dimensions: Dimensions
    collision: Collision
    physics: list[PhysicalParameter] = Field(max_length=64)
    license: License
    source: AssetSource
    dynamicsProfile: VehicleDynamicsReference | None = None
    standardDefinition: StandardVehicleDefinition | None = None
    openScenario: OpenScenarioVehicle | None = None

    @model_serializer(mode="wrap")
    def omit_absent_dynamics(self, handler):
        value = handler(self)
        if self.dynamicsProfile is None:
            value.pop("dynamicsProfile", None)
        if self.standardDefinition is None:
            value.pop("standardDefinition", None)
        if self.openScenario is None:
            value.pop("openScenario", None)
        return value

    @model_validator(mode="after")
    def distinct_parameters(self):
        if self.collision.shape == "none" and self.kind != "road-marking":
            raise ValueError("仅路面标线资产可声明无碰撞体")
        if self.kind == "road-marking" and self.collision.shape != "none":
            raise ValueError("路面标线须明确声明无碰撞体，不能冒充障碍物")
        if self.dynamicsProfile is not None and self.kind != "vehicle":
            raise ValueError("仅车辆资产可绑定动力学档案")
        if self.standardDefinition is not None:
            if self.kind != "vehicle":
                raise ValueError("仅车辆资产可绑定标准车辆定义")
            if self.standardDefinition.modelSha256 != self.source.sha256:
                raise ValueError("标准车辆定义必须绑定当前车辆原件摘要")
        if self.openScenario is not None and self.kind != "vehicle":
            raise ValueError("仅车辆资产可填写 OpenSCENARIO 车辆目录")
        keys = {p.key for p in self.physics}
        if len(keys) != len(self.physics):
            raise ValueError("物理参数重复")
        if self.kind == "vehicle" and not READ_ONLY_PHYSICS.issubset(keys):
            raise ValueError("车辆须列出轮胎宽度、侧偏刚度、弹簧刚度、悬架阻尼比的只读或未接入状态")
        return self
