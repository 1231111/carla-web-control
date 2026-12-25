"""Version-preserving request contracts for this module."""
from __future__ import annotations
from typing import Any, Literal, Optional
from pydantic import BaseModel, Field
from modules._shared.contracts import StrictModel as _StrictModel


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


