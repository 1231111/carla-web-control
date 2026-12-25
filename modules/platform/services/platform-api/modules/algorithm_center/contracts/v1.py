"""Stable HTTP and cross-module DTOs owned by algorithm-center."""
from __future__ import annotations

from typing import Any, Optional

from pydantic import BaseModel, ConfigDict, Field


REF_SCHEMA = "aw-hil.algorithm-version-ref/1"
SNAPSHOT_SCHEMA = "aw-hil.algorithm-snapshot/1"


class StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)


class AlgorithmCreate(StrictModel):
    name: Optional[str] = None
    type: Optional[str] = None
    protocol: Optional[str] = None
    contract: Optional[dict[str, Any]] = None
    params: Optional[dict[str, Any]] = None
    environment: Optional[dict[str, Any]] = None


class AlgorithmUpdate(AlgorithmCreate):
    expectedVersion: int | None = Field(default=None, strict=True, ge=1)


class AlgorithmVersionRef(StrictModel):
    schemaVersion: str = REF_SCHEMA
    id: str = Field(min_length=1, max_length=128)
    version: int = Field(strict=True, ge=1)
    snapshotHash: str = Field(pattern=r"^[0-9a-f]{64}$")


class AlgorithmSnapshot(StrictModel):
    schemaVersion: str = SNAPSHOT_SCHEMA
    reference: str = Field(min_length=1, max_length=160)
    id: str = Field(min_length=1, max_length=128)
    version: int = Field(strict=True, ge=1)
    snapshotHash: str = Field(pattern=r"^[0-9a-f]{64}$")
    snapshot: dict[str, Any]
