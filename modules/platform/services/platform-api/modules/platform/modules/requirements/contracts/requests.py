"""Version-preserving request contracts for this module."""
from __future__ import annotations
from typing import Any, Literal, Optional
from pydantic import BaseModel, Field
from modules._shared.contracts import StrictModel as _StrictModel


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


