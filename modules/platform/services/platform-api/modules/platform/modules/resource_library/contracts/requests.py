"""Version-preserving request contracts for this module."""
from __future__ import annotations
from typing import Any, Literal, Optional
from pydantic import BaseModel, Field
from modules._shared.contracts import StrictModel as _StrictModel


class ResourceCreate(_StrictModel):
    type: Optional[str] = None
    name: Optional[str] = None
    config: Optional[dict] = None


class ResourceUpdate(_StrictModel):
    name: Optional[str] = None
    config: Optional[dict] = None
    expectedVersion: int | None = Field(default=None, strict=True, ge=1)


