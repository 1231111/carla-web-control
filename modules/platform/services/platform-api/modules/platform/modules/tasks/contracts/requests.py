"""Version-preserving request contracts for this module."""
from __future__ import annotations
from typing import Any, Literal, Optional
from pydantic import BaseModel, Field
from modules._shared.contracts import StrictModel as _StrictModel


class TaskCreate(BaseModel):
    name: Optional[str] = None
    scenarioId: Optional[str] = None
    algorithmId: Optional[str] = None
    repeats: Optional[int] = 1
    parameters: Optional[dict] = None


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


