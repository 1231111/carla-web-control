"""Pydantic request models for the platform API (spec sections 5, 9)."""

from __future__ import annotations

from typing import Any, Literal, Optional

from pydantic import BaseModel, Field


class ScenarioCreate(BaseModel):
    name: Optional[str] = None
    category: Optional[str] = "urban"
    tags: list[str] = Field(default_factory=list)
    engine: Optional[str] = "CARLA"
    map: Optional[dict] = None
    environment: Optional[dict] = None
    # P05: full SceneSnapshot (raw dict). If present it is validated
    # (field-path issues -> 400); if absent a default snapshot is built.
    snapshot: Optional[dict] = None
    # P16: scenario library extension (§11) — project assignment, code,
    # status. projectId None = unassigned; code None = derived from name;
    # status None = "active".
    projectId: Optional[str] = None
    code: Optional[str] = None
    status: Optional[str] = None
    # P16: resources referenced by this scenario (vehicle/sensor/
    # environment resource ids). Referenced resources cannot be deleted.
    resourceIds: Optional[list[str]] = None


class ScenarioUpdate(BaseModel):
    name: Optional[str] = None
    category: Optional[str] = None
    tags: Optional[list[str]] = None
    engine: Optional[str] = None
    map: Optional[dict] = None
    environment: Optional[dict] = None
    # P05: replaces the working-draft snapshot (validated if present).
    # Publishing an immutable version is POST /{id}/versions, not PUT.
    snapshot: Optional[dict] = None
    # P16: project assignment / code / status (same rules as create).
    projectId: Optional[str] = None
    code: Optional[str] = None
    status: Optional[str] = None
    # P16: referenced resource ids (validated to exist when provided).
    resourceIds: Optional[list[str]] = None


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


class CaptureExistingScenarioRequest(BaseModel):
    model_config = {"extra": "forbid", "strict": True}
    name: str = Field(min_length=1, max_length=256)
    expectedGateway: dict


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


class TaskCreate(BaseModel):
    name: Optional[str] = None
    scenarioId: Optional[str] = None
    algorithmId: Optional[str] = None
    repeats: Optional[int] = 1
    parameters: Optional[dict] = None


# ---------------------------------------------------------------------------
# P16: management business request models (§8 / §11).
#
# Unknown keys are rejected (extra="forbid" -> 422 with field paths),
# matching the P12 unknown-field discipline for management writes.
# ---------------------------------------------------------------------------

from pydantic import ConfigDict


class _StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid")


class ProjectCreate(_StrictModel):
    code: Optional[str] = None
    name: Optional[str] = None
    description: Optional[str] = None


class ProjectUpdate(_StrictModel):
    name: Optional[str] = None
    description: Optional[str] = None


class ResourceCreate(_StrictModel):
    type: Optional[str] = None
    name: Optional[str] = None
    config: Optional[dict] = None


class ResourceUpdate(_StrictModel):
    name: Optional[str] = None
    config: Optional[dict] = None
    expectedVersion: int | None = Field(default=None, strict=True, ge=1)


class AlgorithmCreate(_StrictModel):
    name: Optional[str] = None
    type: Optional[str] = None
    protocol: Optional[str] = None
    contract: Optional[dict] = None
    params: Optional[dict] = None
    environment: Optional[dict] = None


class AlgorithmUpdate(_StrictModel):
    expectedVersion: Optional[int] = Field(default=None, strict=True, ge=1)
    name: Optional[str] = None
    type: Optional[str] = None
    protocol: Optional[str] = None
    contract: Optional[dict] = None
    params: Optional[dict] = None
    environment: Optional[dict] = None


class TestPlanCreate(_StrictModel):
    projectId: Optional[str] = None
    name: Optional[str] = None
    cases: Optional[list[dict]] = None


class TestPlanUpdate(_StrictModel):
    name: Optional[str] = None
    cases: Optional[list[dict]] = None
    status: Optional[str] = None


class TestTaskCreate(_StrictModel):
    projectId: Optional[str] = None
    name: Optional[str] = None
    scenarioVersionId: Optional[str] = None
    algorithmVersionId: Optional[str] = None
    testPlanId: Optional[str] = None
    executionConfig: Optional[dict] = None
    evaluationConfig: Optional[dict] = None


class TestTaskUpdate(TestTaskCreate):
    """Full-replacement edit of a draft task (same shape as create).

    ``expectedUpdatedAt`` is the optimistic-concurrency guard: when the
    caller sends the ``updatedAt`` it read, a task changed since then is
    rejected with 409 instead of being silently overwritten.
    """

    expectedUpdatedAt: Optional[str] = None


class RequirementCreate(_StrictModel):
    projectId: Optional[str] = None
    code: Optional[str] = None
    title: Optional[str] = None
    description: Optional[str] = None
    status: Optional[str] = None


class RequirementUpdate(_StrictModel):
    code: Optional[str] = None
    title: Optional[str] = None
    description: Optional[str] = None
    status: Optional[str] = None


class DefectCreate(_StrictModel):
    projectId: Optional[str] = None
    title: Optional[str] = None
    description: Optional[str] = None
    severity: Optional[str] = None
    requirementIds: Optional[list[str]] = None
    taskId: Optional[str] = None
    runId: Optional[str] = None
    owner: Optional[str] = None


class DefectUpdate(_StrictModel):
    title: Optional[str] = None
    description: Optional[str] = None
    severity: Optional[str] = None
    status: Optional[str] = None
    owner: Optional[str] = None
    remediation: Optional[str] = None
    retestTaskId: Optional[str] = None
    retestVerdict: Optional[str] = None
    reason: Optional[str] = None


class AcceptanceCreate(_StrictModel):
    projectId: Optional[str] = None
    name: Optional[str] = None
    signer: Optional[str] = None
    note: Optional[str] = None


class MetricCreate(_StrictModel):
    """P17: create a metric definition (version 1)."""

    id: Optional[str] = None
    category: Optional[str] = None
    name: Optional[str] = None
    type: Optional[str] = None
    description: Optional[str] = None
    dataSource: Optional[str] = None
    formula: Optional[str] = None
    unit: Optional[str] = None
    threshold: Optional[float] = None
    rule: Optional[str] = None
    validity: Optional[str] = None


class MetricUpdate(_StrictModel):
    """P17: update a metric definition — any change creates a new version."""

    category: Optional[str] = None
    name: Optional[str] = None
    type: Optional[str] = None
    description: Optional[str] = None
    dataSource: Optional[str] = None
    formula: Optional[str] = None
    unit: Optional[str] = None
    threshold: Optional[float] = None
    rule: Optional[str] = None
    validity: Optional[str] = None


class RuleCreate(_StrictModel):
    """P17: create an evaluation rule (version auto-assigned v<N+1>)."""

    metrics: Optional[list] = None
    required: Optional[list] = None
    note: Optional[str] = None


class EvaluateRequest(_StrictModel):
    """P17: manual (re-)evaluation of a terminal Run."""

    ruleVersion: Optional[str] = None
    required: Optional[list] = None
    evaluationConfig: Optional[dict] = None


class UserCreate(_StrictModel):
    name: Optional[str] = None
    role: Optional[str] = None


class UserUpdate(_StrictModel):
    name: Optional[str] = None
    role: Optional[str] = None


class ArchivePolicyCreate(_StrictModel):
    """P18: create an archive policy (scope + retention days)."""

    scope: Optional[dict] = None
    retentionDays: Optional[int] = None
    enabled: Optional[bool] = None


class ExportCreate(_StrictModel):
    """P18: create an export job (scope + format)."""

    scope: Optional[dict] = None
    format: Optional[str] = None


class CleanupRequest(_StrictModel):
    """P18: data-center cleanup (dryRun summary unless confirm=true)."""

    dryRun: Optional[bool] = None
    confirm: Optional[bool] = None
