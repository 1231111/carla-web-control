"""Version-preserving request contracts for this module."""
from __future__ import annotations
from typing import Any, Literal, Optional
from pydantic import BaseModel, Field
from modules._shared.contracts import StrictModel as _StrictModel


class EngineConnect(BaseModel):
    adapter: str = "carla-gateway"
    host: Optional[str] = None
    port: Optional[int] = None
    mapId: Optional[str] = None


class MapLoad(BaseModel):
    mapId: str


class RunStart(BaseModel):
    executionTarget: Optional[Literal["carla-gateway"]] = "carla-gateway"
    algorithmVersionId: Optional[str] = None
    expectedGateway: Optional[dict] = None
    scenarioId: Optional[str] = None
    # P13: bind to a published scenario version (None = latest published
    # version, or the working draft when the scenario has no versions).
    versionId: Optional[str] = None
    npcCount: Optional[int] = 8
    seed: Optional[int] = 42
    timeScale: Optional[float] = 1.0
    # P14: planned duration in sim seconds (None = no auto-completion).
    # When set, RUNNING -> COMPLETED once sim time reaches it (A94).
    durationSec: Optional[float] = None
    # Phase 4: "kinematic" (default, unchanged) or "bicycle" (3-DOF).
    dynamicsModel: Optional[str] = "carla"
    # Formal direct Run: unified dynamics binding (see dynamics_binding).
    dynamicsBinding: Optional[dict] = None
    resourceVersions: Optional[list] = None
    mode: Optional[str] = None
    # P09: traffic participants (pedestrians / cyclists) for this run.
    # Validated by EngineManager.start_run (validate_participant_configs);
    # kind 'vehicle' is rejected — vehicles are NPCs via npcCount.
    participants: Optional[list[dict[str, Any]]] = None


class RunCreate(BaseModel):
    """P13: create a Run bound to an immutable snapshot.

    dynamicsModel / participants default to None = "take from the bound
    snapshot" (snapshot ego dynamics reference / snapshot traffic). An
    explicit value overrides the snapshot. npcCount / seed / timeScale
    are run parameters, not snapshot content (snapshot traffic vehicles
    are NOT applied to NPC spawning; see A89).
    """
    taskId: Optional[str] = Field(default=None, min_length=1)
    expectedSimulationSnapshotHash: Optional[str] = Field(default=None, pattern="^[0-9a-f]{64}$")
    executionTarget: Literal["carla-gateway"] = "carla-gateway"
    algorithmVersionId: Optional[str] = None
    expectedGateway: Optional[dict] = None
    scenarioId: Optional[str] = None
    versionId: Optional[str] = None
    npcCount: Optional[int] = 8
    seed: Optional[int] = 42
    timeScale: Optional[float] = 1.0
    dynamicsModel: Optional[str] = None
    # Formal direct Run (no taskId): mode + unified dynamics binding.
    mode: Optional[str] = None
    dynamicsBinding: Optional[dict] = None
    resourceVersions: Optional[list] = None
    participants: Optional[list[dict[str, Any]]] = None
    # P14: planned duration in sim seconds (None = no auto-completion).
    # When set, RUNNING -> COMPLETED once sim time reaches it (A94).
    durationSec: Optional[float] = None


class ExecutionPreflightRequest(BaseModel):
    model_config = {"extra": "forbid"}
    taskId: Optional[str] = Field(default=None, min_length=1)
    scenarioId: Optional[str] = None
    versionId: Optional[str] = None
    algorithmVersionId: Optional[str] = None
    executionTarget: Optional[Literal["carla-gateway"]] = "carla-gateway"
    expectedGateway: Optional[dict] = None
    mode: Optional[str] = None
    dynamicsBinding: Optional[dict] = None
    resourceVersions: Optional[list] = None


class EnvironmentUpdate(BaseModel):
    weather: Optional[str] = None
    friction: Optional[float] = None
    timeOfDay: Optional[str] = None
    rain: Optional[float] = None
    fog: Optional[float] = None
    # P10: snowfall intensity 0-1, road surface state, clock time HH:MM,
    # lighting preset. All optional; validated in the endpoint.
    snow: Optional[float] = None
    roadState: Optional[str] = None
    clockTime: Optional[str] = None
    lighting: Optional[str] = None


class VehicleControl(BaseModel):
    steer: Optional[float] = None
    throttle: Optional[float] = None
    brake: Optional[float] = None
    targetSpeed: Optional[float] = None
    mode: Optional[str] = None
    emergency: Optional[bool] = None


