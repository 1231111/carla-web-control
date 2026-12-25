"""Version-preserving request contracts for this module."""
from __future__ import annotations
from typing import Any, Literal, Optional
from pydantic import BaseModel, Field
from modules._shared.contracts import StrictModel as _StrictModel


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


class CaptureExistingScenarioRequest(BaseModel):
    model_config = {"extra": "forbid", "strict": True}
    name: str = Field(min_length=1, max_length=256)
    expectedGateway: dict


